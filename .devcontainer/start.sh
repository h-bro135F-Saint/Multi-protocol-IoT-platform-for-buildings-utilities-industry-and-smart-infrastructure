#!/bin/bash
# Starts the demo in a codespace and prints its address. Safe to run again.
set -euo pipefail
cd "$(dirname "$0")/.."
exec 9> /tmp/iot-start.lock
flock -n 9 || echo "The start is already running in another window. Waiting for it."
flock 9
[ -e .env ] || cp .env.example .env

address() { echo "https://$CODESPACE_NAME-$1.${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN:-app.github.dev}"; }
if [ -n "${CODESPACE_NAME:-}" ]; then
  open=$(address 3000) mailbox=$(address 8025)
else
  open=http://localhost:3000 mailbox=http://localhost:8025
fi
sed -i "s|^PUBLIC_URL=.*|PUBLIC_URL=$open|" .env

for _ in $(seq 60); do docker info > /dev/null 2>&1 && break; sleep 1; done

# Build only when the code has changed since the last time, and then clear what the build leaves behind: storage is limited.
built=.git/iot-built now=$(git rev-parse HEAD)
if [ "$(cat $built 2> /dev/null)" != "$now" ]; then
  echo "Preparing the platform. The first time takes about 5 minutes."
  docker compose build --quiet
  docker compose pull --quiet --ignore-buildable
  docker builder prune -af > /dev/null
  docker image prune -f > /dev/null
  echo "$now" > $built
fi
echo "Starting the platform."
if ! docker compose up -d --quiet-pull 2>&1 | tail -n 3; then
  # Say why, so that the reason can be copied from this window.
  docker compose ps -a --format 'table {{.Service}}\t{{.Status}}'
  docker compose logs --no-log-prefix --tail 25 $(docker compose ps -a --format '{{.Service}} {{.Status}}' | awk '/unhealthy|Restarting|Exited \([1-9]/ {print $1}')
  echo "The platform did not start. Run this again: bash .devcontainer/start.sh" >&2
  exit 1
fi
for _ in $(seq 60); do
  if curl -sf -o /dev/null http://localhost:3000/login && curl -sf -o /dev/null http://localhost:8000/health; then
    cat <<END

  The platform is running. Hold Ctrl (Cmd on a Mac) and click:

    $open

  Email     admin@demo.example
  Password  $(sed -n 's/^DEMO_PASSWORD=//p' .env)

  Its emails arrive here: $mailbox
  When you are done, stop the codespace at https://github.com/codespaces so that it uses no free hours.
END
    exit 0
  fi
  sleep 3
done
docker compose ps -a
echo "The platform did not start. Run this again: bash .devcontainer/start.sh" >&2
exit 1
