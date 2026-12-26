"""Repository test taxonomy and stable-ID collection gates."""

import os

# Tests never download images from the network.
os.environ.setdefault("SI_IMAGE_PROBE_ENABLED", "false")

from tests.tooling.test_ids import effective_test_id, infer_markers, validate_unique_ids


def pytest_collection_modifyitems(config, items):
    records = []
    for item in items:
        for marker in infer_markers(item.nodeid):
            item.add_marker(marker)
        explicit = tuple(mark.args[0] for mark in item.iter_markers(name="test_id"))
        value = effective_test_id(item.nodeid, explicit)
        item.user_properties.append(("test_id", value))
        records.append((item.nodeid, value))
    validate_unique_ids(records)
