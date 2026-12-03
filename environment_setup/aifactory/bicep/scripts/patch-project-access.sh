#!/usr/bin/env bash
# Bash client; the shared Python adapter reads JSON without evaluating its values.
set -euo pipefail
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
for python_command in python python3; do
    if command -v "$python_command" >/dev/null 2>&1 &&
       "$python_command" -c 'import sys; sys.exit(sys.version_info < (3, 10))' >/dev/null 2>&1; then
        exec "$python_command" -B "$script_dir/patch-project-access.py" "$@"
    fi
done
echo "Python 3.10+ is required; no dependencies are installed automatically." >&2
exit 1
