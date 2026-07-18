#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

python3 -m venv .build-venv
source .build-venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt

cp ../docker-compose.yml app/resources/docker-compose.yml

rm -rf build dist
python setup.py py2app

deactivate

echo "Built $SCRIPT_DIR/dist/DevNotes.app"
