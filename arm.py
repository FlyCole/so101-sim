"""Interactive SO-101 follower. Only the main thread touches Isaac or Torch."""
import os
import sys
import time
import traceback
from pathlib import Path

# Keep the detector independent of Kit's extension paths and native libraries.
DETECT_PYTHON, DETECT_ENV = sys.executable, os.environ.copy()
from isaaclab.app import AppLauncher

RUN = Path(os.environ["SO101_RUN"]).resolve()
MODEL = Path(__file__).resolve().parent / 'third_party/so101/so101_new_calib.urdf'
JOINTS = ['shoulder_pan', 'shoulder_lift', 'elbow_flex', 'wrist_flex', 'wrist_roll', 'gripper']
HOME = [0, -35, 22, 42, 0, 35]
TABLE_VIEW = [0, -30, 28, 85, 0, 35]
TEST = [32, -12, -8, 20, 55, 72]
DT = 1 / 200

NATIVE = '--native' in sys.argv
launcher = AppLauncher(
    headless=not NATIVE, enable_cameras=NATIVE, multi_gpu=False,
    device=('cuda:' + os.getenv('SO101_GPU', '0') if NATIVE else 'cpu'),
    kit_args="--/app/extensions/registryEnabled=false --/app/settings/persistent=false "
             "--/renderer/multiGpu/autoEnable=false "
             "--/omni.kit.plugin/syncUsdLoads=true --/app/fastShutdown=true "
             "--/plugins/carb.tasking.plugin/threadCount=4 --/plugins/omni.tbb.globalcontrol/maxThreadCount=4 "
             + ("" if NATIVE else "--/renderer/enabled=none"),
)
import torch
import wrist
import tabletop
import isaaclab.sim as sim
from isaaclab.assets import Articulation, ArticulationCfg
from isaaclab.actuators import ImplicitActuatorCfg


class Arm:
    def __init__(self):
        self.ctx = sim.SimulationContext(sim.SimulationCfg(device='cpu', dt=DT, use_fabric=False))
        table = sim.CuboidCfg(size=(2., 2., .1), collision_props=sim.CollisionPropertiesCfg())
        if NATIVE:
            table.visual_material = sim.PreviewSurfaceCfg(diffuse_color=(.34, .39, .44))
            light = sim.DomeLightCfg(intensity=210., color=(1., 1., 1.))
            light.func('/World/Sky', light)
            key = sim.DistantLightCfg(intensity=650.)
            key.func('/World/Key', key, orientation=(.924, .383, 0., 0.))
            self.ctx.set_camera_view((.49, -.63, .42), (.145, 0., .15))
        table.func('/World/Table', table, translation=(0., 0., -.05))
        drive = sim.UrdfConverterCfg.JointDriveCfg
        asset = sim.UrdfFileCfg(
            asset_path=str(MODEL), usd_dir=str(RUN / 'usd'), fix_base=True,
            merge_fixed_joints=True, make_instanceable=False,
            joint_drive=drive(gains=drive.PDGainsCfg(stiffness=0., damping=0.)),
            articulation_props=sim.ArticulationRootPropertiesCfg(
                enabled_self_collisions=False, solver_position_iteration_count=12,
                solver_velocity_iteration_count=4),
        )
        self.robot = Articulation(ArticulationCfg(
            prim_path='/World/SO101', spawn=asset,
            init_state=ArticulationCfg.InitialStateCfg(
                joint_pos=dict(zip(JOINTS, torch.deg2rad(torch.tensor(HOME, dtype=torch.float32)).tolist()))),
            actuators={'servos': ImplicitActuatorCfg(
                joint_names_expr=['shoulder_.*', 'elbow_flex', 'wrist_.*'], stiffness=48., damping=1.3, armature=.006,
                effort_limit_sim=2.5, velocity_limit_sim=3.),
                'jaw': ImplicitActuatorCfg(joint_names_expr=['gripper'], stiffness=3., damping=.15,
                    armature=.0005, effort_limit_sim=.32, velocity_limit_sim=3.)},
        ))
        import omni.usd
        stage = omni.usd.get_context().get_stage()
        rubber = sim.RigidBodyMaterialCfg(static_friction=2., dynamic_friction=1.6, friction_combine_mode='max')
        rubber.func('/World/Rubber', rubber)
        # The URDF importer instances each collision subtree. Make just the
        # two fingers editable so PhysX can bind the contact material.
        for finger in ['gripper_link', 'moving_jaw_so101_v1_link']:
            path = '/World/SO101/' + finger
            stage.GetPrimAtPath(path + '/collisions').SetInstanceable(False)
            sim.bind_physics_material(path, '/World/Rubber')
            sim.modify_collision_properties(path, sim.CollisionPropertiesCfg(contact_offset=.001, rest_offset=0.))
        self.props = tabletop.spawn_objects()
        self.wrist = wrist.install(NATIVE)
        self.ctx.reset()
        robot = self.robot
        print('SO101', self.ctx.device, robot.joint_names, robot.body_names)
        if robot.joint_names != JOINTS:
            raise RuntimeError(f'Unexpected joints: {robot.joint_names}')
        limits = robot.data.joint_pos_limits[0].rad2deg()
        self.limits = [[round(lo, 1), round(hi, 1)] for lo, hi in limits.tolist()]
        # Use the physical closed jaw as zero and omit the URDF's negative overtravel.
        self.limits[-1] = [0., 100.]
        self.drive = robot.data.default_joint_pos.clone()
        robot.write_joint_state_to_sim(self.drive, torch.zeros_like(self.drive))
        self.command(TABLE_VIEW if '--look-down' in sys.argv and '--test' not in sys.argv else HOME)
        self.steps = 0

    @property
    def names(self):
        return self.robot.body_names

    def hold(self):
        return self.drive[0].rad2deg().tolist()

    def command(self, values):
        self.target = values
        self.goal = torch.tensor([values], dtype=torch.float32).deg2rad()

    def step(self):
        self.drive += (self.goal - self.drive).clamp(-1.6 * DT, 1.6 * DT)
        self.robot.set_joint_position_target(self.drive)
        self.robot.write_data_to_sim()
        self.ctx.step(render=NATIVE and (self.steps + 1) % 5 == 0)
        self.robot.update(DT)
        for prop in self.props:
            prop.update(DT)
        self.steps += 1
        if self.wrist is not None:
            self.wrist.update(DT)

    def sample(self):
        q = self.robot.data.joint_pos[0].rad2deg()
        poses = self.robot.data.body_link_state_w[0, :, :7]
        if not (torch.isfinite(q).all() and torch.isfinite(poses).all()):
            raise RuntimeError("Non-finite PhysX state")
        props = [prop.data.root_state_w[0, :7].tolist() for prop in self.props]
        return dict(actual=q.tolist(), target=self.target, poses=poses.tolist(), props=props, step=self.steps)


