import unittest

from edbot.reactions import ATTEND, CLIPS, REST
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

    def wait_phase(self, phase, timeout=4):
        for _ in range(round(timeout / self.s.dt)):
            if self.s.phase == phase:
                return
            old = self.s.arm.hold()
            self.s.advance([])
            delta = max(abs(a-b) for a, b in zip(old, self.s.arm.target))
            self.assertLessEqual(delta, 80*self.s.dt + 1e-6)
        self.fail(f"Expected {phase}, got {self.s.phase}")

    def test_raise_listen_lower_and_continue_scan(self):
        self.send("run", id="scan")
        self.advance(2.65)
        r = self.s.routine
        pose, cursor = self.s.arm.hold(), (r.index, r.elapsed)
        self.assertGreater(pose[3], 80)
        self.send("listen")
        self.assertEqual(self.s.arm.target, pose)
        self.assertEqual(self.s.phase, "entering")
        self.wait_phase("performing")
        for q, target in zip(self.s.arm.target, ATTEND):
            self.assertAlmostEqual(q, target, delta=.26)
        start = self.s.arm.steps
        self.advance(1.1)
        self.assertGreater(self.s.arm.target[4], 17)
        self.wait_phase("returning")
        self.assertAlmostEqual((self.s.arm.steps-start)*self.s.dt, CLIPS["listen"][-1][0], delta=.006)
        self.assertEqual((r.index, r.elapsed), cursor)
        self.assertEqual(r.status, "resuming")
        self.wait_phase(None)
        for q, target in zip(self.s.arm.target, pose):
            self.assertAlmostEqual(q, target, delta=.3)
        self.assertAlmostEqual(r.elapsed, cursor[1]+self.s.dt)
        self.advance(.4)
        self.assertLess(self.s.arm.target[0], pose[0]-3)
        self.advance(10)
        self.assertEqual((r.status, r.cuts), ("complete", 1))

    def test_reaction_during_return_keeps_original_scan_pose(self):
        self.send("run", id="scan")
        self.advance(2.5)
        pose = self.s.arm.hold()
        r = self.s.routine
        self.send("listen")
        self.wait_phase("performing")
        self.wait_phase("returning")
        self.advance(.7)
        midway = self.s.arm.hold()
        self.assertTrue(10 < midway[3] < 80)
        self.send("sound_right")
        self.assertEqual(self.s.transition.start, midway[:5])
        self.assertEqual(r.resume_pose, pose[:5])
        self.wait_phase("performing")
        self.advance(1.45)
        self.assertGreater(self.s.arm.target[0], 30)
        self.wait_phase("returning")
        self.wait_phase(None)
        for q, target in zip(self.s.arm.target, pose):
            self.assertAlmostEqual(q, target, delta=.4)
        self.advance(12)
        self.assertEqual((r.status, r.cuts), ("complete", 2))

    def test_clip_waits_for_measured_pose_and_preserves_jaw(self):
        self.send("run", id="grip")
        self.advance(4.5)
        arm = self.s.arm
        measured = arm.hold()
        measured[1] += 1.5
        arm.sample = lambda: {"actual": measured.copy()}
        self.send("agree")
        self.assertEqual(self.s.transition.start, measured[:5])
        self.advance(3.5)  # longer than the entire nod
        self.assertEqual(self.s.phase, "entering")
        self.assertIsNone(self.s.brain.onset)
        self.assertEqual(arm.target[5], measured[5])
        measured[:5] = ATTEND
        self.wait_phase("performing")
        self.advance(.95)
        self.assertGreater(arm.target[3], 21)
        self.assertEqual(arm.target[5], measured[5])

    def test_new_clip_during_entry_runs_only_latest_clip(self):
        self.send("run", id="scan")
        self.advance(2.5)
        self.send("listen")
        self.advance(.4)
        self.send("sound_left")
        self.wait_phase("performing")
        self.assertEqual(self.s.mode, "sound_left")
        self.assertEqual(self.s.routine.cuts, 1)
        self.advance(1.5)
        self.assertLess(self.s.arm.target[0], -30)
        self.wait_phase("returning")
        self.wait_phase(None)
        self.assertEqual(self.s.routine.index, 1)

    def test_speaker_and_hand_share_attention_pose(self):
        self.send("run", id="grip")
        self.advance(4.3)
        jaw = self.s.arm.target[5]
        self.send("speaking")
        self.wait_phase("performing")
        self.assertLess(abs(self.s.arm.target[4]), 1.)
        for _ in range(5):
            self.send("point", x=.4, y=.6)
            self.advance(.1)
        self.assertEqual(self.s.mode, "follow_hand")
        self.assertEqual(self.s.arm.target[5], jaw)
        self.send("lost")
        self.send("quiet")
        self.wait_phase("returning")
        self.wait_phase(None)
        self.advance(7)
        self.assertEqual(self.s.routine.status, "complete")

    def test_stop_during_entry_never_plays_stale_reaction(self):
        self.send("run", id="scan")
        self.advance(2.5)
        pose = self.s.arm.hold()
        self.send("listen")
        self.advance(.75)
        self.send("stop")
        hold = self.s.arm.hold()
        self.advance(4)
        self.assertEqual(self.s.arm.target, hold)
        self.send("resume")
        self.assertEqual(self.s.phase, "returning")
        self.wait_phase(None)
        self.assertAlmostEqual(self.s.arm.target[3], pose[3], delta=.3)
        self.assertEqual(self.s.mode, "instruction")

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
        for _ in range(7200):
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
        self.advance(12)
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
