"""Check the fal key and the candidate model ids without spending anything.

An empty body is rejected by validation before a job is queued, so a 4xx here
proves the credential and the endpoint exist at zero cost. The key is never
printed.
"""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools import falclient  # noqa: E402

QUEUE = falclient.QUEUE_BASE
BODY = b"{}"


def probe(url: str, key: str) -> tuple[int, str]:
    req = urllib.request.Request(url, data=BODY, method="POST")
    req.add_header("Authorization", f"Key {key}")
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, resp.read().decode(errors="replace")[:160]
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode(errors="replace")[:160]
    except urllib.error.URLError as exc:
        return 0, f"network error: {exc.reason}"


def verdict(status: int) -> str:
    if status == 401:
        return "key rejected"
    if status == 200:
        return "endpoint exists and key accepted (empty job fails validation; no generation)"
    if status in (400, 422):
        return "key ok, endpoint exists"
    if status == 404:
        return "endpoint not found"
    if status == 403:
        return "key valid but not allowed for this model"
    if status == 0:
        return "no connection"
    return "unexpected"


def main() -> int:
    try:
        key = falclient.load_key()
    except falclient.FalError as exc:
        print(f"FAIL  {exc}")
        return 2

    print(f"key loaded: {len(key)} chars (value not shown)")
    registry = falclient.registry()
    bad = 0
    for slot, entry in sorted(registry.items()):
        if slot.startswith("_"):
            continue
        model = entry["model"]
        status, message = probe(f"{QUEUE}/{model}", key)
        note = verdict(status)
        print(f"{status:>3}  {slot:<12} {model}  -> {note}")
        if status == 401:
            bad += 1
            break
        if status not in (200, 400, 422):
            bad += 1
    print("OK" if bad == 0 else f"{bad} problem(s)")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())