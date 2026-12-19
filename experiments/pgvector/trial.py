"""Synthetic exact qualification. Individual keys, vectors and errors stay in memory."""

import hashlib
import json
import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import copy_context

import psycopg
from sqlalchemy.pool import QueuePool

from .contract import (
    KS,
    PIN,
    PROFILE,
    Fixture,
    Rejected,
    admit,
    compare,
    encode,
    page_result,
    require,
    wire,
)
from .database import borrow, connect, proof, reader_pool, scope
from .fixtures import Data, generate

P = bytes.fromhex(PIN)
WRONG = bytes(32)
ALLOW = "DOCUMENT_ALLOWLIST"
FULL = "CORPUS_READ"
CANARY = "invalid_lab_input_619eb"
# Materialize the clock before invoking search, then finish counting before the second clock.
# Ordinality retains the service order, including ties. One null row times an empty page.
TIMED = """WITH started AS MATERIALIZED (SELECT clock_timestamp() AS t),
 page AS MATERIALIZED (
   SELECT s.* FROM started, LATERAL lab.search(%s,%s,%s,CASE WHEN t IS NOT NULL THEN %s::int END)
      WITH ORDINALITY AS s),
 finished AS MATERIALIZED (
   SELECT extract(epoch FROM (clock_timestamp()-(SELECT t FROM started)))::float8*1000 AS ms
   FROM page HAVING count(*)>=0)
 SELECT doc,ver,distance,ms FROM finished LEFT JOIN page ON true ORDER BY ordinality"""


def summary(values):
    asc = sorted(values)
    require(asc and all(math.isfinite(x) and x >= 0 for x in asc), "metric")
    return {
        "n": len(asc),
        "max": asc[-1],
        **{f"p{q}": asc[math.ceil(len(asc) * q / 100) - 1] for q in (50, 95, 99)},
    }


def elapsed(start):
    return (time.perf_counter() - start) * 1000


@contextmanager
def denied(counts, case, codes=("42501",)):
    try:
        yield
    except psycopg.Error as exc:
        require(exc.sqlstate in codes, "unexpected_" + case)
        counts[case] = counts.get(case, 0) + 1
    else:
        raise Rejected("accepted_" + case)


