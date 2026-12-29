"""Create test-only tables on the disposable runner. Never install a job migration."""

import os
from dataclasses import replace
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import text

from eks.authorization import AccessDenied
from experiments.workbench import jobs


def test_generated_prefix_is_strict():
    job = SimpleNamespace(
        snapshot=jobs.snapshot(),
        version=jobs.VERSION,
        recipe=jobs.RECIPE,
        position=32,
        state="paused",
        total=jobs.TOTAL,
    )
    items, checksum = jobs.batch(0)
    row = SimpleNamespace(start_at=0, items=items, checksum=checksum)
    jobs.verify(job, [row])
    for rows in ([], [row, row], [SimpleNamespace(start_at=32, items=items, checksum=checksum)]):
        with pytest.raises(jobs.Refused):
            jobs.verify(job, rows)
    items[0][1] += 1
    with pytest.raises(jobs.Refused):
        jobs.verify(job, [row])


@pytest.fixture
def job(project_db, as_owner, space):
    if os.getenv("GITHUB_ACTIONS") != "true":
        pytest.skip("Disposable CI database only")
    assert project_db.database == "eks_test"
    namespace = uuid4()
    schema = "work_" + namespace.hex
    with as_owner(space.tenant) as db:
        db.execute(text(f"CREATE SCHEMA {schema}"))
        db.execute(text(f"SET LOCAL search_path=pg_catalog,{schema}"))
        db.execute(
            text(f"""
          CREATE TABLE {schema}.jobs(
            tenant_id uuid,id uuid,corpus uuid NOT NULL,actor uuid NOT NULL,
            version integer NOT NULL,snapshot text NOT NULL,recipe text NOT NULL,total integer NOT NULL,
            position integer NOT NULL DEFAULT 0,fence bigint NOT NULL DEFAULT 0,lease timestamptz,
            state text NOT NULL DEFAULT 'pending' CHECK(state IN ('pending','running','paused','failed','cancelled','complete')),
            PRIMARY KEY(tenant_id,id),CHECK(position BETWEEN 0 AND total),
            CHECK((state='running')=(lease IS NOT NULL)))
        """)
        )
        db.execute(
            text(f"""
          CREATE TABLE {schema}.batches(
            tenant_id uuid,id uuid,start_at integer,items jsonb NOT NULL,checksum text NOT NULL,
            PRIMARY KEY(tenant_id,id,start_at), FOREIGN KEY(tenant_id,id) REFERENCES {schema}.jobs)
        """)
        )
        for table in ("jobs", "batches"):
            db.execute(text(f"ALTER TABLE {schema}.{table} ENABLE ROW LEVEL SECURITY"))
            db.execute(text(f"ALTER TABLE {schema}.{table} FORCE ROW LEVEL SECURITY"))
            db.execute(
                text(f"""CREATE POLICY local_job ON {schema}.{table}
                USING(tenant_id=nullif(current_setting('eks.tenant_id',true),'')::uuid)""")
            )
    result = jobs.Job(namespace, uuid4(), space, as_owner)
    result.create()
    return result


@pytest.mark.postgres
def test_recover_after_commit_and_fence(job):
    first = job.claim()
    with pytest.raises(jobs.Refused):
        job.claim()
    with pytest.raises(InterruptedError):
        job.step(first, interrupt="before")
    with job.transaction() as (db, p):
        assert job.lock(db, p)[0].position == 0
    with pytest.raises(InterruptedError):
        job.step(first, interrupt="after")
    with pytest.raises(jobs.Refused):
        job.result()
    with job.transaction() as (db, p):
        assert job.lock(db, p)[0].position == 32
        db.execute(text("UPDATE jobs SET lease=clock_timestamp()-interval '1 second'"))
    with pytest.raises(jobs.Refused):
        job.step(first)
    restarted = replace(job)
    second = restarted.claim()
    assert second > first
    with pytest.raises(jobs.Refused):
        job.step(first)
    assert restarted.step(second, stop="paused") == "paused"
    assert restarted.step(restarted.claim(), stop="failed") == "failed"
    assert restarted.run() == [[i, len(jobs.source(i))] for i in range(jobs.TOTAL)]
    with pytest.raises(jobs.Refused):
        restarted.claim()


@pytest.mark.postgres
@pytest.mark.parametrize(
    "change",
    [
        "UPDATE jobs SET version=0",
        "UPDATE jobs SET recipe='other'",
        "UPDATE jobs SET snapshot='other'",
        "UPDATE jobs SET position=0",
        "UPDATE batches SET checksum='changed'",
        "UPDATE batches SET items='[]'::jsonb",
    ],
)
def test_corrupt_state_refused(job, change):
    token = job.claim()
    job.step(token)
    job.step(token, stop="paused")
    with job.transaction() as (db, p):
        db.execute(text(change))
    with pytest.raises(jobs.Refused):
        job.claim()
    with pytest.raises(jobs.Refused):
        job.result()


@pytest.mark.postgres
def test_no_output_after_cancel(job):
    token = job.claim()
    job.step(token)
    job.step(token, stop="cancelled")
    with pytest.raises(jobs.Refused):
        job.run()
    with pytest.raises(jobs.Refused):
        job.result()


@pytest.mark.postgres
def test_revoked_job(job, manager, space):
    token = job.claim()
    job.step(token)
    manager.set_grant(
        space.manager, space.corpus, space.writer.principal_id, read=False, write=False
    )
    with pytest.raises(AccessDenied):
        job.step(token)
    with pytest.raises(AccessDenied):
        job.claim()
