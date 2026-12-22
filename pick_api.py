"""Loopback HTTP interface to the native SO-101 panel.

Handler threads exchange plain data with the simulator. Only the simulation
thread may access the controller, Kit UI, camera, or PhysX.
"""
from base64 import b64encode
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
from queue import Empty, Full, Queue
from threading import Event, Lock, Thread
import time


@dataclass
class Request:
    action: str
    prompt: str
    conf: float
    created: float = field(default_factory=time.monotonic)
    response: Queue = field(default_factory=Queue)
    expired: Event = field(default_factory=Event)


def parse_request(path, body):
    data = json.loads(body)
    if not isinstance(data, dict) or set(data) - {'prompt', 'conf'}:
        raise ValueError('Expected a JSON object with prompt and optional conf')
    prompt = data.get('prompt')
    if not isinstance(prompt, str) or not prompt.strip(', ') or len(prompt) > 256:
        raise ValueError('Supply a prompt of 1 to 256 characters')
    names = [name.strip() for name in prompt.split(',')]
    if any(not name for name in names) or len(names) > 16:
        raise ValueError('Supply 1 to 16 nonempty object names')
    if path == '/grasp' and len(names) != 1:
        raise ValueError('Grasp accepts one object name')
    conf = data.get('conf', .18)
    if type(conf) not in (float, int) or not .01 <= conf <= 1:
        raise ValueError('conf must be a number from 0.01 to 1')
    return Request('pick' if path == '/grasp' else 'detect', prompt.strip(), float(conf))


class Handler(BaseHTTPRequestHandler):
    def reply(self, code, payload):
        raw = json.dumps(payload, allow_nan=False).encode()
        try:
            self.send_response(code)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_POST(self):
        host = self.headers.get('Host', '')
        port = self.server.server_port
        if host not in (f'127.0.0.1:{port}', f'localhost:{port}') or self.headers.get(
                'Origin', 'http://' + host) != 'http://' + host:
            return self.reply(403, {'error': 'Local requests only'})
        if self.path not in ('/detect', '/grasp'):
            return self.reply(404, {'error': 'Use POST /detect or POST /grasp'})
        if self.headers.get_content_type() != 'application/json':
            return self.reply(415, {'error': 'Use application/json'})
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= 4096:
                raise ValueError('Expected 1 to 4096 bytes')
            self.connection.settimeout(5)
            req = parse_request(self.path, self.rfile.read(length))
        except (ValueError, TimeoutError, RecursionError) as exc:
            return self.reply(400, {'error': str(exc)})
        code, payload = self.server.submit(req)
        self.reply(code, payload)


class PickAPI(ThreadingHTTPServer):
    def __init__(self, port):
        super().__init__(('127.0.0.1', port), Handler)
        self.lock = Lock()
        self.pending = Queue(maxsize=1)
        self.active = None

    def start(self):
        Thread(target=self.serve_forever, daemon=True).start()
        print(f'SO101 native API http://127.0.0.1:{self.server_port}  POST /detect  POST /grasp')

    def submit(self, req):
        if not self.lock.acquire(blocking=False):
            return 409, {'error': 'Another request is running'}
        try:
            self.pending.put_nowait(req)
            try:
                code, payload = req.response.get(timeout=3)
                if code == 100:  # The physics loop accepted this command.
                    code, payload = req.response.get(timeout=75)
            except Empty:
                req.expired.set()
                return 504, {'error': 'Simulation timed out. Check Isaac Play and the arm.'}
            # Read the small binary masks off the simulation thread.
            if 'result_dir' in payload:
                for item in payload['detections']:
                    mask = Path(payload['result_dir']) / item['mask']
                    item['mask_png_base64'] = b64encode(mask.read_bytes()).decode('ascii')
            return code, payload
        except Full:
            return 409, {'error': 'Simulator has a pending request'}
        except OSError:
            return 500, {'error': 'Cannot read saved masks'}
        finally:
            self.lock.release()

    def dispatch(self, panel):
        """Called once per rendered frame, before advancing the pick controller."""
        if self.active:
            if self.active.expired.is_set():
                panel.hold()
            return
        try:
            req = self.pending.get_nowait()
        except Empty:
            return
        if req.expired.is_set() or time.monotonic() - req.created > 2.5:
            req.response.put_nowait((503, {'error': 'Simulator paused. Press Play and retry.'}))
            return
        if panel.action or panel.demo_queue or (panel.held and req.action == 'pick'):
            message = 'Release the current grasp first' if panel.held else 'Arm is busy'
            req.response.put_nowait((409, {'error': message}))
            return
        self.active = req
        req.response.put_nowait((100, {}))
        panel.prompt.set_value(req.prompt)
        panel.conf.set_value(req.conf)
        panel.on_complete = self.complete
        panel.start(req.action, req.prompt, req.conf)

    def complete(self, outcome, payload):
        req, self.active = self.active, None
        if req.expired.is_set():
            return
        code = {'ok': 200, 'cancelled': 409, 'rejected': 422, 'failed': 503}[outcome]
        req.response.put((code, dict(payload, elapsed_ms=round((time.monotonic()-req.created)*1000, 1))))


def serve():
    port = int(os.getenv('SO101_API_PORT', '8102'))
    if port:
        api = PickAPI(port)
        api.start()
        return api
