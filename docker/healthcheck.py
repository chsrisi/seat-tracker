"""Container healthcheck: GET /healthz on the local server.

Sends the first DJANGO_ALLOWED_HOSTS entry as Host, so it passes Django's host
check without having to allow "localhost" in production.
"""

import os
import sys
import urllib.request

host = (os.environ.get("DJANGO_ALLOWED_HOSTS", "") or "localhost").split(",")[0].strip()
host = host.lstrip(".") or "localhost"  # ".example.com" wildcard -> example.com

req = urllib.request.Request("http://127.0.0.1:8000/healthz", headers={"Host": host})
try:
    with urllib.request.urlopen(req, timeout=4) as resp:
        sys.exit(0 if resp.status == 200 else 1)
except Exception as exc:
    print(f"healthcheck failed: {exc}", file=sys.stderr)
    sys.exit(1)
