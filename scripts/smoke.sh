#!/usr/bin/env bash
# Starts the image as in production and checks the essentials: healthy, login page and PWA files.
# Usage: scripts/smoke.sh <image>. The `smoke` container is left up so CI can print its log on failure.
set -euo pipefail

image="${1:?usage: scripts/smoke.sh <image>}"
port="${SMOKE_PORT:-8000}"
url="http://127.0.0.1:$port"

docker run -d --name smoke -e PASSPHRASE_HASH=x -e SESSION_SECRET=ci -p "127.0.0.1:$port:8000" \
  --read-only --tmpfs /tmp --cap-drop ALL "$image" >/dev/null

for _ in $(seq 1 30); do
  [ "$(docker inspect -f '{{.State.Health.Status}}' smoke)" = healthy ] && break
  sleep 1
done
docker inspect -f '{{.State.Health.Status}}' smoke | grep -qx healthy || { echo "not healthy"; exit 1; }
curl -fsS "$url/login" | grep 'name="passphrase"' >/dev/null || { echo "no login page"; exit 1; }
curl -fsS "$url/manifest.webmanifest" | grep '"standalone"' >/dev/null || { echo "no manifest"; exit 1; }
curl -fsS -o /dev/null "$url/static/icons/icon-180.png" || { echo "no icon"; exit 1; }
echo "smoke ok"
