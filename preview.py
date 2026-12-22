"""Lightweight motion preview of the same URDF. No physics."""
import os
from pathlib import Path
import sys
from xml.etree import ElementTree

import numpy as np
from scipy.spatial.transform import Rotation

from display import link_offset
from reaction_sim import check, serve
from edbot.reactions import REST

MODEL = Path(__file__).parent / "third_party/so101/so101_new_calib.urdf"
DT = .005


class Preview:
    def __init__(self):
        tree = ElementTree.parse(MODEL)
        self.names = ["base_link"]
        self.offsets = []
        self.limits = []
        for name in ("shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll", "gripper"):
            joint = tree.find(f"joint[@name='{name}']")
            assert joint.find("parent").get("link") == self.names[-1]
            assert joint.find("axis").get("xyz") == "0 0 1"
            self.names.append(joint.find("child").get("link"))
            self.offsets.append(link_offset(joint))
            self.limits.append([np.degrees(float(joint.find("limit").get(k))) for k in ("lower", "upper")])
        self.limits[-1] = [0., 100.]
        self.steps = 0
        self.target = [*REST, 35.]

    def command(self, values):
        self.target = values

    def hold(self):
        return self.target.copy()

    def step(self):
        self.steps += 1

    def sample(self):
        poses = [[0., 0., 0., 1., 0., 0., 0.]]
        world = np.eye(4)
        for origin, angle in zip(self.offsets, self.target):
            world = world @ origin
            world[:3, :3] = world[:3, :3] @ Rotation.from_euler("z", angle, degrees=True).as_matrix()
            quat = Rotation.from_matrix(world[:3, :3]).as_quat()
            poses.append([*world[:3, 3], *np.roll(quat, 1)])
        return dict(actual=self.target, target=self.target, poses=poses, props=[], step=self.steps)


if __name__ == "__main__":
    os.environ.setdefault("LIBGL_ALWAYS_SOFTWARE", "1")
    os.environ.setdefault("EGL_PLATFORM", "surfaceless")
    os.environ.setdefault("__EGL_VENDOR_LIBRARY_FILENAMES", "/usr/share/glvnd/egl_vendor.d/50_mesa.json")
    # Mesa enumerates the software renderer after the hardware devices (see run.sh).
    os.environ.setdefault("GLCONTEXT_DEVICE_INDEX", str(len(list(Path("/dev/dri").glob("renderD*")))))
    out = Path(__file__).parent / ".runtime/preview"
    out.mkdir(parents=True, exist_ok=True)
    if "--test" in sys.argv:
        check(Preview(), DT, MODEL, out, "--record" in sys.argv)
    else:
        serve(Preview(), DT, MODEL, "URDF preview")
