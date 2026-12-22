# SO-101 Sim

Control a simulated SO-101 follower with six sliders in NVIDIA Isaac Sim
or in a local web browser. Run the built-in motion demo, inspect measured
joint positions, or send joint targets over HTTP.

![SO-101 browser controller](preview.png)

## Setup

Tested on Linux with Python 3.11, Isaac Sim 5.0.0 and Isaac Lab 2.2.0.
Use a Python environment with the pip distributions of [Isaac Sim](https://docs.isaacsim.omniverse.nvidia.com/5.0.0/installation/install_python.html)
and [Isaac Lab](https://github.com/isaac-sim/IsaacLab/tree/v2.2.0).
The native viewer uses NVIDIA RTX and an active display. The browser viewer
uses Mesa EGL and llvmpipe for rendering. On Ubuntu install the system
packages `libegl-mesa0`, `libgl1-mesa-dri` and `mesa-vulkan-drivers`.

Activate your Isaac environment and run the following commands.

```bash
git clone https://github.com/FlyCole/so101-sim.git
cd so101-sim
python -m pip install -r requirements.txt
```

The launcher prefers a local `.runtime/so101-env` and otherwise uses the active Python executable. Set `ISAAC_PYTHON` to
an absolute interpreter path to override it.

## Start a demo

Run one of the following commands. Use the environment variable only if you
have accepted the [NVIDIA Omniverse license](https://docs.omniverse.nvidia.com/platform/latest/common/NVIDIA_Omniverse_License_Agreement.html).

```bash
# Native Isaac Sim window with the SO-101 control panel
OMNI_KIT_ACCEPT_EULA=Y bash run.sh --native

# Browser controls using the same Isaac physics in a separate headless session
OMNI_KIT_ACCEPT_EULA=Y bash run.sh
```

For the browser version, wait for `SO101 ready` and open [the local controller](http://127.0.0.1:8101/).
Drag the view to orbit, use the wheel to zoom, or click **Reset view**.
Set `SO101_PORT` to use a different loopback port.

- **Run demo** turns the arm in both directions, rolls the wrist, moves the jaw and returns home.
- **Hold** cancels the remaining poses and targets the current measured positions. Gravity and contacts can still move the arm.
- **Home** commands a smooth return to the initial pose.
- Drag any slider to send a new target. The first five values are degrees. Jaw travel is 0–100%, mapped to 0–100° in this demo. Negative jaw overtravel is excluded.
- Close the native control panel or press Ctrl+C in the launching terminal to stop. Closing the browser tab leaves the server running. Physics pauses after 15 seconds without requests and resumes on the next request.

## Wrist camera

Use **Look down** to point the gripper at the tabletop. The native window has
a live RGB preview. The browser switches to **Wrist camera** automatically
for this pose. Click **Orbit** to go back to the external view.

![Wrist camera in the tabletop pose](wrist-view.png)

The camera is attached to `gripper_link`, downstream of wrist roll and upstream
of the moving jaw. Its bracket, body and lens are visual geometry only. They
add no payload mass or collision shapes. The mount uses assumed dimensions
for simulation. A real camera needs its own calibration.

- **Native Isaac Lab** uses an RTX pinhole camera at
  `/World/SO101/gripper_link/WristCamera`. Read `arm.wrist.data.output["rgb"][0]`
  after a rendered step and sensor update. Allow several frames for warmup.
- **Browser** renders the same projection in Mesa from the measured link pose.
  `GET /wrist.jpg` returns an RGB JPEG. Its `X-Arm` JSON header contains the
  sampled joint state, physics step and `world_from_camera` matrix for that image.
- **Calibration** is in [wrist.py](wrist.py). At 640 × 480 the focal lengths are
  247 px and the principal point is (320, 240). Camera space follows OpenGL
  with +X right, +Y up and −Z forward. Distances are in metres.

The native test saves four wrist frames under `.runtime/so101-native/` and
checks the sensor pose against the gripper transform. At extreme openings
the moving jaw can leave the image.

## Grasp with the RGB wrist camera

Install the detector once with `bash setup_yolo.sh` if needed. Launch
`bash run.sh --native --look-down --detect` and keep the Isaac timeline playing.
The optional `--detect` flag previews the prompt after startup without initiating a grasp.
The **SO-101 | RGB grasp** panel warms YOLOE once during scene startup.
It keeps the detector and the 16 most recent prompt embeddings in memory.
Each request still captures fresh pixels. Text encoding runs on CPU and
image inference defaults to the first visible CUDA GPU, with CPU fallback.
Set `SO101_YOLO_DEVICE=cpu` or `SO101_YOLO_DEVICE=1` before launch to
override it independently of the Isaac rendering GPU. The standalone
`detect.sh` command starts a new process on each invocation.

The panel reports detection time from capture through the overlay update.
New prompts can take longer than repeated ones. The arm advances when the
measured joints settle, with a minimum closing time and a one-second final
hold. If a waypoint stays blocked for 2.75 simulated seconds, motion stops.

1. Enter **ceramic cup** or **coca cola can**. Try **ripe red tomato** for
   a smaller object or **purple brinjal** for the eggplant. Leave **Min score** at 0.18 to start.
2. **Detect** takes a single frame from the current view. Switch between
   **Overlay** and **Masked RGB** to inspect the predictions. This step is optional.
3. **Grasp** moves to the observation pose, waits for the arm to settle,
   takes a fresh frame and plans from the highest scoring mask for one prompt.
   It approaches, closes the jaw and lifts. Check the viewport to confirm the
   object stayed between the fingers. Jaw position alone cannot confirm success.
4. **Release** opens the gripper at its current position. **Reset scene**
   returns to the tabletop view and restores the props. Use **Cancel / Hold**
   or drag a joint slider to interrupt automatic motion.

Each detection saves the input, overlay, masked RGB, instance masks and JSON
under `.runtime/so101-native/picks/`. The grasp button always uses an
in-process sensor frame. It never loads a saved preview from the CLI.

[grasp.py](grasp.py) uses camera intrinsics and the measured wrist transform
to project the mask onto a fixed plane 24 mm above the table. The projected
center and short axis give the planar grasp target and closing direction.
A bounded solver uses the URDF joint transforms to plan waypoints.
No depth image, simulator object pose or object-specific coordinates enter the
planner. The fingers use simulated high-friction material and a torque-limited
jaw. The object stays free throughout the grasp.

This is a single-view tabletop demo. The fixed plane assumes small objects
on a level table. Tall, moving, overlapping or partly hidden objects may
produce misses. The approach checks joint limits and mask size but does
not plan around obstacles. The mug's collision hull fills the handle opening.

### Native lift test

```bash
bash run.sh --native --test-grasp
SO101_PROMPT="coca cola can" bash run.sh --native --test-grasp
```

Run a test in its own session with the default lunch scene. It exercises the
same panel and planner, waits for a one-second hold, then uses simulated
body positions only for evaluation. The default test checks that the mug
rose at least 25 mm. It saves a viewport capture as `lift.png` on success.

![SO-101 lifting the mug in Isaac Sim](grasp-lift.png)

## Native HTTP API

Launch the interactive demo with `bash run.sh --native --look-down`.
Keep the Isaac timeline playing. The native API listens on
`http://127.0.0.1:8102` and controls the same arm as the native panel.
Set `SO101_API_PORT` before launch to change the port or use `0` to disable
the server. The browser simulation on port 8101 is independent.

Both endpoints accept JSON with a required text `prompt` and an optional
minimum confidence `conf` from 0.01 to 1. The default is 0.18.

| Endpoint | Behavior |
| --- | --- |
| `POST /detect` | Captures the current RGB view without commanding motion. Accepts up to 16 comma-separated names. Returns an empty `detections` array if nothing matches. |
| `POST /grasp` | Accepts one name. Looks down, takes a fresh image, selects the highest-scoring match and returns after the lift and one-second hold. A prior detection is optional. |

```bash
curl -sS http://127.0.0.1:8102/detect -H 'Content-Type: application/json' \
  -d '{"prompt":"ceramic cup, coca cola can","conf":0.25}'

curl -sS http://127.0.0.1:8102/grasp -H 'Content-Type: application/json' \
  -d '{"prompt":"ceramic cup","conf":0.25}'
```

You can also call the two functions in [client.py](client.py) from a separate
Python process in this directory. They use the standard library.

```python
from base64 import b64decode
from pathlib import Path
from client import detect, grasp

scene = detect("ceramic cup", conf=0.25)
for i, obj in enumerate(scene["detections"]):
    print(obj["label"], obj["confidence"], obj["xyxy"])
    Path(f"cup-{i}.png").write_bytes(b64decode(obj["mask_png_base64"]))

result = grasp("ceramic cup", conf=0.25)
print(result["status"], result["grip_detected"], result["jaw_deg"])
```

Each successful response includes `width`, `height`, `detections`, `result_dir`,
`detection_ms` and `elapsed_ms`. The `xyxy` coordinates are image pixels
from the top left. Each `mask_png_base64` decodes to a full-resolution
single-channel PNG with 255 for foreground and 0 for background. The
`mask` filenames, `overlay.png` and `masked.png` are relative to `result_dir`.

The grasp response identifies the selected detection by `target_index`.
`status: lift_complete` means the motion finished. `grip_detected` is an
estimate from the final jaw angle, so inspect the viewport to verify the
lift. Use **Release** or **Reset scene** in the panel before another grasp.

The requests are synchronous. Allow 85 seconds for the client timeout.
Closing the client does not cancel a running grasp. Use **Cancel / Hold**
in Isaac to interrupt it. Errors return JSON with an `error` field.
Invalid requests return 400 or 415, busy or interrupted commands return
409, and a missing or unreachable grasp target returns 422. A paused or
unavailable simulator can return 503 or 504. The Python client raises
`RuntimeError` for these HTTP errors.

## Text prompts on wrist RGB

The default scene contains a ceramic mug, tomato, drink can and eggplant.
These are [textured RoboTwin meshes](third_party/tabletop/README.md), scaled
to 54–94 mm on their longest axis. Each is a movable 35 g body with a convex
collision hull. This fills in the mug cavity and handle opening for physics.
Use `SO101_SCENE=shapes` to select the block, ball and cylinder instead.

On a new installation run `bash setup_yolo.sh` once in the Isaac environment.
It expects the environment's PyTorch, torchvision, OpenCV and NumPy. It puts
the additional packages and official Ultralytics YOLOE-26 segmentation
weights plus MobileCLIP text encoder under `.runtime/`. This computer already
has the downloads.

```bash
# Reproduce the included wrist capture without running the simulator
bash detect.sh --sample 'ceramic cup, ripe red tomato, coca cola can, purple brinjal'

# Start native Isaac looking at the table, then use a second terminal
bash run.sh --native --look-down
bash detect.sh 'ceramic cup' --conf 0.25 --show
bash detect.sh 'ceramic cup, ripe red tomato, coca cola can, purple brinjal'

# For a running browser demo, choose Look down first
bash detect.sh --browser 'ripe red tomato'
```

![YOLOE overlay from a native wrist capture](wrist-detections.png)

Omit the prompt to type it interactively. Use short names separated by commas.
"Purple brinjal" is another name for eggplant and scored better on this view.
Scores vary with wording, lighting and camera angle. The default `--conf 0.12`
is for exploration. Review the overlay before using detections for grasping.
`--model l` gave the best results here. Try `--model n` or `--model s` for
smaller checkpoints. Inference defaults to CPU. Pass `--device 0` for CUDA.

The detector reads only RGB. Native mode publishes a PNG about four times
per second while Isaac is playing. If the last frame is over five seconds old,
`--show` previews it with a timestamp and warning. The JSON records
`captured_at` and `stale_at_read` for native frames. Runs without `--show`
reject stale frames. Press Play in Isaac to resume updates. Use
`--image FILE` for a saved frame. Each run writes to a new directory under
`.runtime/detections/` or to a new directory specified by `--out PATH`.

- `rgb.png` is the exact input and `overlay.png` shows the predictions.
- `masked.png` retains RGB pixels inside any detection and sets everything else to black. Use `--show` for a side-by-side preview. Press Space to cycle through the combined mask and individual objects, and Esc to close.
- `detections.json` records each prompt label, confidence, mask filename
  and `xyxy` box in pixels from the upper left, with Y increasing downwards.
- `mask-00.png` and subsequent masks match the input dimensions with 255 for
  the object and 0 elsewhere. An empty detections array produces no mask files.

## What runs

![Native Isaac Sim viewport](isaac-viewport.png)

Isaac Lab 2.2.0 and Isaac Sim 5.0.0 run a fixed-base articulation at a 5 ms
physics timestep on CPU. The arm uses position drives, a rate limit, gravity
and table collision. Self-collision is off. The motor parameters are illustrative.
There is no serial connection, hardware calibration or physical robot control.

The native window uses RTX rendering. GPU 0 is the default. Set `SO101_GPU=1`
if your monitor is connected to a second GPU.
The launcher selects one NVIDIA Vulkan ICD for this process. First launch can
take several minutes while shaders compile.

The browser viewer draws the seven measured PhysX link poses using the same
STL meshes and Mesa OpenGL. Headless Kit may log missing GPU or CUDA errors
when graphics are disabled. Check for the ready message. In this mode,
`GET /state` returns the six measured and target values, limits, step number
and XYZ + WXYZ link poses. To send a pose from another terminal, run

```bash
curl -fsS http://127.0.0.1:8101/target -H 'Content-Type: application/json' \
  -d '[32,-12,-8,20,55,72]'
```

The order is shoulder pan, shoulder lift, elbow flex, wrist flex, wrist roll,
gripper. Use one controller at a time. Browser targets are shared across tabs.

## Verification and environment

```bash
OMNI_KIT_ACCEPT_EULA=Y bash run.sh --test
OMNI_KIT_ACCEPT_EULA=Y bash run.sh --native --test
```

The headless check moves all joints out and back for 660 steps. Both checks
require finite state and a settled error below two degrees. Native and headless
sessions keep separate Kit directories and USD caches under `.runtime`.

The browser launcher selects the software Mesa EGL device after the hardware
render nodes. If your driver enumerates devices differently, set
`GLCONTEXT_DEVICE_INDEX` to the index of llvmpipe.

## Robot assets

The stock [SO-101 robot description and meshes](https://github.com/TheRobotStudio/SO-ARM100/tree/141aea7bcac2744d92998e30268c413202a56f96/Simulation/SO101)
are bundled under [Apache 2.0](third_party/so101/LICENSE).
