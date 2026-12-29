"""Literal context is an optional display hint, never a ranking input."""

from uuid import uuid4

import pytest
from sqlalchemy import text

from eks import bm25, evidence
from eks.authorization import AccessDenied
from eks.file_input import LocalFile
from eks.knowledge import enable, publish
from eks.library import Library
from eks.local_library import manage, private_reader
from eks.search import FTS, Request, SearchService
from tools.sample_docs import pdf


def test_literal_candidates():
    req = Request(uuid4(), "The cafe\u0301 café A + (orchard)* orchard", profile=bm25.PROFILE)
    assert evidence.candidates(req) == ["café", "orchard"]
    assert len(evidence.candidates(Request(uuid4(), " ".join(map(str, range(100)))))) == 16
    assert not evidence.candidates(Request(uuid4(), "and the", profile=bm25.PROFILE))


def test_page_requires_full_containment():
    pages = [dict(unit="page", number=i + 1, start=i * 10, end=i * 10 + 8) for i in range(2)]
    assert evidence.page_number(pages, 10, 18) == 2
    for start, end in ((8, 10), (6, 12), (12, 12), (-1, 1)):
        assert evidence.page_number(pages, start, end) is None
    assert evidence.page_number(pages[::-1], 1, 3) is None
    assert evidence.page_number([{}, {}], 1, 3) is None


@pytest.mark.postgres
@pytest.mark.parametrize("profile", [FTS, bm25.PROFILE])
def test_exact_offsets_and_authority(profile, auth, tmp_path, as_owner):
    c = manage(auth.settings, tmp_path, "Evidence")
    files = enable(auth.settings, tmp_path, c)
    a = private_reader(tmp_path, c)
    lib = Library(auth, (a,))
    prefix = "😀 cafe\u0301 " + "field " * 120
    raw = (prefix + "saffron <script>literal</script> running").encode()

    def guard():
        pass

    for name, data in (("long.txt", raw), ("two.pdf", pdf())):
        files.put(auth, LocalFile(name, data), guard)
    publish(auth, tmp_path, c, guard)
    if profile != FTS:
        publish(auth, tmp_path, c, guard, bm25=True)

    def get(query):
        req = Request(c, query, profile=profile)
        page = SearchService(auth).search(a.actor, req)
        assert len(page.hits) == 1
        hit = page.hits[0]
        return hit, evidence.snippets(auth, a.actor, req, page.hits)[hit.version_id]

    _, found = get("the saffron saffron")
    assert found["literal"]["start"] == len(prefix)
    assert len(found["excerpt"]) <= 280 and "saffron" in found["excerpt"]
    assert found["literal"]["page"] is None
    if profile == FTS:
        assert get("run")[1] == {}
    assert get("guide")[1] == dict(title_literal=True)
    hit, found = get("irrigation")
    assert found["literal"]["page"] == 2
    lib.check_version(c, hit.document_id, hit.version_id)
    with as_owner(a.actor.tenant_id) as db:
        db.execute(text("UPDATE eks.corpus_grant SET can_read=false"))
    with pytest.raises(AccessDenied):
        lib.check_version(c, hit.document_id, hit.version_id)
    with pytest.raises(AccessDenied):
        evidence.snippets(auth, a.actor, Request(c, "irrigation"), [hit])
