import pytest
from cloudflare_worker.testing import Recorder, mock_runtime


@pytest.fixture
def recorder() -> Recorder:
    return mock_runtime(stack="staging")
