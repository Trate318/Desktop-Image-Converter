#!/bin/sh
# Build dist/Image Converter.app. Needs Homebrew's Python 3.13 with Tk:
#   brew install python-tk@3.13
# Other Pythons work too (PYTHON=/path/to/python3 ./build.sh) if their Tk is 8.6 or newer.
set -eu
cd "$(dirname "$0")"

PYTHON=${PYTHON:-/opt/homebrew/bin/python3.13}
if [ ! -x .venv/bin/python ]; then
    "$PYTHON" -m venv .venv
fi
.venv/bin/python -m pip install --quiet --disable-pip-version-check -r requirements.txt -r requirements-build.txt

.venv/bin/python -m unittest discover -s tests -q
.venv/bin/python -m PyInstaller --noconfirm --clean --log-level WARN ImageConverter.spec

echo "Built dist/Image Converter.app"
