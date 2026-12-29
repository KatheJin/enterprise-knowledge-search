"""The qualification boundary uses generated text and injected services exclusively."""

import json
from concurrent.futures import CancelledError
from time import monotonic
from uuid import uuid4

import pytest

from eks import local_models
from eks.grounded import Changed, GroundedSearch
from eks.passages import DENSE, Document, ModelUnavailable, Offline, Projection
from eks.web import PassageQuery
from experiments.workbench import matrix
from experiments.workbench.matrix import Fixture, accepted, measure


@pytest.mark.parametrize("fault", ["missing", "duplicate", "cross"])
def test_wrong_release_is_incomplete(monkeypatch, fault):
    cls, cases, langs = matrix.SUITES["field"]
    if fault == "missing":
        cases = cases[:-1]
    elif fault == "duplicate":
        cases = cases[:-1] + cases[:1]
    else:
        cls = matrix.Orchard
    monkeypatch.setitem(matrix.SUITES, "field", (cls, cases, langs))
    row = measure("tfidf", "search", Fixture())
    assert row["status"] == "INCOMPLETE" and row["total"]["invalid"] == 1


def test_same_two_suites_and_additional_intents():
    for mode in ("extract", "first", "verbatim", "abstain"):
        result = measure("tfidf", mode, Fixture(mode))
        assert result["status"] == "COMPLETE"
        summary = result["total"]
        assert (summary["n"], summary["positive"], summary["negative"]) == (108, 77, 31)
        assert summary["facts"] == sum(result["groups"][k]["facts"] for k in ("field", "orchard"))
        assert summary["correct"] == 31 and summary["claims"] == summary["exact"]
        assert summary["missed"] + summary["wrong"] + summary["facts"] == 77
    extra = measure("tfidf", "extract", Fixture(), extra=True)
    assert extra["status"] == "COMPLETE" and extra["total"]["n"] == 12
    assert len([key for key in extra["groups"] if key.startswith("intent/")]) == 7


def test_explicit_qualification_with_injected_service(capfd):
    provider = Fixture()
    pins = {m: provider.identity(m, 1)[1] for m in (provider.chat, provider.embedding)}
    checks = []
    result = accepted(provider, pins, lambda p: checks.append(p == pins))
    assert result["status"] == "COMPLETE" and result["total"]["n"] == 108
    assert all(checks) and len(checks) > 108 and 0 < provider.calls["max_batch"] <= 8
    with capfd.disabled():
        print("Injected two-suite qualification", result["total"], dict(provider.calls))


@pytest.mark.parametrize("fault", ["timeout", "cancel", "invalid", "drift"])
def test_fault_cannot_count_as_abstention(fault):
    class Fault(Fixture):
        def generate(self, *args):
            if fault == "timeout":
                raise TimeoutError
            if fault == "cancel":
                raise CancelledError
            if fault == "drift":
                self.chat = "changed"
            return super().generate(*args)

    provider = Fault("invalid" if fault == "invalid" else "verbatim")
    result = measure("tfidf", "generate", provider)
    assert result["status"] == "INCOMPLETE"
    assert result["total"]["correct"] == 0
    assert result["total"][fault if fault in ("timeout", "cancel") else "invalid"] == 1


def test_default_operator_gate_closed(monkeypatch):
    monkeypatch.delenv("EKS_RUN_APPROVAL", raising=False)
    with pytest.raises(ValueError):
        matrix.operator_gate({})


@pytest.mark.parametrize("bad", [[], [[1], [2]], [[0]], [[float("inf")]], [[float("nan")]], ["x"]])
def test_production_embed_adapter_with_invalid_response(monkeypatch, bad):
    service = local_models.Models(embedding="all-minilm:latest")
    monkeypatch.setattr(
        local_models, "local_call", lambda *args: dict(model=service.embedding, embeddings=bad)
    )
    source = matrix.Orchard()
    from eks.passages import passages

    with pytest.raises(ModelUnavailable):
        Projection.build(
            passages(source.docs)[:1], lambda values: service.embed(values, monotonic() + 1)
        )


