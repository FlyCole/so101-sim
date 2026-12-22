"""Exercise a dedicated running EdBot simulator. Changes its state."""
import json
import os
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

base = "http://127.0.0.1:" + os.getenv("SO101_PORT", "8101")


def read():
    with urlopen(base + "/state", timeout=3) as response:
        return json.load(response)


def post(name, **fields):
    body = json.dumps(dict(event=name, **fields)).encode()
    request = Request(base + "/event", body, {"Content-Type": "application/json"})
    with urlopen(request, timeout=3) as response:
        assert json.load(response)["ok"]


def expect(name):
    until = time.monotonic() + 2
    while time.monotonic() < until:
        state = read()
        if state["reaction"] == name:
            print(state["step"], name)
            return state
        time.sleep(.02)
    raise AssertionError((state["reaction"], name))


if __name__ == "__main__":
    assert read()["reaction"] == "idle", "Run on an idle, dedicated test instance"
    try:
        post("point", x=1.1, y=.5)
    except HTTPError as e:
        assert e.code == 400
    else:
        raise AssertionError("Invalid point accepted")
    post("demo")
    expect("wake")
    post("speaking")
    expect("listening")
    for _ in range(13):
        post("face", x=.15, y=.2)
        time.sleep(.05)
    assert read()["actual"][0] < -15
    for _ in range(21):
        post("point", x=.85, y=.8)
        time.sleep(.06)
    assert expect("follow_hand")["actual"][0] > 15
    expect("listening")
    post("quiet")
    post("task_start")
    expect("task")
    post("happy")
    time.sleep(.12)
    expect("task")
    post("stop")
    locked = expect("stopped")["target"]
    post("task_end")
    post("demo")
    time.sleep(.2)
    assert expect("stopped")["target"] == locked
    post("resume")
    expect("idle")
