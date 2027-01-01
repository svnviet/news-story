"""The server imports these early; a test run has imported half of them already, which hides a cycle.

Not ``api.app``: importing it connects to the database of this host."""

import subprocess
import sys
from pathlib import Path


def test_the_knowledge_bridge_imports_in_a_new_interpreter():
    done = subprocess.run([sys.executable, "-c", "import services.knowledge_bridge"], cwd=Path(__file__).parents[2],
                          capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr[-2000:]
