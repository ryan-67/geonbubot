#!/usr/bin/env bash
# Start a local Pokémon Showdown server pinned to config/showdown.ref.
# The checkout lives in .showdown/ and is gitignored. No ladder credentials are used.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
REF="$(tr -d '[:space:]' < "${ROOT}/config/showdown.ref")"
DEST="${SHOWDOWN_DIR:-${ROOT}/.showdown/pokemon-showdown}"
PORT="${SHOWDOWN_PORT:-8000}"
LOG="${DEST}/server.log"
PID_FILE="${ROOT}/.showdown/showdown.pid"

if [[ ! "${REF}" =~ ^[0-9a-f]{40}$ ]]; then
  echo "config/showdown.ref must be a 40-character commit id (got '${REF}')" >&2
  exit 1
fi

ready() {
  curl --output /dev/null --silent --head --fail \
    --connect-timeout 1 --max-time 2 "http://127.0.0.1:${PORT}/"
}

if ready; then
  echo "Showdown is already listening on 127.0.0.1:${PORT}"
  exit 0
fi

mkdir -p "$(dirname "${DEST}")"

if [[ ! -d "${DEST}/.git" ]]; then
  git init "${DEST}"
  git -C "${DEST}" remote add origin https://github.com/smogon/pokemon-showdown.git
fi

current="$(git -C "${DEST}" rev-parse HEAD 2>/dev/null || true)"
if [[ "${current}" != "${REF}" ]]; then
  echo "Fetching Pokémon Showdown ${REF}"
  git -C "${DEST}" fetch --depth 1 origin "${REF}"
  git -C "${DEST}" checkout --force FETCH_HEAD
  git -C "${DEST}" submodule update --init --recursive
  rm -rf "${DEST}/node_modules"
fi

if [[ ! -d "${DEST}/node_modules" ]]; then
  echo "Installing Pokémon Showdown dependencies"
  (cd "${DEST}" && npm ci --engine-strict)
fi

sed -e 's/backdoor = true/backdoor = false/' \
  -e 's/noguestsecurity = false/noguestsecurity = true/' \
  -e 's/nothrottle = false/nothrottle = true/' \
  "${DEST}/config/config-example.js" > "${DEST}/config/config.js"

echo "Starting Pokémon Showdown on port ${PORT}"
nohup node --max-old-space-size=3000 "${DEST}/pokemon-showdown" start --no-security \
  > "${LOG}" 2>&1 &
echo $! > "${PID_FILE}"

startup_timeout="${SHOWDOWN_STARTUP_TIMEOUT:-90}"
deadline=$((SECONDS + startup_timeout))
while true; do
  if ! kill -0 "$(cat "${PID_FILE}")" 2>/dev/null; then
    echo "Showdown exited before becoming ready. Log:" >&2
    tail -n 80 "${LOG}" >&2 || true
    exit 1
  fi
  if ready; then
    echo "Showdown is ready at http://127.0.0.1:${PORT} (log: ${LOG})"
    exit 0
  fi
  if ((SECONDS >= deadline)); then
    echo "Showdown did not become ready within ${startup_timeout}s. Log:" >&2
    tail -n 80 "${LOG}" >&2 || true
    exit 1
  fi
  sleep 1
done
