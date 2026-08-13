#!/usr/bin/env bash
# start_all.sh — boot the full Saksham stack (Linux)
# Order matters: Intelligence API + LiteLLM first, then Gateway, then UI.
set -e
cd "$(dirname "$0")"
source .venv-linux/bin/activate

mkdir -p logs

echo "[1/4] Intelligence API (:8001) — loads models, takes ~30-60s..."
nohup python intelligence_api.py > logs/intelligence_api.log 2>&1 &
echo $! > logs/intelligence_api.pid

echo "[2/4] LiteLLM proxy (:4000)..."
nohup litellm --config gateway/config/litellm_config.yaml --port 4000 > logs/litellm.log 2>&1 &
echo $! > logs/litellm.pid

echo "    waiting for Intelligence API..."
until curl -s http://localhost:8001/health > /dev/null 2>&1; do sleep 2; done
echo "    waiting for LiteLLM..."
until curl -s http://localhost:4000/health/liveliness > /dev/null 2>&1; do sleep 2; done

echo "[3/4] Gateway (:8000)..."
nohup python gateway.py > logs/gateway.log 2>&1 &
echo $! > logs/gateway.pid
until curl -s http://localhost:8000/health > /dev/null 2>&1; do sleep 1; done

echo "[4/4] Frontend (:3000)..."
cd ../saksham-chat
nohup npm run dev > ../saksham/logs/frontend.log 2>&1 &
echo $! > ../saksham/logs/frontend.pid
until curl -s -o /dev/null http://localhost:3000 2>/dev/null; do sleep 1; done

echo ""
echo "All up. Open http://localhost:3000"
echo "Health:  curl localhost:8001/health | localhost:4000/health/liveliness | localhost:8000/health"
echo "Logs:    tail -f logs/*.log      Stop: ./stop_all.sh"
