#!/bin/sh
# Exercise the mounted runtime home and the host port together.
set -eu
cd "$(dirname "$0")"
if docker compose config --services | grep -qx lean; then
    echo "The default stack should not build the one-shot Lean image" >&2
    exit 1
fi
make -C .. up
docker compose exec -T andy sh -ec 'test "$(id -u)" != 0 && test -w "$HOME/.andy/config"'
binding=$(docker compose port andy 8765)
echo "$binding"
test "$binding" = "127.0.0.1:8765"
status=$(curl -fsS -o /dev/null -w '%{http_code}' http://localhost:8765/api/health)
echo "GET /api/health $status"
test "$status" = 200
curl -fsS http://localhost:8765/ | grep 'script type="module"'
