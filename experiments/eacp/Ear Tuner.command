#!/bin/bash
set -eu
cd "$(dirname "$0")/../../src"
export PYTHONPATH=.
exec python3 -m ear_tuner.macos_desktop --native-window "$@"
