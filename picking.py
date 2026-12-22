"""Nonblocking pick controls. Run YOLOE outside the Kit Python runtime."""
import json
import time

import numpy as np
from PIL import Image

import grasp
import wrist


class PickController:
    """Shared perception and closed-loop movement for the native and browser panels."""
    def __init__(self, arm, model, table_view, dt, apply, queue, detector):
        self.arm, self.model, self.view, self.dt = arm, model, table_view, dt
        self.apply, self.demo_queue = apply, queue
        self.detector = detector
        self.link = arm.robot.body_names.index(wrist.LINK)
        self.action = self.result = self.waiting = None
        self.moves = []
        self.on_complete = None
        self.snapshot = {}
        self.held = False
        self.place_back = False

    def preview(self, kind):
        pass

    def complete(self, outcome='ok', **fields):
        if self.on_complete:
            callback, self.on_complete = self.on_complete, None
            callback(outcome, dict(self.snapshot, **fields))

    def cancel(self):
        self.complete('cancelled', error='Interrupted by manual control')
        self.detector.cancel()
        self.waiting = None
        self.moves.clear()
        self.action = None
        self.status_text = 'Manual control'
        self.held = False

    def hold(self):
        self.cancel()
        self.demo_queue.clear()
        self.apply([max(lo, min(hi, q)) for (lo, hi), q in zip(self.arm.limits, self.arm.sample()['actual'])])

    def start(self, action, prompt, conf):
        if self.action:
            self.status_text = 'Busy. Cancel / Hold to interrupt.'
            return
        if self.held and action == 'pick':
            self.status_text = 'Release the current grasp first.'
            return
        self.demo_queue.clear()
        if action == 'release':
            self.held = False
            self.apply([*self.arm.target[:5], 72])
            self.status_text = 'Opening gripper'
            return
        self.snapshot = {}
        self.query = prompt
        self.threshold = conf
        if action != 'reset':
            if not self.query.strip(', ') or (action == 'pick' and ',' in self.query):
                self.status_text = 'Enter one object name to grasp.'
                return
            if not .01 <= self.threshold <= 1:
                self.status_text = 'Use a minimum score from 0.01 to 1.'
                return
        self.action = action
        self.started = self.arm.steps
        self.started_at = time.monotonic()
        self.detail_text = ''
        if action in ('pick', 'reset'):
            self.apply(self.view)
            self.wait_for('View', self.view)
            self.status_text = 'Moving to tabletop view...'
        else:
            self.status_text = 'Capturing wrist RGB...'

    def wait_for(self, phase, goal):
        self.waiting = phase
        self.goal = np.asarray(goal)
        self.sent = self.arm.steps
        self.previous = None
        self.stable = 0

    def settled(self, actual):
        elapsed = (self.arm.steps - self.sent) * self.dt
        # The jaw may stop against an object before reaching its commanded angle.
        # Require low measured motion and track the other five joints throughout.
        q = np.array(actual)
        count = 6 if self.waiting in ('View', 'Hover') else 5
        near = np.max(np.abs(q[:count] - self.goal[:count])) < 2.5
        still = self.previous is not None and np.max(np.abs(q - self.previous)) < .18
        self.previous = q
        self.stable = self.stable + 1 if near and still else 0
        minimum = {'View': .10, 'Close': .30, 'Open': .30, 'Hold': 1.}.get(self.waiting, .075)
        if elapsed >= minimum and self.stable >= 2:
            print('SO101 phase', self.waiting, round(elapsed, 3))
            self.waiting = None
            return True
        if elapsed > 2.75:
            phase = self.waiting
            self.hold()
            raise ValueError(f'{phase} blocked. Holding position.')
        return False

    def finish(self, pose):
        result = self.detector.poll()
        if result is None:
            return
        self.result = result
        self.preview('overlay')
        report = json.loads((self.result / 'detections.json').read_text())
        latency = round(1000 * (time.monotonic() - self.detector.started))
        print('SO101 detection', self.query, report['device'], latency, 'ms', self.result)
        self.snapshot = dict(report, result_dir=str(self.result), detection_ms=latency)
        if not report['detections']:
            if self.action == 'detect':
                self.status_text = 'No match above the minimum score.'
                self.action = None
                self.complete()
                return
            raise ValueError('No match above the minimum score.')
        best = max(report['detections'], key=lambda item: item['confidence'])
        self.detail_text = f"{best['label']}   {best['confidence']:.2f}   |   box {list(map(round, best['xyxy']))}"
        print('SO101 best', best)
        if self.action == 'detect':
            self.status_text = f"{len(report['detections'])} detection(s)   |   {latency} ms   |   {report['device']}"
            self.action = None
            self.complete()
            return
        self.snapshot['target_index'] = report['detections'].index(best)
        if not np.allclose(wrist.world_from_camera(pose), self.camera, atol=.003):
            raise ValueError('Camera moved. Try again.')
        self.moves = grasp.plan(self.model, self.arm.limits, self.result / best['mask'], self.camera,
                                place_back=self.place_back)
        self.action = 'moving'

    def update(self, rgb, actual, pose):
        if self.action is None:
            return
        try:
            self.advance(rgb, actual, pose)
        except (OSError, ValueError, RuntimeError) as error:
            self.complete('rejected' if isinstance(error, ValueError) else 'failed', error=str(error))
            self.cancel()
            self.status_text = str(error)
            print('SO101 pick stopped', error)
            return str(error)

    def advance(self, rgb, actual, pose):
        phase = self.waiting
        if phase and not self.settled(actual):
            return
        if self.action == 'moving':
            if phase == 'Hold':
                self.lift_jaw = actual[-1]
            if not self.moves:
                seconds = time.monotonic() - self.started_at
                print('SO101 grasp seconds', round(seconds, 3), 'wall,',
                      (self.arm.steps - self.started) * self.dt, 'simulated')
                detected = self.lift_jaw > 12
                self.held = detected and not self.place_back
                self.status_text = f'Lift in {seconds:.1f} s. Check grip.' if detected else 'Jaw closed. Possible miss.'
                self.action = None
                self.complete(status='lift_complete', grip_detected=detected,
                              jaw_deg=round(self.lift_jaw, 2))
                return
            label, q = self.moves.pop(0)
            self.status_text = label
            self.apply(q)
            self.wait_for(label, q)
            return
        if self.action in ('pick', 'reset') and max(abs(a-b) for a,b in zip(actual, self.view)) > 2:
            raise ValueError('Table view blocked. Use Hold.')
        if self.action == 'reset':
            # Only an explicit scene reset writes object poses.
            for prop in self.arm.props:
                prop.write_root_pose_to_sim(prop.data.default_root_state[:, :7])
                prop.write_root_velocity_to_sim(prop.data.default_root_state[:, 7:])
                prop.reset()
            self.action = None
            self.held = False
            self.status_text = 'Table reset'
            return
        if self.detector.pending is None:
            self.camera = wrist.world_from_camera(pose)
            self.detector.submit(rgb() if callable(rgb) else rgb, self.query, self.threshold)
            self.status_text = 'Running YOLOE on wrist RGB...'
        else:
            self.finish(pose)


