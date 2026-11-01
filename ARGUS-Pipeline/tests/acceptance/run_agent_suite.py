"""Run ARGUS's acceptance criteria through the SDLC agent suite's TestingAgent.

    python tests/acceptance/run_agent_suite.py              # all tickets
    python tests/acceptance/run_agent_suite.py ARGUS-GEO    # one ticket

The agent derives one test per acceptance criterion (not per code path), writes them under tests/unit/acceptance/, and runs them through a real
CI step (pytest). It never marks anything complete on its own say-so: a ticket completes only when every criterion's test passed. The two
ARGUS-GAP tickets are deliberate: no criteria, and a criterion with no check. Both must come out BLOCKED.

The agent suite is a separate project: https://github.com/zubertaj123/sdlc-agent-suite (set SDLC_AGENT_SUITE to where it is cloned).
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent                       # ARGUS-Pipeline
OUT_DIR = ROOT / "tests" / "unit" / "acceptance"
SUITE = Path(os.environ.get("SDLC_AGENT_SUITE", Path.home() / "tools" / "sdlc-agent-suite"))
sys.path.insert(0, str(SUITE))
sys.path.insert(0, str(HERE))

from sdlc import InMemoryTracker, TestingAgent, TestOutcome, Ticket  # noqa: E402
from criteria import CHECKS, TICKETS  # noqa: E402


class FileRepository:
    """Repository protocol over the ARGUS test folder. It only ever writes inside tests/unit/acceptance/."""

    def __init__(self) -> None:
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        for old in OUT_DIR.glob("test_*.py"):           # regenerate from the criteria every run, so a removed criterion leaves no stale test
            old.unlink()
        self.written: dict[str, str] = {}
        self.current_branch = "working-tree"

    def _safe(self, path: str) -> Path:
        target = (ROOT / path).resolve()
        if OUT_DIR not in target.parents:
            raise PermissionError(f"agents may only write under {OUT_DIR}: {path}")
        return target

    def read(self, path: str):
        p = self._safe(path)
        return p.read_text() if p.exists() else None

    def write(self, path: str, content: str) -> None:
        p = self._safe(path); p.write_text(content); self.written[path] = content

    def branch(self, name: str) -> None:
        self.current_branch = name

    def diff(self) -> dict[str, str]:
        return dict(self.written)


class PytestCI:
    """CI protocol: really runs pytest, in the interpreter that has ARGUS's test dependencies."""

    def __init__(self) -> None:
        self.python = os.environ.get("ARGUS_TEST_PYTHON", sys.executable)

    def run_tests(self, paths: list[str] | None = None) -> TestOutcome:
        env = {**os.environ, "ARGUS_ENV": "development", "PYTHONDONTWRITEBYTECODE": "1"}
        cmd = [self.python, "-m", "pytest", "-q", "-p", "no:warnings", "-p", "no:cacheprovider", "-rf", "--tb=line", *(paths or [str(OUT_DIR)])]
        proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)
        text = proc.stdout + proc.stderr
        passed = int((re.search(r"(\d+) passed", text) or [0, 0])[1])
        failed = int((re.search(r"(\d+) failed", text) or [0, 0])[1])
        errors = int((re.search(r"(\d+) error", text) or [0, 0])[1])
        failures = [ln[7:].strip() for ln in text.splitlines() if ln.startswith("FAILED ")]
        if proc.returncode not in (0, 1) or (not passed and not failed and not errors):
            failures.append(f"pytest did not run cleanly (exit {proc.returncode}): {text.strip().splitlines()[-1:] }")
            failed += 1
        return TestOutcome(passed=passed, failed=failed + errors, failures=failures)

    def lint(self) -> list[str]:
        return []


class ArgusTestAuthor:
    """TestAuthor protocol: one test file per criterion, with a real body from criteria.CHECKS. No body -> a test that fails on purpose."""

    def author(self, ticket: Ticket, criterion: str) -> tuple[str, str]:
        slug = re.sub(r"[^a-z0-9]+", "_", criterion.lower()).strip("_")[:48]
        path = f"tests/unit/acceptance/test_{ticket.key.lower().replace('-', '_')}__{slug}.py"
        body = CHECKS.get(criterion)
        if body is None:
            src = f'def test_{slug}():\n    raise AssertionError("no executable check is bound to this criterion: {criterion}")\n'
        else:
            indented = "\n".join(("    " + ln if ln.strip() else ln) for ln in body.strip("\n").splitlines())
            src = f'"""{ticket.key}: {criterion}"""\n\n\ndef test_{slug}():\n{indented}\n'
        return path, src


def main(argv: list[str]) -> int:
    wanted = set(argv)
    tracker = InMemoryTracker([Ticket(k, title, title, list(criteria)) for k, (title, criteria) in TICKETS.items() if not wanted or k in wanted])
    repo, ci = FileRepository(), PytestCI()
    agent = TestingAgent(tracker, repo, ci, ArgusTestAuthor())
    rows, bad = [], 0
    for key in [k for k in TICKETS if not wanted or k in wanted]:
        run = agent.run(key)
        expected_blocked = key.startswith("ARGUS-GAP")
        ok = run.outcome == ("blocked" if expected_blocked else "completed")
        bad += not ok
        t = run.final_tests
        rows.append((key, run.outcome, len(TICKETS[key][1]), f"{t.passed}/{t.total}" if t else "-", "OK" if ok else "UNEXPECTED", run.reason))
    print(f"\n{'ticket':<14} {'agent outcome':<11} {'criteria':>8} {'tests':>7}  verdict   reason")
    for r in rows:
        print(f"{r[0]:<14} {r[1]:<11} {r[2]:>8} {r[3]:>7}  {r[4]:<9} {r[5]}")
    for gap in OUT_DIR.glob("test_argus_gap*.py"):      # the deliberate-gap tests fail on purpose: never leave them where the normal suite would collect them
        gap.unlink()
    print(f"\n{len(rows) - bad}/{len(rows)} tickets behaved as required (the GAP tickets are meant to be BLOCKED).")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
