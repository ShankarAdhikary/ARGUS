"""Do the acceptance tests actually detect bugs? Break the code on purpose, in a temporary copy, and require a failure each time.

    python tests/acceptance/mutation_check.py      # uses ARGUS_TEST_PYTHON or the current interpreter
"""

import os, re, shutil, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
PY = os.environ.get("ARGUS_TEST_PYTHON", sys.executable)

# (file, regex, replacement, the criterion keyword that must fail)
MUTATIONS = [
    ("rules_engine.py", r"MAX_ALERTS_PER_RULE = 10", "MAX_ALERTS_PER_RULE = 1000", "broad_alert_rule"),
    ("report_signing.py", r"return hmac\.compare_digest\(sign\(.*\n", "return True\n", "single_byte"),
    ("geo_risk.py", r"if count >= high_cut and \(count > 1 or max\(ordered\) == 1\):", "if count >= high_cut:", "one_fir_is_not"),
    ("account_policy.py", r"def password_problems\(password: str, employee_id: str, name: str, banned: set\[str\]\) -> list\[str\]:\n", "def password_problems(password, employee_id, name, banned):\n    return []\n", "weak_passwords"),
    ("admin_reports_api.py", r'return "\'" \+ text if text\[:1\] in \(.*\) else text', "return text", "neutralises_spreadsheet"),
    ("geo_store.py", r"    if not cats and network\.isascii\(\).*\n        cats = \[network\]\n", "", "without_section_numbers"),
    ("case_planning_api.py", r"if patch\.due_on > current\[\"due_on\"\] and len\(\(patch\.reason or \"\"\)\.strip\(\)\) < 3:", "if False:", "moved_later_needs_a_reason"),
    ("case_planning_api.py", r"\{0: \"today\", 1: \"d1\", 3: \"d3\", 7: \"d7\"\}", '{0: "today", 1: "d1", 2: "d2", 3: "d3", 7: "d7"}', "reminders_go_out"),
    ("case_planning_api.py", r"if entry_date > today:", "if False:", "future"),
    ("user_admin_api.py", r"self_edit = str\(actor\[\"user_id\"\]\) == str\(target\[\"user_id\"\]\)", "self_edit = False", "cannot_deactivate_their_own"),
]

def run_once(work: Path) -> list[str]:
    env = {**os.environ, "ARGUS_ENV": "development", "PYTHONDONTWRITEBYTECODE": "1"}
    p = subprocess.run([PY, "-m", "pytest", "-q", "-p", "no:warnings", "-p", "no:cacheprovider", "-rf", "--tb=no", "--ignore-glob=*argus_gap*", "tests/unit/acceptance"], cwd=work, env=env, capture_output=True, text=True, timeout=300)
    return [l for l in p.stdout.splitlines() if l.startswith("FAILED ")]

def main() -> int:
    caught = 0
    for f, pattern, repl, keyword in MUTATIONS:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "app"
            shutil.copytree(ROOT, work, ignore=shutil.ignore_patterns("__pycache__", "uploads", "backups", "data", "vault", "nginx", "*.json", ".pytest_cache", "vendor"), symlinks=True)
            shutil.copytree(ROOT / "data", work / "data")
            src = (work / f).read_text()
            new, n = re.subn(pattern, repl, src, count=1)
            if n == 0:
                print(f"SKIP  {f}: pattern not found (code changed?)"); continue
            (work / f).write_text(new)
            failed = run_once(work)
            hit = [l for l in failed if keyword in l]
            print(f"{'CAUGHT' if hit else 'MISSED'}  {f}: {len(failed)} test(s) failed" + ("" if hit else f"  (expected one matching '{keyword}'; got {[l[:90] for l in failed]})"))
            caught += bool(hit)
    print(f"\n{caught}/{len(MUTATIONS)} deliberate bugs were caught.")
    return 0 if caught == len(MUTATIONS) else 1

if __name__ == "__main__":
    sys.exit(main())