class Trial:
    def __init__(self, f, data, guard, pool, writer, diag, report):
        self.f, self.data, self.guard, self.pool = f, data, guard, pool
        self.writer, self.diag, self.report = writer, diag, report
        self.counts = report["checks"]
        self.epoch = 0
        self.base = None
        self.q = data.queries[0]

    def op(self, statement, args=(), db=None):
        self.guard.check()
        with scope(db or self.writer, self.f.tenant) as c:
            if statement.startswith("SELECT lab.publish("):
                # Complete coverage and checksum passes must scan both full relations.
                c.execute("SET LOCAL jit=off")
                c.execute("SET LOCAL enable_nestloop=off")
            return c.execute(statement, args).fetchone()[0]

    def seed(self, expansion_from=None):
        f = self.f
        digests = [hashlib.sha256(proof(f.tenant, a).encode()).digest() for a in (1, 2)]
        args = (f.corpus, f.size, admit(json.dumps(PROFILE)), P, *digests)
        if expansion_from is None:
            self.guard.check()
        else:
            # The last full sample is the gate to the very first Stage B transaction.
            total, stage, budget = self.guard.enter_b(expansion_from["g2"]["relation_delta"])
            expansion_from["resource_window"] = stage
            self.report.update(stage=1000, stage_b_estimate=budget, admission_snapshot=total)
        with scope(self.writer, f.tenant):
            self.writer.execute("SELECT lab.seed(%s,%s,%s,%s,%s,%s)", args)

    def policy(self, actor, mode, ids=(), enabled=True):
        f = self.f
        before = self.metrics()["policy"]
        # Separate connection commits independently of the reader or build.
        with connect("writer") as db:
            rev = self.op(
                "SELECT lab.policy_edit(%s,%s,%s,%s::int[],%s)",
                (f.corpus, actor, mode, list(ids), enabled),
                db,
            )
        require(rev == before + 1, "policy_revision")
        f.grants[actor] = mode
        f.allowed[actor] = set(ids)
        (f.readers.add if enabled else f.readers.discard)(actor)

    def content(self, action):
        self.op("SELECT lab.content_edit(%s,1,%s)", (self.f.corpus, action))
        f = self.f
        if action == "replace":
            f.versions[1] += 1
        elif action in ("attach", "detach"):
            (f.members.add if action == "attach" else f.members.discard)(1)
        else:
            (f.deleted.add if action == "delete" else f.deleted.discard)(1)

    def stage(self, g, p=P, checksum=None):
        self.op(
            "SELECT lab.stage(%s,%s,%s,%s,%s)",
            (self.f.corpus, g, p, self.epoch, checksum or self.data.checksum(self.f)),
        )

    def load(self, g, ids, payloads, p=P):
        require(len(ids) <= 32 and sum(len(x or "") + 8 for x in payloads) <= 262144, "batch_size")
        self.op(
            "SELECT lab.load_rows(%s,%s,%s,%s::int[],%s::text[])",
            (self.f.corpus, g, p, ids, payloads),
        )

    def readback(self, g, start):
        with scope(self.diag, self.f.tenant):
            return self.diag.execute(
                "SELECT * FROM lab.readback(%s,%s,%s)", (self.f.corpus, g, start)
            ).fetchall()

    def build(self, g, reverse=False, staged=False):
        start = time.perf_counter()
        if not staged:
            self.stage(g)
        ids = sorted(self.f.members - self.f.deleted, reverse=reverse)
        loading = time.perf_counter()
        for i in range(0, len(ids), 32):
            group = ids[i : i + 32]
            self.load(g, group, [encode(self.data.docs[d - 1]) for d in group])
        load_ms = elapsed(loading)
        build_ms = elapsed(start)
        rows = {}
        for i in range(1, self.f.size + 1, 32):
            self.guard.check()
            rows.update(self.readback(g, i))
        require(rows == {d: wire(self.data.docs[d - 1]) for d in ids}, "fp32_roundtrip")
        self.counts["row_roundtrips"] = self.counts.get("row_roundtrips", 0) + len(rows)
        return dict(build_ms=build_ms, load_ms=load_ms, rows_per_s=len(ids) * 1000 / load_ms)

    def switch(self, g, back=False, p=P, expected=None, db=None):
        return self.op(
            "SELECT lab.publish(%s,%s,%s,%s,%s)",
            (self.f.corpus, g, p, self.epoch if expected is None else expected, back),
            db,
        )

    def publish(self, g, back=False):
        start = time.perf_counter()
        epoch = self.switch(g, back)
        duration = elapsed(start)
        self.epoch += 1
        stats = self.metrics()
        require(epoch == self.epoch == stats["epoch"] == stats["events"], "journal")
        return duration

    def metrics(self):
        self.guard.check()
        with scope(self.diag, self.f.tenant):
            row = self.diag.execute(
                """SELECT m.*, pg_current_wal_insert_lsn() - '0/0'::pg_lsn,
             lab_meta.retained(),pg_database_size(current_database()) FROM lab.metrics(%s) m""",
                (self.f.corpus,),
            ).fetchone()
        return dict(
            zip(
                (
                    "epoch",
                    "events",
                    "vector_bytes",
                    "relations",
                    "projection",
                    "policy",
                    "wal",
                    "retained",
                    "database",
                ),
                map(int, row),
                strict=True,
            )
        )

    def page(self, actor=1, k=50, q=None, p=P, tenant=None, token=None, cid=None):
        self.guard.check()
        start = time.perf_counter()
        with (
            borrow(self.pool) as db,
            scope(db, self.f.tenant if tenant is None else tenant, actor, token),
        ):
            rows = db.execute(
                TIMED, (self.f.corpus if cid is None else cid, p, self.q if q is None else q, k)
            ).fetchall()
        return [row[:3] for row in rows if row[0] is not None], rows[0][3], elapsed(start)

    def oracle(self, actor, index=0, duplicates=False):
        f = self.f
        expected = f.eligible(f.tenant, f.corpus, actor)
        with scope(self.diag, f.tenant, actor):
            actual = self.diag.execute(
                "SELECT * FROM lab.diagnose(%s,%s,%s)", (f.corpus, P, self.data.queries[index])
            ).fetchall()
        errors, order = compare(expected, self.data.distances[index], actual, duplicates)
        self.counts["diagnostics"] = self.counts.get("diagnostics", 0) + 1
        return actual, errors, order

    def probe(self, actor=2, duplicates=False):
        self.guard.check()
        actual, _, order = self.oracle(actor, duplicates=duplicates)
        for k in KS:
            rows, _, _ = self.page(actor, k)
            page_result(rows, actual, order, k)
            self.counts["probe_pages"] = self.counts.get("probe_pages", 0) + 1
        return actual

    def score(self, actor, baseline, totals):
        errors = []
        rounds = []
        exact = sets = 0
        cached = []
        for i in range(100):
            self.guard.check()
            actual, err, expected = self.oracle(actor, i)
            errors.extend(err)
            # Compare all eligible rows under reverse insertion and rollback too.
            fingerprint = hashlib.sha256(repr(actual).encode()).digest()
            require(baseline.setdefault((actor, i), fingerprint) == fingerprint, "generation_order")
            # Full domain and inversion checks finished above. Retain only scored prefixes.
            cached.append((actual[: max(KS)], expected[: max(KS)]))
        for _ in range(3):
            db_ms = []
            end_ms = []
            by_k = {k: {"ordered": 0, "sets": 0, "db": [], "client": []} for k in KS}
            for i, (actual, expected) in enumerate(cached):
                self.guard.check()
                for k in KS:
                    page, sql_ms, client_ms = self.page(actor, k, self.data.queries[i])
                    matched, same_set = page_result(page, actual, expected, k)
                    self.report["primary"] += 1
                    exact += matched
                    sets += same_set
                    db_ms.append(sql_ms)
                    end_ms.append(client_ms)
                    totals["db_ms"].append(sql_ms)
                    totals["client_ms"].append(client_ms)
                    totals[f"db_k{k}"].append(sql_ms)
                    totals[f"client_k{k}"].append(client_ms)
                    by_k[k]["ordered"] += matched
                    by_k[k]["sets"] += same_set
                    by_k[k]["db"].append(sql_ms)
                    by_k[k]["client"].append(client_ms)
            for values in by_k.values():
                for metric in ("db", "client"):
                    values[metric] = summary(values[metric])
            rounds.append(dict(db_ms=summary(db_ms), client_ms=summary(end_ms), by_k=by_k))
        return dict(
            error=summary(errors),
            ordered=exact,
            sets=sets,
            near_tie_pages=900 - exact,
            rounds=rounds,
            eligible=len(errors) // len(cached),
        )

    def qualify(self):
        baseline = {}
        result = {}
        metrics = ["db_ms", "client_ms", *(f"{m}_k{k}" for m in ("db", "client") for k in KS)]
        totals = {mode: {m: [] for m in metrics} for mode in ("full", "selective")}
        for g, phase in ((1, "g1"), (2, "g2"), (1, "rollback")):
            self.guard.check()
            before = self.metrics()
            data = {} if phase == "rollback" else self.build(g, reverse=g == 2)
            data["switch_ms"] = self.publish(g, phase == "rollback")
            after = self.metrics()
            data.update(
                storage=after,
                before=before,
                wal_delta=after["wal"] - before["wal"],
                relation_delta=after["relations"] - before["relations"],
            )
            for actor, mode in ((1, "full"), (2, "selective")):
                data[mode] = self.score(actor, baseline, totals[mode])
            result[phase] = data
        result["latency"] = {
            mode: {key: summary(series) for key, series in times.items()}
            for mode, times in totals.items()
        }
        return result

    def invalid(self):
        # Deliberately malformed and non-finite synthetic payloads never go to logs.
        def vec(x, n=384):
            return "[" + ",".join([x] + ["0"] * (n - 1)) + "]"

        invalid = [
            vec("0"),
            vec("NaN"),
            vec("Infinity"),
            vec("-Infinity"),
            vec("2"),
            vec("1", 383),
            vec("1", 385),
            CANARY,
            "[1,]",
            None,
        ]
        self.stage(3)
        for item in invalid:
            with (
                denied(self.counts, "invalid_query", ("22023",)),
                borrow(self.pool) as db,
                scope(db, self.f.tenant, 1),
            ):
                db.execute("SELECT * FROM lab.search(%s,%s,%s,1)", (self.f.corpus, P, item))
            with denied(self.counts, "atomic_batch", ("22023",)):
                self.load(3, [1, 2], [self.q, item])
            require(not self.readback(3, 1), "batch_rollback")
        with denied(self.counts, "bad_stage", ("P0001",)):
            self.stage(4, WRONG)
        with denied(self.counts, "bad_write", ("P0001",)):
            self.load(3, [1], [self.q], WRONG)
        self.load(3, [1], [self.q])
        self.load(3, [1], [self.q])
        with denied(self.counts, "conflicting_replay", ("P0001",)):
            self.load(3, [1], [encode(self.data.docs[60])])
        with denied(self.counts, "interrupted_build", ("P0001",)):
            self.publish(3)
        self.stage(4, checksum=WRONG)
        self.build(4, staged=True)
        with denied(self.counts, "corrupt_build", ("P0001",)):
            self.publish(4)
        self.probe(1)

    def privileges(self):
        for statement in (
            "SELECT * FROM lab.projection",
            "SELECT * FROM lab.read_grant",
            "DELETE FROM lab.document",
            "SET ROLE lab_owner",
            "SET ROLE lab_writer",
            "CREATE TABLE lab.unwanted(i int)",
            "SELECT * FROM lab.diagnose(1,NULL,NULL)",
            "SELECT * FROM lab.readback(1,1,1)",
            "SELECT lab.publish(1,1,NULL,0,false)",
            "SELECT * FROM lab.ranked(1,NULL,NULL,NULL)",
            "SELECT lab.policy_edit(1,1,NULL,NULL,true)",
        ):
            with (
                denied(self.counts, "runtime_privilege"),
                borrow(self.pool) as db,
                scope(db, self.f.tenant, 1),
            ):
                db.execute(statement)
        with denied(self.counts, "unbound"), borrow(self.pool) as db, db.transaction():
            db.execute("SELECT * FROM lab.search(1,%s,%s,1)", (P, self.q))
        for kwargs in (
            dict(token="x" * 64),
            dict(actor=99),
            dict(tenant=999),
            dict(cid=999),
            dict(p=WRONG),
            dict(tenant=self.f.tenant + 1, token=proof(self.f.tenant, 1)),
        ):
            with denied(self.counts, "wrong_scope"):
                self.page(**kwargs)
        with denied(self.counts, "limit", ("P0001",)):
            self.page(k=1000)
        with denied(self.counts, "bad_mode", ("23514",)):
            self.policy(2, "UNKNOWN")
        with denied(self.counts, "foreign_document", ("23503",)):
            self.policy(2, ALLOW, [1001])
        with (
            denied(self.counts, "cancelled", ("57014",)),
            borrow(self.pool) as db,
            scope(db, self.f.tenant, 1),
        ):
            db.execute("SET LOCAL statement_timeout='10ms'")
            db.execute("SELECT pg_sleep(0.1)")
        # A timed-out request must leave the pool usable without prior scope.
        with borrow(self.pool) as db:
            require(
                db.execute("""SELECT coalesce(current_setting('lab.tenant',true),'')='',
             coalesce(current_setting('lab.actor',true),'')='',coalesce(current_setting('lab.proof',true),'')=''""").fetchone()
                == (True, True, True),
                "leaked_scope",
            )

    def race(self):
        # Both transactions start from exactly one predecessor. Only one can publish.
        self.build(5)
        self.build(6)
        barrier = threading.Barrier(2, timeout=8)

        def contender(g):
            with connect("writer") as db:
                barrier.wait()
                try:
                    return self.switch(g, db=db)
                except psycopg.errors.RaiseException:
                    return 0

        with ThreadPoolExecutor(max_workers=2) as workers:
            jobs = [workers.submit(copy_context().run, contender, g) for g in (5, 6)]
            results = [job.result() for job in jobs]
        require(sorted(results) == [0, self.epoch + 1], "publication_race")
        self.epoch += 1
        require(self.metrics()["events"] == self.epoch, "race_journal")
        self.counts["race_winner"] = 1
        self.probe(1)

    def acl(self):
        self.policy(2, ALLOW, [])
        require(self.probe() == [], "empty")
        self.policy(2, ALLOW, [61])
        require(len(self.probe()) == 1, "sparse")
        with borrow(self.pool) as db, scope(db, self.f.tenant, 2):
            pid = db.info.backend_pid
            args = (self.f.corpus, P, self.q)
            query = "SELECT * FROM lab.search(%s,%s,%s,50)"
            require(len(db.execute(query, args).fetchall()) == 1, "grant")
            # Hold the pooled transaction open over an independent committed revoke.
            self.policy(2, ALLOW, [])
            require(not db.execute(query, args).fetchall(), "inflight_revoke")
        for _ in range(2):
            require(not self.probe(), "last_revoke")
        with borrow(self.pool) as db:
            require(db.info.backend_pid == pid, "pool_reuse")
        self.build(2, True)
        self.publish(2)
        require(not self.probe(), "switch_revoke")
        for kw in (dict(back=True, p=WRONG), dict(back=True, expected=0), dict(back=True)):
            target = 2 if len(kw) == 1 else 1
            with denied(self.counts, "rollback_denied", ("P0001",)):
                self.switch(target, **kw)
        self.publish(1, True)
        require(not self.probe(), "rollback_revoke")
        with connect("runtime") as db, scope(db, self.f.tenant, 2):
            require(not db.execute(query, args).fetchall(), "reconnect")
        self.policy(2, None)
        with denied(self.counts, "no_grant"):
            self.page(2)
        self.policy(2, FULL, enabled=False)
        with denied(self.counts, "inactive"):
            self.page(2)
        self.policy(2, FULL)
        require(len(self.probe()) == 184, "mode_change")
        self.policy(2, ALLOW, range(61, 121))
        actual = self.probe(duplicates=True)
        require(len(actual) == 60 and all(score == 1 for _, _, score in actual), "hidden_nearest")
        # More than K identical bytes. Then place a close or separated pair across K.
        self.policy(2, ALLOW, range(1, 61))
        self.probe(duplicates=True)
        for k in KS:
            for d in (181, 183):
                self.policy(2, ALLOW, [*range(1, k), d, d + 1, 121])
                actual = self.probe()
                gap = self.data.distances[0][d] - self.data.distances[0][d - 1]
                require(
                    0 < gap and (gap <= 2e-5) == (d == 181) and len(actual) == k + 2, "boundary"
                )
        self.counts["acl_boundaries"] = 6

    def lifecycle(self, other):
        self.content("replace")
        other.f.versions[1] += 1
        for trial in (self, other):
            with denied(self.counts, "shared_version"):
                trial.page()
        with denied(self.counts, "stale_rollback", ("P0001",)):
            self.switch(1, True)
        for i, change in enumerate((None, "delete", "restore", "detach", "attach"), 10):
            if change:
                self.content(change)
                with denied(self.counts, "stale_generation"):
                    self.page()
            self.build(i)
            self.publish(i)
            self.probe(1)
            with denied(self.counts, "stale_predecessor", ("P0001",)):
                self.switch(i - 1 if i > 10 else 5, True)
        self.counts["lifecycle"] = 5


