#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

python3 -m venv .build-venv
source .build-venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt

rm -rf app/resources/vendor app/resources/migrations app/resources/frontend_dist app/resources/backend_scripts

pip install --target app/resources/vendor ../backend

mkdir -p app/resources/migrations
cp -r ../backend/alembic app/resources/migrations/alembic
cp ../backend/alembic.ini app/resources/migrations/alembic.ini

(cd ../frontend && VITE_API_URL="http://localhost:30081" npm ci && VITE_API_URL="http://localhost:30081" npm run build)
cp -r ../frontend/dist app/resources/frontend_dist

# pg_control.py, server_control.py, and backend_runner.py must run under a
# plain (non-py2app-frozen) interpreter at runtime -- see backend_runner.py's
# module docstring for why -- so they're bundled here as loose files rather
# than relying on py2app's own modulegraph freezing of main.py's siblings.
mkdir -p app/resources/backend_scripts
cp app/pg_control.py app/resources/backend_scripts/pg_control.py
cp app/server_control.py app/resources/backend_scripts/server_control.py
cp app/backend_runner.py app/resources/backend_scripts/backend_runner.py

# The backend subprocess is spawned with this exact interpreter -- it's the
# one `pip install --target app/resources/vendor` just installed compiled
# wheels (asyncpg, pydantic-core) for, so it's guaranteed ABI-compatible.
# This persists on disk after the build (never deleted), which is fine for
# this project's personal single-machine scope.
python3 -c "import sys; print(sys.executable)" > app/resources/runtime_python.txt

rm -rf build dist
python setup.py py2app

deactivate

echo "Built $SCRIPT_DIR/dist/DevNotes.app"
