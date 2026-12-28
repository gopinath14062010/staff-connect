"""Single ping to keep the free Render web service awake.

Run every 5 minutes via Windows Task Scheduler (see install_keep_awake.bat).
Render free web services spin down after 15 idle minutes and take ~1 minute
to wake; a ping keeps the app instantly available for staff on phones/PCs.
"""

from __future__ import annotations

import os
import time

import requests

URL = os.environ.get("STAFF_CONNECT_URL", "https://staff-connect-bv7i.onrender.com").rstrip("/") + "/api/health"


def main() -> None:
    for attempt in range(4):
        try:
            r = requests.get(URL, timeout=90)
            if r.ok:
                print("awake", r.status_code)
                return
            print("retry", r.status_code, flush=True)
        except requests.RequestException as exc:
            print("retry", type(exc).__name__, flush=True)
        time.sleep(20)
    raise SystemExit("Could not reach Staff Connect")


if __name__ == "__main__":
    main()
