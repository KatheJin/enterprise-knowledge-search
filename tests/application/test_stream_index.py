from dataclasses import replace

import pytest

from eks.authorization import AccessDenied
from eks.passages import LimitReached
from eks.stream_index import InvalidIndex, StreamIndex
from experiments.workbench.stream_capacity import Encoder, Material, build, reference


@pytest.mark.parametrize("batch", [1, 2, 4, 8])
@pytest.mark.parametrize("dim", [7, 64, 384])
def test_verified_prefix_and_reference(tmp_path, batch, dim):
    src = Material(19)
    enc = Encoder(dim)
    store = build(tmp_path, "one", src, enc)
    q = enc.vector("query")

    def cut(_):
        raise InterruptedError

    with pytest.raises(InterruptedError):
        store.build(batch, on_checkpoint=cut)
    with pytest.raises(InvalidIndex):
        store.search(q, 10)
    assert build(tmp_path, "one", src, enc).build(batch)["prefix"] == batch
    assert store.build()["prefix"] == enc.items == 19 and enc.largest == batch
    assert [p for _, p in store.search(q, 10)] == [p for _, p in reference(src, enc, q, 10)]
    src.denied = {f"{i:06}" for i in range(18)}
    assert len(store.search(q, 10)) == 1
    with pytest.raises(AccessDenied):
        StreamIndex(tmp_path, store.recipe, src, enc, lambda: 8)


@pytest.mark.parametrize("bad", [[], [1], [0, 0], [float("inf"), 1], [float("nan"), 0]])
def test_numerics(tmp_path, bad):
    src = Material(5)
    enc = Encoder(2)
    store = build(tmp_path, "ties", src, enc)
    enc.vector = lambda text: [1, 1e-4 if text.endswith("4 · a") else 0]
    store.build()
    assert [p.document for _, p in store.search([1, 0], 5)] == [f"{i:06}" for i in range(5)]
    with pytest.raises(InvalidIndex):
        store.search(bad, 1)
    enc.vector = lambda _: bad
    with pytest.raises(InvalidIndex):
        build(tmp_path, "bad", src, enc).build()


@pytest.mark.parametrize(
    "fault", ["revoked", "model", "source", "order", "short", "corrupt", "permutation"]
)
def test_fence(tmp_path, fault):
    src = Material(15)
    enc = Encoder(8)
    store = build(tmp_path, "a", src, enc)
    real = enc.encode

    def unsafe(rows):
        result = real(rows)
        if fault == "revoked":
            src.denied.add("000000")
        if fault == "model":
            enc.model = "b" * 64
        if fault == "source":
            src.snapshot = "edited"
        if fault == "order":
            return result[::-1]
        return result[:-1] if fault == "short" else result

    enc.encode = unsafe
    if fault == "permutation":
        pos = list(src.positions())
        src.positions = lambda: iter(pos[::-1])
    if fault == "corrupt":
        store.build()
        (store.path / "0.batch").write_bytes(b"{}")
        with pytest.raises(InvalidIndex):
            store.search([1] * 8, 5)
    else:
        with pytest.raises((InvalidIndex, AccessDenied)):
            store.build()
        assert not list(store.path.iterdir())


def test_shrink_and_stop(tmp_path):
    src = Material(15)
    enc = Encoder(8)
    limit = [8]

    def reserve():
        if not limit[0]:
            raise LimitReached()
        return limit[0]

    store = build(tmp_path, "a", src, enc, reserve)

    def tick(n):
        limit[0] = 1 if n == 8 else 0

    with pytest.raises(LimitReached):
        store.build(on_checkpoint=tick)
    assert enc.items == 9
    limit[0] = 8
    with pytest.raises(LimitReached):
        store.build()
    assert build(tmp_path, "a", src, enc).build()["prefix"] == 9
    wrong = replace(store.recipe, splitter="different")
    with pytest.raises(InvalidIndex):
        StreamIndex(tmp_path, wrong, src, enc, reserve, enabled=True).build(reuse=store)
