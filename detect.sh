#!/usr/bin/env bash
set -euo pipefail
root="$(cd "$(dirname "$0")" && pwd)"
runtime="$root/.runtime"
python="${ISAAC_PYTHON:-$runtime/so101-env/bin/python}"
if [[ ! -x "$python" ]]; then
    python="$(command -v python3)"
fi
export OMP_NUM_THREADS=4 OPENBLAS_NUM_THREADS=1
exec "$python" -B "$root/detect.py" "$@"
