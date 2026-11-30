#!/usr/bin/env bash
# Generate mock traffic so the Grafana dashboard has something to show.
# Usage: scripts/load-test.sh [base_url] [iterations]
set -euo pipefail
BASE=${1:-http://localhost:8000}
N=${2:-200}

for i in $(seq 1 "$N"); do
  id=$(curl -s -X POST "$BASE/members" -H 'Content-Type: application/json' \
        -d "{\"full_name\":\"Load Test $i\",\"phone\":\"+2547$(printf '%08d' "$i")\"}" \
        | python3 -c 'import sys,json; print(json.load(sys.stdin)["id"])')
  curl -s -o /dev/null -X POST "$BASE/members/$id/deposit" -H 'Content-Type: application/json' \
       -d "{\"amount\":\"$((RANDOM % 5000 + 100))\"}"
  # Roughly 1 in 3 withdrawals is too large, producing 400s.
  curl -s -o /dev/null -X POST "$BASE/members/$id/withdraw" -H 'Content-Type: application/json' \
       -d "{\"amount\":\"$((RANDOM % 7000 + 1))\"}"
  curl -s -o /dev/null "$BASE/members/$id/balance"
  curl -s -o /dev/null "$BASE/members/999999/balance" # 404
done
echo "done: $N iterations against $BASE"
