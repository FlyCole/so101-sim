import unittest

from edbot.reactions import REST
from edbot.tasks import instructions, validate_command
from reaction_sim import Session


class Arm:
    def __init__(self):
        self.steps = 0
        self.target = [*REST, 35]
        self.limits = [(-100, 100)]*6

    def step(self):
        self.steps += 1

    def sample(self):
        return {"actual": self.target.copy()}

    def hold(self):
        return self.target.copy()

    def command(self, target):
        self.target = target


class Picker:
    available = True
    locked = False
    action = None
    status_text = "Hover"
    released = False
    error = None
    pauses = 0

    def tick(self, prompt):
        self.locked = not self.released
        return self.released, self.error

    def pause(self):
        self.pauses += 1


class Tasks(unittest.TestCase):
    def setUp(self):
        self.s = Session(Arm(), .005)

    def send(self, name, **fields):
        self.s.advance([dict(event=name, **fields)])

    def advance(self, seconds):
        for _ in range(round(seconds / self.s.dt)):
            self.s.advance([])

    def test_gesture_is_relative_then_moves_directly_to_waypoint(self):
        self.send("run", id="scan")
        self.advance(2.65)
        r = self.s.routine
        pose, elapsed = self.s.arm.hold(), r.elapsed
        self.assertLess(pose[0], -8)  # well away from the neutral pose
        self.send("sound_left")
        self.assertEqual(self.s.arm.hold(), pose)
        self.advance(2.58)
        self.assertEqual(r.elapsed, elapsed)
        end = self.s.arm.hold()
        self.assertAlmostEqual(end[0], pose[0]-29, delta=.3)
        self.assertEqual(end[1:3], pose[1:3])
        self.assertEqual(end[5], pose[5])
        # The next target (-29) is between the end of the gesture (~-41)
        # and the interrupted pose (~-12). Returning to the latter is wrong.
        self.assertLess(end[0], -29)
        for _ in range(1000):
            if r.index != 1:
                break
            self.s.advance([])
            self.assertLessEqual(self.s.arm.target[0], -28.99)
        self.assertEqual(r.index, 2)
        self.advance(10)
        self.assertEqual((r.status, r.cuts), ("complete", 1))

    def test_retrigger_and_interruption_during_resume(self):
        self.send("run", id="scan")
        self.advance(2.5)
        r = self.s.routine
        for cue in ("listen", "sound_right", "sound_right", "agree"):
            current = self.s.arm.hold()
            self.send(cue)
            self.assertEqual(self.s.gesture.anchor, current[:5])
            self.assertEqual(self.s.arm.target, current)
            self.advance(.85)
        self.advance(1.35)
        self.assertEqual(r.status, "resuming")
        self.assertEqual(r.index, 1)
        self.assertGreater(r.elapsed, r.since)
        here = self.s.arm.hold()
        self.send("listen")
        self.assertEqual(self.s.gesture.anchor, here[:5])
        self.advance(14)
        self.assertEqual((r.status, r.cuts), ("complete", 2))

    def test_measured_angles_and_slew_limit_at_both_handoffs(self):
        self.send("run", id="scan")
        self.advance(2.8)
        arm = self.s.arm
        measured = arm.hold()
        measured[1] += 1.5
        arm.sample = lambda: {"actual": measured.copy()}
        old = arm.hold()
        self.send("wake")
        self.assertEqual(self.s.gesture.anchor, measured[:5])
        for _ in range(310):
            self.assertLessEqual(max(abs(a-b) for a, b in zip(old, arm.target)), .40001)
            old = arm.hold()
            measured[:] = old
            measured[2] -= .5
            self.s.advance([])
            if self.s.routine.status == "resuming":
                break
        self.assertEqual(self.s.routine.status, "resuming")
        self.assertEqual(self.s.routine.start[:5], measured[:5])
        self.assertLessEqual(max(abs(a-b) for a, b in zip(old, arm.target)), .40001)

    def test_speaker_and_hand_anchor_at_current_pose(self):
        self.send("run", id="grip")
        self.advance(4.3)
        pose = self.s.arm.hold()
        self.send("speaking")
        self.send("face", x=.6, y=.5)
        self.advance(.45)
        self.assertEqual(self.s.gesture.anchor, pose[:5])
        self.assertAlmostEqual(self.s.arm.target[4], pose[4])
        for _ in range(5):
            self.send("point", x=.4, y=.6)
            self.advance(.1)
        self.assertEqual(self.s.mode, "follow_hand")
        self.assertEqual(self.s.arm.target[5], pose[5])
        self.send("lost")
        self.send("quiet")
        self.advance(7)
        self.assertEqual(self.s.routine.status, "complete")

    def test_pause_gripper_for_speech_and_cancel(self):
        self.send("run", id="grip")
        self.advance(2.3)
        jaw = self.s.arm.target[5]
        self.send("speaking")
        self.advance(4)
        self.assertEqual(self.s.arm.target[5], jaw)
        self.assertEqual(self.s.routine.status, "paused")
        self.send("quiet")
        self.advance(1)
        self.assertGreater(self.s.arm.target[5], jaw)
        self.send("idle")
        self.advance(3)
        self.assertIsNone(self.s.routine)
        self.assertEqual(self.s.mode, "idle")

    def test_tour_delivers_both_cues_and_completes(self):
        self.send("run", id="tour")
        seen = set()
        for _ in range(6400):
            self.s.advance([])
            seen.add(self.s.mode)
        self.assertTrue({"listen", "sound_right", "instruction"} <= seen)
        self.assertEqual(self.s.routine.status, "complete")
        self.assertEqual(self.s.routine.cuts, 2)

    def start_pick(self):
        self.s = Session(Arm(), .005, Picker())
        self.send("run", id="cup")
        self.advance(2)
        self.assertTrue(self.s.protected)

    def test_stop_in_contact_latches_and_clears_queue(self):
        self.start_pick()
        self.send("listen")
        self.send("stop")
        locked = self.s.arm.hold()
        self.send("run", id="tour")
        self.send("greeting")
        self.advance(4)
        self.assertEqual(self.s.arm.target, locked)
        self.assertEqual(self.s.mode, "stopped")
        self.assertEqual(self.s.picker.pauses, 1)
        self.assertIsNone(self.s.pending)
        self.send("resume")
        self.advance(.2)
        self.assertEqual(self.s.routine.key, "cup")
        self.assertEqual(self.s.routine.status, "running")

    def test_defer_latest_reaction_through_release(self):
        self.start_pick()
        self.send("listen")
        self.send("sound_right")
        self.advance(3)
        self.assertEqual(self.s.mode, "instruction")
        self.s.picker.released = True
        self.advance(.1)
        self.assertEqual(self.s.mode, "sound_right")
        self.advance(8)
        self.assertEqual(self.s.routine.status, "complete")

    def test_blocked_pick_stays_stopped(self):
        self.start_pick()
        self.send("greeting")
        self.s.picker.released = True
        self.s.picker.error = "Blocked"
        self.advance(3)
        self.assertEqual(self.s.routine.status, "failed")
        self.assertEqual(self.s.mode, "stopped")
        self.assertIsNone(self.s.pending)

    def test_allow_only_available_instructions(self):
        options = instructions(None)
        validate_command({"event": "run", "id": "scan"}, options)
        for event in [{"event": "run", "id": x} for x in ("cup", "unknown", [], None)] + [
                {"event": "run"}, {"event": "run", "id": "scan", "joint": 1}]:
            with self.assertRaises(ValueError):
                validate_command(event, options)
