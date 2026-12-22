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


def status(name, timeout=10):
    return wait_for(lambda s: s["routine"] and s["routine"]["status"] == name, timeout)


def tip_height(s):
    # The nominal pinch point is 83 mm along the gripper link's local -Z.
    _, _, z, _, qx, qy, _ = s["poses"][5]
    return z - .083*(1 - 2*(qx*qx + qy*qy))


def scan():
    post("run", id="scan")
    status("running")
    wait_for(lambda s: s["routine"]["number"] == 2 and s["actual"][0] < -10)
    post("listen")
    low = wait_for(lambda s: s["reaction_phase"] == "entering")
    assert low["routine"]["status"] == "paused"
    high = wait_for(lambda s: s["reaction_phase"] == "performing")
    assert high["reaction"] == "listen"
    assert tip_height(high) - tip_height(low) > .16
    assert abs(high["actual"][4]) < 2, high["actual"]
    tilted = wait_for(lambda s: s["actual"][4] > 15)
    assert tilted["reaction_phase"] == "performing"
    leaving = wait_for(lambda s: s["reaction_phase"] == "returning")
    assert 2.2 <= (leaving["step"] - high["step"])/200 <= 2.4
    back = status("running")
    assert back["routine"]["number"] == low["routine"]["number"]
    assert max(abs(a-b) for a, b in zip(back["actual"], low["actual"])) < 2
    assert abs(tip_height(back) - tip_height(low)) < .005
    print("Pinch height (mm), scan / ready / listening / scan",
          [round(tip_height(s)*1000, 1) for s in (low, high, tilted, back)])
    wait_for(lambda s: s["actual"][0] < low["actual"][0]-4)
    post("sound_left")
    status("paused")
    turned = wait_for(lambda s: s["reaction_phase"] == "performing" and s["actual"][0] < -30)
    assert tip_height(turned) > .24
    status("running")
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
