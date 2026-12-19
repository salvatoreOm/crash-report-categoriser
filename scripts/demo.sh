#!/bin/sh
# Walks through two weekly files for the screen recording. Press Enter to advance.
#   sh scripts/demo.sh data/reports-week1.txt data/reports-week2.txt
set -e
[ $# -eq 2 ] || { echo "usage: sh scripts/demo.sh WEEK1 WEEK2"; exit 2; }
step() {
    printf '\n$ crashcat %s ' "$*" >&2  # stderr, so a pipe cannot hold the prompt back
    read -r _
    python3 -m crashcat --db demo.db "$@"
}
step reset
step ingest "$1"
step ingest "$2"
step show ISS-9
step reports ISS-9 | head -20
step reset
