#!/usr/bin/env python3
"""Run managed actionlint with exact local-call semantics on a temporary mirror.

GitHub's dedicated same-repository spelling is normalized only for the reviewed
Java LTS resolver until actionlint understands it natively. No lint diagnostics
are suppressed, and zizmor still inspects the real checked-out workflows.
"""
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CALL = re.compile(r"(?m)^(    uses: )\$/([.]github/workflows/java-lts[.]yml)([ \t]*(?:#.*)?)$")


def normalize(source):
    return CALL.sub(lambda match: match[1] + "./" + match[2] + match[3], source)


def main():
    binary = Path(sys.argv[1]).resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="crossinput-actionlint-") as name:
        root = Path(name)
        mirror = root / ".github"
        shutil.copytree(ROOT / ".github", mirror, symlinks=True)
        workflows = sorted((mirror / "workflows").glob("*.y*ml"))
        if not workflows or any(path.is_symlink() or not path.is_file() for path in workflows):
            raise SystemExit("missing or unsafe workflow inventory")
        for path in workflows:
            source = path.read_text(encoding="utf-8")
            normalized = normalize(source)
            if normalized != source:
                path.write_text(normalized, encoding="utf-8")
        subprocess.run(["git", "init", "-q", str(root)], check=True)
        subprocess.run([str(binary), "-no-color", *map(str, workflows)], cwd=root, check=True)
        # Missing output must still fail the actual local-workflow linter.
        probe = mirror / "workflows/invalid-lts-caller.yml"
        probe.write_text(normalize(
            'name: Negative local-call control\non: workflow_dispatch\npermissions: {}\njobs:\n'
            '  resolve:\n    uses: $/.github/workflows/java-lts.yml\n    permissions: {}\n'
            '  consume:\n    needs: resolve\n    runs-on: ubuntu-latest\n'
            '    steps:\n      - env:\n          VALUE: $' + '{{ needs.resolve.outputs.missing }}\n'
            '        run: echo "$VALUE"\n'
        ), encoding="utf-8")
        invalid = subprocess.run([str(binary), "-no-color", str(probe)], cwd=root,
                                 text=True, capture_output=True)
        diagnostic = invalid.stdout + invalid.stderr
        if invalid.returncode == 0 or "missing" not in diagnostic or probe.name not in diagnostic:
            raise SystemExit("actionlint accepted an invalid local output or failed for an unrelated reason")
    print("Full workflow semantics and local resolver negative control passed")


if __name__ == "__main__":
    main()
