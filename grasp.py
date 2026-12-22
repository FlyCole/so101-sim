"""RGB mask to tabletop pinch. Units are metres, degrees and seconds."""
from xml.etree import ElementTree
import numpy as np
from scipy.spatial.transform import Rotation
from scipy.optimize import least_squares
from PIL import Image
import wrist


def locate(mask, camera):
    # Intersect the silhouette with a fixed horizontal grasp plane.
    row, col = np.nonzero(mask)
    if len(row) < 100:
        raise ValueError('No usable mask')
    if (row.min() == 0 or col.min() == 0 or row.max() == mask.shape[0]-1
            or col.max() == mask.shape[1]-1):
        raise ValueError('Object clipped by frame')
    f = wrist.FOCAL_PX
    rays = np.column_stack((col - wrist.SIZE[0]/2, wrist.SIZE[1]/2 - row, np.full(len(row), -f)))
    rays = rays @ camera[:3, :3].T
    origin = camera[:3, 3]
    if np.any(rays[:, 2] > -1.) or origin[2] <= .024:
        raise ValueError('Point the camera down at the work surface')
    points = origin[:2] + rays[:, :2] * ((.024 - origin[2]) / rays[:, 2:])
    center = points.mean(axis=0)
    _, axes = np.linalg.eigh(np.cov(points.T))
    sizes = np.ptp((points-center) @ axes, axis=0)
    angle = np.degrees(np.arctan2(*axes[::-1, 0]))
    if not .024 <= sizes[0] <= .071 or sizes[1] > .15:
        raise ValueError('Mask outside grasp size range')
    return center, sizes, angle


def kinematics(model):
    tree = ElementTree.parse(model)
    offsets = []
    for name in ['shoulder_pan','shoulder_lift','elbow_flex','wrist_flex','wrist_roll']:
        origin = tree.find(f"./joint[@name='{name}']/origin")
        m = np.eye(4)
        m[:3, 3] = np.fromstring(origin.get('xyz'), sep=' ')
        m[:3, :3] = Rotation.from_euler('xyz', np.fromstring(origin.get('rpy'), sep=' ')).as_matrix()
        offsets.append(m)

    def forward(q):
        m = np.eye(4)
        for transform, angle in zip(offsets, np.radians(q)):
            m = m @ transform
            c, s = np.cos(angle), np.sin(angle)
            m[:3, :3] = m[:3, :3] @ [[c,-s,0],[s,c,0],[0,0,1]]
        return m
    return forward


def plan(model, limits, mask_file, camera, *, place_back=False):
    """Validate the complete path before moving. No object poses or depth input."""
    with Image.open(mask_file) as image:
        if image.size != wrist.SIZE:
            raise ValueError('Mask and wrist sizes differ')
        center, sizes, yaw = locate(np.asarray(image), camera)
    forward = kinematics(model)
    # Shoulder axis from the SO-101 URDF. Zero wrist roll has a -2.79 degree offset.
    radial = center - [.0388353, 0]
    reach = np.linalg.norm(radial)
    if center[0] < .085 or not .095 <= reach <= .335:
        raise ValueError('Target outside tabletop workspace')
    pan = -np.degrees(np.arctan2(radial[1], radial[0]))
    roll = 2.79
    if sizes[1] > sizes[0]*1.35:
        # Close across the short mask axis. Both signs describe the same pinch.
        roll += (yaw + pan + 90) % 180 - 90
    # Pinch line is 83 mm from wrist roll. One jaw is fixed and the other pivots.
    offset = sizes[0]/2 - .006
    opening = 58 if sizes[0] > .055 else 46
    seed = [pan, 0, 30, 65, roll]
    bounds = np.array(limits[:5]).T

    def pose(z):
        nonlocal seed
        # Allow forward tilt near full extension. Weight angles in metres per degree.
        tilt = max(0, (reach-.212)*1000)*(.18+.85*z)

        def loss(q):
            point = (forward(q) @ [offset, 0, -.083, 1])[:3]
            return [*(point - [*center, z]), (sum(q[1:4])-90+tilt)*.004, (q[4]-roll)*.003]

        res = least_squares(loss, seed, bounds=bounds, gtol=1e-10)
        seed = res.x
        # Approximate static gravity sag with the simulated position drives.
        target = seed - [0, .45, .5, .1, 0]
        if (np.linalg.norm(res.fun) > .0015 or np.any(target < bounds[0])
                or np.any(target > bounds[1])):
            raise ValueError('No reachable approach')
        return target.tolist()

    points = [pose(z) for z in [.084, .070, .055, .040, .026]]
    moves = ([('Hover', points[0]+[opening])] +
            [('Descend', q+[opening]) for q in points[1:]] +
            [('Close', points[-1]+[9])] +
            [('Lift', q+[9]) for q in points[-2::-1]] +
            [('Hold', points[0]+[9])])
    if place_back:
        # Release one waypoint (14 mm) above the original pinch. A tilted
        # object may touch the table early, especially after a long pause.
        clearance = opening + 10
        moves += [('Lower', q+[9]) for q in points[1:-1]]
        moves += [('Open', points[-2]+[clearance])]
        moves += [('Retreat', q+[clearance]) for q in points[-3::-1]]
    return moves
