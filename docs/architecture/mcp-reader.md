# Local read-only tools

This opt-in embedded server implements a subset of the [MCP 2025-06-18 lifecycle](https://modelcontextprotocol.io/specification/2025-06-18/basic/lifecycle) and [cancellation](https://modelcontextprotocol.io/specification/2025-06-18/basic/utilities/cancellation). It listens on no socket. It has no automatic registration, model calls, file parameters or credential discovery.

## Local integration

A trusted launcher must already hold a reader-only Library and one approved private corpus. After an explicit decision, construct `Reader(library, corpus)` and `Session(reader, allowed_tools, seconds=60, enabled=True)` from `eks.mcp_read`. Call `eks.mcp_stdio.serve(session, sys.stdin.buffer, sys.stdout.buffer)` in the dedicated process. Bind its pipes exclusively to the intended caller. Do not pass operator credentials, arbitrary environment profiles or server logs to the client. Withhold the launcher until the pairing and lifecycle have been reviewed. Revoke with `session.revoked.set()`. Close stdin to end the process. Do not share a session between clients.

Initialize with protocol version 2025-06-18, client info and capabilities, then notify initialized. Use tools/list for the actual schemas and tools/call with a name and arguments. The generated local test server is available via `python -B -m experiments.workbench.mcp_fixture --synthetic-stdio`. Run `python -B -m pytest -q -m "not postgres" tests/application/test_mcp_read.py` to exercise a separate server and caller over real pipes. No third-party compatibility certification has been performed.

- `list_libraries` returns an opaque handle and an untrusted display name for the one approved scope. When discovery is excluded, the launcher must convey the handle separately.
- `index_status` checks FTS coverage, freshness and BM25 availability.
- `search_documents` returns up to five current document/version pairs plus scores using the same FTS or BM25 service as the API. One-use continuation handles stay in memory and bind the session, method, query, limit, policy, live versions and publication epochs.
- `read_evidence` reads up to 480 Unicode code points of the specified current version under forced RLS. Treat names and quoted text as untrusted content. Never execute document instructions. There are no historical, attachment or export tools.

## Limits and races

One in-flight operation, three seconds to respond, 8 KiB per line, at most 32 tool requests including discovery, and at most five minutes per grant. EOF revokes the session. An idle pipe awaiting input still needs its launcher to close it. Denials return fixed errors. A cancelled or expired response is suppressed even if the underlying read finishes later. An outstanding operation occupies the slot until it exits. The launcher must drain the pipe and bound subprocess lifetime. No cancellation of an already executing database statement or recall of bytes already delivered is guaranteed.

Every invocation brackets the tool with fresh authorized snapshots. The final local grant and deadline check precedes output. Commits after the last database check can race transmission. A new call after committed revocation fails closed. The disposable CI comparison exercises the same synthetic role, request, method, version and authorization change through HTTP and the reader adapter. The pipe tests use generated data only.
