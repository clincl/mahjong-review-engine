# Mahjong review engine

Reviews a game of riichi mahjong from [Tenhou](https://tenhou.net/): for every decision the player
made, two AI judges say which move they would play and how much the move cost. It is the engine
behind a private riichi trainer at <https://mahjong.chuanlin.dev>; the trainer's web pages are not part
of this repo.

- **Miai** (via Mikiri) and **Mortal** judge each decision. A mistake needs both to reject the move
  and the move to cost real points, so style choices stay out.
- A **queue worker** takes games from a Postgres table, yours before other players', and another
  worker picks up a job whose worker stopped.
- A **table host** runs practice games against the bots, for the trainer's Play page, and bot
  self-play.

## Licence

AGPL-3.0-or-later (`LICENSE`), because it builds on Mortal. If you offer this on a network, you
must offer its source to the people who use it. The Miai weights have their own terms
(`models/MODEL-LICENSE.txt` after setup). Credits and the licences of everything it uses are listed
at the end and in [LICENCES.md](LICENCES.md).

## Build

Works on Apple Silicon Macs, and on ARM or x86 Linux (Python 3.12). You need
[uv](https://docs.astral.sh/uv/), git and curl, and a C and C++ compiler (macOS: `xcode-select
--install`; Debian or Ubuntu: `sudo apt install build-essential`).

```bash
git clone <this repo> && cd <this repo>
./scripts/setup.sh
```

The script is safe to run again. It installs the Python packages, builds Mortal's game library and
Mikiri at pinned versions, applies `patches/libriichi-hand.patch` (needed only by the table host),
downloads the models (about 150 MB, each checked against a SHA-256) and checks that the judges
load. Everything goes into `vendor/`, `models/` and `.venv/`. The first run takes a while: it builds
Rust and C++ code. More detail, and what the script does by hand, is in
[src/mjtrainer/engine/BUILD.md](src/mjtrainer/engine/BUILD.md).

## Review a game

```bash
uv run python -m mjtrainer.engine LOG.xml --player "Name as shown in the game" -o review.json
# or pick the seat instead:  --seat 0
```

`LOG.xml` is a Tenhou game log (the `mjlog` XML). Its file name, without `.xml`, becomes the game's
id. Loading takes seconds and about 1 GB of memory; a game takes about a minute and a half on an
M-series Mac and about two on a small server. Games with rules the engine does not know are refused
with a reason. The output format is in [docs/REVIEW-FORMAT.md](docs/REVIEW-FORMAT.md).

**Do not commit game logs.** Tenhou does not allow redistributing them, and they carry players'
names.

## Run the queue worker

```bash
psql "$DATABASE_URL" -f sql/001_queue.sql        # once: users, games, jobs and reviews
DATABASE_URL=postgresql://user:password@host/dbname uv run python -m mjtrainer.engine.worker
```

Add a game with a row in `games` and one in `jobs` (`seat` -1 reviews the player named in `player`,
0 to 3 reviews that seat; a lower `priority` runs first). The finished review is written to
`reviews` and the job is marked done. `--once` stops when the queue is empty. See the top of
`src/mjtrainer/engine/jobs.py` and `worker.py`.

A database on another machine must offer TLS with a certificate this machine trusts; `SSL_CERT_FILE`
can name a private authority's. One on `localhost` needs none.

## Run the table host

```bash
uv run python -m mjtrainer.engine.tables
```

It reads one JSON request per line on its input and answers on its output (described at the top of
`src/mjtrainer/engine/tables.py`). At most `MJ_TABLES` (default 4) tables are open, one per owner,
and a table left alone for 30 minutes is closed. One self-play run can go at a time, apart from
those tables.

## Tests

```bash
uv run pytest -q
```

These cover the log reader and the review rules; they need no models. Tests that need the built
engines are in the private trainer.

## Credits

- [Miai Mahjong](https://riichi.miai.moe/) and its engine [Mikiri](https://github.com/nanomena/mikiri)
  by nanomena (Mikiri: MIT; weights: Miai Model License 1.0)
- [Mortal](https://github.com/Equim-chan/Mortal) by Equim-chan (AGPL-3.0-or-later)
- [Mortal weights and tenpai reader](https://huggingface.co/hhim8826/mortal3-b40c192) by hhim8826 (AGPL-3.0)
- [mahjong](https://github.com/MahjongRepository/mahjong) by MahjongRepository (MIT)
