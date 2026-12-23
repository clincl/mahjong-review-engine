"""python -m mjtrainer.engine.worker: review what is queued in DATABASE_URL, one game at a time."""

from __future__ import annotations

import argparse
import os
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

from . import jobs
from .convert import UnsupportedGame

IDLE = 5.0  # seconds between looks at an empty queue
PULSE = 15.0  # seconds between signs of life


def review(reviewer, job: dict) -> dict:
    with tempfile.TemporaryDirectory() as folder:
        log = Path(folder) / f"{job['game_id']}.xml"  # the reviewer takes the id from the name
        log.write_bytes(job["log"])
        if job["seat"] < 0:
            return reviewer.review_file(log, job["player"])
        return reviewer.review_seat(log, job["seat"], f"{job['game_id']}~{job['seat']}")


def work_one(url: str, worker: str, reviewer, pulse: float = PULSE,
             stale: float = jobs.STALE) -> dict | None:
    """Take one job and see it through; returns it, or None when nothing is waiting."""
    db = jobs.connect(url)
    try:
        job = jobs.claim(db, worker, stale)
        if job is None:
            return None
        done = threading.Event()

        def alive() -> None:
            own = None  # its own connection: one serves one thread
            while not done.wait(pulse):
                try:
                    own = own or jobs.connect(url)
                    jobs.beat(own, job, worker)
                except Exception as e:  # noqa: BLE001 - a lost database must not stop the heart
                    print(f"job {job['id']}: no sign of life sent ({e})", file=sys.stderr, flush=True)
                    own = None  # connect afresh next time
            if own:
                own.close()

        heart = threading.Thread(target=alive, daemon=True)
        heart.start()
        try:
            result = review(reviewer(), job)
        except UnsupportedGame as e:
            jobs.give_back(db, job, worker, "skipped", str(e))
        except ImportError:  # a broken install: no game gets the blame
            db.run("UPDATE jobs SET status = 'queued', attempts = attempts - 1 "
                   "WHERE id = :id", id=job["id"])
            raise
        except (KeyboardInterrupt, SystemExit):
            raise
        # BaseException: a panic inside libriichi (pyo3's PanicException) is no Exception
        except BaseException as e:  # noqa: BLE001 - one odd game must not stop the queue
            jobs.give_back(db, job, worker, "failed", f"review crashed ({type(e).__name__}: {e})")
        else:
            jobs.finish(db, job, worker, result)
        finally:
            done.set()
            heart.join()
        return job
    finally:
        db.close()


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog=__package__ + ".worker", description=__doc__)
    p.add_argument("--once", action="store_true", help="stop when the queue is empty")
    p.add_argument("--seconds", type=float, help="take no new job after this long")
    args = p.parse_args(argv)
    start = time.monotonic()
    url = os.environ.get("DATABASE_URL")
    if not url:
        sys.exit("set DATABASE_URL, like postgresql://user:password@localhost/trainer")
    worker = f"{socket.gethostname()}:{os.getpid()}"
    loaded = []

    def reviewer():
        if not loaded:  # the models are loaded for the first job and kept
            from .review import Reviewer

            loaded.append(Reviewer())
        return loaded[0]

    while args.seconds is None or time.monotonic() - start < args.seconds:
        job = work_one(url, worker, reviewer)
        if job:
            print(f"job {job['id']}: {job['game_id']} seat {job['seat']}", flush=True)
        elif args.once:
            return
        else:
            time.sleep(IDLE)


if __name__ == "__main__":
    main()
