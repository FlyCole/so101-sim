"""Segment a single SO-101 wrist RGB frame with text-prompted YOLOE."""
import argparse
from contextlib import chdir, redirect_stdout
from datetime import datetime
from io import BytesIO
import json
import os
from pathlib import Path
import sys
import time
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent
RUNTIME = ROOT / '.runtime'
MODELS = RUNTIME / 'models'


def configure():
    sys.path.insert(0, str(RUNTIME / 'yolo-deps'))
    os.environ.setdefault('YOLO_CONFIG_DIR', str(RUNTIME / 'yolo-config'))
    os.environ['YOLO_AUTOINSTALL'] = 'false'


def frame(args):
    from PIL import Image

    if args.browser:
        url = f"http://127.0.0.1:{int(os.getenv('SO101_PORT', '8101'))}/wrist.jpg"
        with urlopen(url, timeout=10) as response:
            return Image.open(BytesIO(response.read())).convert('RGB'), dict(source=url)
    if args.sample:
        path = ROOT / 'wrist-view.png'
    elif args.image:
        path = args.image.resolve()
    else:
        path = RUNTIME / 'so101-native' / 'wrist-live.png'
        if not path.is_file():
            raise SystemExit('No native wrist image yet. Start bash run.sh --native --look-down '
                             'or pass --sample, --browser or --image FILE.')
        # The simulator replaces this file atomically. Read the age and pixels
        # from the same open file even if a newer frame arrives during capture.
        with path.open('rb') as stream:
            stamp = os.fstat(stream.fileno()).st_mtime
            stale = time.time() - stamp > 5
            captured = datetime.fromtimestamp(stamp).astimezone().isoformat(timespec='seconds')
            if stale:
                message = f'Last native frame is from {captured}. Resume Play in Isaac for a new frame.'
                if not args.show:
                    raise SystemExit(message + ' Use --show to inspect this saved frame.')
                print('Showing a saved image. ' + message, file=sys.stderr)
            return Image.open(stream).convert('RGB'), dict(source=str(path), captured_at=captured,
                                                          stale_at_read=stale)
    with Image.open(path) as image:
        return image.convert('RGB'), dict(source=str(path))


def detect(image, prompts, size, conf, device):
    from ultralytics import YOLOE

    checkpoint = f'yoloe-26{size}-seg.pt'
    for name in (checkpoint, 'mobileclip2_b.ts'):
        if not (MODELS / name).is_file():
            raise SystemExit(f'Missing {name}. Run bash setup_yolo.sh first.')
    # Ultralytics resolves its MobileCLIP text encoder relative to the working directory.
    with chdir(MODELS):
        model = YOLOE(checkpoint)
        model.set_classes(prompts)
    return model.predict(image, imgsz=640, conf=conf, device=device,
                         verbose=False, retina_masks=True)[0]


