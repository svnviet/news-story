"""Record one comparison through the running engine: ``python -m learning.compare``."""

import json
import os
import urllib.request


def main():
    request = urllib.request.Request(
        os.environ.get("LEARNING_URL", "http://127.0.0.1:8020") + "/api/comparison", method="POST",
        headers={"X-Learning-Key": os.environ["LEARNING_API_KEY"]})
    with urllib.request.urlopen(request, timeout=900) as response:
        print("compared", json.load(response)["clusters"], "clusters")


if __name__ == "__main__":
    main()
