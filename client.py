"""Small Python client for the running native Isaac demo. No Isaac imports."""
import json
import os
from urllib.error import HTTPError
from urllib.request import Request, urlopen


def _post(endpoint, prompt, conf):
    port = int(os.getenv('SO101_API_PORT', '8102'))
    req = Request(f'http://127.0.0.1:{port}/{endpoint}',
                  data=json.dumps(dict(prompt=prompt, conf=conf)).encode(),
                  headers={'Content-Type': 'application/json'})
    try:
        with urlopen(req, timeout=85) as response:
            return json.load(response)
    except HTTPError as error:
        raise RuntimeError(f'{endpoint} failed ({error.code}): {json.load(error)["error"]}') from error


def detect(prompt, conf=.18):
    """Return boxes, scores and base64 PNG masks from the current wrist view."""
    return _post('detect', prompt, conf)


def grasp(prompt, conf=.18):
    """Look down, detect a fresh target, pinch and lift. Blocks until completion."""
    return _post('grasp', prompt, conf)
