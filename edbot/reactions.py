"""Intent events -> one active behaviour -> five arm angles. No Isaac imports."""
from math import cos, pi, sin

import py_trees as bt

# Joint degrees in SO-101 order, excluding the jaw. Image right is positive pan.
REST = (0, -35, 22, 42, 0)
ATTEND = (0, -32, 15, 5, 0)
# Time since onset, pan, wrist flex, roll. Shoulder/elbow stay at ATTEND.
CLIPS = {
    "listen": [(0, 0, 5, 0), (.8, 0, 2, 18), (1.9, 0, 2, 18), (2.3, 0, 5, 0)],
    "sound_left": [(0, 0, 5, 0), (.6, 8, 5, 0), (1.4, -38, 9, -14),
                   (1.8, -29, 5, -8), (2.6, -29, 5, -8)],
    "sound_right": [(0, 0, 5, 0), (.6, -8, 5, 0), (1.4, 38, 9, 14),
                    (1.8, 29, 5, 8), (2.6, 29, 5, 8)],
    "wake": [(0, 0, 5, 0), (1.5, 0, 5, 0)],
    "greeting": [(0, 0, 5, 0), (.65, 0, 5, 0), (1, -12, 5, -18),
                 (1.55, 12, 5, 18), (2, 0, 5, 0), (2.3, 0, 5, 0)],
    "agree": [(0, 0, 5, 0), (.55, 0, 5, 0), (.9, 0, 26, 0),
              (1.3, 0, 5, 0), (1.65, 0, 24, 0), (2.1, 0, 5, 0)],
    "confused": [(0, 0, 5, 0), (.7, 6, 2, -32), (1.6, 6, 2, -32), (2.3, 0, 5, 0)],
    "thinking": [(0, 0, 5, 0), (1, -12, -5, 17), (2, -12, -5, 17), (2.6, 0, 5, 0)],
    "happy": [(0, 0, 5, 0), (.6, 0, 3, 10), (1, 7, 12, -10),
              (1.4, -7, 3, 10), (1.8, 7, 12, -10), (2.2, 0, 5, 0)],
}
POINT_EVENTS = {"point", "face"}
EVENTS = set(CLIPS) | POINT_EVENTS | {
    "speaking", "quiet", "lost", "stop", "resume", "task_start", "task_end", "idle"
}


def validate(event):
    if not isinstance(event, dict) or not isinstance(event.get("event"), str):
        raise ValueError("Expected an event name")
    name = event["event"]
    if name not in EVENTS:
        raise ValueError("Unknown event")
    required = {"event", "x", "y"} if name in POINT_EVENTS else {"event"}
    if set(event) != required or any(type(event[k]) not in (int, float) or
                                     not 0 <= event[k] <= 1 for k in required - {"event"}):
        raise ValueError("Expected normalized image coordinates for face or point")


class Choice(bt.behaviour.Behaviour):
    def __init__(self, name, active):
        super().__init__(name)
        self.active = active

    def update(self):
        return bt.common.Status.RUNNING if self.active() else bt.common.Status.FAILURE


class Reactions:
    """Single-threaded. Call event() then tick() with the same monotonic seconds."""
    def __init__(self):
        self.stopped = self.task = False
        self.now = 0.
        self.clear()
        self.root = bt.composites.Selector("EdBot", memory=False, children=[
            Choice("stopped", lambda: self.stopped),
            Choice("task", lambda: self.task),
            Choice("follow_hand", self.following),
            Choice("listening", lambda: self.speaking),
            Choice("expression", lambda: self.clip is not None),
            Choice("idle", lambda: True),
        ])

    def clear(self):
        self.clip = self.face = self.hand = None
        self.speaking = False

    def following(self):
        return self.hand is not None and self.now - self.hand[0] >= .4 - 1e-9

    def expire(self, now):
        self.now = now
        if self.hand and now - self.hand[1] > .25 + 1e-9:
            self.hand = None
        if self.face and now - self.face[0] > .5 + 1e-9:
            self.face = None
        if self.clip and now - self.onset >= CLIPS[self.clip][-1][0]:
            self.clip = None

    def event(self, event, now):
        validate(event)
        self.expire(now)
        name = event["event"]
        if name in ("stop", "resume"):
            self.stopped = name == "stop"
            self.clear()
        elif name in ("task_start", "task_end"):
            self.task = name == "task_start"
            self.clear()
        elif self.stopped or self.task:
            return
        elif name == "idle":
            self.clear()
        elif name == "lost":
            self.hand = None
        elif name == "point":
            start = self.hand[0] if self.hand else now
            self.hand = (start, now, event["x"], event["y"])
        elif name == "face":
            self.face = (now, event["x"], event["y"])
        elif name in ("speaking", "quiet"):
            self.speaking = name == "speaking"
            if self.speaking:
                self.clip = None
        elif not self.speaking and not self.following():
            if name != "wake" or not self.clip:
                self.clip, self.onset = name, now

    def tick(self, now):
        self.expire(now)
        self.root.tick_once()
        name = self.root.current_child.name
        if name in ("stopped", "task"):
            return name, None
        if name in ("follow_hand", "listening"):
            self.clip = None
            observation = self.hand if name == "follow_hand" else self.face
            x, y = observation[-2:] if observation else (.5, .5)
            return name, ((x - .5) * 64, -32, 15, 5 + (y - .5) * 50, 0)
        if name == "idle":
            return name, (1.8 * sin(now * .85), -35, 22, 42 + 1.5 * sin(now * 1.7), 0)
        t = now - self.onset
        frames = CLIPS[self.clip]
        for a, b in zip(frames, frames[1:]):
            if t <= b[0]:
                weight = .5 - .5 * cos(pi * (t - a[0]) / (b[0] - a[0]))
                pan, flex, roll = (u + weight * (v-u) for u, v in zip(a[1:], b[1:]))
                return self.clip, (pan, *ATTEND[1:3], flex, roll)
        raise RuntimeError("Unreachable clip time")


# Apply expression offsets in the interrupted arm's joint frame. A modest
# upward wrist tilt makes room for nods even near the downward travel limit.
TILT = {"wake": 28, "listen": 13, "listening": 13, "follow_hand": 10,
        "sound_left": 12, "sound_right": 12, "agree": 14}
DEFAULT_TILT = 8
ENTRY_TIME = .45


class Gesture:
    """One fixed origin per cue, including when a cue interrupts another."""
    def __init__(self, key, now, actual):
        self.key = key
        self.start = now
        self.anchor = actual[:5]

    def target(self, goal, now):
        # The original clips are authored about ATTEND. Remove that bias,
        # retain their timing and direction and start with zero displacement.
        delta = [a-b for a, b in zip(goal, ATTEND)]
        delta[3] -= TILT.get(self.key[0], DEFAULT_TILT)
        u = min(1., (now-self.start)/ENTRY_TIME)
        weight = .5 - .5*cos(pi*u)
        return [a + weight*d for a, d in zip(self.anchor, delta)]


class Motion:
    """Slew-limited, low-pass joint targets. Five-angle gestures preserve the jaw command."""
    def __init__(self, initial, limits):
        self.q = list(initial)
        self.limits = limits

    def step(self, goal, dt):
        for i, value in enumerate(goal):
            lo, hi = self.limits[i]
            error = max(lo, min(hi, value)) - self.q[i]
            self.q[i] += max(-80 * dt, min(80 * dt, error * min(1., 14 * dt)))
        return self.q.copy()
