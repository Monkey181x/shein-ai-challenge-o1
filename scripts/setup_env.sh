#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."

/usr/bin/python3 -c 'import sys; assert sys.version_info[:3] == (3, 9, 6), sys.version'
if [[ "$(uname -s)" == Darwin ]]; then
  if ! command -v brew >/dev/null; then
    echo "Homebrew is required to provision libomp on macOS." >&2
    exit 1
  fi
  if ! test -r "$(brew --prefix libomp)/lib/libomp.dylib"; then
    brew install libomp
  fi
  test -r "$(brew --prefix libomp)/lib/libomp.dylib"
fi

/usr/bin/python3 -m venv .venv39
python=.venv39/bin/python
"$python" -m pip --isolated --disable-pip-version-check install --no-compile --only-binary=:all: \
  numpy==1.26.4 pandas==2.2.3 scipy==1.13.1 scikit-learn==1.5.2 \
  lightgbm==4.5.0 xgboost==2.1.4
"$python" -m pip --disable-pip-version-check check
"$python" -B scripts/check_env.py
