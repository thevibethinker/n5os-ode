#!/bin/sh
set -eu
exec python3 "$(dirname "$0")/scripts/ode_install.py" "$@"
