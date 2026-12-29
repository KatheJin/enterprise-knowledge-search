"""No credentials, database, model or real files."""

import json
from uuid import uuid4

import pytest
from pydantic import ValidationError

from tools.workbench import Commands


@pytest.mark.parametrize(
    "action,fields",
    [
        ("remove", dict(document=str(uuid4()), expected=str(uuid4()), confirm="unlink")),
        ("upload", dict(name="test.txt", data="QQ==")),
        ("publish_bm25", {}),
    ],
)
def test_unsigned_preconditions_fail_closed(action, fields):
    raw = json.dumps(
        dict(nonce=str(uuid4()), issued=123, corpus=str(uuid4()), action=action, **fields)
    )
    with pytest.raises(ValidationError):
        Commands.validate_json(raw)
