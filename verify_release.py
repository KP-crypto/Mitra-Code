import hashlib
import os
import time
from pathlib import Path
from urllib.request import urlopen

wheel, = (Path(os.environ["CI_PROJECT_DIR"]) / "dist").glob("*.whl")
version = wheel.name.split("-")[1]
import json

for attempt in range(18):
    try:
        with urlopen(f"https://pypi.org/pypi/mitracode/{version}/json", timeout=10) as response:
            files = json.load(response)["urls"]
        if all(any(f["filename"] == path.name and
                   f["digests"]["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
                   for f in files) for path in wheel.parent.iterdir()):
            print("Verified PyPI distribution hashes", version)
            break
    except OSError:
        pass
    time.sleep(5)
else:
    raise SystemExit("Could not verify published files")
