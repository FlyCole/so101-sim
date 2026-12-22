"""Adapt the RGB grasp pipeline to the reaction viewer's PhysX clock."""
from io import BytesIO

import numpy as np
from PIL import Image

from detect import MODELS
from picking import PickController
import tabletop


class TablePick(PickController):
    def __init__(self, arm, model, view, dt, detector):
        super().__init__(arm, model, view, dt, arm.command, [], detector)
        self.place_back = True
        self.available = (tabletop.PROPS == tabletop.SCENES["lunch"] and
                          all((MODELS / f).is_file() for f in ("yoloe-26l-seg.pt", "mobileclip2_b.ts")))
        self.frozen = None

    @property
    def locked(self):
        return self.action == "moving"

    def pause(self):
        if self.locked:
            # A stop is immediate even in contact. Keep the in-flight waypoint.
            if self.frozen is None:
                self.frozen = self.arm.steps
        elif self.action:
            self.cancel()

    def tick(self, prompt):
        if self.frozen is not None:
            self.sent += self.arm.steps - self.frozen
            self.frozen = self.previous = None
            self.apply(self.goal.tolist())
        if not self.action:
            self.held = False
            self.start("reset" if prompt == "reset" else "pick", prompt, .18)
        if self.arm.steps % 5:
            return False, None
        state = self.arm.sample()

        def capture():
            jpeg = self.panel.pool.submit(self.panel.display.draw, state, "wrist").result()
            with Image.open(BytesIO(jpeg)) as image:
                return np.array(image.convert("RGB"))

        error = self.update(capture, state["actual"], state["poses"][self.link])
        if not error and not self.action and prompt != "reset" and self.lift_jaw <= 12:
            error = self.status_text
        return not self.action, error
