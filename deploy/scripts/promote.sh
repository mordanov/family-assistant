#!/usr/bin/env bash
set -Eeuo pipefail
set +x

fail() {
  printf '%s\n' "$1" >&2
  exit 1
}

[[ $# -eq 1 ]] || fail "Usage: promote.sh ghcr.io/<owner>/miveralta-assistant-backend@sha256:<digest>"
image_reference=$1
[[ "$image_reference" =~ ^ghcr\.io/[a-z0-9][a-z0-9_.-]*/miveralta-assistant-backend@sha256:[a-f0-9]{64}$ ]] \
  || fail "Production promotion requires an immutable Assistant image digest."

[[ -n "${PRODUCTION_SSH_HOST:-}" ]] || fail "PRODUCTION_SSH_HOST must be configured in the production Environment."
[[ -n "${PRODUCTION_SSH_USER:-}" ]] || fail "PRODUCTION_SSH_USER must be configured in the production Environment."
[[ -n "${PRODUCTION_SSH_PRIVATE_KEY:-}" ]] || fail "PRODUCTION_SSH_PRIVATE_KEY must be configured in the production Environment."
[[ -n "${PRODUCTION_SSH_KNOWN_HOSTS:-}" ]] || fail "PRODUCTION_SSH_KNOWN_HOSTS must be configured in the production Environment."
[[ -n "${PRODUCTION_WEB_FOLDERS_DIR:-}" ]] || fail "PRODUCTION_WEB_FOLDERS_DIR must be configured in the production Environment."
[[ "${ROLLBACK_SCHEMA_COMPATIBLE:-}" == true || "${ROLLBACK_SCHEMA_COMPATIBLE:-}" == false ]] \
  || fail "ROLLBACK_SCHEMA_COMPATIBLE must be explicitly true or false."

[[ "$PRODUCTION_SSH_HOST" =~ ^[A-Za-z0-9.-]+$ ]] || fail "Invalid production SSH host."
[[ "$PRODUCTION_SSH_USER" =~ ^[A-Za-z_][A-Za-z0-9_-]*$ ]] || fail "Invalid production SSH user."
[[ "$PRODUCTION_WEB_FOLDERS_DIR" =~ ^/[A-Za-z0-9._/-]+$ ]] \
  || fail "PRODUCTION_WEB_FOLDERS_DIR must be an absolute path without whitespace."

ssh_dir="$HOME/.ssh"
key_file="$ssh_dir/miveralta-assistant-deploy"
known_hosts_file="$ssh_dir/miveralta-assistant-known-hosts"
install -d -m 700 "$ssh_dir"
umask 077
printf '%s\n' "$PRODUCTION_SSH_PRIVATE_KEY" > "$key_file"
printf '%s\n' "$PRODUCTION_SSH_KNOWN_HOSTS" > "$known_hosts_file"
trap 'rm -f "$key_file" "$known_hosts_file"' EXIT

ssh-keygen -F "$PRODUCTION_SSH_HOST" -f "$known_hosts_file" >/dev/null \
  || fail "Pinned known_hosts does not contain PRODUCTION_SSH_HOST."

remote_command="bash -s -- $PRODUCTION_WEB_FOLDERS_DIR $image_reference $ROLLBACK_SCHEMA_COMPATIBLE"
ssh \
  -i "$key_file" \
  -o IdentitiesOnly=yes \
  -o BatchMode=yes \
  -o StrictHostKeyChecking=yes \
  -o "UserKnownHostsFile=$known_hosts_file" \
  -o GlobalKnownHostsFile=/dev/null \
  "$PRODUCTION_SSH_USER@$PRODUCTION_SSH_HOST" \
  "$remote_command" < "$(dirname "$0")/production-remote.sh"
