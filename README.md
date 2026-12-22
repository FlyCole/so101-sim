# SO-101 Sim

Control a simulated SO-101 follower with six sliders in NVIDIA Isaac Sim
or in a local web browser. Run the built-in motion demo, inspect measured
joint positions, or send joint targets over HTTP. The [EdBot reaction demo](#edbot-reactions)
adds gesture playback and supports both simulated input and
[live D455 face and hand tracking](#live-d455-face-and-hand-tracking).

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

The launcher uses the active Python executable. Set `ISAAC_PYTHON` to
an absolute interpreter path to override it.

## EdBot reactions

After installing the requirements above, launch the reaction viewer from this checkout.
Use the Isaac command only if you have accepted the [NVIDIA Omniverse license](https://docs.omniverse.nvidia.com/platform/latest/common/NVIDIA_Omniverse_License_Agreement.html).

```bash
# Choose one. Both use the same policy and browser controls.
OMNI_KIT_ACCEPT_EULA=Y bash run.sh --reactions
# Or use the SO-101 URDF directly with Mesa EGL, without Isaac or physics.
python preview.py
```

Open [the viewer](http://127.0.0.1:8101/) and select **Play 22 s**. Click a
reaction to take over. Drag on **Speaker** to simulate speech and a face
position. Hold **Pointing hand** for 0.4 seconds and drag to guide the arm.
**Task hold** suppresses social motion until released. **Stop** cancels playback
and holds the current drive setpoint until **Resume**. The scripted demo
includes its own stop and resume. Manual stops cancel any scheduled resume.

The [py_trees policy](edbot/reactions.py) takes events and monotonic seconds.
Each tick selects stop, task ownership, hand following, listening, expression
or idle, in priority order. The [simulation adapter](reaction_sim.py) limits
target changes to 80 degrees per second and preserves the jaw command.
The default inputs are synthetic. No camera, microphone or servo connection is required.
The simulation hold supplies no hardware emergency protection.

Reaction mode exposes `POST /event` instead of the manual `/target` endpoint.
Use `GET /state` to inspect the selected reaction and measured pose.

```bash
curl -fsS http://127.0.0.1:8101/event -H 'Content-Type: application/json' -d '{"event":"greeting"}'
```

| Event | Behavior |
| --- | --- |
| `wake`, `greeting`, `agree`, `confused`, `thinking`, `happy` | Look up, wave, nod, tilt, think or sway |
| `speaking`, `quiet` | Begin or end listening |
| `{"event":"face","x":0.3,"y":0.4}` | Update speaker position while listening. Recenter after 0.5 s without updates. |
| `{"event":"point","x":0.7,"y":0.5}` | Stream at 10–20 Hz. Follow after 0.4 s and release after a gap over 0.25 s or a `lost` event. |
| `task_start`, `task_end` | Simulate a task owning or releasing the arm |
| `stop`, `resume` | Latch or release a hold while preserving task ownership |
| `idle`, `demo` | Clear interactive cues or start playback |

Both coordinates range from 0 to 1 with image right and down positive.
The mapping assumes a fixed front camera and needs calibration for a real mount.

### Live D455 face and hand tracking

Use a Linux desktop with a RealSense D455, Mesa EGL and access to the V4L2
color device. The camera client expects one D455 color stream at
`/dev/v4l/by-id/*455*video-index0`. It requests 640 × 480 at 30 fps.
This mode connects to the local URDF preview. It does not require Isaac.

Start the preview in an environment with `requirements.txt` installed.

```bash
SO101_PORT=8116 python preview.py
```

In a second terminal in the same checkout, install the optional camera
dependencies in a separate environment and start the client.

```bash
python3.12 -m venv .runtime/cam-env
.runtime/cam-env/bin/python -m pip install -r requirements-camera.txt
.runtime/cam-env/bin/python live_rgb.py --port 8116 --seconds 300
```

The window shows mirrored RGB beside the simulated arm. The largest detected
face guides the listening pose. Keep a hand visible for 0.4 seconds to
switch to palm tracking. Move it out of view to return to the face.
**Space** pauses motion input while the camera stays on. **Q** or **Esc**
closes the camera. The default session lasts five minutes.

MediaPipe processes frames locally. The client sends only reaction events
and normalized coordinates to the loopback simulator. It uses no depth or
microphone input and saves no images. The terminal reports detection counts
and simulated pan ranges.

### Test and record

```bash
python -m unittest discover -s tests
python preview.py --test
# On a dedicated, idle reaction viewer, exercise the event endpoint.
python tests/live.py
# In a separate run with Isaac, record poses and frames, then encode with ffmpeg.
OMNI_KIT_ACCEPT_EULA=Y bash run.sh --test-reactions --record
python record.py .runtime/so101 edbot.mp4
```

The replay checks 4,400 simulation steps at 200 Hz and samples every tenth
step. Omit `--record` to skip the image files. Encoding uses ffmpeg with
drawtext and H.264. Set `SO101_PORT` consistently for the server and live test
if the default port is in use.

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
