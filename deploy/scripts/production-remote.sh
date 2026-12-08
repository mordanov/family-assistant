#!/usr/bin/env bash
set -Eeuo pipefail
set +x

fail() {
  printf '%s\n' "$1" >&2
  exit 1
}

[[ $# -eq 3 ]] || fail "Expected web-folders directory, immutable image reference, and rollback compatibility."
web_folders_dir=$1
image_reference=$2
rollback_schema_compatible=$3
[[ "$web_folders_dir" =~ ^/[A-Za-z0-9._/-]+$ ]] || fail "Invalid web-folders directory."
[[ "$image_reference" =~ ^ghcr\.io/[a-z0-9][a-z0-9_.-]*/miveralta-assistant-backend@sha256:[a-f0-9]{64}$ ]] \
  || fail "Production requires an immutable Assistant image digest."
[[ "$rollback_schema_compatible" == true || "$rollback_schema_compatible" == false ]] \
  || fail "Rollback compatibility must be explicitly true or false."
[[ -f "$web_folders_dir/docker-compose.yaml" ]] \
  || fail "The configured web-folders Compose file was not found."

cd "$web_folders_dir"
umask 077
override_file=$(mktemp "$web_folders_dir/.assistant-resource-override.XXXXXX")
trap 'rm -f -- "$override_file"' EXIT
cat > "$override_file" <<'YAML'
services:
  assistant-worker:
    mem_limit: 256m
  assistant-scheduler:
    mem_limit: 256m
YAML
compose=(docker compose --project-name web-folders -f docker-compose.yaml -f "$override_file")
unset ASSISTANT_IMAGE

previous_image=$(
  "${compose[@]}" config --format json |
    python3 -c '
import json
import sys

config = json.load(sys.stdin)
services = config.get("services", {})
required = {"assistant-api", "assistant-worker", "assistant-scheduler", "assistant-migrate"}
if not required.issubset(services):
    raise SystemExit("Required Assistant services are missing from web-folders.")
print(services["assistant-api"]["image"])
'
) || fail "Could not read the previous Assistant image reference."

[[ "$previous_image" =~ ^ghcr\.io/[a-z0-9][a-z0-9_.-]*/miveralta-assistant-backend@sha256:[a-f0-9]{64}$ ]] \
  || fail "The current Assistant image is not an immutable digest; refusing promotion."
[[ "${previous_image%@*}" == "${image_reference%@*}" ]] \
  || fail "The current and candidate image repositories do not match."

export ASSISTANT_IMAGE="$image_reference"
export ASSISTANT_ENVIRONMENT=production
export ASSISTANT_PROBE_TOKEN=
export ROLLBACK_SCHEMA_COMPATIBLE="$rollback_schema_compatible"

wait_for_http() {
  local url=$1
  local attempt
  for attempt in $(seq 1 36); do
    if curl --silent --fail --location --max-time 10 "$url" >/dev/null 2>&1; then
      return 0
    fi
    sleep 5
  done
  return 1
}

wait_for_health() {
  local service=$1
  local attempt
  local container_id
  local health
  for attempt in $(seq 1 36); do
    container_id=$("${compose[@]}" ps -q "$service")
    if [[ -n "$container_id" ]]; then
      health=$(docker inspect --format \
        '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$container_id")
      [[ "$health" == healthy ]] && return 0
    fi
    sleep 5
  done
  return 1
}

verify_rollout() {
  wait_for_http "https://assistant.miveralta.ru/health/ready" &&
    wait_for_http "https://assistant.miveralta.ru/admin/" &&
    wait_for_health assistant-api &&
    wait_for_health assistant-worker &&
    wait_for_health assistant-scheduler
}

persist_image_reference() {
  python3 - "$web_folders_dir/.env" "$image_reference" <<'PY'
import os
import re
import stat
import sys
import tempfile
from pathlib import Path

env_file = Path(sys.argv[1])
image_reference = sys.argv[2]
if not env_file.is_file():
    raise SystemExit("The web-folders .env file was not found.")

with env_file.open("r", encoding="utf-8", newline="") as source:
    lines = source.readlines()

matches = [
    index
    for index, line in enumerate(lines)
    if re.match(r"^\s*ASSISTANT_IMAGE\s*=", line)
]
if len(matches) != 1:
    raise SystemExit("Expected exactly one ASSISTANT_IMAGE setting in web-folders .env.")

index = matches[0]
line_ending = "\r\n" if lines[index].endswith("\r\n") else "\n" if lines[index].endswith("\n") else ""
key = lines[index].split("=", maxsplit=1)[0]
lines[index] = f"{key}={image_reference}{line_ending}"
mode = stat.S_IMODE(env_file.stat().st_mode)
descriptor, temporary_name = tempfile.mkstemp(prefix=".assistant-env-", dir=env_file.parent)
try:
    with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as temporary:
        temporary.writelines(lines)
        temporary.flush()
        os.fsync(temporary.fileno())
    os.chmod(temporary_name, mode)
    os.replace(temporary_name, env_file)
finally:
    if os.path.exists(temporary_name):
        os.unlink(temporary_name)
PY
}

restore_previous_image() {
  local cause=$1
  local schema_changed=$2
  printf 'Deployment failed (%s).\n' "$cause" >&2
  if [[ "$schema_changed" == true && "$ROLLBACK_SCHEMA_COMPATIBLE" != true ]]; then
    printf '%s\n' "Automatic rollback is disabled without backward-compatibility confirmation." >&2
    if ! "${compose[@]}" stop assistant-api assistant-worker assistant-scheduler; then
      printf '%s\n' "Could not stop all Assistant services after the failed rollout." >&2
    fi
    printf '%s\n' "Rollout halted; operator recovery is required." >&2
    return 1
  fi
  printf '%s\n' "Restoring the previous Assistant image." >&2
  export ASSISTANT_IMAGE="$previous_image"
  if "${compose[@]}" up -d --no-deps --force-recreate \
    assistant-api assistant-worker assistant-scheduler && verify_rollout; then
    printf '%s\n' "Previous Assistant image restored and verified." >&2
  else
    printf '%s\n' "Automatic rollback could not be verified; operator recovery is required." >&2
  fi
}

"${compose[@]}" pull assistant-api assistant-worker assistant-scheduler assistant-migrate
if ! "${compose[@]}" stop assistant-api assistant-worker assistant-scheduler; then
  restore_previous_image "could not stop existing Assistant writers" false
  exit 1
fi

if ! "${compose[@]}" run --rm --no-deps assistant-migrate </dev/null; then
  restore_previous_image "migration failure" true
  exit 1
fi

if ! "${compose[@]}" up -d --no-deps --force-recreate assistant-api; then
  restore_previous_image "API startup failure" true
  exit 1
fi
if ! wait_for_http "https://assistant.miveralta.ru/health/ready" ||
  ! wait_for_http "https://assistant.miveralta.ru/admin/"; then
  restore_previous_image "public API health failure" true
  exit 1
fi

if ! "${compose[@]}" up -d --no-deps --force-recreate assistant-worker assistant-scheduler; then
  restore_previous_image "worker or scheduler startup failure" true
  exit 1
fi
if ! verify_rollout; then
  restore_previous_image "post-rollout health failure" true
  exit 1
fi
if ! persist_image_reference; then
  restore_previous_image "could not persist promoted image reference" true
  exit 1
fi

printf 'Production deployment verified for %s.\n' "$image_reference"
