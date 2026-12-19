# Linux Runner Preflight

**020B-2D.3B · Accepted on 2026-12-19.** [Run 50485104798](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/50485104798), [job 155775320297](https://github.com/KatheJin/enterprise-knowledge-search/actions/runs/50485104798/job/155775320297), number 1, attempt 1. The hosted job took 65 seconds, including a 57-second preflight step. The step executed and produced one validated `preflight_passed` summary. No artifacts were uploaded.

Checkout used [6a542cb](https://github.com/KatheJin/enterprise-knowledge-search/commit/6a542cbb8df32addc6337b0564a082f8c61cd4c5). The workflow came from temporary merge `140989f1882b73b8b2645960c2a69216dddf1a14`. Both revisions had tree `4a7ffa996adccab60577603c732e0f7798d93326`. The original label and references still matched at final verification.

## Observations

The standard Ubuntu 24.04 x64 runner used image 20261129.29.1, CPython 3.12.16, Docker Server 28.0.4 and Compose 2.38.2. Both hash-locked wheel environments passed pip checks. The single-threaded digest worker matched all three frozen synthetic inputs. The read-only checks covered the local Engine, port, routes and normalized Compose configuration.

| Public aggregate | Observed |
| --- | ---: |
| Stability samples | 31 |
| Minimum effective RAM in the window | 14,770 MiB |
| Minimum effective RAM over the job's monitored interval | 14,711 MiB |
| Final effective RAM | 14,838 MiB |
| Minimum estimated Docker headroom | 15,701 MiB |
| Distinct filesystems | 1 |
| Initial available bytes | 94,528,364,544 |
| Minimum available bytes | 94,313,033,728 |
| Maximum observed decrease | 215,330,816 bytes |

The single-device difference reconciles exactly. Docker headroom overlaps host memory. The public aggregate cannot replay individual samples or establish transient peaks.

## Limits

The [preflight](../architecture/pgvector-linux-ci.md#preflight-only) used no experimental image or database. Image identity, bootstrap readability, volume and database cgroups, full scoring, authorization, publication and Stage B remain unmeasured. This evidence cannot supply M0, a stage, a Format 3 receipt, Windows measurements or production performance. **Linux Functional Qualification and Windows Hardware Qualification remain PENDING.**
