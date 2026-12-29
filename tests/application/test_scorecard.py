from dataclasses import replace

import pytest

from experiments.workbench import scorecard as s


def test_harbor_sealed():
    src, cases, _ = s.harbor()
    assert len(cases) == len(src.docs) == 108
    for d, c in zip(src.docs, cases, strict=True):
        if c.target:
            assert d.name == c.target and all(
                f in d.body for f, _ in ((c.fact, c.page), *c.additional)
            )


def test_damaged_run_and_controls():
    key = ("additional", "tfidf", "abstain")
    rows = list(s.observe(key, s.Fixture("abstain")))
    result = s.audit(key, rows)["all"]
    assert (result["missed"], result["correct"]) == (8, 4)
    for changed in [
        rows[1:],
        rows[:-1] + rows[:1],
        rows[::-1],
        [replace(rows[0], profile="drift"), *rows[1:]],
        [replace(rows[0], verdict="invalid"), *rows[1:]],
    ]:
        with pytest.raises(ValueError):
            s.audit(key, changed)
    for error in [TimeoutError, KeyboardInterrupt, ValueError]:

        def bad(mode, e=error):
            raise e()

        assert s.measure(key, bad)["status"] == "INCOMPLETE"
