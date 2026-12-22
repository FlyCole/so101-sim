"""Predefined instructions. Only simulation time spent on task advances the path."""
from dataclasses import dataclass
from math import cos, pi

from .reactions import REST, validate


@dataclass(frozen=True)
class Step:
    label: str
    seconds: float
    pose: tuple = ()
    prompt: str = ""


HOME = Step("Return home", 1.65, (*REST, 35))
VIEW = Step("Look down", 1.6, (0, -30, 28, 85, 0, 35))
SCAN = (VIEW, Step("Scan left", 2.1, (-29, -30, 28, 82, -10, 35)),
        Step("Scan right", 3.4, (30, -30, 28, 82, 12, 35)), VIEW, HOME)
GRIP = (Step("Present gripper", 1.6, (0, -32, 15, 10, 0, 35)),
        Step("Open", 1.5, (0, -32, 15, 10, 0, 75)),
        Step("Turn wrist", 2., (0, -32, 15, 10, 65, 75)),
        Step("Close", 1.65, (0, -32, 15, 10, 65, 5)), HOME)
ROUTINES = {"scan": ("Scan the table", SCAN), "grip": ("Show the gripper", GRIP),
            "tour": ("Scan and show the gripper", SCAN + GRIP)}
# Cues are tied to the task cursor, so a manual interruption never skips a cue.
TOUR_CUES = {1: "listen", 2: "sound_right"}
PICKS = {"cup": ("Lift the mug", "ceramic cup"), "can": ("Lift the can", "coca cola can")}


def instructions(picker):
    options = {key: title for key, (title, _) in ROUTINES.items()}
    if picker:
        options["reset"] = "Reset table"
        if picker.available:
            options.update({key: title for key, (title, _) in PICKS.items()})
    return options


def validate_command(event, options):
    if event == {"event": "demo"}:
        return
    if isinstance(event, dict) and event.get("event") == "run":
        if set(event) != {"event", "id"} or not isinstance(event["id"], str) or event["id"] not in options:
            raise ValueError("Unknown instruction")
        return
    validate(event)


class Routine:
    """Remember a trajectory cursor and blend back to the interrupted pose."""
    def __init__(self, key):
        self.key = key
        if key == "reset":
            self.path = (VIEW, Step("Reset table", 0, prompt="reset"), HOME)
        elif key in PICKS:
            title, prompt = PICKS[key]
            self.path = (VIEW, Step(title, 0, prompt=prompt), VIEW, HOME)
        else:
            self.path = ROUTINES[key][1]
        self.index = self.cuts = 0
        self.elapsed = 0.
        self.start = self.saved = None
        self.status = "running"
        self.message = ""
        self.cues = TOUR_CUES.copy() if key == "tour" else {}

    @property
    def active(self):
        return self.status in ("running", "paused", "resuming")

    @property
    def step(self):
        return self.path[self.index]

    def state(self):
        return dict(id=self.key, status=self.status, stage=self.step.label,
                    number=self.index + 1, total=len(self.path), interruptions=self.cuts,
                    detail=self.message)

    def cue(self):
        if self.status == "running" and self.elapsed >= .7:
            return self.cues.pop(self.index, None)

    def pause(self, pose):
        if self.status != "paused":
            if self.saved is None:
                self.saved = list(pose)
            self.status = "paused"
            self.cuts += 1

    def advance(self, motion, dt, picker):
        if self.saved is not None:
            self.status = "resuming"
            q = motion.step(self.saved, dt)
            if max(abs(a-b) for a, b in zip(q, self.saved)) < .15:
                self.saved = None
                self.status = "running"
            return q
        stage = self.step
        if stage.prompt:
            # The picker owns the drives during this stage. A paused observation
            # is discarded and taken again when the arm is back in position.
            done, error = picker.tick(stage.prompt)
            self.message = picker.status_text
            if not done:
                return None
            if error:
                self.message = error
                self.status = "failed"
                return None
            self.message = ""
            q = None
        else:
            if self.start is None:
                self.start = motion.q.copy()
            self.elapsed = min(self.elapsed + dt, stage.seconds)
            w = (1 - cos(pi * self.elapsed / stage.seconds)) / 2
            q = motion.step([a + w*(b-a) for a, b in zip(self.start, stage.pose)], dt)
            if self.elapsed < stage.seconds or max(abs(a-b) for a, b in zip(q, stage.pose)) > .15:
                return q
        if self.index + 1 == len(self.path):
            self.status = "complete"
        else:
            self.index += 1
            self.start, self.elapsed = None, 0.
        return q
