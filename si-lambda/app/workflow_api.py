import json
import threading
import urllib.request
from pathlib import Path

import boto3

from . import config

INTERNAL_API_KEY_HEADER = "X-Authorization"

_key_lock = threading.Lock()
_cached_key = None


def internal_api_key():
    # read once per container
    global _cached_key
    with _key_lock:
        if _cached_key is None:
            ssm = boto3.client("ssm", region_name=config.AWS_REGION)
            answer = ssm.get_parameter(Name=config.INTERNAL_API_KEY_PARAM, WithDecryption=True)
            _cached_key = answer["Parameter"]["Value"]
        return _cached_key


def _send(request):
    with urllib.request.urlopen(request, timeout=config.HTTP_TIMEOUT_SECONDS) as answer:
        return answer.read()


def _post_json(url, body):
    request = urllib.request.Request(
        url,
        data=json.dumps(body).encode(),
        method="POST",
        headers={"Content-Type": "application/json", INTERNAL_API_KEY_HEADER: internal_api_key()},
    )
    raw = _send(request)
    return json.loads(raw) if raw else {}


def upload(url, source: Path):
    # urllib would send a form Content-Type otherwise
    headers = {"Content-Type": "application/octet-stream"}
    _send(urllib.request.Request(url, data=source.read_bytes(), method="PUT", headers=headers))


def reserve_output_urls(url, names):
    files = _post_json(url, {"filePaths": names}).get("files", [])
    reserved = {entry["name"]: entry["uploadUrl"] for entry in files}
    missing = [name for name in names if name not in reserved]
    if missing:
        raise RuntimeError(f"No upload URL came back for {', '.join(missing)}")
    return reserved


def complete(callback_url, status, error=None):
    body = {"status": status}
    if error:
        body["error"] = error
    _post_json(callback_url, body)
