"""Single hosted qualification. Only the verified aggregate may leave the process."""

import contextlib
import io
import os
import signal
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from experiments.pgvector import linux_audit, linux_ci
from experiments.pgvector import preflight_identity as identity
from experiments.pgvector.audit import same
from experiments.pgvector.contract import require

FAILURES = {
    step: f"QUALIFICATION_REJECTED {step}"
    for step in (
        "IDENTITY",
        "SETUP",
        "CLIENT",
        "WORKER",
        "PULL",
        "CREATE",
        "START",
        "PROVISION",
        "STAGE_A",
        "STAGE_B",
        "CLEANUP",
        "AUDIT",
        "FINAL_APPROVAL",
    )
}


def main():
    token = linux_ci.STEP.set("IDENTITY")
    capture = io.StringIO()
    try:
        with contextlib.redirect_stdout(capture), contextlib.redirect_stderr(capture):
            require(len(sys.argv) == 1 and sys.flags.no_site, "entry")
            state = identity.local(identity.FUNCTIONAL)
            identity.verify(state, identity.FUNCTIONAL)

            def approve():
                require(identity.local(identity.FUNCTIONAL) == state, "context_drift")
                identity.verify(state, identity.FUNCTIONAL)

            verdict = linux_ci.run(state["job"], approve)
            if verdict == {"result": "CANCELLED"}:
                raise KeyboardInterrupt
            same(
                verdict,
                {"qualification": "linux-ci-functional", "result": "PASS", **linux_audit.COUNTS},
            )
            require(not capture.getvalue(), "unexpected_output")
            output = linux_audit.encode(verdict).decode("ascii")
    except (KeyboardInterrupt, SystemExit):
        print("QUALIFICATION_CANCELLED", flush=True)
        return 1
    except BaseException:
        print(FAILURES.get(linux_ci.STEP.get(), "QUALIFICATION_REJECTED"), flush=True)
        return 1
    finally:
        linux_ci.STEP.reset(token)
    print(output, flush=True)
    return 0


if __name__ == "__main__":

    def interrupt(*_):
        raise KeyboardInterrupt

    os.umask(0o077)
    signal.signal(signal.SIGTERM, interrupt)
    signal.signal(signal.SIGALRM, interrupt)
    signal.alarm(33 * 60)
    sys.exit(main())
