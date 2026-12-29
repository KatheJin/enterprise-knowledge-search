"""Synthetic disclosure boundary and distinct failure modes of a paired request."""

from types import SimpleNamespace
from uuid import uuid4

import pytest

from eks import compare
from eks.authorization import AccessDenied
from eks.grounded import Busy, Changed
from eks.passages import CapabilityMismatch, LowMemory
from eks.web import Comparison


class Pair:
    def __init__(self):
        self.corpus = uuid4()
        self.models = SimpleNamespace(embedding="configured")
        self.state = self.revision = 1
        self.doc, self.ver = uuid4(), uuid4()
        self.sent = []
        self.problem = None

    def stamp(self):
        if not self.revision:
            raise AccessDenied()
        return self.revision

    def describe(self, corpus):
        return SimpleNamespace(fresh=True, searchable=True, bm_state=self.state)

    def check_version(self, c, doc, v):
        if (c, doc, v) != (self.corpus, self.doc, self.ver):
            raise AccessDenied()

    def run(self, source, body, mode, verify_session):
        self.sent.append((body.query, body.top_k))
        verify_session()
        if len(self.sent) == 2 and self.problem:
            self.problem()
        return dict(
            hits=[
                dict(
                    document_id=self.doc,
                    version_id=self.ver,
                    name="same",
                    quote="text",
                    start=0,
                    end=4,
                    page=None,
                )
            ]
        )

    def execute(self, right="dense"):
        return compare.compare(
            self,
            self,
            self,
            Comparison(corpus=self.corpus, query=" example ", left="tfidf", right=right),
            self.stamp,
        )


@pytest.mark.parametrize(
    "failure,status",
    [
        (Busy, "busy"),
        (TimeoutError, "timeout"),
        (LowMemory, "model_memory"),
        (CapabilityMismatch, "model_capability"),
    ],
)
def test_partial_pair(failure, status):
    p = Pair()

    def fail():
        raise failure()

    p.problem = fail
    r = p.execute()
    assert not r["comparable"] and r["windows"][0]["hits"]
    assert r["windows"][1]["status"] == status and not r["windows"][1]["hits"]
    assert p.sent == [("example", 8)] * 2


def test_stale_unbuilt_and_disabled():
    for state in ("stale", "unbuilt"):
        p = Pair()
        p.state = state
        assert p.execute("hybrid")["windows"][1]["status"] == state
        assert len(p.sent) == 1
    p = Pair()
    p.models.embedding = ""
    assert p.execute()["windows"][1]["status"] == "model_disabled"


@pytest.mark.parametrize("change", ["revoked", "version", "scope"])
def test_no_partial_disclosure(change):
    p = Pair()

    def change_scope():
        if change == "version":
            p.ver = uuid4()
        else:
            p.revision = 0 if change == "revoked" else 2

    p.problem = change_scope
    with pytest.raises(AccessDenied if change == "revoked" else Changed):
        p.execute()
