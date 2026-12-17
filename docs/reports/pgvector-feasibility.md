# Isolated pgvector feasibility

Task 020B-2A · 2026-12-16 · [Reviewed base](https://github.com/KatheJin/enterprise-knowledge-search/commit/74c8c5d332bb84d20dc011661c8eb214b0bd8beb) · [Proposed lab and acceptance protocol](../architecture/pgvector-lab.md)

**Defer startup.** The Windows observation was below even the existing 2.5 GiB database startup floor. The proposed trial also needs explicit approval. This assessment used public metadata, local configuration and read-only operating system and Docker counters. It performed no image pull, installation, model load, database query, migration, data transfer or trial. No estimate below is a measured pgvector result.

## Upstream evidence

The [pgvector project](https://github.com/pgvector/pgvector/blob/v1.0.0/README.md#docker) publishes [pgvector/pgvector](https://hub.docker.com/r/pgvector/pgvector). The [release Dockerfile](https://github.com/pgvector/pgvector/blob/v1.0.0/Dockerfile) builds the extension on the [Docker Official Image for PostgreSQL](https://hub.docker.com/_/postgres). The resulting image is maintained upstream by pgvector. Its [control file](https://github.com/pgvector/pgvector/blob/v1.0.0/vector.control) names version 1.0.0 for extension `vector`. The [release history](https://github.com/pgvector/pgvector/blob/v1.0.0/CHANGELOG.md) and [installation requirements](https://github.com/pgvector/pgvector/blob/v1.0.0/README.md#installation) cover PostgreSQL 15 and newer. [PostgreSQL lists 16.16](https://www.postgresql.org/support/versioning/) as the current supported 16.x minor at this review.

The following Linux AMD64 values came from Docker Hub's public tag metadata and linked layer histories on the review date. Sizes are compressed bytes reported by the registry. The embedded package version comes from build metadata. Runtime compatibility still needs a fresh isolated test.

| Candidate | PostgreSQL package in image history | Bytes | MiB |
| --- | --- | ---: | ---: |
| [1.0.0-pg16-bookworm](https://hub.docker.com/layers/pgvector/pgvector/1.0.0-pg16-bookworm/images/sha256-528ab4ba04e040144feb324be63a80898e46dc33d60b36f974f7366bf89845be) | 16.16-1.pgdg12+1 | 162,557,514 | 155.03 |
| [1.0.0-pg16-trixie](https://hub.docker.com/layers/pgvector/pgvector/1.0.0-pg16-trixie/images/sha256-e838cd233b5941791bc946b55c6bfc7daa2eaab344941e33345e734908a940d5) | 16.16-1.pgdg13+1 | 170,781,957 | 162.87 |

Prefer **Bookworm** to match the foundation's OS family and PostgreSQL minor. The unqualified PG16 tags default to Trixie for this release. Matching versions do not authorize sharing a volume or loading a binary into the current server.

| Proposed lock for [Bookworm](https://hub.docker.com/v2/repositories/pgvector/pgvector/tags/1.0.0-pg16-bookworm) | Value |
| --- | --- |
| OCI index | `sha256:074426f828739ebf16d1f67451d784117337662be1b699f255346cfbfbb7f281` |
| Linux AMD64 manifest | `sha256:528ab4ba04e040144feb324be63a80898e46dc33d60b36f974f7366bf89845be` |
| Proposed image reference | `docker.io/pgvector/pgvector:1.0.0-pg16-bookworm@sha256:528ab4ba04e040144feb324be63a80898e46dc33d60b36f974f7366bf89845be` |

Before any approved acquisition, recheck the publisher, tag, [index and platform manifest](https://docs.docker.com/dhi/explore/security-concepts/digests/), platform `linux/amd64`, available provenance and security notices. Stop for review on drift. Never silently follow a mutable tag. Verify the local platform and image identity after acquisition, distinguishing the config ID from the manifest digest. Require `server_version_num = 160016`, the expected extension version available, then installed version 1.0.0 in the specified schema on the verified lab only. A digest identifies content. Independent signature verification and a full package inventory remain open.

[PostgreSQL](https://www.postgresql.org/about/licence/) and [pgvector](https://github.com/pgvector/pgvector/blob/v1.0.0/LICENSE) use the PostgreSQL License. Retain their notices. The image combines separately licensed software, including [Debian packages](https://www.debian.org/doc/debian-policy/ch-docs.html#copyright-information). Complete image redistribution rights are unverified. No image or package redistribution is proposed.

## Read-only workstation observations

Sample window 21:36–21:38 JST on 2026-12-16. Recheck at use. Counts and capacities are point observations, without a peak or availability guarantee.

| Scope | Observation |
| --- | --- |
| Windows | 16 GiB installed, 13.856 GiB visible, 2,177.2 MiB available. Project drive 260.99 GiB free. |
| Docker Desktop Linux engine | 29.9.2, x86-64, 16 logical CPUs and 7,191,339,008 bytes (6.697 GiB) reported memory capacity. Linux `MemAvailable` 5,934.86 MiB. |
| Existing workloads | One running container, the healthy foundation PG16 on loopback 5433. One CPU and 512 MiB cap. One Docker stats sample showed 0.00% CPU and 115.7 MiB. Separate cgroup charge 244.37 MiB includes cache. Stopped workloads were left alone. |
| Storage | Existing PostgreSQL volume filesystem 941.87 GiB virtual free. The local foundation image's reported size was 611.93 MiB. The candidate's uncompressed size, actual new layer allocation and future lab filesystem space remain unmeasured. |
| Ports | No TCP listener on 5434, no Docker publication and no matching IPv4 or IPv6 exclusion. 8001 had no listener. Preserve 5433, 8001 and all reserved ports even when idle. No socket was bound. |
| Network | No proposed container, volume or network prefix collision. Candidate `10.246.211.0/28` had no non-default overlap among 42 Docker IPv4 subnets across 44 networks, 38 Windows route entries and two routes in the only running WSL distribution. The existing bridge uses a different /28. |

Windows and Linux share physical memory. Apply both gates independently. Docker capacity minus container usage omits VM overhead. Virtual disk free space cannot substitute for physical space on the backing drive. Verify Docker's actual backing location and any separate volume quota before acquisition. Repeat network checks with current VPN routes, running WSL guests and Docker IPAM immediately before creation. The check did not reserve a port.

**Sampling method.** Windows PowerShell 5.1 read CIM memory counters and installed capacities, drive free space, active TCP listeners, TCP exclusions and IPv4 routes. Docker observations used the verified local Linux named pipe, scoped inspect and port output, `docker info`, `docker network inspect` IPAM fields and one `docker stats --no-stream` sample. Only the already healthy foundation container supplied `/proc/meminfo`, `/sys/fs/cgroup/memory.current` and `df -Pk /var/lib/postgresql/data`. Read `/proc/net/route` only from the verified running Docker Desktop guest. Compare non-default prefixes as in the [existing preflight](../../tools/db_preflight.py). No stopped distribution or container was started.

## Planning estimates for 020B-2B

**Proposed limits.** One lab database, 512 MiB maximum, 1 CPU, 64 MiB shared buffers, 12 server connections, 2 MiB work memory per operation, 32 MiB maintenance memory, no parallel query workers. Start with one pooled runtime connection, zero overflow and one independent short-lived writer for revocations. Bound statement and lock waits at 5 s and 2 s. Use one sequential client and one numerical thread. No GPU or encoder.

**Storage arithmetic.** A 384-element FP32 row carries 1,536 raw bytes. The [vector datum](https://github.com/pgvector/pgvector/blob/v1.0.0/README.md#vector-type) takes 1,544 bytes. An illustrative 4 KiB per row per generation allows roughly 2.5 KiB more for tuple, keys, alignment, page slack, snapshot links and ordinary indexes. Fixed relations, initial allocation, policy tables, logs, WAL and staging are extra. This estimate can understate small-table overhead.

| Documents | Raw MiB, one generation | Datum MiB, one / two | 4 KiB estimate MiB, one / two |
| ---: | ---: | ---: | ---: |
| 100 | 0.1465 | 0.1472 / 0.2945 | 0.3906 / 0.7813 |
| 1,000 | 1.4648 | 1.4725 / 2.9449 | 3.9063 / 7.8125 |

At 511,962 documents, two generations with four vectors each would require about **5.89 GiB** in vector data alone. Four chunks is illustrative. No throughput or resident-memory extrapolation follows.

**Download and peak disk envelope.** Plan for a cold 155.03 MiB compressed payload plus metadata and retries. Actual traffic depends on shared layers and retries. Reassess above a proposed 200 MiB transfer allowance. Estimate 0.45–0.75 GiB unpacked from the local PG16 size proxy and a roughly 3–5× planning factor, without assuming layer reuse. [Containerd can retain both forms](https://docs.docker.com/engine/storage/containerd/). Budget 0.20 GiB compressed, 0.75 unpacked, 0.25 temporary extraction, 0.50 initialized database and trial rows, 0.50 retained WAL and 0.05 staging and diagnostics. Total 2.25 GiB. A 30% contingency rounds the peak allowance up to **3 GiB**. It covers only the small lab. Check actual growth at each gate and defer extra copies or restore drills until separately budgeted.

Allow a provisional 1–4× the row estimate for WAL generated by a fresh load (about 8–32 MiB for two 1,000-row generations), separate from retained segments. This heuristic excludes initialization and is not a bound. Full-page images, checkpoints and indexes can dominate. Keep durability enabled. A proposed 128 MiB [max_wal_size](https://www.postgresql.org/docs/16/runtime-config-wal.html) is a soft target. Compare cluster WAL insert positions with `pg_wal_lsn_diff` around each committed batch and the full stage. Measure retained WAL separately, plus database and relation sizes including indexes, temporary files, image storage and host disk deltas. Background activity can contribute.

### Admission and stop rules

1. Preserve the [project budget](../resource-budget.md) and [startup guard](../development.md#first-local-startup). Sample background load before any approved work. For the synthetic trial require at least **3.25 GiB Windows available** before startup (2 untouched + 0.5 database + 0.25 clients + 0.5 VM and contingency). Retain the independent 2.5 GiB minimum for database startup, 2 GiB Windows runtime reserve and existing 1.5 GiB Docker headroom check. Require at least **1.75 GiB Linux available** before startup and 1 GiB after projected use. Raise either threshold for larger measured peaks.
2. On each relevant physical and guest filesystem require at least 31 GiB free before work and 30 GiB after peak growth. With the 3 GiB allowance require **33 GiB** initially. Verify the project, backing drive and existing guest space before acquisition and the actual lab filesystem before loading.
3. Check before download, creation, startup, each bounded batch, publication and each query group. Sample memory, CPU, disk, swap, container charge, OOM flags and errors during work. Pause between transactions on a missed cushion. Stop on lost observability, reserve breach, sustained swapping, interference, invalid identity or any correctness failure. Preserve the last valid generation and mark partial runs separately. No global cleanup or intervention in other workloads.
4. The [first full real vector experiment](embedding-cpu.md#next-budgets-for-review-only) stays behind separate approval and at least **4.25 GiB Windows available** or 2 GiB plus 1.3 times measured combined incremental peak, whichever is higher. Reassess the guest and disk separately. No real records are in scope here.