def check(arm):
    for goal in (HOME, TEST, HOME):
        arm.command(goal)
        for _ in range(220):
            arm.step()
        state = arm.sample()
        print('SO101 CHECK', goal, [round(x, 3) for x in state['actual']])
        if max(abs(a - b) for a, b in zip(state['actual'], goal)) > 2:
            raise RuntimeError("Joint tracking exceeded 2 degrees")
    print('SO101 PASS', arm.steps)


def main():
    if '--test-grasp' in sys.argv and (not NATIVE or '--test' in sys.argv):
        raise ValueError('Use --native --test-grasp separately from --test')
    reactions = {'--test-reactions', '--reactions'}.intersection(sys.argv)
    if reactions and (NATIVE or '--test' in sys.argv or len(reactions) != 1):
        raise ValueError("Run one reaction mode separately from native and joint tests")
    if "--test-reactions" in sys.argv:
        from reaction_sim import check as check_reactions
        return check_reactions(Arm(), DT, MODEL, RUN, "--record" in sys.argv)
    if "--reactions" in sys.argv:
        from reaction_sim import serve
        from detector_client import DetectorClient
        from table_pick import TablePick
        detector = DetectorClient(DETECT_PYTHON, DETECT_ENV)
        try:
            arm = Arm()
            picker = TablePick(arm, MODEL, TABLE_VIEW, DT, detector)
            return serve(arm, DT, MODEL, "Isaac Lab · PhysX", picker)
        finally:
            detector.close()
    if NATIVE:
        from detector_client import DetectorClient
        from native import run
        detector = DetectorClient(DETECT_PYTHON, DETECT_ENV)
        try:
            if '--test' not in sys.argv:
                detector.start()  # Overlap model warmup with scene construction.
            return run(Arm(), launcher.app, HOME, TEST, TABLE_VIEW, DT, '--test' in sys.argv,
                       MODEL, detector, '--test-grasp' in sys.argv)
        finally:
            detector.close()
    arm = Arm()
    if '--test' in sys.argv:
        return check(arm)
    from viewer import Panel
    panel = Panel(MODEL, arm.robot.body_names, arm.limits, arm.sample())
    panel.start()
    deadline = time.monotonic()
    while panel.is_alive():
        # Avoid advancing an unattended browser session indefinitely.
        if time.monotonic() - panel.activity > 15:
            time.sleep(.1)
            deadline = time.monotonic()
            continue
        if panel.target is not arm.target:
            arm.command(panel.target)
        arm.step()
        if arm.steps % 4 == 0:
            panel.state = arm.sample()
        deadline += DT
        delay = deadline - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        elif delay < -.05:
            deadline = time.monotonic()
    raise RuntimeError("Viewer exited")


if __name__ == '__main__':
    status = 0
    try:
        main()
    except KeyboardInterrupt:
        pass
    except BaseException:
        traceback.print_exc()
        status = 1
    finally:
        # Kit can hang during GPU plug-in teardown in headless mode.
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(status)
