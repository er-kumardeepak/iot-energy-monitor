#!/usr/bin/env bash
# Voltix AI - Run Script for Energy Monitor & Predictive Analytics

cd "$(dirname "$0")"

echo "=========================================================="
echo "⚡ VOLTIX AI - Advanced Predictive Energy Monitor"
echo "=========================================================="
echo "Starting FastAPI server on http://0.0.0.0:8000 ..."

# Launch uvicorn
python3 -m uvicorn app:app --host 0.0.0.0 --port 8000 --reload &
PID=$!

echo "Server running with PID $PID"
echo "Access dashboard at: http://localhost:8000"
echo "To exit, press Ctrl+C"

# Launch browser on Raspberry Pi touchscreen / desktop
if command -v chromium &> /dev/null; then
  sleep 1.5
  chromium --app=http://localhost:8000 &
elif command -v chromium-browser &> /dev/null; then
  sleep 1.5
  chromium-browser --app=http://localhost:8000 &
elif command -v google-chrome &> /dev/null; then
  sleep 1.5
  google-chrome --app=http://localhost:8000 &
elif command -v firefox &> /dev/null; then
  sleep 1.5
  firefox http://localhost:8000 &
fi

wait $PID
