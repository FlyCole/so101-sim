"""Private stdin channel to one YOLOE worker, independent of Kit libraries."""
from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import time

from PIL import Image


class DetectorClient:
    def __init__(self, python, env):
        self.python = python
        self.env = dict(env, OMP_NUM_THREADS='2', MKL_NUM_THREADS='2')
        self.directory = Path(os.environ['SO101_RUN']).resolve() / 'picks'
        self.directory.mkdir(exist_ok=True)
        self.worker = None
        self.pending = None

    def start(self):
        if self.worker is not None and self.worker.poll() is None:
            return
        script = Path(__file__).with_name('vision_worker.py')
        with (self.directory / 'worker.log').open('a') as log:
            self.worker = subprocess.Popen(
                [self.python, '-Bu', str(script)], env=self.env, stdin=subprocess.PIPE,
                text=True, stdout=log, stderr=subprocess.STDOUT)

    def submit(self, rgb, prompt, conf):
        self.start()
        self.started = time.monotonic()
        run = self.directory / datetime.now().strftime('%Y%m%d-%H%M%S-%f')
        run.mkdir()
        Image.fromarray(rgb).save(run / 'wrist.png', compress_level=1)
        message = json.dumps(dict(run=str(run), prompt=prompt, conf=conf))
        self.worker.stdin.write(message + '\n')
        self.worker.stdin.flush()
        self.pending = run

    def poll(self):
        run = self.pending
        if (run / 'done').exists():
            self.pending = None
            return run / 'result'
        if (run / 'error').exists():
            print((run / 'error').read_text()[-1200:])
            raise RuntimeError('Detection failed. See simulator log.')
        if self.worker.poll() is not None:
            raise RuntimeError('YOLOE exited. See picks/worker.log.')
        if time.monotonic() - self.started > 60:
            self.close()
            raise RuntimeError('YOLOE timed out. Retry to restart.')
        return None

    def cancel(self):
        # Detach the current request. A completed result from its directory
        # cannot satisfy a subsequent request, even for an identical prompt.
        self.pending = None

    def close(self):
        self.cancel()
        if self.worker is not None:
            self.worker.stdin.close()
            if self.worker.poll() is None:
                self.worker.terminate()
                try:
                    self.worker.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    self.worker.kill()
                    self.worker.wait()
            self.worker = None
