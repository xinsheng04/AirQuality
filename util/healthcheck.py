"""Verify the local service after installation or update."""

import json
import time
from urllib.request import urlopen

from util.settings import PUBLIC_SETTINGS, SERVER, TELEMETRY


def fetch(path):
    # Fetch and decode one dashboard endpoint.
    with urlopen(f"http://127.0.0.1:{SERVER['http_port']}/{path}", timeout=2) as response:
        return json.load(response)


def check():
    # Poll until the service exposes matching API and settings responses.
    for _ in range(15):
        try:
            data = fetch("api")
            if ("rows" in data and data.get("protocol") == TELEMETRY["protocol"]
                    and fetch("constants.json") == PUBLIC_SETTINGS):
                print(f"Dashboard ready on port {SERVER['http_port']}. Readings: {len(data['rows'])}")
                return
        except (OSError, ValueError):
            pass
        time.sleep(1)
    raise SystemExit("Could not verify the dashboard and its settings.")


if __name__ == "__main__":
    check()
