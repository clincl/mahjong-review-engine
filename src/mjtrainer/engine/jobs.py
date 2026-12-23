"""The review queue in Postgres, as a worker sees it: take a job, stay alive, hand it in.

The tables are made by `sql/001_queue.sql`. A job whose worker has stopped giving signs
of life goes back to the next one that asks, MAX_ATTEMPTS times at most. A user can ask for a
failed job again, one run at a time, until it has run MAX_RUNS times in all.
"""

from __future__ import annotations

import json
import ssl
from contextlib import contextmanager, nullcontext, suppress
from ipaddress import ip_address
from urllib.parse import parse_qs, unquote, urlsplit

MAX_ATTEMPTS = 3
MAX_RUNS = 6  # the user's own retries included
STALE = 120.0  # seconds without a sign of life before a job is taken from its worker
TIMEOUT = 15.0  # seconds the database may stay silent: longer than it takes to wake


class Unreachable(RuntimeError):
    """The database did not answer."""


def _local(host: str) -> bool:
    try:
        return ip_address(host).is_loopback
    except ValueError:  # a name
        return host == "localhost"


def connect(url: str):
    """postgresql://user:password@host:port/database, or ...?host=/socket/folder.

    A database on another machine is reached only over TLS, with its certificate and host name
    checked, whatever the address says about `sslmode`. SSL_CERT_FILE can name a private authority."""
    import pg8000.native

    u = urlsplit(url)
    if u.scheme not in ("postgres", "postgresql"):
        raise ValueError("the database address must start with postgresql://")
    folder = parse_qs(u.query).get("host", [None])[0]
    where = {"unix_sock": f"{folder}/.s.PGSQL.{u.port or 5432}"} if folder else {
        "host": u.hostname or "localhost", "port": u.port or 5432}
    if not folder and not _local(where["host"]):
        # without this pg8000 checks nothing, and goes on in plain text if the server has no TLS
        where["ssl_context"] = ssl.create_default_context()
    lost = (pg8000.exceptions.InterfaceError, OSError)

    class Connection(pg8000.native.Connection):
        def __init__(self, *args, **kwargs) -> None:
            try:
                super().__init__(*args, **kwargs)
            except lost as e:
                raise Unreachable(f"the database did not answer ({e})") from e

        def close(self) -> None:
            with suppress(*lost):  # a broken one is closed all the same
                super().close()

        # pg8000 sends a query with values in three rounds. Neon's pooler may hand the server
        # to another client between them unless a transaction holds it, and the values then
        # reach that client's statement.
        def run(self, sql, stream=None, types=None, **params):
            # the status is None until a new connection's first query
            alone = self._transaction_status not in (b"T", b"E") and (params or stream is not None)
            try:
                with transaction(self) if alone else nullcontext():
                    rows = super().run(sql, stream=stream, types=types, **params)
                    context = self._context
            except lost as e:
                raise Unreachable(f"the database did not answer ({e})") from e
            self._context = context  # .columns and .row_count are this query's, not COMMIT's
            return rows

    return Connection(
        unquote(u.username or "postgres"), database=u.path.lstrip("/") or "postgres",
        password=unquote(u.password) if u.password else None, timeout=TIMEOUT, **where)


@contextmanager
def transaction(db):
    db.run("BEGIN")
    try:
        yield db
    except BaseException:
        with suppress(Unreachable):  # the first failure is the one to report
            db.run("ROLLBACK")
        raise
    db.run("COMMIT")


def claim(db, worker: str, stale: float = STALE) -> dict | None:
    """The next job, now this worker's: lowest priority number, then fewest tries (so a job that
    takes its worker down does not stay ahead of the others), then oldest."""
    db.run("UPDATE jobs SET status = 'failed', reason = 'its worker kept stopping' "
           "WHERE status = 'running' AND attempts >= :most "
           "AND beat < now() - make_interval(secs => :stale)", most=MAX_ATTEMPTS, stale=stale)
    rows = db.run(
        "UPDATE jobs SET status = 'running', worker = :worker, beat = now(), "
        "attempts = attempts + 1 WHERE id = ("
        "  SELECT id FROM jobs WHERE status = 'queued' "
        "  OR (status = 'running' AND beat < now() - make_interval(secs => :stale))"
        "  ORDER BY priority, attempts, id FOR UPDATE SKIP LOCKED LIMIT 1) "
        "RETURNING id, user_id, game_id, seat, player, attempts", worker=worker, stale=stale)
    if not rows:
        return None
    job = dict(zip(("id", "user_id", "game_id", "seat", "player", "attempts"), rows[0],
                   strict=True))
    [[job["log"]]] = db.run("SELECT log FROM games WHERE user_id = :u AND game_id = :g",
                            u=job["user_id"], g=job["game_id"])
    return job


# every change below is ignored once another worker has taken the job over
_MINE = "WHERE id = :id AND worker = :worker AND status = 'running'"


def beat(db, job: dict, worker: str) -> None:
    db.run(f"UPDATE jobs SET beat = now() {_MINE}", id=job["id"], worker=worker)


def finish(db, job: dict, worker: str, review: dict) -> bool:
    """Save the review and close the job; False if the job is no longer this worker's."""
    with transaction(db):
        if not db.run(f"UPDATE jobs SET status = 'done', reason = NULL {_MINE} RETURNING id",
                      id=job["id"], worker=worker):
            return False
        db.run("INSERT INTO reviews (user_id, game_id, seat, review) "
               "VALUES (:u, :g, :s, CAST(:r AS jsonb)) ON CONFLICT (user_id, game_id, seat) "
               "DO UPDATE SET review = EXCLUDED.review, done = now()",
               u=job["user_id"], g=job["game_id"], s=job["seat"],
               r=json.dumps(review, ensure_ascii=False))
    return True


def give_back(db, job: dict, worker: str, status: str, reason: str) -> None:
    """`status` is "skipped" for a game that can never be reviewed, else "failed": then it is
    tried again until its attempts run out."""
    if status == "failed" and job["attempts"] < MAX_ATTEMPTS:
        status = "queued"
    db.run(f"UPDATE jobs SET status = :status, reason = :reason {_MINE}",
           status=status, reason=reason, id=job["id"], worker=worker)
