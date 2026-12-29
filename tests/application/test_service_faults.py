import multiprocessing

import pytest

from experiments.workbench.pulse import compare
from experiments.workbench.service_faults import FAULTS


@pytest.mark.parametrize("case,reason", FAULTS.items())
def test_service_isolated(case, reason):
    before = set(multiprocessing.active_children())
    result = compare(case)
    assert result["clean"] and result["reason"] == reason
    assert result["delivered"] == result["accepted"] == (not reason)
    assert not set(multiprocessing.active_children()) - before
