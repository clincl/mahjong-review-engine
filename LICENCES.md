# Licences

This repo is AGPL-3.0-or-later (`LICENSE`).

## Python packages it installs (`uv.lock`)

Direct dependencies:

| Package | Licence |
|---|---|
| torch (CPU build on Linux) | BSD-style, with Apache-2.0 and other permissive parts |
| numpy | BSD-3-Clause (with 0BSD, MIT, Zlib, CC0 parts) |
| onnxruntime | MIT |
| mahjong | MIT |
| pg8000 (and scramp, asn1crypto, python-dateutil, six) | BSD, MIT-0, MIT, BSD and Apache-2.0 |

Development only (`uv sync` installs them): pytest (MIT) and ruff (MIT).

Their own dependencies are MIT, BSD, Apache-2.0, PSF-2.0 or MPL-2.0 (`certifi`, per file). Checked
2026-12-21 against the packages' metadata; nothing is GPL or AGPL. `uv pip list` shows the set.

## Built or downloaded by `scripts/setup.sh`

| Part | Licence |
|---|---|
| Mortal (libriichi) at the pinned commit, plus `patches/libriichi-hand.patch` | AGPL-3.0-or-later |
| Mortal weights and tenpai reader by hhim8826 | AGPL-3.0 |
| Mikiri | MIT |
| Miai weights | Miai Model License 1.0 (`models/MODEL-LICENSE.txt`): read it before using the weights for anything but reviewing games |
| Rust and the C and C++ compilers used to build | tools, not shipped |

## Tools the build uses (not shipped, not part of this repo)

| Tool | Licence |
|---|---|
| Rust, installed by `scripts/setup.sh` through rustup | MIT or Apache-2.0 |
| CMake (your own, or `uvx cmake` from PyPI) | BSD-3-Clause |
| gcc, g++ and make (`build-essential` on Debian or Ubuntu) or Apple's command line tools | GPL for the compilers; the programs they build are not covered by it |
| uv, git, curl | MIT or Apache-2.0, GPL-2.0, curl licence |

Nothing in this table is copied into the repo or into what you build, except that Rust's standard
library (MIT or Apache-2.0) is linked into `libriichi`.
