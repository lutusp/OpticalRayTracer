#!/usr/bin/env bash

# launch in visible terminal:
args="$@"
tty -s || [ -n "$1" ] || exec gnome-terminal -- $0 "$args"

# get path:
path=$(pwd)

set -euo pipefail

clear

PORT="${1:-8092}"

# kill off prior servers without script exit

fuser -k $PORT/tcp || true

echo "Starting Ray Tracer on http://localhost:${PORT}"
echo "Press Ctrl+C to stop."

nohup uvicorn python_source.main:app --host 0.0.0.0 --port "${PORT}" --reload > errors.log 2>&1 &

xdg-open "http://localhost:${PORT}"

sleep 4

# prompt if no arg is present:
[[ $1 == "" ]] && {
	read -p "Press Enter to close this window:"
}