def publication_boundary(edge, guard, pool, writer, diag, report, tenant):
    # Reassign the three basis scores to different documents. Every distance
    # changes between generations. Neither fixture touches the random matrices.
    def fixture(indices):
        data = Data([edge.docs[i] for i in indices], edge.queries, [])
        return Trial(Fixture(3, tenant, 1), data, guard, pool, writer, diag, report)

    old = fixture([0, 60, 120])
    new = fixture([120, 0, 60])
    original = [(1, 1, 0.0), (2, 1, 1.0), (3, 1, 2.0)]
    replacement = [(2, 1, 0.0), (3, 1, 1.0), (1, 1, 2.0)]
    old.seed()
    old.build(1)
    old.publish(1)
    new.epoch = 1
    new.build(2)
    pending = threading.Event()
    release = threading.Event()

    def publisher():
        with connect("writer") as db, db.transaction():
            # switch's nested transaction only releases a savepoint here.
            require(new.switch(2, db=db) == 2, "publisher_epoch")
            pending.set()
            require(release.wait(8), "reader_timeout")
            guard.check()

    with ThreadPoolExecutor(max_workers=1) as executor:
        result = executor.submit(copy_context().run, publisher)
        try:
            require(pending.wait(8), "publisher_timeout")
            require(old.page()[0] == original, "mixed_before_commit")
            before = old.metrics()
            require(before["events"] == before["epoch"] == 1, "premature_epoch")
        finally:
            release.set()
        result.result(timeout=10)

    new.epoch = 2
    require(new.page()[0] == replacement, "mixed_after_commit")
    new.stage(3)
    with denied(new.counts, "failed_activation", ("P0001",)):
        new.switch(3)
    after = new.metrics()
    require(
        after["epoch"] == after["events"] == 2 and new.page()[0] == replacement, "failed_switch"
    )
    new.policy(2, ALLOW, [1, 2])
    require(new.page(2)[0] == [replacement[0], replacement[2]], "new_scope")
    new.policy(2, ALLOW, [1])
    new.publish(1, True)
    require(new.page()[0] == original and new.page(2)[0] == original[:1], "rollback_scope")
    new.counts["concurrent_pages"] = 6
    new.counts["reader_publisher"] = 1