@pytest.mark.parametrize(
    "fault", ["timeout", "wrong", "truncated", "status", "tools", "json", "empty"]
)
def test_production_chat_response(monkeypatch, fault):
    service = local_models.Models(chat="llama3.2:1b")

    def call(*args):
        if fault == "timeout":
            raise Offline
        msg = dict(role="assistant", content=json.dumps({"claims": []}))
        reply = dict(model=service.chat, message=msg, done=True, done_reason="stop")
        if fault == "wrong":
            reply["model"] = "unexpected"
        if fault == "truncated":
            reply["done_reason"] = "length"
        if fault == "status":
            reply["done"] = False
        if fault == "tools":
            msg["tool_calls"] = [{}]
        if fault == "json":
            msg["content"] = '{"claims":[],"claims":[]}'
        if fault == "empty":
            reply.clear()
        return reply

    monkeypatch.setattr(local_models, "local_call", call)
    with pytest.raises(ModelUnavailable):
        service.generate("generated", ["generated"], monotonic() + 5)


def test_cross_scope_cache_and_mid_batch_revocation():
    provider = Fixture()
    src = matrix.Orchard()
    src.docs = [Document(uuid4(), uuid4(), "sample", "generated text") for _ in range(17)]
    engine = GroundedSearch(provider)
    req = PassageQuery(corpus=src.scope[2], query="generated", profile=DENSE)

    def search():
        return engine.run(src, req, mode="search", verify_session=lambda: None)

    search()
    assert provider.calls["embedding"] == 4
    search()
    assert provider.calls["embedding"] == 5
    src.scope = (uuid4(), *src.scope[1:])
    search()
    assert provider.calls["embedding"] == 9
    src.scope = (uuid4(), *src.scope[1:])
    previous = provider.embed

    def revoke(*args):
        data = previous(*args)
        src.docs.pop()
        return data

    provider.embed = revoke
    with pytest.raises(Changed):
        search()
    assert engine.cached is None and provider.calls["embedding"] == 10


def test_transport_timeout_closes_and_never_counts_as_refusal(monkeypatch):
    from eks.passages import ModelTimeout

    closed = []

    class Delayed:
        def __init__(self, *args, **kwargs):
            pass

        def request(self, *args, **kwargs):
            raise TimeoutError

        def close(self):
            closed.append(True)

    monkeypatch.setattr(local_models.http.client, "HTTPConnection", Delayed)
    with pytest.raises(ModelTimeout):
        local_models.local_call("/api/tags", None, monotonic() + 5)
    assert closed == [True]

    class Slow(Fixture):
        def generate(self, *args):
            raise ModelTimeout

    result = measure("tfidf", "generate", Slow())
    assert result["status"] == "INCOMPLETE" and result["total"]["timeout"] == 1
    assert result["total"]["correct"] == 0


def test_explanation_and_identity_signals_are_request_local():
    src = matrix.Orchard()
    src.docs = [Document(uuid4(), uuid4(), "sample", "The pump weighs 8 kg.")]
    provider = Fixture()
    engine = GroundedSearch(provider)

    def run(question, mode, profile):
        return engine.run(
            src,
            PassageQuery(corpus=src.scope[2], query=question, profile=profile),
            mode=mode,
            verify_session=lambda: None,
        )

    result = run("What color is the pump?", "extract", matrix.SPARSE)
    assert result["status"] == "insufficient" and result["reason"] == "attribute_term_missing"
    assert not result["checked_embedding"] and not result["checked_generator"]
    assert not provider.calls
    result = run("pump", "ask", DENSE)
    assert result["checked_embedding"] and result["checked_generator"]
    result = run("missing", "ask", matrix.SPARSE)
    assert not result["checked_embedding"] and not result["checked_generator"]
