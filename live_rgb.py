"""Local D455 color -> MediaPipe -> EdBot loopback simulator. No frame storage."""
import argparse
from collections import Counter
from contextlib import suppress
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import signal
import time

import cv2
import mediapipe as mp
import numpy as np

TITLE = "EdBot   |   RealSense D455 RGB   +   SO-101 simulation"
ADDRESS = "/frame?yaw=-57&pitch=18&zoom=1.23"


def request(port, path, data=None):
    conn = HTTPConnection("127.0.0.1", port, timeout=1)
    try:
        if data is None:
            conn.request("GET", path)
        else:
            conn.request("POST", path, json.dumps(data), {"Content-Type": "application/json"})
        response = conn.getresponse()
        if response.status != 200:
            raise RuntimeError(f"Simulator {path} returned {response.status}")
        return response.read(), response.getheader("X-Arm")
    finally:
        conn.close()


def camera():
    # D455 index 0 is the color stream on this Linux UVC device.
    devices = list(Path("/dev/v4l/by-id").glob("*455*video-index0"))
    if len(devices) != 1:
        raise RuntimeError("Expected exactly one D455 color device")
    cap = cv2.VideoCapture(str(devices[0].resolve()), cv2.CAP_V4L2)
    if not cap.isOpened():
        raise RuntimeError("Cannot open D455 color stream")
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
    cap.set(cv2.CAP_PROP_FPS, 30)
    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
    return cap


def track(frame, faces, hands):
    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    rgb.flags.writeable = False
    detected = faces.process(rgb).detections or []
    palms = hands.process(rgb).multi_hand_landmarks or []
    h, w = frame.shape[:2]
    targets = {}
    if detected:
        boxes = [d.location_data.relative_bounding_box for d in detected]
        b = max(boxes, key=lambda box: box.width * box.height)
        x, y = b.xmin, b.ymin
        targets["face"] = (x + b.width / 2, y + b.height / 2)
        cv2.rectangle(frame, (int(x*w), int(y*h)), (int((x+b.width)*w), int((y+b.height)*h)), (115, 222, 91), 2)
    if palms:
        hand = palms[0]
        mp.solutions.drawing_utils.draw_landmarks(frame, hand, mp.solutions.hands.HAND_CONNECTIONS)
        points = np.array([(p.x, p.y) for p in hand.landmark])
        # Follow the palm so both open hands and pointed fingers are easy to use.
        targets["point"] = points[[0, 5, 9, 13, 17]].mean(axis=0)
    return targets


def label(frame, text, x, y, color=(241, 244, 246)):
    cv2.putText(frame, text, (x, y), cv2.FONT_HERSHEY_SIMPLEX, .56, color, 1, cv2.LINE_AA)


def run(args):
    def post(event, **values):
        request(args.port, "/event", dict(event=event, **values))

    state = json.loads(request(args.port, "/state")[0])
    if state.get("engine") != "URDF preview":
        raise RuntimeError("Start the local EdBot preview first")
    cap = camera()
    counts = Counter()
    ranges = {}
    last_seen = {}
    smooth = {}
    start = last_report = time.monotonic()
    last_render = 0.
    paused = False
    canvas = np.full((580, 1280, 3), (43, 37, 32), np.uint8)
    try:
        cv2.namedWindow(TITLE, cv2.WINDOW_NORMAL)
        cv2.resizeWindow(TITLE, 1152, 522)
        with mp.solutions.face_detection.FaceDetection(0, .5) as faces, \
                mp.solutions.hands.Hands(max_num_hands=1, model_complexity=0,
                                         min_detection_confidence=.55, min_tracking_confidence=.5) as hands:
            while time.monotonic() - start < args.seconds:
                ok, image = cap.read()
                if not ok:
                    raise RuntimeError("Lost camera signal")
                image = cv2.flip(image, 1)
                targets = track(image, faces, hands)
                now = time.monotonic()
                counts["frames"] += 1
                blocked = paused or state["stopped"] or state["task"] or state["demo"]
                for key in ("face", "point"):
                    if key in targets:
                        counts[key] += 1
                    if blocked or key not in targets:
                        if key in last_seen and (blocked or now-last_seen[key] > (.35 if key == "face" else .18)):
                            if not state["demo"]:
                                post("quiet" if key == "face" else "lost")
                            del last_seen[key], smooth[key]
                        continue
                    target = np.clip(targets[key], 0, 1)
                    xy = smooth[key] = .45 * target + .55 * smooth.get(key, target)
                    if key == "face" and (key not in last_seen or state["reaction"] == "idle"):
                        # Visual attention uses the listening pose without opening a microphone.
                        post("speaking")
                    post(key, x=float(xy[0]), y=float(xy[1]))
                    last_seen[key] = now
                    cv2.circle(image, tuple((xy * image.shape[1::-1]).astype(int)), 8, (0, 184, 255), -1)
                if now-last_render >= .075:
                    jpeg, header = request(args.port, ADDRESS)
                    state = json.loads(header)
                    robot = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
                    canvas[44:524, 640:] = cv2.resize(robot, (640, 480))
                    last_render = now
                    mode = state["reaction"]
                    key = {"listening": "face", "follow_hand": "point"}.get(mode)
                    if key in targets and not blocked:
                        counts[mode] += 1
                        pan = round(state["actual"][0], 1)
                        lo, hi = ranges.get(mode, (pan, pan))
                        ranges[mode] = (min(lo, pan), max(hi, pan))
                canvas[44:524, :640] = cv2.resize(image, (640, 480))
                canvas[:44] = canvas[524:] = (43, 37, 32)
                label(canvas, "D455     /    MIRRORED RGB", 16, 29)
                label(canvas, "Face " + ("ON" if "face" in targets else "--") +
                      "      Hand " + ("ON" if "point" in targets else "--"), 380, 29, (115, 222, 91))
                label(canvas, "SO-101     /    " + ("INPUT PAUSED" if paused else mode.upper()), 656, 29)
                label(canvas, "Pan %+.1f    Flex %+.1f" % (state["actual"][0], state["actual"][3]), 1040, 29)
                label(canvas, "Face the camera. Hold up one hand for 0.4 s to take over. Lower it to return to face tracking.", 16, 556)
                label(canvas, "Space   pause input      Q   close camera", 879, 556, (104, 181, 255))
                cv2.imshow(TITLE, canvas)
                key = cv2.waitKey(1) & 255
                if key in (27, ord("q"), ord("Q")) or cv2.getWindowProperty(TITLE, cv2.WND_PROP_VISIBLE) < 1:
                    break
                if key == 32:
                    paused = not paused
                if now - last_report >= 5:
                    print(f"{now-start:.1f}s", dict(counts), "sim pan ranges", ranges, flush=True)
                    last_report = now
    finally:
        cap.release()
        cv2.destroyAllWindows()
        if not state["demo"]:
            for name, event in [("point", "lost"), ("face", "quiet")]:
                if name in last_seen:
                    with suppress(Exception):
                        post(event)
        print("Finished", dict(counts), "sim pan ranges", ranges, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=int(os.getenv("SO101_PORT", "8116")))
    parser.add_argument("--seconds", type=int, default=300)
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    run(parser.parse_args())
