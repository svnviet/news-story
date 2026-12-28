"""The scheduled refresh: pull new clusters from story-api, update phrases, embeddings
and priorities, then grade story-api and cut a release.

    python -m kie.pipeline.refresh
"""

import logging
import subprocess
import sys
from datetime import datetime, timezone

from svn_obskit import Observability, WorkflowTracker

from ..telemetry import SERVICE

logger = logging.getLogger(__name__)

# step -> module arguments, run in this order; a failed step stops the run
STEPS = {
    "sync": ["kie.pipeline.run_sync"],
    "fill": ["kie.pipeline.build", "fill"],
    "harvest": ["kie.pipeline.build", "harvest"],
    "profile": ["kie.pipeline.build", "profile"],
    "evaluate": ["kie.pipeline.build", "evaluate", "--note", "scheduled"],
}


def run_step(arguments: list[str]) -> None:
    done = subprocess.run([sys.executable, "-m", *arguments], capture_output=True, text=True, timeout=3600)
    if done.returncode:
        # the last line names the error; earlier ones may quote article text
        raise RuntimeError(f"{arguments[0]} failed: {(done.stderr.strip().splitlines() or ['?'])[-1][:200]}")


def main():
    obs = Observability(SERVICE).initialize()
    logging.getLogger().setLevel(logging.INFO)
    try:
        worker = obs.worker("kie-refresh", worker_type="refresh", capacity=1)
        with WorkflowTracker().workflow("kie-refresh", workflow_id="kie-refresh") as run:
            with worker.job(f"kie-refresh-{datetime.now(timezone.utc):%Y%m%dT%H%M%S}", workflow_run_id=run.id):
                for name, arguments in STEPS.items():
                    with run.step(name):
                        run_step(arguments)
                        logger.info("refresh step done: %s", name)
    finally:
        obs.shutdown()


if __name__ == "__main__":
    main()
