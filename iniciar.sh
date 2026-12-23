#!/usr/bin/env bash
# Linux: ./iniciar.sh   (o ./iniciar.sh verify | demo | test)
cd "$(dirname "$0")"
python3 start.py "$@"
