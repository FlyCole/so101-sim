"""Long-lived YOLOE process for the native demo. Each line names one fresh snapshot."""
from contextlib import chdir
from functools import lru_cache
import json
import os
from pathlib import Path
import sys
import time
import traceback

import detect


class Detector:
    def __init__(self, device):
        import torch
        from ultralytics import YOLOE
        from ultralytics.nn.text_model import build_text_model

        self.device = device
        self.active = None
        # Keep MobileCLIP on CPU. Upload only the small text embeddings.
        with chdir(detect.MODELS):
            self.model = YOLOE('yoloe-26l-seg.pt')
            self.encoder = build_text_model(self.model.model.text_model, device=torch.device('cpu'))
        self.model.to(device)
        self.embeddings = lru_cache(maxsize=16)(self.encode)

    def encode(self, prompts):
        import torch
        with torch.inference_mode():
            tokens = self.encoder.tokenize(list(prompts))
            features = self.encoder.encode_text(tokens).unsqueeze(0).to(self.device)
            return self.model.model.model[-1].get_tpe(features)

    def predict(self, image, prompts, conf):
        if prompts != self.active:
            self.model.set_classes(list(prompts), self.embeddings(prompts))
            self.active = prompts
        return self.model.predict(image, imgsz=640, conf=conf, device=self.device,
                                  verbose=False, retina_masks=True)[0].cpu()


def load(device, prompt):
    from PIL import Image
    model = Detector(device)
    model.predict(Image.new('RGB', (640, 480)), (prompt,), .25)
    print('YOLOE ready on', device)
    return model


def main():
    detect.configure()
    import torch
    from PIL import Image
    prompt = os.getenv('SO101_PROMPT', 'ceramic cup')
    device = os.getenv('SO101_YOLO_DEVICE', 'auto')
    if device == 'auto':
        device = 'cuda:0' if torch.cuda.is_available() else 'cpu'
    if device.isdecimal():
        device = 'cuda:' + device
    try:
        detector = load(device, prompt)
    except RuntimeError:
        if device == 'cpu':
            raise
        traceback.print_exc()
        print('Falling back to CPU')
        detector = load('cpu', prompt)

    for line in sys.stdin:
        request = json.loads(line)
        run = Path(request['run'])
        try:
            started = time.perf_counter()
            prompts = tuple(dict.fromkeys(c.strip() for c in request['prompt'].split(',') if c.strip()))
            image = Image.open(run / 'wrist.png').convert('RGB')
            conf = request['conf']
            result = detector.predict(image, prompts, conf)
            elapsed = time.perf_counter() - started
            metadata = dict(source=str(run / 'wrist.png'), prompts=prompts, conf=conf,
                            model='yoloe-26l-seg', device=detector.device, inference_ms=round(elapsed*1000, 1))
            detect.save(image, result, run / 'result', metadata)
            # A unique completion marker prevents cancelled requests from controlling the arm.
            (run / 'done').touch()
        except Exception:
            (run / 'error.tmp').write_text(traceback.format_exc())
            (run / 'error.tmp').replace(run / 'error')


if __name__ == '__main__':
    main()
