from dataclasses import replace
from uuid import uuid4

import pytest
from test_review_boundaries import run

from eks.evidence_text import review
from eks.grounded import extract
from eks.passages import Document, passages


@pytest.mark.parametrize("mode", ["ask", "extract"])
@pytest.mark.parametrize("index", range(7))
def test_paired(mode, index):
    q, ok, bad, why = [
        ("Gasket length", "Gasket length is 56 mm.", "Gasket length is 56.", "qualifier"),
        ("箱重量", "箱重量为８公斤。", "纸箱重量为８公斤。", "ambiguous"),
        ("軸の幅", "軸の幅は９センチです。", "軸の幅は９です。", "qualifier"),
        ("Desk entry", "Desk entry requires a card.", "Desk entry requires", "qualifier"),
        ("Seal price", "Seal price is £40.", "Used seal price is £40.", "ambiguous"),
        ("Bay access", "Bay access is not allowed.", "Bay access is allowed.", "conflict"),
        ("Gate date", "Gate date is 2029-02-04.", "Gate date is 2029-02-05.", "conflict"),
    ][index]
    assert run(q, [ok], [ok], mode)["claims"][0]["quote"] == ok
    both = why == "conflict"
    result = run(q, [ok + " " + bad] if both else [bad], [ok if both else bad], mode)
    assert result["reason"] == why and not result["claims"]
    assert run(q, [bad], mode="search")["hits"]


def test_version_and_condition_collision():
    p = passages([Document(uuid4(), uuid4(), "sample", "Entry requires a card.")])[0]
    assert review("entry", [p, replace(p, version=uuid4())]) == "version_changed"
    assert not extract("entry", [p, replace(p, text="Entry requires an escort.")])
    assert not extract("entry", [p, replace(p, text="Entry is not allowed.")])
    assert review("its price", [p]) == "ambiguous"
