"""Loopback-only controls. The render thread owns the EGL context."""
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import time
from pathlib import Path
from threading import Thread, Lock
from urllib.parse import urlsplit, parse_qs

from display import Display
import wrist


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, body, mime='application/json', state=None):
        self.send_response(200)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(body)))
        if state:
            self.send_header('X-Arm', json.dumps(state))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (ConnectionResetError, BrokenPipeError):
            pass

    def local(self):
        host = f'127.0.0.1:{self.server.server_port}'
        if self.headers.get('Host') != host or self.headers.get('Origin', 'http://' + host) != 'http://' + host:
            self.send_error(403)
            return False
        return True

    def do_GET(self):
        if not self.local():
            return
        panel = self.server.panel
        url = urlsplit(self.path)
        panel.activity = time.monotonic()
        state = panel.state
        if url.path == '/':
            page = "reactions.html" if panel.engine else "index.html"
            self.reply(Path(__file__).with_name(page).read_bytes(), "text/html; charset=utf-8")
        elif url.path == '/state':
            self.reply(json.dumps(dict(state, limits=panel.limits, engine=panel.engine)).encode())
        elif url.path == '/wrist.jpg':
            image = panel.pool.submit(panel.display.draw, state, 'wrist').result()
            pose = wrist.world_from_camera(state['poses'][panel.display.gripper])
            self.reply(image, 'image/jpeg', dict(state, world_from_camera=pose.tolist()))
        elif url.path == '/frame':
            try:
                query = parse_qs(url.query)
                camera = tuple(float(query[k][0]) for k in ('yaw', 'pitch', 'zoom'))
                if not (abs(camera[0]) <= 360 and 5 <= camera[1] <= 89 and .5 <= camera[2] <= 2.5):
                    raise ValueError
            except (ValueError, KeyError):
                return self.send_error(400)
            image = panel.pool.submit(panel.display.draw, state, camera).result()
            self.reply(image, "image/jpeg", {k: v for k, v in state.items() if k != 'poses'})
        else:
            self.send_error(404)

    def do_POST(self):
        if not self.local():
            return
        panel = self.server.panel
        endpoint = '/event' if panel.engine else '/target'
        if self.path != endpoint or self.headers.get('Content-Type') != 'application/json':
            return self.send_error(400)
        try:
            length = int(self.headers.get('Content-Length', 0))
            if not 0 < length <= 512:
                raise ValueError
            values = json.loads(self.rfile.read(length))
            if panel.engine:
                from edbot.tasks import validate_command
                validate_command(values, panel.state["instructions"])
                with panel.lock:
                    if values["event"] == "stop":
                        panel.events[:] = [e for e in panel.events if e["event"] in ("task_start", "task_end")]
                    elif len(panel.events) >= 64:
                        return self.send_error(429)
                    panel.events.append(values)
                    panel.activity = time.monotonic()
                return self.reply(b'{"ok":true}')
            if not isinstance(values, list) or len(values) != 6:
                raise ValueError
            for x, (lo, hi) in zip(values, panel.limits):
                if type(x) not in (float, int) or not lo <= x <= hi:
                    raise ValueError
        except (ValueError, UnicodeError):
            return self.send_error(400)
        panel.activity = time.monotonic()
        panel.target = values
        self.reply(b'{"ok":true}')


class Panel(Thread):
    def __init__(self, model, names, limits, state, engine=None):
        super().__init__(daemon=True)
        self.engine = engine
        self.lock = Lock()
        self.events = []
        self.activity = time.monotonic()
        self.state, self.target, self.limits = state, state['target'], limits
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.server = ThreadingHTTPServer(('127.0.0.1', int(os.getenv("SO101_PORT", 8101))), Handler)
        self.server.panel = self
        self.display = self.pool.submit(Display, model, names).result()

    def drain(self):
        with self.lock:
            events, self.events = self.events, []
            return events

    def run(self):
        print(f'SO101 ready at http://127.0.0.1:{self.server.server_port}/')
        self.server.serve_forever()
