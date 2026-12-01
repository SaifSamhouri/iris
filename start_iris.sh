#!/bin/bash
set -e

# Run from the directory this script lives in (the repo root)
cd "$(dirname "$0")"

# Kill any leftover processes on port 8000
lsof -ti:8000 | xargs kill -9 2>/dev/null || true

# Activate virtual environment
source venv/bin/activate

# Electron handles server.py and main.py — just launch it
cd frontend
npm run electron:dev
