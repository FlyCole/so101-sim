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

    def test_resume_same_step_after_second_interruption_on_return(self):
        self.send("run", id="scan")
        self.advance(2.6)
        r = self.s.routine
        cursor, pose = (r.index, r.elapsed), self.s.arm.hold()
        self.send("listen")
        self.advance(2.45)
        self.assertEqual(r.status, "resuming")
        self.send("sound_left")
        self.advance(1.65)
        self.assertLess(self.s.arm.target[0], -25)
        self.assertEqual((r.index, r.elapsed), cursor)
        self.assertEqual(r.saved, pose)
        self.advance(3)
        self.assertEqual(r.status, "running")
        self.assertEqual(r.index, cursor[0])
        self.assertGreater(r.elapsed, cursor[1])
        self.advance(11)
        self.assertEqual((r.status, r.cuts), ("complete", 2))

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
