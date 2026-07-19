# DevNotes.app (macOS packaging)

Personal packaging tool that wraps DevNotes as a native-ish macOS app using
pywebview. Postgres, the FastAPI backend, and the built frontend all run as
native local processes — no Docker.

## Prerequisites

- Homebrew Postgres installed (e.g. `brew install postgresql@15`, any recent
  version works). It doesn't need to be running — the app starts it
  automatically if needed, using trust authentication as your macOS user (no
  password prompt).
- Node.js/npm available at build time only (to build the frontend's static
  assets) — not required on the machine that runs the packaged app.

## Build

```bash
cd mac
./build.sh
```

This produces `dist/DevNotes.app`. The backend (FastAPI, SQLAlchemy,
asyncpg, Alembic, uvicorn) and its own `app` package are vendored via
`pip install --target` into the bundle at build time, and the frontend is
built once with `VITE_API_URL` pointing at `http://localhost:30081`.

**Important:** don't delete `mac/.build-venv/` after building. The backend
runs as a subprocess of the app (not in-process) using
`.build-venv/bin/python3` directly — asyncpg's compiled extension crashes
with a low-level `SystemError` if imported inside py2app's own frozen
interpreter, so the backend needs a plain, unfrozen interpreter instead, and
`.build-venv` is it (its absolute path is baked into
`dist/DevNotes.app/Contents/Resources/runtime_python.txt` at build time).
This is fine for this project's personal single-machine scope, but means
`.build-venv` is a real runtime dependency of the built app, not just build
scratch space. One layer further down, `.build-venv` itself is a symlink-based
venv on top of whatever `python3` resolved to at build time (typically a
Homebrew or pyenv-managed interpreter) — if that base interpreter is later
upgraded or uninstalled, `.build-venv/bin/python3` can break even though the
venv directory itself is untouched. If backend startup ever fails with an
interpreter-not-found error, rebuilding (`./build.sh`) regenerates both the
venv and `runtime_python.txt` against whatever `python3` currently resolves
to.

## Install

Drag `dist/DevNotes.app` into `/Applications`.

## First launch

macOS Gatekeeper will refuse to open an unsigned app via double-click the
first time. Right-click `DevNotes.app` → **Open** → **Open** in the dialog.
This is only needed once; subsequent launches work normally (including via
Spotlight/Dock).

## Ports

The backend listens on `127.0.0.1:30081` and the frontend's static files are
served from `127.0.0.1:30080` — both loopback-only, both above the common
dev-server port ranges to avoid collisions.

## Architecture note: why the backend is a subprocess

The backend (FastAPI/SQLAlchemy/asyncpg/Alembic/uvicorn) runs as a *subprocess*
of the app, spawned via `backend_scripts/backend_runner.py` under the plain
interpreter recorded in `runtime_python.txt` — not in-process inside the
launcher. This was forced by a real, reproduced bug: asyncpg's compiled C
extension raises `SystemError: ... raised unreported exception` when imported
inside py2app's own frozen interpreter bootstrap, even though the identical
compiled files import fine under a normal interpreter. Running the backend in
a separate, unfrozen process sidesteps this entirely. See
`mac/app/backend_runner.py`'s module docstring and `mac/app/server_control.py`
(`_clean_subprocess_env`) for the mechanics.

One consequence: `pg_control.DatabaseSetupError` and `server_control.
MigrationError` (database-setup and migration failures) can now only be
raised *inside* the subprocess, not in `main.py`. `startup_sequence` in
`main.py` can no longer catch them by type — it only sees a generic
`ServerStartTimeoutError` if the backend fails to become healthy in time,
with the subprocess's captured log (`~/Library/Logs/DevNotes/backend.log`)
appended as detail text. So a database-setup failure and a slow-starting
backend both currently surface under the same "DevNotes did not become ready
in time" title; the appended log content is what actually distinguishes them
for the user. This is an accepted tradeoff of the subprocess split, not an
oversight.
