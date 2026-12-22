#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
runtime="$PWD/.runtime"
python="${ISAAC_PYTHON:-$runtime/so101-env/bin/python}"
if [[ ! -x "$python" && -z "${ISAAC_PYTHON:-}" ]]; then
    python="$(command -v python || true)"
fi
if [[ ! -x "$python" ]]; then
    echo 'Activate your Isaac Lab environment or set ISAAC_PYTHON.' >&2
    exit 1
fi
export OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 OMP_NUM_THREADS=1 LP_NUM_THREADS=6
unset PYTHONPATH PYTHONHOME
export SO101_RUN="$runtime/so101"
if [[ " $* " == *" --native "* ]]; then
    export SO101_RUN="$runtime/so101-native"
    if [[ -f /usr/share/vulkan/icd.d/nvidia_icd.json ]]; then
        export VK_ICD_FILENAMES=/usr/share/vulkan/icd.d/nvidia_icd.json
        export VK_DRIVER_FILES="$VK_ICD_FILENAMES"
    fi
    export CUDA_DEVICE_ORDER=PCI_BUS_ID
    export XAUTHORITY="${XAUTHORITY:-$HOME/.Xauthority}"
else
    unset DISPLAY WAYLAND_DISPLAY
    export CUDA_VISIBLE_DEVICES="" VK_ICD_FILENAMES=/usr/share/vulkan/icd.d/lvp_icd.json
    export VK_DRIVER_FILES="$VK_ICD_FILENAMES" LIBGL_ALWAYS_SOFTWARE=1 EGL_PLATFORM=surfaceless
    export __EGL_VENDOR_LIBRARY_FILENAMES=/usr/share/glvnd/egl_vendor.d/50_mesa.json
    # The final Mesa EGL device is llvmpipe, after the hardware render nodes.
    export GLCONTEXT_DEVICE_INDEX="${GLCONTEXT_DEVICE_INDEX:-$(find /dev/dri -name 'renderD*' 2>/dev/null | wc -l || true)}"
fi
mkdir -p "$SO101_RUN"/{home,kit,usd}
export HOME="$SO101_RUN/home" XDG_CACHE_HOME="$SO101_RUN/home/.cache"
exec "$python" -Bu arm.py "$@" --portable-root "$SO101_RUN/kit"
