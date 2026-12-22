#!/usr/bin/env bash
# Add detector packages in isolation, keeping the Isaac PyTorch and NumPy pins.
set -euo pipefail
cd "$(dirname "$0")"
runtime="$PWD/.runtime"
python="${ISAAC_PYTHON:-$runtime/so101-env/bin/python}"
if [[ ! -x "$python" ]]; then
    python="$(command -v python3)"
fi
mkdir -p "$runtime/models"
if command -v uv >/dev/null; then
    installer=(uv pip install --python "$python")
else
    installer=("$python" -m pip install)
fi
"${installer[@]}" --target "$runtime/yolo-deps" --no-deps \
    ultralytics==8.4.253 ultralytics-thop==2.2.6 polars==2.2.0 polars-runtime-32==2.2.0 \
    ftfy regex wcwidth https://github.com/ultralytics/CLIP/archive/refs/heads/main.zip
cd "$runtime/models"
download_weight() {
    local file="$1" digest="$2"
    if echo "$digest  $file" | sha256sum --check --status 2>/dev/null; then
        return
    fi
    curl --fail --location --retry 3 --output "$file.part" \
        "https://github.com/ultralytics/assets/releases/download/v8.4.0/$file"
    echo "$digest  $file.part" | sha256sum --check
    mv "$file.part" "$file"
}
download_weight mobileclip2_b.ts 35d7f213e4d75f38514e4656ad3cb91158bd33e3805d8ac349f23b186f66982f
download_weight yoloe-26l-seg.pt a612d2d505f24e14d87ec82d688b823b6cb600646664f16125ce6c84ce360da9
download_weight yoloe-26s-seg.pt 48f24206bc8680d60cbbfa296b0140da849669b9515058b72f5a945142df0654
download_weight yoloe-26n-seg.pt 1741c1f8da3cea47e2c01829c334a50dc0b9bbd05e685b90a3ce84fae32c8c1b
