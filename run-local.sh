#!/usr/bin/env bash
# Start the app on Mac or Linux. Another port: PORT=8090 bash run-local.sh (remembered for next time).
cd "$(dirname "$0")" && exec python3 start.py