def negative(edge, guard, pool, writer, diag, report, offset):
    def setup(t, c):
        trial = Trial(Fixture(184, t, c), edge, guard, pool, writer, diag, report)
        trial.seed()
        trial.build(1)
        trial.publish(1)
        return trial

    main = setup(offset + 3, 1)
    other = setup(offset + 3, 2)
    foreign = setup(offset + 4, 1)
    foreign.policy(1, ALLOW, [121])
    require(foreign.probe(1) == [(121, 1, 2.0)], "foreign_scope")
    scores = {d: s for d, _, s in main.probe(1)}
    require([scores[d] for d in (1, 61, 121)] == [0, 1, 2], "basis")
    main.privileges()
    main.acl()
    main.invalid()
    main.race()
    main.lifecycle(other)
    publication_boundary(edge, guard, pool, writer, diag, report, offset + 5)

    # A failure in the authority transport must propagate without returning a page.
    def offline():
        raise psycopg.OperationalError("unavailable")

    failed = QueuePool(offline, pool_size=1, max_overflow=0)
    test = Trial(main.f, edge, guard, failed, writer, diag, report)
    try:
        test.page()
    except psycopg.OperationalError:
        report["checks"]["unavailable"] = 1
    else:
        raise Rejected("authority_fallback")
    finally:
        failed.dispose()


def qualify(guard, report, record, offset):
    guard.check()
    normal, edge = generate(guard.check)
    guard.check()
    with reader_pool() as pool, connect("writer") as writer, connect("diagnostic") as diag:
        report["stage"] = 100
        for size, t in ((100, 1), (1000, 2)):
            trial = Trial(Fixture(size, offset + t, 1), normal, guard, pool, writer, diag, report)
            trial.seed(report.get("100"))
            result = trial.qualify()
            report[str(size)] = result
            require(report["primary"] == t * 5400, "primary_count")
            if t == 1:
                negative(edge, guard, pool, writer, diag, report, offset)
                total, stage, _ = guard.checkpoint_snapshot()
                result["resource_window"] = stage
                growth = result["g2"]["relation_delta"]
                report["resources"] = total
                report["stage_b_estimate"] = guard.estimate(total, growth)
                record()
            else:
                guard.check()
