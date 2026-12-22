import unittest

from edbot.reactions import CLIPS, Motion, Reactions, REST, validate
from reaction_sim import Session


class Policies(unittest.TestCase):
    def setUp(self):
        self.r = Reactions()

    def send(self, name, t=0, **fields):
        self.r.event(dict(event=name, **fields), t)
        return self.r.tick(t)[0]

    def test_expressions_return_to_idle(self):
        for name, frames in CLIPS.items():
            with self.subTest(name=name):
                self.assertEqual(self.send(name), name)
                self.assertEqual(self.r.tick(frames[-1][0])[0], "idle")

    def test_speech_cancels_clip_and_ignores_new_greetings(self):
        self.send("happy")
        self.assertEqual(self.send("speaking", .5), "listening")
        self.assertEqual(self.send("wake", .6), "listening")
        self.assertEqual(self.send("quiet", .7), "idle")

    def test_stale_face_returns_to_center(self):
        self.send("speaking")
        self.send("face", x=.75, y=.2)
        self.assertGreater(self.r.tick(.1)[1][0], 0)
        self.assertEqual(self.r.tick(.51)[1][0], 0)

    def test_point_dwell_timeout_and_speech_fallback(self):
        self.send("speaking")
        for t in (0., .2, .39):
            self.assertEqual(self.send("point", t, x=.9, y=.1), "listening")
        self.assertEqual(self.send("point", .4, x=.9, y=.1), "follow_hand")
        self.assertGreater(self.r.tick(.45)[1][0], 0)
        self.assertEqual(self.r.tick(.66)[0], "listening")

    def test_broken_point_has_to_reacquire(self):
        for t in (0., .3, .49, .65):
            self.assertEqual(self.send("point", t, x=0, y=1), "idle")
        self.assertEqual(self.send("point", .71, x=0, y=1), "follow_hand")
        self.assertEqual(self.send("lost", .72), "idle")

    def test_stop_survives_task_changes(self):
        self.send("task_start")
        self.send("stop")
        for event in ("task_end", "task_start", "idle", "greeting", "speaking"):
            self.assertEqual(self.send(event), "stopped")
        self.assertEqual(self.send("resume"), "task")
        self.assertEqual(self.send("happy"), "task")
        self.assertEqual(self.send("task_end"), "idle")

    def test_validation(self):
        for event in [None, [], {"event": []}, {"event": "grasp"}, {"event": "face"},
                      {"event": "stop", "x": 0}, *[dict(event="point", x=x, y=0)
                      for x in (None, False, "0", -1, 1.01, float("nan"), float("inf"))]]:
            with self.assertRaises(ValueError):
                validate(event)

    def test_motion_limits_and_jaw(self):
        motion = Motion([*REST, 47], [(-45, 45)] * 6)
        for _ in range(500):
            old = motion.q.copy()
            q = motion.step([90, -90, 90, 90, 90], .005)
            self.assertLessEqual(max(abs(a-b) for a, b in zip(q, old)), .40001)
            self.assertLessEqual(max(map(abs, q[:5])), 45)
            self.assertEqual(q[-1], 47)


class Arm:
    steps = 0
    target = [*REST, 35]
    limits = [(-95, 95)] * 6

    def step(self):
        self.steps += 1

    def sample(self):
        return {"actual": self.target.copy()}

    def hold(self):
        return self.target.copy()

    def command(self, q):
        self.target = q


class Playback(unittest.TestCase):
    def test_user_stop_cancels_scripted_resume(self):
        session = Session(Arm(), .005)
        session.advance([{"event": "demo"}])
        for _ in range(3650):
            session.advance([])
        session.advance([{"event": "stop"}])
        pose = session.arm.target
        for name in ("demo", "happy", "idle"):
            session.advance([{"event": name}])
        for _ in range(800):
            session.advance([])
        self.assertEqual(session.mode, "stopped")
        self.assertEqual(session.arm.target, pose)

    def test_new_event_preempts_demo(self):
        session = Session(Arm(), .005)
        session.advance([{"event": "demo"}])
        for _ in range(1000):
            session.advance([])
        self.assertEqual(session.mode, "listening")
        session.advance([{"event": "confused"}])
        self.assertIsNone(session.demo)
        self.assertEqual(session.mode, "confused")


if __name__ == "__main__":
    unittest.main()
