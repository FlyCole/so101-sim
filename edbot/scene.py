"""Deterministic synthetic perception sequence in simulation seconds."""
from math import sin

CUES = [(0, "idle"), (.6, "wake"), (2.1, "greeting"), (4.4, "speaking"),
        (7, "quiet"), (7, "agree"), (9.1, "confused"), (11.4, "happy"),
        (16.8, "lost"), (17, "thinking"), (17.8, "stop"), (18, "happy"),
        (19, "resume"), (20, "task_start"), (20.2, "greeting"), (21, "task_end")]
DURATION = 22


def script(t, dt):
    for start, name in CUES:
        if round(t / dt) == round(start / dt):
            yield {"event": name}
    if 4.4 <= t < 7:
        yield {"event": "face", "x": .5 + .36 * sin((t-4.4)*2.4), "y": .35}
    if 13.3 <= t < 16.8:
        yield {"event": "point", "x": .5 + .42 * sin((t-13.7)*2), "y": .5 + .38 * sin((t-13.7)*3)}