class PickPanel(PickController):
    def __init__(self, *args, **kwargs):
        import omni.ui as ui
        super().__init__(*args, **kwargs)
        self.provider = ui.ByteImageProvider()
        self.window = ui.Window('SO-101  |  RGB grasp', width=394, height=490)
        self.window.position_x, self.window.position_y = 445, 100
        with self.window.frame:
            with ui.VStack(spacing=5):
                with ui.HStack(height=26, spacing=5):
                    ui.Label(' Object', width=55)
                    self.prompt = ui.StringField().model
                    ui.Label(' Min score', width=76)
                    self.conf = ui.FloatField(width=56).model
                    self.conf.set_value(.18)
                with ui.HStack(height=30, spacing=4):
                    for text, action in [('Detect', 'detect'), ('Grasp', 'pick'),
                                         ('Release', 'release'), ('Reset scene', 'reset')]:
                        ui.Button(text, clicked_fn=lambda a=action: self.start(a))
                self.status = ui.Label('Grasp looks down and takes a new image.', height=28)
                self.details = ui.Label('Use one object name for grasping.', height=22)
                ui.ImageWithProvider(self.provider, fill_policy=ui.IwpFillPolicy.IWP_PRESERVE_ASPECT_FIT)
                with ui.HStack(height=26):
                    ui.Button('Overlay', clicked_fn=lambda: self.preview('overlay'))
                    ui.Button('Masked RGB', clicked_fn=lambda: self.preview('masked'))
                    ui.Button('Cancel / Hold', clicked_fn=self.hold)

    @property
    def status_text(self):
        return self.status.text

    @status_text.setter
    def status_text(self, message):
        self.status.text = message

    @property
    def detail_text(self):
        return self.details.text

    @detail_text.setter
    def detail_text(self, message):
        self.details.text = message

    def start(self, action, prompt=None, conf=None):
        if prompt is None:
            prompt = self.prompt.get_value_as_string().strip()
        if conf is None:
            conf = self.conf.get_value_as_float()
        super().start(action, prompt, conf)

    def preview(self, kind):
        if self.result:
            with Image.open(self.result / (kind + '.png')) as image:
                self.provider.set_data_array(np.asarray(image.convert('RGBA')).ravel(), list(wrist.SIZE))
