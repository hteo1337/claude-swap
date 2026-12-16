"""Compare the release fixtures with the running claude-swap pin."""

from __future__ import annotations

import argparse
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import xml.etree.ElementTree as ET

RUNNING_PIN = "894e49a0180b16cc6a9f924e74349a2796996a69"
FORK = Path(__file__).resolve().parents[1]
OBSERVATIONS = "test_release_parity.py"


def run_source(source: Path, work: Path, *, baseline: bool) -> dict:
    output = work / "observations"
    output.mkdir(parents=True)
    env = {
        **os.environ,
        "PYTHONPATH": str(source / "src"),
        "TMPDIR": str(work),
        "CSWAP_PARITY_OUTPUT": str(output),
    }
    env.pop("GITHUB_ACTIONS", None)
    if baseline:
        env["CSWAP_PARITY_BASELINE"] = "1"
    else:
        env.pop("CSWAP_PARITY_BASELINE", None)
    subprocess.run(
        [sys.executable, "-m", "pytest", "-n", "0", "-q", "--tb=no",
         "--basetemp", str(work / "pytest"), f"tests/{OBSERVATIONS}"],
        cwd=source, env=env, check=True,
    )
    return {path.stem: json.loads(path.read_text(encoding="utf-8")) for path in output.glob("*.json")}


def run_quota(source: Path, quota: Path, work: Path) -> set[tuple[str, str]]:
    work.mkdir(parents=True)
    report = work / "quota.xml"
    env = {**os.environ, "CSWAP_COMPAT_SOURCE": str(source)}
    env.pop("VIRTUAL_ENV", None)
    subprocess.run(
        ["uv", "run", "--locked", "pytest", "-q", "--tb=no",
         "--junitxml", str(report), "tests/test_cswap_json_compat.py"],
        cwd=quota, env=env, check=True,
    )
    cases = ET.parse(report).getroot().findall(".//testcase")
    if not cases or any(list(case) for case in cases):
        raise SystemExit("QuotaSwap compatibility tests must all run and pass")
    return {(case.attrib["classname"], case.attrib["name"]) for case in cases}


def differences(before: object, after: object, path: str = "") -> set[str]:
    if isinstance(before, dict) and isinstance(after, dict):
        changed = {f"{path}/{key}" for key in before.keys() ^ after.keys()}
        for key in before.keys() & after.keys():
            changed.update(differences(before[key], after[key], f"{path}/{key}"))
        return changed
    if isinstance(before, list) and isinstance(after, list) and len(before) == len(after):
        changed = set()
        for index, (old, new) in enumerate(zip(before, after, strict=True)):
            changed.update(differences(old, new, f"{path}/{index}"))
        return changed
    return {path or "/"} if before != after else set()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quotaswap", required=True, type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="cswap-release-parity-") as folder:
        root = Path(folder)
        baseline = root / "running"
        archive = subprocess.check_output(["git", "archive", RUNNING_PIN], cwd=FORK)
        with tarfile.open(fileobj=io.BytesIO(archive)) as bundle:
            bundle.extractall(baseline, filter="data")
        (baseline / "tests" / OBSERVATIONS).write_bytes((FORK / "tests" / OBSERVATIONS).read_bytes())

        old = run_source(baseline, root / "old-tests", baseline=True)
        new = run_source(FORK, root / "new-tests", baseline=False)
        if not old or old.keys() != new.keys():
            raise SystemExit("Baseline and candidate observations differ in coverage")
        allowed = json.loads((FORK / "tests/release_parity_differences.json").read_text(encoding="utf-8"))
        changes = {name: paths for name in old if (paths := sorted(differences(old[name], new[name])))}
        expected = {name: spec["paths"] for name, spec in allowed.items()}
        for name in sorted(changes.keys() | expected.keys()):
            if changes.get(name) != expected.get(name):
                print(f"{name}: actual paths {changes.get(name)}, expected {expected.get(name)}", file=sys.stderr)
        if changes != expected:
            raise SystemExit("Unapproved or stale parity difference")
        for spec in allowed.values():
            if not spec.get("condition") or not spec.get("description"):
                raise SystemExit("A parity exception needs its release condition and rationale")

        old_quota = run_quota(baseline, args.quotaswap.resolve(), root / "old-quota")
        new_quota = run_quota(FORK, args.quotaswap.resolve(), root / "new-quota")
        if old_quota != new_quota:
            raise SystemExit("QuotaSwap harness coverage differs")
        print(f"{len(old)} fork observations matched except for {len(changes)} listed cases.")
        print(f"All {len(old_quota)} QuotaSwap compatibility cases passed against both revisions.")


if __name__ == "__main__":
    main()
