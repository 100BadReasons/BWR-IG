#!/usr/bin/env bash
# ./ig.sh <command> — see `./ig.sh --help`
cd "$(dirname "$0")" && exec /usr/bin/env python3 -m ig "$@"
