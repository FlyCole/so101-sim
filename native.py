"""Omniverse Kit controls for the live SO-101 articulation."""
import os
from pathlib import Path
import sys
import time
import omni.ui as ui
import numpy as np
from PIL import Image
import wrist
from picking import PickPanel
import pick_api


def run(arm, app, home, reach, table_view, dt, test, model, detector, test_grasp):
    window = ui.Window("SO-101  |  Joint control", width=370, height=380)
    window.position_x = 35
    window.position_y = 100
    sliders = []
    labels = []
    poses = [reach, [-32, -35, 35, 42, -48, 10], home]
    queue = []

    def apply(values):
        for model, x in zip(sliders, values):
            model.set_value(float(x))

    def manual():
        queue.clear()
        pick.cancel()

    def move(pose):
        manual()
        apply(pose)

    def hold():
        manual()
        apply([max(lo, min(hi, q)) for (lo, hi), q in zip(arm.limits, arm.sample()['actual'])])

    def demo():
        manual()
        queue[:] = [(arm.steps + round(1.65*i/dt), q) for i, q in enumerate(poses)]

    with window.frame:
        with ui.VStack(spacing=8, height=0):
            ui.Label("   SO-101    /    PhysX    /    simulation only", height=30)
            with ui.HStack(height=30, spacing=6):
                ui.Button("Run demo", clicked_fn=demo)
                ui.Button("Look down", clicked_fn=lambda: move(table_view))
                ui.Button("Home", clicked_fn=lambda: move(home))
                ui.Button("Hold", clicked_fn=hold)
            ui.Label("   Joint                         Target                         Actual", height=22)
            for name, (lo, hi), x in zip(arm.robot.joint_names, arm.limits, arm.target):
                with ui.HStack(height=30, spacing=5):
                    ui.Label("  " + name.replace("_", " ").title(), width=112)
                    slider = ui.FloatSlider(min=float(lo), max=float(hi), step=.5, format="%.1f")
                    slider.model.set_value(float(x))
                    slider.model.add_begin_edit_fn(lambda model: manual())
                    sliders.append(slider.model)
                    labels.append(ui.Label("", width=65))
            ui.Label("   Arm in degrees    /    Gripper 0–100%", height=22)
    provider = ui.ByteImageProvider()
    preview = ui.Window("Wrist camera  |  RGB", width=388, height=320)
    preview.position_x = 35
    preview.position_y = 490
    with preview.frame:
        ui.ImageWithProvider(provider, fill_policy=ui.IwpFillPolicy.IWP_PRESERVE_ASPECT_FIT)
    pick = PickPanel(arm, model, table_view, dt, apply, queue, detector)
    print('SO101 native controls ready')
    prompt = os.getenv('SO101_PROMPT', 'ceramic cup')
    pick.prompt.set_value(prompt)
    if test_grasp:
        import tabletop
        expected = {'ceramic cup': 'Mug', 'coca cola can': 'Can', 'ripe red tomato': 'Tomato',
                    'purple brinjal': 'Eggplant'}.get(prompt.lower())
        pick.start('pick')
        baseline = None
    elif '--detect' in sys.argv and not test:
        pick.start('detect')
        pick.wait_for('View', arm.target)
    if test:
        demo()
        queue.append((1000, table_view))
    api = None
    if not test and not test_grasp:
        try:
            api = pick_api.serve()
        except OSError as error:
            print('SO101 native API unavailable:', error)
    seen = set()
    live_image = Path(os.environ['SO101_RUN']) / 'wrist-live.png'
    last_capture = 0.
    while app.is_running() and window.visible:
        tick = time.monotonic()
        if queue and arm.steps >= queue[0][0]:
            apply(queue.pop(0)[1])
        values = [m.get_value_as_float() for m in sliders]
        if values != arm.target:
            arm.command(values)
        for _ in range(5):
            arm.step()
        state = arm.sample()
        actual = state['actual']
        if arm.steps >= 25:
            data = arm.wrist.data
            rgb = data.output['rgb'][0].cpu().numpy()
            rgba = np.empty((*rgb.shape[:2], 4), dtype=np.uint8)
            rgba[:, :, :3] = rgb
            rgba[:, :, 3] = 255
            provider.set_data_array(rgba.ravel(), list(wrist.SIZE))
            if api:
                api.dispatch(pick)
            pick.update(rgb, actual, state['poses'][pick.link])
            if test_grasp:
                # Ground truth is read by the test only, after the planner has
                # committed to an RGB-derived grasp. No poses enter the planner.
                if baseline is None and pick.action == 'moving':
                    baseline = np.array(state['props'])[:, 2]
                if pick.action is None:
                    if baseline is None:
                        raise RuntimeError(pick.status.text)
                    lift = np.array(state['props'])[:, 2] - baseline
                    print('Vertical displacement (m)', lift)
                    if expected and tabletop.PROPS[int(np.argmax(lift))].name != expected:
                        raise RuntimeError(f'Expected to lift {expected}')
                    if max(lift) < .025 or not pick.held:
                        raise RuntimeError('Grasp did not hold an object')
                    from omni.kit.viewport.utility import capture_viewport_to_file, get_active_viewport
                    capture = capture_viewport_to_file(get_active_viewport(), str(pick.result / 'lift.png'))
                    for _ in range(30):
                        arm.step()
                    print('SO101 GRASP PASS', pick.result)
                    return
            if not test and not test_grasp and tick - last_capture >= .25:
                # Publish only complete RGB frames to the separate detector process.
                tmp = live_image.with_suffix('.tmp')
                Image.fromarray(rgb).save(tmp, format='PNG', compress_level=1)
                tmp.replace(live_image)
                last_capture = tick
            if test and arm.steps in (285, 620, 915, 1240):
                frame = Image.fromarray(rgb)
                frame.save(os.path.join(os.environ['SO101_RUN'], f'wrist-{arm.steps}.png'))
                assert frame.size == wrist.SIZE and rgb.std() > 5
                # A close housing or bracket in front of the lens would block the view.
                assert (rgb.max(axis=2) < 35).mean() < .05
                predicted = wrist.world_from_camera(state['poses'][arm.robot.body_names.index(wrist.LINK)])
                observed = wrist.pose_matrix([*data.pos_w[0].tolist(), *data.quat_w_opengl[0].tolist()])
                print('WRIST', arm.steps, data.intrinsic_matrices[0], np.max(np.abs(predicted-observed)))
                np.testing.assert_allclose(observed, predicted, atol=1e-4)
        for i, label in enumerate(labels):
            label.text = f"{actual[i]:.1f}" + ("%" if i == 5 else "°")
        if test:
            if arm.steps == 915:
                from omni.kit.viewport.utility import capture_viewport_to_file, get_active_viewport
                capture = capture_viewport_to_file(get_active_viewport(), os.path.join(os.environ["SO101_RUN"], "view.png"))
            for i, pose in enumerate(poses):
                if max(abs(x-y) for x, y in zip(actual, pose)) < 2:
                    seen.add(i)
            if arm.steps == 1250:
                np.testing.assert_allclose(actual, table_view, atol=2)
                assert len(seen) == 3, seen
                print('SO101 NATIVE PASS', arm.steps)
                return
        time.sleep(max(0., 5*dt - (time.monotonic() - tick)))
    pick.cancel()
    if api:
        api.shutdown()
        api.server_close()
    if test or test_grasp:
        raise RuntimeError("Native window closed before demo completed")
