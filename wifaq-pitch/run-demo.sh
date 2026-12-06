#!/usr/bin/env bash
set -euo pipefail

pitch_dir=$(cd -- "$(dirname -- "$0")" && pwd)
pitch_port=${WIFAQ_PITCH_PORT:-8774}
saved_db="$pitch_dir/.rehearsal/jury.sqlite3"
case "${1:-}" in
  "") ;;
  --saved)
    if [[ ! -f "$saved_db" ]]; then
      printf 'Saved rehearsal database missing at %s\n' "$saved_db" >&2
      exit 1
    fi
    ;;
  *) printf 'Usage: bash %s [--saved]\n' "$0" >&2; exit 2 ;;
esac
pitch_db_dir=$(mktemp -d /tmp/wifaq-jury.XXXXXX)
export WIFAQ_DB_PATH="$pitch_db_dir/jury.sqlite3"
export WIFAQ_DEBUG=1 WIFAQ_DEMO_BANKING=1 WIFAQ_BUSINESS_VERIFICATION=1 WIFAQ_REQUIRE_BUSINESS_VERIFICATION=1
export WIFAQ_PITCH_PORT="$pitch_port"

cd -- "$pitch_dir/../wifaq-app"
if [[ "${1:-}" == --saved ]]; then
  cp -- "$saved_db" "$WIFAQ_DB_PATH"
fi
.venv/bin/python manage.py migrate --noinput --verbosity 0
if [[ "${1:-}" == --saved ]]; then
  printf 'Saved rehearsal sign-ins: %s\n' "$pitch_dir/.rehearsal/sign-ins.txt"
else
  .venv/bin/python manage.py shell --verbosity 0 < "$pitch_dir/seed-rehearsal.py"
fi
.venv/bin/python manage.py shell --verbosity 0 < "$pitch_dir/seed-verification-example.py"
exec .venv/bin/python manage.py runserver "127.0.0.1:$pitch_port" --noreload
