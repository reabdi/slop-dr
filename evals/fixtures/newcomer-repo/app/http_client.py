"""The one place the service makes HTTP calls, so every call has a timeout."""
import json
import urllib.request

TIMEOUT_SECONDS = 5


def get(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=TIMEOUT_SECONDS) as response:
        return json.loads(response.read())
