"""Shared wrist optics. All transforms use metres and OpenGL camera axes."""
import numpy as np
from scipy.spatial.transform import Rotation

LINK = 'gripper_link'
PARENT = '/World/SO101/' + LINK
SIZE = (640, 480)
NEAR, FAR = .005, 4.
FOCAL_PX = 247.
POSITION = (.017, -.064, .002)
# View along the fingers from beside the servo. Image up points away from the palm.
ROTATION = Rotation.from_euler('x', 18, degrees=True) * Rotation.from_euler('z', 180, degrees=True)
QUAT = tuple(np.roll(ROTATION.as_quat(), 1).tolist())
LOCAL = np.eye(4)
LOCAL[:3, :3] = ROTATION.as_matrix()
LOCAL[:3, 3] = POSITION


def pose_matrix(pose):
    """XYZ + WXYZ to a homogeneous transform."""
    world = np.eye(4)
    world[:3, :3] = Rotation.from_quat(np.roll(pose[3:], -1)).as_matrix()
    world[:3, 3] = pose[:3]
    return world


def world_from_camera(gripper_pose):
    return pose_matrix(gripper_pose) @ LOCAL


def projection():
    w, h = SIZE
    return np.array([[2*FOCAL_PX/w, 0, 0, 0], [0, 2*FOCAL_PX/h, 0, 0],
                     [0, 0, -(FAR+NEAR)/(FAR-NEAR), -2*FAR*NEAR/(FAR-NEAR)],
                     [0, 0, -1, 0]])


def housing():
    """Visual pieces only, no added rigid bodies, inertia or collisions."""
    bracket = np.eye(4)
    bracket[:3, 3] = [.009, -.044, .014]
    yield 'Bracket', (.014, .048, .006), bracket
    riser = np.eye(4)
    riser[:3, 3] = [.009, -.025, .002]
    yield 'Riser', (.014, .010, .026), riser
    for name, size, depth in [('CameraBody', (.032, .026, .014), .013),
                              ('Lens', (.014, .014, .006), .003)]:
        piece = LOCAL.copy()
        piece[:3, 3] += depth * LOCAL[:3, 2]
        yield name, size, piece


def install(native):
    """Parent the optical frame and housing directly under the moving USD link."""
    import isaaclab.sim as sim
    for name, size, transform in housing():
        color = (.025, .065, .09) if name == 'Lens' else (.055, .065, .08)
        cfg = sim.CuboidCfg(size=size, visual_material=sim.PreviewSurfaceCfg(diffuse_color=color))
        rot = Rotation.from_matrix(transform[:3, :3])
        cfg.func(PARENT + '/' + name, cfg, translation=tuple(transform[:3, 3].tolist()),
                 orientation=tuple(np.roll(rot.as_quat(), 1).tolist()))
    if native:
        from isaaclab.sensors import Camera, CameraCfg
        width, height = SIZE
        return Camera(CameraCfg(
            prim_path=PARENT + '/WristCamera', width=width, height=height,
            data_types=['rgb'], update_latest_camera_pose=True,
            offset=CameraCfg.OffsetCfg(pos=POSITION, rot=QUAT, convention='opengl'),
            spawn=sim.PinholeCameraCfg(focal_length=FOCAL_PX/100,
                                      horizontal_aperture=width/100, clipping_range=(NEAR, FAR))))
