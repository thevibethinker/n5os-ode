#!/usr/bin/env bash
set -eu
if [[ "$1" =~ ^0{40}$ ]]; then
    git rev-parse --verify "$2^{commit}" >/dev/null
else
    git merge-base --is-ancestor "$1" "$2"
fi
