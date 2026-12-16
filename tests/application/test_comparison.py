import pytest
from sqlalchemy.exc import SQLAlchemyError

from eks import __main__ as cli
from eks import startup
from eks.database import EXPECTED_REVISION
from tools import bm25_evaluation as evaluation
from tools import regression


def test_pinned_groups_reject_split_or_test_contamination(monkeypatch):
    groups = {
        "development": list(range(643)),
        "validation": list(range(643, 807)),
        "collision": [807, 808],
    }
    labels = dict.fromkeys(range(809))
    reserved = dict.fromkeys(range(900, 1200))
    monkeypatch.setattr(evaluation, "split", lambda *_: (groups, regression.SPLIT))
    evaluation.pinned_groups({}, labels, reserved)
    groups["development"][0] = 900
    with pytest.raises(RuntimeError):
        evaluation.pinned_groups({}, labels, reserved)
    monkeypatch.setattr(evaluation, "split", lambda *_: (groups, "unexpected"))
    with pytest.raises(RuntimeError):
        evaluation.pinned_groups({}, labels, reserved)


def test_comparison_requires_matching_publication():
    class Index:
        def status(self):
            return [row]

    row = dict(active=True, state="ready", fresh=True, documents=5183, digest=regression.SNAPSHOT)
    assert evaluation.serving(Index()) is row
    for key, value in dict(
        active=False, state="building", fresh=False, documents=5182, digest="other"
    ).items():
        old = row[key]
        row[key] = value
        with pytest.raises(RuntimeError):
            evaluation.serving(Index())
        row[key] = old


def test_status_does_not_bind_or_disclose(monkeypatch, capsys):
    from eks.settings import Settings

    monkeypatch.setattr(
        cli,
        "Settings",
        lambda: Settings(_env_file=None, environment="test", db_port=5433, api_port=8001),
    )
    monkeypatch.setattr(cli, "serve", lambda *a, **k: pytest.fail("status must not bind"))
    monkeypatch.setattr(startup, "ready", lambda _: None)
    assert cli.main(["--status"]) == 0
    assert EXPECTED_REVISION in capsys.readouterr().out

    def offline(_):
        raise SQLAlchemyError("sensitive-canary")

    monkeypatch.setattr(startup, "ready", offline)
    assert cli.main(["--status"]) == 1
    err = capsys.readouterr().err
    assert "PostgreSQL" in err and "sensitive-canary" not in err
