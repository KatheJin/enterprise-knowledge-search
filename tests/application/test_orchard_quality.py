"""Synthetic aggregate evidence, with real PostgreSQL profiles on the disposable runner."""

import json
import os

import pytest

from eks.file_input import LocalFile
from eks.grounded import PrivateSource
from eks.knowledge import enable, publish
from eks.library import Library
from eks.local_library import manage, private_reader
from experiments.workbench.orchard import PREVIOUS, Orchard, release
from experiments.workbench.orchard_labels import CASES
from experiments.workbench.quality import evaluate, measured, model_run


def test_fixed_labels_and_offline_evidence():
    source = Orchard()
    assert len(CASES) == 36 and len({case.query for case in CASES}) == 36
    docs = {d.name: d for d in source.docs}
    for case in CASES:
        assert bool(case.target) != bool(case.reason)
        if case.target:
            doc = docs[case.target]
            for fact, number in ((case.fact, case.page), *case.additional):
                if number:
                    page = doc.pages[number - 1]
                    assert fact in doc.body[page["start"] : page["end"]]
                else:
                    assert fact in doc.body
    report = evaluate(source, "tfidf")
    assert report["positive"] == 29 and report["negative"] == 7
    assert report["claims"] == report["exact"] > 0
    assert report["fact_sets"] > 0 and report["correct_refusals"] > 0


def test_unexpected_model_blocks_measurement():
    class Mismatch:
        embedding = "embed"
        chat = "chat"

        def identity(self, name, deadline):
            return name, "unexpected"

    with pytest.raises(ValueError):
        model_run(Mismatch(), {"embed": "pinned"}, lambda: None)


@pytest.mark.postgres
@pytest.mark.skipif(os.getenv("GITHUB_ACTIONS") != "true", reason="Fresh runner only")
def test_real_synthetic_comparison(auth, tmp_path, capfd):
    def check():
        assert auth.settings.database == "eks_test"

    check()
    kb = manage(auth.settings, tmp_path, "Generated")
    writer = enable(auth.settings, tmp_path, kb)
    reader = private_reader(tmp_path, kb)
    source = PrivateSource(Library(auth, (reader,)), kb)
    writer.put(auth, LocalFile("Plums.txt", PREVIOUS), check)
    for name, raw in release().items():
        writer.put(auth, LocalFile(name, raw), check)
    publish(auth, tmp_path, kb, check)
    publish(auth, tmp_path, kb, check, bm25=True)
    stamp = source.stamp()
    results = [measured(source, mode) for mode in ("fts", "bm25", "tfidf", "hybrid")]
    assert source.stamp() == stamp
    assert all(row["n"] == len(CASES) and row["positive"] == 29 for row in results)
    assert all(r["claims"] == r["exact"] for r in results[2:])
    with capfd.disabled():
        for r in results:
            print("Generated comparison", json.dumps(r, sort_keys=True))
