"""Bridge from the portable controller to the simulated articulation."""
import json

from edbot.reactions import CLIPS, Gesture, Motion, Reactions
from edbot.scene import DURATION, script
from edbot.tasks import Routine, instructions


class Session:
    def __init__(self, arm, dt, picker=None):
        self.arm, self.dt, self.picker = arm, dt, picker
        self.options = instructions(picker)
        self.brain = Reactions()
        self.motion = Motion(arm.target, arm.limits)
        self.demo = self.routine = self.pending = None
        self.mode = "idle"
        self.gesture = None

    @property
    def busy(self):
        return self.routine is not None and self.routine.active

    @property
    def protected(self):
        return self.picker is not None and self.picker.locked

    def event(self, event, now):
        name = event["event"]
        # Manual control cancels all future cues from the old reaction reel,
        # including the scripted resume. The interruptible tour is independent.
        if self.demo is not None:
            self.brain = Reactions()
            self.demo = None
        if name in ("stop", "task_start", "task_end", "resume"):
            self.pending = None
            self.brain.event(event, now)
        elif self.brain.stopped or self.brain.task:
            return
        elif self.protected:
            # Don't turn away from the table while the fingers are in contact.
            # Only replay the latest discrete cue, never a stale tracking sample.
            if name in CLIPS:
                self.pending = event
            elif name == "quiet":
                self.brain.clear()
        elif name == "run":
            if not self.busy:
                self.brain.clear()
                self.routine = Routine(event["id"])
        elif name == "demo":
            if not self.busy:
                self.routine = None
                self.brain.clear()
                self.demo = self.arm.steps
        else:
            if name == "idle":
                if self.picker and self.picker.action:
                    self.picker.cancel()
                self.routine = self.pending = None
            self.brain.event(event, now)

    def advance(self, events):
        arm = self.arm
        now = self.dt * arm.steps
        if self.pending and not self.protected:
            self.event(self.pending, now)
            self.pending = None
        for event in events:
            self.event(event, now)
        if self.demo is not None:
            elapsed = (arm.steps - self.demo) * self.dt
            for event in script(elapsed, self.dt):
                self.brain.event(event, now)
            if elapsed >= DURATION:
                self.demo = None
        mode, goal = self.brain.tick(now)
        if self.busy and mode == "idle":
            cue = self.routine.cue()
            if cue:
                self.brain.event({"event": cue}, now)
                mode, goal = self.brain.tick(now)

        if self.busy and mode == "idle":
            was_protected = self.protected
            self.gesture = None
            actual = arm.sample()["actual"] if self.routine.status == "paused" else None
            target = self.routine.advance(self.motion, self.dt, self.picker, actual)
            if was_protected and self.routine.status == "failed":
                # A blocked approach must never turn into a queued gesture.
                self.event({"event": "stop"}, now)
                arm.command(arm.hold())
            if target is None:
                self.motion.q = arm.hold()
            else:
                arm.command(target)
            mode = "stopped" if self.brain.stopped else "instruction"
        else:
            if self.busy and self.routine.status != "paused":
                self.motion.q = arm.hold()
                self.routine.pause()
                if self.picker:
                    self.picker.pause()
            relative = mode in CLIPS or (self.busy and mode in ("listening", "follow_hand"))
            if relative and self.demo is None:
                key = mode, self.brain.onset if mode in CLIPS else None
                if self.gesture is None or self.gesture.key != key:
                    # anchor once, not every tick: repeated feedback would drift
                    self.motion.q = arm.hold()
                    self.gesture = Gesture(key, now, arm.sample()["actual"])
                goal = self.gesture.target(goal, now)
            else:
                self.gesture = None
            if goal is not None:
                arm.command(self.motion.step(goal, self.dt))
            elif mode != self.mode:
                self.motion.q = arm.hold()
                arm.command(self.motion.q.copy())
        self.mode = mode
        arm.step()

    def state(self):
        return dict(self.arm.sample(), reaction=self.mode, demo=self.demo is not None,
                    stopped=self.brain.stopped, task=self.brain.task, instructions=self.options,
                    routine=self.routine.state() if self.routine else None,
                    protected=self.protected, queued=self.pending and self.pending["event"])


def check(arm, dt, model, out, render):
    from collections import defaultdict
    from edbot.scene import CUES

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
    assert set(samples) == {name for _, name in CUES if name in CLIPS} | {
        "listening", "follow_hand", "idle", "stopped", "task"}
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


def serve(arm, dt, model, engine, picker=None):
    import time
    from viewer import Panel

    session = Session(arm, dt, picker)
    panel = Panel(model, arm.names, arm.limits, session.state(), engine)
    if picker:
        picker.panel = panel
        if picker.available:
            picker.detector.start()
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