def overlay(image, detections, output):
    """Keep labels inside the frame and out of neighbouring labels."""
    import cv2
    import numpy as np
    from PIL import Image

    canvas = np.array(image)
    palette = [(9, 121, 91), (33, 77, 191), (175, 40, 66), (116, 52, 166)]
    occupied = []
    for i, item in enumerate(detections):
        color = palette[i % len(palette)]
        mask = cv2.imread(str(output / item['mask']), cv2.IMREAD_GRAYSCALE)
        inside = mask > 0
        canvas[inside] = canvas[inside] * .65 + np.array(color) * .35
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        cv2.drawContours(canvas, contours, -1, color, 1, cv2.LINE_AA)
        x, y, right, bottom = map(round, item['xyxy'])
        cv2.rectangle(canvas, (x, y), (right, bottom), color, 2)
        label = f"{item['label']} {item['confidence']:.2f}"
        font = cv2.FONT_HERSHEY_SIMPLEX
        width = cv2.getTextSize(label, font, .45, 1)[0][0] + 12
        left = max(0, min(image.width - width, (x + right - width) // 2))
        for top in [y - 23, bottom + 1, y + 1]:
            if 0 <= top <= image.height - 22 and all(
                    top + 22 < a or top > a + 22 or left + width < b or left > c
                    for a, b, c in occupied):
                break
        top = max(0, min(top, image.height - 22))
        occupied.append((top, left, left + width))
        cv2.rectangle(canvas, (left, top), (left + width, top + 22), color, -1)
        cv2.putText(canvas, label, (left + 6, top + 16), font, .45, (255, 255, 255), 1, cv2.LINE_AA)
    Image.fromarray(canvas).save(output / 'overlay.png', compress_level=1)


def show(output, detections, source):
    """Compare the overlay to the combined or individual object pixels."""
    import cv2
    import numpy as np

    if sys.platform.startswith('linux') and not os.getenv('DISPLAY'):
        raise SystemExit(f'No display available. Open {output / "masked.png"} to view the result.')
    title = 'SO-101 wrist camera'
    rgb = cv2.imread(str(output / 'rgb.png'))
    annotated = cv2.imread(str(output / 'overlay.png'))
    combined = cv2.imread(str(output / 'masked.png'))
    index = 0
    cv2.namedWindow(title, cv2.WINDOW_NORMAL)
    cv2.resizeWindow(title, 1160, 460)
    while True:
        if index:
            item = detections[index - 1]
            mask = cv2.imread(str(output / item['mask']), cv2.IMREAD_GRAYSCALE)
            pixels = cv2.bitwise_and(rgb, rgb, mask=mask)
            label = f"{index}/{len(detections)}  {item['label']}  {item['confidence']:.2f}"
        else:
            pixels = combined
            label = f'All detections ({len(detections)})' if detections else 'No detections'
        view = np.hstack((annotated, pixels))
        view = cv2.copyMakeBorder(view, 44, 0, 0, 0, cv2.BORDER_CONSTANT, value=(34, 28, 24))
        for x, caption in [(14, 'YOLOE    /    Space to cycle masks    /    Esc to close'),
                           (rgb.shape[1] + 14, label)]:
            cv2.putText(view, caption, (x, 28), cv2.FONT_HERSHEY_SIMPLEX,
                        .58, (245, 245, 245), 1, cv2.LINE_AA)
        if source.get('stale_at_read'):
            view = cv2.copyMakeBorder(view, 36, 0, 0, 0, cv2.BORDER_CONSTANT, value=(17, 67, 139))
            cv2.putText(view, 'Saved frame   ' + source['captured_at'] + '    /    Camera paused or offline',
                        (14, 24), cv2.FONT_HERSHEY_SIMPLEX, .6, (255, 255, 255), 1, cv2.LINE_AA)
        cv2.imshow(title, view)
        while True:
            key = cv2.waitKey(60)
            if cv2.getWindowProperty(title, cv2.WND_PROP_VISIBLE) < 1:
                return
            if key in (27, ord('q')):
                cv2.destroyWindow(title)
                return
            if key == 32:
                index = (index + 1) % (len(detections) + 1)
                break


def save(image, result, output, metadata):
    from PIL import Image
    import numpy as np

    if len(result.boxes) and (result.masks is None or len(result.boxes) != len(result.masks)):
        raise RuntimeError('Expected one instance mask per bounding box')
    output.mkdir(parents=True, exist_ok=False)
    image.save(output / 'rgb.png', compress_level=1)
    foreground = np.zeros((image.height, image.width), dtype=bool)
    detections = []
    for i, box in enumerate(result.boxes):
        binary = result.masks.data[i].cpu().numpy() > .5
        if binary.shape != (image.height, image.width):
            raise RuntimeError('Mask dimensions differ from the RGB image')
        foreground |= binary
        name = f'mask-{i:02d}.png'
        Image.fromarray(binary.astype(np.uint8) * 255).save(output / name)
        detections.append(dict(label=result.names[int(box.cls.item())],
                               confidence=round(box.conf.item(), 4),
                               xyxy=[round(x, 2) for x in box.xyxy[0].tolist()], mask=name))
    Image.fromarray(np.where(foreground[:, :, None], np.asarray(image), 0)).save(output / 'masked.png', compress_level=1)
    overlay(image, detections, output)
    report = dict(**metadata, width=image.width, height=image.height, detections=detections)
    text = json.dumps(report, indent=2, ensure_ascii=False)
    (output / 'detections.json').write_text(text + '\n')
    print(text)
    print(f'Saved results in {output}', file=sys.stderr)
    return detections


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('prompt', nargs='?', help='One class or comma-separated classes, e.g. "mug, tomato"')
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--sample', action='store_true', help='Bundled Isaac wrist capture')
    source.add_argument('--browser', action='store_true', help='Local browser demo instead of native RTX')
    source.add_argument('--image', type=Path, help='Saved wrist image')
    parser.add_argument('--model', choices=('n', 's', 'l'), default='l')
    parser.add_argument('--conf', type=float, default=.12)
    parser.add_argument('--device', default='cpu')
    parser.add_argument('--show', action='store_true', help='Preview masks, allowing the last native frame when paused')
    parser.add_argument('--out', type=Path, help='New output directory')
    args = parser.parse_args()
    prompt = args.prompt
    if prompt is None:
        print("Object names, comma-separated > ", file=sys.stderr, end="", flush=True)
        prompt = input()
    prompts = list(dict.fromkeys(c.strip() for c in prompt.split(',') if c.strip()))
    if not prompts or not 0 < args.conf <= 1:
        parser.error('Supply at least one object name and a confidence in (0, 1].')
    configure()
    try:
        image, source = frame(args)
    except OSError as error:
        parser.error(f'Cannot read wrist image: {error}')
    with redirect_stdout(sys.stderr):
        result = detect(image, prompts, args.model, args.conf, args.device)
    output = args.out or RUNTIME / 'detections' / datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    metadata = dict(**source, prompts=prompts, model=f'yoloe-26{args.model}-seg', conf=args.conf)
    detections = save(image, result, output, metadata)
    if args.show:
        show(output, detections, source)


if __name__ == '__main__':
    main()
