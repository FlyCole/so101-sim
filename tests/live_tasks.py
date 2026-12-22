"""Exercise the interruptible demo on a dedicated viewer. Pass --pick for Isaac + YOLOE."""
import sys
import time

from live import post, read


def wait_for(predicate, timeout=6):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        s = read()
        if predicate(s):
            return s
        time.sleep(.025)
    raise AssertionError((s["reaction"], s["routine"], s["queued"]))


def status(name, timeout=6):
    return wait_for(lambda s: s["routine"] and s["routine"]["status"] == name, timeout)


def scan():
    post("run", id="scan")
    status("running")
    moving = wait_for(lambda s: s["routine"]["number"] == 2 and s["actual"][0] < -10)
    post("sound_left")
    paused = status("paused")
    assert paused["reaction"] == "sound_left"
    resumed = status("resuming")
    # The reaction should turn another 29 degrees from the interrupted pan,
    # with no intervening trip through the default viewing posture.
    assert abs(resumed["actual"][0] - moving["actual"][0] + 29) < 3, resumed["actual"]
    assert abs(resumed["actual"][1] - moving["actual"][1]) < 1.
    assert status("running")["routine"]["number"] == 2
    post("listen")
    second = status("paused")
    assert second["reaction"] == "listen"
    after = status("resuming")
    assert abs(second["actual"][0] - after["actual"][0]) < 2
    print("Scan pan before, after sound, after listen (degrees)",
          [round(s["actual"][0], 1) for s in (moving, resumed, after)])
    end = time.monotonic() + 4
    while time.monotonic() < end:
        state = read()
        if state["routine"]["number"] != 2:
            break
        # Go from the end of the gesture straight to -29, never back to -10.
        assert state["target"][0] <= -28.95, state["target"]
        time.sleep(.025)
    assert state["routine"]["number"] == 3
    assert status("complete", 15)["routine"]["interruptions"] == 2
    print("Scan resumed twice and finished")


def pick(key, index):
    post("run", id="reset")
    status("running")
    status("complete")
    # Measured object poses are only used to grade the test.
    z = read()["props"][index][2]
    post("run", id=key)
    status("running")
    wait_for(lambda s: s["routine"]["number"] == 2)
    post("listen")
    status("paused")
    status("running")
    wait_for(lambda s: s["routine"]["detail"] == "Lift", 30)
    post("sound_right")
    queued = wait_for(lambda s: s["queued"] == "sound_right")
    assert queued["protected"]
    height = wait_for(lambda s: s["routine"]["detail"] == "Hold")["props"][index][2] - z
    assert height > .025, height
    post("stop")
    stopped = wait_for(lambda s: s["stopped"])
    time.sleep(.25)
    assert read()["target"] == stopped["target"]
    assert not read()["queued"]
    post("resume")
    status("running")
    post("sound_left")
    wait_for(lambda s: s["queued"] == "sound_left")
    released = wait_for(lambda s: s["reaction"] == "sound_left")
    assert not released["protected"]
    assert abs(released["props"][index][2] - z) < .015
    status("complete", 12)
    print(f"{key} lifted {height*1000:.1f} mm, released, reacted and returned home")


if __name__ == "__main__":
    assert read()["reaction"] == "idle", "Use a dedicated idle simulator"
    scan()
    if "--pick" in sys.argv:
        pick("cup", 0)
        pick("can", 2)
