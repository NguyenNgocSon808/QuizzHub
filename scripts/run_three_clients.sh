#!/usr/bin/env bash
set -euo pipefail

repository_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
port="${PORT:-5050}"
tmp_db="$(mktemp -t quizzhub_three_clients.XXXXXX.db)"
db_path="${QUIZZHUB_DB_PATH:-$tmp_db}"

make -C "$repository_root/server" all
QUIZZHUB_DB_PATH="$db_path" "$repository_root/server/build/quizzhub-server" "$port" &
server_pid=$!
cleanup() {
    kill "$server_pid" 2>/dev/null || true
    wait "$server_pid" 2>/dev/null || true
    rm -f "$tmp_db"
}
trap cleanup EXIT

sleep 0.3
for client_number in 1 2 3; do
    python3 "$repository_root/client/ping_client.py" --port "$port" --request-id "three-client-$client_number"
done
