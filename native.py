"""Omniverse Kit controls for the live SO-101 articulation."""
import os
import time
import omni.ui as ui


def run(arm, app, home, reach, dt, test):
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

    def reset():
        queue.clear()
        apply(home)

    def hold():
        queue.clear()
        apply([max(lo, min(hi, q)) for (lo, hi), q in zip(arm.limits, arm.sample()['actual'])])

    def demo():
        queue[:] = [(arm.steps + round(1.65*i/dt), q) for i, q in enumerate(poses)]

    with window.frame:
        with ui.VStack(spacing=8, height=0):
            ui.Label("   SO-101    /    PhysX    /    simulation only", height=30)
            with ui.HStack(height=30, spacing=6):
                ui.Button("Run demo", clicked_fn=demo)
                ui.Button("Home", clicked_fn=reset)
                ui.Button("Hold", clicked_fn=hold)
            ui.Label("   Joint                         Target                         Actual", height=22)
            for name, (lo, hi), x in zip(arm.robot.joint_names, arm.limits, home):
                with ui.HStack(height=30, spacing=5):
                    ui.Label("  " + name.replace("_", " ").title(), width=112)
                    slider = ui.FloatSlider(min=float(lo), max=float(hi), step=.5, format="%.1f")
                    slider.model.set_value(float(x))
                    slider.model.add_begin_edit_fn(lambda model: queue.clear())
                    sliders.append(slider.model)
                    labels.append(ui.Label("", width=65))
            ui.Label("   Arm in degrees    /    Gripper 0–100%", height=22)
    print('SO101 native controls ready')
    if test:
        demo()
    seen = set()
    while app.is_running() and window.visible:
        tick = time.monotonic()
        if queue and arm.steps >= queue[0][0]:
            apply(queue.pop(0)[1])
        values = [m.get_value_as_float() for m in sliders]
        if values != arm.target:
            arm.command(values)
        for _ in range(5):
            arm.step()
        actual = arm.sample()['actual']
        for i, label in enumerate(labels):
            label.text = f"{actual[i]:.1f}" + ("%" if i == 5 else "°")
        if test:
            if arm.steps == 915:
                from omni.kit.viewport.utility import capture_viewport_to_file, get_active_viewport
                capture = capture_viewport_to_file(get_active_viewport(), os.path.join(os.environ["SO101_RUN"], "view.png"))
            for i, pose in enumerate(poses):
                if max(abs(x-y) for x, y in zip(actual, pose)) < 2:
                    seen.add(i)
            if arm.steps * dt >= 5:
                assert len(seen) == 3, seen
                print('SO101 NATIVE PASS', arm.steps)
                return
        time.sleep(max(0., 5*dt - (time.monotonic() - tick)))
    if test:
        raise RuntimeError("Native window closed before demo completed")
