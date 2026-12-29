# Workbench verification for review

This branch includes the Task 025.1 fixes in #20 and #21. Review the Task 026 delta from `feb81ba`. No migration of a retained installation or real model run is implied.

## Reproduction and scope

1. Run `python -B -m pytest -q -m "not postgres" tests/application` and `python -B -m unittest discover -s tests -q`. Run `python -B -m experiments.workbench.matrix` without model flags.
2. Follow the [paired evaluation protocol](../architecture/evidence-review.md). Harbor was frozen at `1deda0e` before baseline scoring at `75c824b` and the evidence changes at `baed6e8`. Both records completed 30 groups. No original release or judgment changed.
3. Build with `npm --prefix web run build`. Run `node web/saved-check.mjs`, `node web/workbench-check.mjs` and, after generating the desk, `node web/desk-check.mjs`. The offline page replays eight generated cases. Its language preview and read denial use the same quote as the second case. It never applies a real restore, publication or rollback.
4. Disposable CI tests exercise the [task center](../architecture/saved-passages.md), [history grants](../architecture/file-history.md) and [API and tool parity](../architecture/mcp-reader.md). The runner can migrate a fresh tagged test database in committed steps through 0011, 0012 and 0013 before repeating the head upgrade. The development database on the same ephemeral runner follows the clean upgrade path.
5. Run `python -B -m experiments.workbench.service_faults` to check the spawned observer. All fifteen generated scenarios closed cleanly on the development host. Only the healthy service case delivered a simulated result. The separate normal progress control also passed. Simulated cancellation and failure do not qualify a live service.

## Windows file pipeline

All nine trials completed, three per size. The table shows median elapsed milliseconds and maximum process peak working set before the full reference comparison. A prefix is deliberately interrupted after a committed batch near halfway. Recovery time includes rechecking that prefix. Change time includes verifying and writing a new generation. Five reads are timed together after the first query. Caches were left alone.

| Files | Build | Prefix | Resume | Edit 1% | First query | Five queries | Peak MiB |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 100 | 78.881 | 29.896 | 40.971 | 75.934 | 22.943 | 48.516 | 60.625 |
| 1,000 | 515.730 | 267.602 | 412.347 | 713.511 | 297.523 | 377.771 | 60.734 |
| 5,000 | 2606.309 | 1274.222 | 2315.589 | 3920.963 | 1972.918 | 1879.775 | 61.078 |

At batch size eight, prefix and remaining calls were 7 + 6, 63 + 62 and 313 + 312. They covered exactly 100, 1,000 and 5,000 positions. Edits sent 1, 10 and 50 items. New generation sizes were 34,211, 340,799 and 1,704,299 bytes. Every top ten matched an independent full comparison. Peak working set including the full reference reached 67.25 MiB. The trial code sampled at least 5,652 MiB of available memory and 258,839 MiB of free disk. The surrounding guard and adjacent focused tests observed at least 5,590 MiB and 252.8 GiB. Measurements preceded stricter argument-type and malformed-header rejection. The focused tests passed again after those checks changed.

A small generated encoder makes verification and file creation comparatively expensive. Reusing 99 percent of positions reduced encoding volume but did not consistently reduce elapsed time. These are 32-dimensional generated vectors on a local file pipeline. The shelf uses a different hash representation. Disposable database fixtures exercise correctness at a small scale. The separate optional database capacity entry in `experiments.workbench.capacity` covers lexical services and needs a dedicated approved test target. No full-scale database, learned model, hardware-isolation or throughput claim follows from these runs.

## Pending decisions

Keep closed-page delegation, historical grant provisioning, connection to real models, large database measurements and third-party tool integration out of deployment until separately approved. A live model must have an independent identity, capability and network isolation check. Do not infer coverage of the paused scientific runs from this generated evaluation.
