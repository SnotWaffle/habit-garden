#!/bin/bash
# Double-click launcher. Creates the venv on first run, then starts the server
# (or just opens the browser if it's already running).
cd "$(dirname "$0")"

PORT=$(python3 -c "import json; print(json.load(open('habit-garden-config.json'))['port'])" 2>/dev/null || echo 8769)

if python3 -c "import socket,sys; s=socket.socket(); s.settimeout(1); sys.exit(0 if s.connect_ex(('127.0.0.1',$PORT))==0 else 1)" 2>/dev/null; then
    open "http://127.0.0.1:$PORT"
    exit 0
fi

if [ ! -d venv ]; then
    echo "Creating virtualenv and installing dependencies..."
    python3 -m venv venv
    ./venv/bin/pip install --quiet --upgrade pip
    ./venv/bin/pip install --quiet -r requirements.txt
fi

exec ./venv/bin/python server.py
