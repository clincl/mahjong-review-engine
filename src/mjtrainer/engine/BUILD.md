# Review engine: build and versions

A Tenhou log goes in, the review comes out (the format is in `docs/REVIEW-FORMAT.md`; its number is
`SCHEMA` in `schema.py`). Nothing here imports the app this was split from.

## Run

```bash
python -m mjtrainer.engine LOG.xml --player NAME    # or --seat 0..3; -o review.json
```

Run it from the repo with `uv run`. To keep `vendor/` and `models/` somewhere else, set
`MJ_ENGINE_ROOT` to the folder that holds them. The log's file name becomes the game's id. Loading takes seconds and about 1 GB of memory.

## Queue worker

Reviews can be queued in Postgres (`jobs.py`); `sql/001_queue.sql` makes the tables.
A worker takes one game at a time, yours before opponents', and another picks up the job of one that
stopped:

```bash
DATABASE_URL=postgresql://user:password@localhost/trainer python -m mjtrainer.engine.worker
```

It also needs `pg8000` (BSD). `--once` stops when the queue is empty.

## Versions

For Apple Silicon Macs, ARM Linux and x86 Linux.

- Python 3.12 with numpy 2.5.5, torch 2.16.0, onnxruntime 1.32.0, mahjong 2.3.0
- [Mortal](https://github.com/Equim-chan/Mortal) (AGPL-3.0) at `0cff2b52982be5b1163aa9a62fb01f03ce91e0d2`, built with Rust 1.91.1
- [Mikiri](https://github.com/nanomena/mikiri) (MIT) at `ada2a1f42c9b0e01bcd7dc0a29602c396fc17cf5`

## Build

In the folder that will be `MJ_ENGINE_ROOT`, with the Python packages above installed
(`scripts/setup.sh` does all of this):

```bash
mkdir -p vendor/lib models
git clone https://github.com/Equim-chan/Mortal vendor/Mortal
git -C vendor/Mortal checkout 0cff2b52982be5b1163aa9a62fb01f03ce91e0d2
git clone https://github.com/nanomena/mikiri vendor/mikiri
git -C vendor/mikiri checkout ada2a1f42c9b0e01bcd7dc0a29602c396fc17cf5

(cd vendor/Mortal && PYO3_PYTHON="$(command -v python)" \
  RUSTFLAGS="-C link-arg=-undefined -C link-arg=dynamic_lookup" \
  cargo +1.91.1 build -p libriichi --lib --release --locked)
cp vendor/Mortal/target/release/libriichi.dylib vendor/lib/libriichi.so

cmake -S vendor/mikiri -B vendor/mikiri/build/native -DCMAKE_BUILD_TYPE=Release
cmake --build vendor/mikiri/build/native --parallel
cp vendor/mikiri/mikiri.json vendor/mikiri/build/native/libmikiri_c.dylib vendor/lib/
```

On Linux, leave `RUSTFLAGS` out, and the two libraries end in `.so`: copy
`target/release/libriichi.so` and `libmikiri_c.so`.

We also patch libriichi (`patches/libriichi-hand.patch`) for its practice table.
Reviews do not use the patched part.

## Practice tables

`python -m mjtrainer.engine.tables` hosts practice games for several players in one process: one
table each, at most `MJ_TABLES` (4) open, one left alone for 30 minutes closed. It reads one JSON
request per line on its input and answers on its output (see the top of `tables.py`); logs go to
its error output. It also runs bot self-play (`bots.py`), one run at a time: the public site starts its
runs there. The web app never loads the game engine: it starts this process and asks.
The game itself is `match.py`, which imports nothing from the web app. It needs the patched
libriichi (`patches/libriichi-hand.patch`), built like the one above.

## Models

Not part of the source. Put them in `models/` and check each with `shasum -a 256`.
`MODEL-LICENSE.txt` holds the terms of the Miai weights; Mortal's weights and the tenpai reader are AGPL-3.0.

| File | From | SHA-256 |
|---|---|---|
| `mortal.pth` | https://huggingface.co/hhim8826/mortal3-b40c192/resolve/main/mortal.pth | `ec679c428766af25fe2c0520938fffc7047f6c8016e3930f3b6c61fdabe48559` |
| `tenpai.onnx` | https://huggingface.co/hhim8826/mortal3-b40c192/resolve/main/tenpai.onnx | `50893ddca230bd90c678086bc8e3b9fe229492b5c9f15fe8145149464b8c1cea` |
| `riichi-4p-2612.safetensors` | https://github.com/nanomena/mikiri/releases/download/v2612/riichi-4p-2612.safetensors | `00c647edef44bccef45b5df36ee5f2181fc6070bd26253968461dcb3892bae04` |
| `riichi-4p-H-2612.safetensors` | https://github.com/nanomena/mikiri/releases/download/v2612/riichi-4p-H-2612.safetensors | `e3dc3a42cfdb15eca6837c9053090e36d111e9603b9b308d05cf6581f870c46d` |
| `MODEL-LICENSE.txt` | https://github.com/nanomena/mikiri/releases/download/v2612/MODEL-LICENSE.txt | `b11e4bdff0567412fb02aa0825bf3b4ffed9e3bde3f2703544c394a20b8e2f3b` |
