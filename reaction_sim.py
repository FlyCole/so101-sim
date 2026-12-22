"""Bridge from the portable controller to the simulated articulation."""
import json
from pathlib import Path
import sys

deps = Path(__file__).parent / ".runtime/reaction-deps"
if deps.is_dir():
    sys.path.append(str(deps))

from edbot.reactions import Motion, Reactions
from edbot.scene import DURATION, script


class Session:
    def __init__(self, arm, dt):
        self.arm = arm
        self.dt = dt
        self.brain = Reactions()
        self.motion = Motion(arm.target, arm.limits)
        self.demo = None
        self.mode = "idle"

    def advance(self, events):
        arm = self.arm
        now = self.dt * arm.steps
        for event in events:
            # Only the scripted task/stop can be active inside a demo. A real
            # stop cancels playback, including its scheduled resume.
            if self.demo is not None:
                self.brain = Reactions()
            self.demo = None
            if event == {"event": "demo"}:
                if not (self.brain.stopped or self.brain.task):
                    self.demo = arm.steps
            else:
                self.brain.event(event, now)
        if self.demo is not None:
            elapsed = (arm.steps - self.demo) * self.dt
            for event in script(elapsed, self.dt):
                self.brain.event(event, now)
            if elapsed >= DURATION:
                self.demo = None
        mode, goal = self.brain.tick(now)
        if goal is not None:
            arm.command(self.motion.step(goal, self.dt))
        elif mode != self.mode:
            # Hold the drive setpoint already applied, discarding any remaining slew.
            self.motion.q = arm.hold()
            arm.command(self.motion.q.copy())
        self.mode = mode
        arm.step()

    def state(self):
        return dict(self.arm.sample(), reaction=self.mode, demo=self.demo is not None,
                    stopped=self.brain.stopped, task=self.brain.task)


def check(arm, dt, model, out, render):
    from collections import defaultdict
    from edbot.reactions import CLIPS

    session = Session(arm, dt)
    link = arm.names.index("gripper_link")
    if render:
        from display import Display
        display = Display(model, arm.names)
        frames = out / "frames"
        frames.mkdir(exist_ok=True)
    samples = defaultdict(list)
    trace = []
    previous = None
    while arm.steps < round(DURATION / dt):
        session.advance([{"event": "demo"}] if not arm.steps else [])
        if arm.steps % 10:
            continue
        state = session.state()
        name = state["reaction"]
        if previous != name:
            print(f"{arm.steps*dt:.2f} s  {name}")
            previous = name
        actual = state["actual"]
        assert all(lo <= q <= hi for q, (lo, hi) in zip(actual, arm.limits))
        assert abs(state["target"][5] - 35) < .001
        samples[name].append(actual)
        z = state["poses"][link][2]
        trace.append(dict(time=arm.steps*dt, action=name, actual=actual, target=state["target"], z=z))
        if render:
            (frames / f"{len(trace):04}.jpg").write_bytes(display.draw(state, (-57, 18, 1.23)))
    (out / "trace.json").write_text(json.dumps(trace))
    assert set(samples) == set(CLIPS) | {"listening", "follow_hand", "idle", "stopped", "task"}
    lift = max(s["z"] for s in trace if s["action"] == "wake") - trace[9]["z"]
    assert lift > .03, lift
    for name in ("listening", "follow_hand"):
        pan = [q[0] for q in samples[name]]
        assert min(pan) < -15 and max(pan) > 15
    for name in ("task", "stopped"):
        locked = [s["target"] for s in trace if s["action"] == name]
        assert all(q == locked[0] for q in locked)
    assert min(q[4] for q in samples["confused"]) < -28
    assert max(q[3] for q in samples["agree"][14:]) > 21
    print(f"EDBOT PASS {arm.steps} steps, wake lift {lift*1000:.1f} mm")


def serve(arm, dt, model, engine):
    import time
    from viewer import Panel

    session = Session(arm, dt)
    panel = Panel(model, arm.names, arm.limits, session.state(), engine)
    panel.start()
    deadline = time.monotonic()
    while panel.is_alive():
        if time.monotonic() - panel.activity > 15:
            time.sleep(.05)
            deadline = time.monotonic()
            continue
        session.advance(panel.drain())
        if arm.steps % 4 == 0:
            panel.state = session.state()
        deadline += dt
        delay = deadline - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        elif delay < -.05:
            deadline = time.monotonic()
