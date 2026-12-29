"""Only the signed operator may request a separate BM25 build."""

import json
from uuid import uuid4

import pytest
from pydantic import ValidationError

from tools.workbench import Commands


def command(action, **fields):
    return Commands.validate_json(
        json.dumps(dict(nonce=str(uuid4()), issued=1, corpus=str(uuid4()), action=action, **fields))
    )


def test_separate_bm25_command():
    reviewed = dict(fts_epoch=2, bm_epoch=0)
    assert command("publish_bm25", **reviewed).action == "publish_bm25"
    assert command("publish").action == "publish"
    for extra in ({"profile": "bm25-en-v1"}, {"epoch": 1}, {"generation": str(uuid4())}):
        with pytest.raises(ValidationError):
            command("publish", **extra)
        with pytest.raises(ValidationError):
            command("publish_bm25", **reviewed, **extra)
    for bad in ({"fts_epoch": True}, {"bm_epoch": -1}, {"fts_epoch": 2**53}):
        with pytest.raises(ValidationError):
            command("publish_bm25", **(reviewed | bad))


def test_detach_requires_confirmation_and_version():
    valid = dict(document=str(uuid4()), expected=str(uuid4()), confirm="unlink", guard="a" * 64)
    assert command("remove", **valid).confirm == "unlink"
    for field in valid:
        with pytest.raises(ValidationError):
            command("remove", **{k: v for k, v in valid.items() if k != field})
    for bad in ({"confirm": "delete"}, {"extra": True}, {"expected": None}):
        with pytest.raises(ValidationError):
            command("remove", **(valid | bad))
