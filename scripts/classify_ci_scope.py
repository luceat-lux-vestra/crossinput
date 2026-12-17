#!/usr/bin/env python3
"""Fail-closed PR/push scope classifier for CrossInput two-tier CI."""

from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
from pathlib import Path

SHA_RE = re.compile(r"[0-9a-f]{40}\Z")
DOC_EXACT = frozenset({"README.md", "CONTRIBUTING.md", "AGENTS.md"})
DOC_MD_RE = re.compile(r"^docs/.*\.md\Z")
FULL_LABEL = "run-full-e2e"
VALID_STATUSES = frozenset({
    "added", "modified", "removed", "renamed", "copied", "changed", "unchanged",
})


def _b(value: bool) -> str:
    return "true" if value else "false"


def _fail_closed(reason: str) -> dict[str, str]:
    print(f"::warning::CI scope classification fell back fail-closed: {reason}",
          file=sys.stderr)
    return {
        "scope_valid": "false",
        "unrelated_label": "false",
        "full_qualification": "true",
        "docs_only": "false",
        "macos_required": "true",
        "android_required": "true",
        "pr_draft": "false",
    }


def _safe_path(value: object) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError("missing changed-file path")
    if value.startswith("/") or ".." in value.split("/"):
        raise ValueError(f"unsafe changed-file path: {value!r}")
    return value


def _is_doc_path(path: str) -> bool:
    return path in DOC_EXACT or DOC_MD_RE.fullmatch(path) is not None


def _extract_paths(
    pull: dict,
    pages: list,
    expected_head: str,
    expected_base: str = "",
    pull_after: dict | None = None,
) -> set[str]:
    if SHA_RE.fullmatch(expected_head or "") is None:
        raise ValueError("invalid expected PR HEAD")
    if not isinstance(pull, dict) or not isinstance(pull.get("head"), dict):
        raise ValueError("missing PR metadata")
    if pull["head"].get("sha") != expected_head:
        raise ValueError("PR HEAD changed during scope classification")
    if expected_base:
        if SHA_RE.fullmatch(expected_base) is None:
            raise ValueError("invalid expected PR base")
        if not isinstance(pull.get("base"), dict) or pull["base"].get("sha") != expected_base:
            raise ValueError("PR base changed during scope classification")
    if pull_after is not None:
        if (
            not isinstance(pull_after, dict)
            or not isinstance(pull_after.get("head"), dict)
            or not isinstance(pull_after.get("base"), dict)
            or pull_after["head"].get("sha") != pull["head"].get("sha")
            or pull_after["base"].get("sha") != (pull.get("base") or {}).get("sha")
            or pull_after.get("changed_files") != pull.get("changed_files")
        ):
            raise ValueError("PR metadata shifted during changed-file listing")
    if not isinstance(pull.get("draft"), bool):
        raise ValueError("missing or invalid PR draft boolean")
    count = pull.get("changed_files")
    if type(count) is not int or count <= 0 or count > 3000:
        raise ValueError(f"unsupported PR changed_files count: {count!r}")
    if (
        not isinstance(pages, list)
        or not pages
        or not all(isinstance(page, list) for page in pages)
    ):
        raise ValueError("invalid paginated changed-file listing")
    entries = [entry for page in pages for entry in page]
    if len(entries) != count:
        raise ValueError(f"incomplete changed-file listing: {len(entries)} != {count}")

    seen: set[str] = set()
    paths: set[str] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("malformed changed-file entry")
        filename = _safe_path(entry.get("filename"))
        if filename in seen:
            raise ValueError(f"duplicate changed-file entry: {filename!r}")
        seen.add(filename)
        status = entry.get("status")
        if status not in VALID_STATUSES:
            raise ValueError(f"unknown changed-file status: {status!r}")
        paths.add(filename)
        if status == "renamed":
            paths.add(_safe_path(entry.get("previous_filename")))
    return paths


def classify_scope(
    *,
    event: str,
    action: str,
    label: str,
    pull: dict | None,
    pages: list | None,
    expected_head: str,
    expected_base: str = "",
    pull_after: dict | None = None,
) -> dict[str, str]:
    if event != "pull_request":
        return {
            "scope_valid": "true",
            "unrelated_label": "false",
            "full_qualification": "true",
            "docs_only": "false",
            "macos_required": "true",
            "android_required": "true",
            "pr_draft": "false",
        }

    if action in {"labeled", "unlabeled"} and label.lower() != FULL_LABEL:
        return {
            "scope_valid": "true",
            "unrelated_label": "true",
            "full_qualification": "false",
            "docs_only": "false",
            "macos_required": "false",
            "android_required": "false",
            "pr_draft": "false",
        }

    try:
        if pull is None or pages is None:
            raise ValueError("missing pull or pages payload")
        paths = _extract_paths(
            pull, pages, expected_head, expected_base=expected_base, pull_after=pull_after
        )
        raw_labels = pull.get("labels")
        if not isinstance(raw_labels, list):
            raise ValueError("missing PR labels list")
        label_names: set[str] = set()
        for item in raw_labels:
            if not isinstance(item, dict):
                raise ValueError("malformed PR label entry")
            name = item.get("name")
            if not isinstance(name, str) or not name:
                raise ValueError("malformed PR label name")
            label_names.add(name)
        is_draft = bool(pull["draft"])
        full_qualification = (not is_draft) and any(
            n.lower() == FULL_LABEL for n in label_names
        )
        if full_qualification:
            return {
                "scope_valid": "true",
                "unrelated_label": "false",
                "full_qualification": "true",
                "docs_only": "false",
                "macos_required": "true",
                "android_required": "true",
                "pr_draft": _b(is_draft),
            }
        docs_only = all(_is_doc_path(p) for p in paths)
        if docs_only:
            return {
                "scope_valid": "true",
                "unrelated_label": "false",
                "full_qualification": "false",
                "docs_only": "true",
                "macos_required": "false",
                "android_required": "false",
                "pr_draft": _b(is_draft),
            }
        macos_required = not all(p.startswith("android/") for p in paths)
        android_required = not all(p.startswith("apps/macos/") for p in paths)
        return {
            "scope_valid": "true",
            "unrelated_label": "false",
            "full_qualification": "false",
            "docs_only": "false",
            "macos_required": _b(macos_required),
            "android_required": _b(android_required),
            "pr_draft": _b(is_draft),
        }
    except Exception as error:
        return _fail_closed(str(error))


def _load_json(path: str | None):
    if not path:
        return None
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _self_test() -> int:
    head = "a" * 40
    base = "c" * 40
    other = "b" * 40

    def pr(files, *, draft=False, labels=(), head_sha=head, base_sha=base, changed_files=None):
        return (
            {
                "head": {"sha": head_sha},
                "base": {"sha": base_sha},
                "draft": draft,
                "labels": [{"name": name} for name in labels],
                "changed_files": len(files) if changed_files is None else changed_files,
            },
            [[{"filename": f, "status": "modified"} for f in files]],
        )

    assert classify_scope(
        event="push", action="", label="", pull=None, pages=None, expected_head=""
    ) == {
        "scope_valid": "true",
        "unrelated_label": "false",
        "full_qualification": "true",
        "docs_only": "false",
        "macos_required": "true",
        "android_required": "true",
        "pr_draft": "false",
    }

    assert classify_scope(
        event="pull_request", action="labeled", label="bug",
        pull=None, pages=None, expected_head=head, expected_base=base,
    ) == {
        "scope_valid": "true",
        "unrelated_label": "true",
        "full_qualification": "false",
        "docs_only": "false",
        "macos_required": "false",
        "android_required": "false",
        "pr_draft": "false",
    }

    assert classify_scope(
        event="pull_request", action="unlabeled", label="bug",
        pull=None, pages=None, expected_head=head, expected_base=base,
    ) == {
        "scope_valid": "true",
        "unrelated_label": "true",
        "full_qualification": "false",
        "docs_only": "false",
        "macos_required": "false",
        "android_required": "false",
        "pr_draft": "false",
    }

    p, pg = pr(["android/helper/Foo.kt"])
    assert classify_scope(
        event="pull_request", action="unlabeled", label=FULL_LABEL,
        pull=p, pages=pg, expected_head=head, expected_base=base,
    ) == {
        "scope_valid": "true",
        "unrelated_label": "false",
        "full_qualification": "false",
        "docs_only": "false",
        "macos_required": "false",
        "android_required": "true",
        "pr_draft": "false",
    }

    p, pg = pr(["android/helper/Foo.kt"], labels=[FULL_LABEL])
    assert classify_scope(
        event="pull_request", action="labeled", label=FULL_LABEL,
        pull=p, pages=pg, expected_head=head, expected_base=base,
    ) == {
        "scope_valid": "true",
        "unrelated_label": "false",
        "full_qualification": "true",
        "docs_only": "false",
        "macos_required": "true",
        "android_required": "true",
        "pr_draft": "false",
    }

    p, pg = pr(["android/helper/Foo.kt"], labels=["RUN-FULL-E2E"])
    assert classify_scope(
        event="pull_request", action="labeled", label="RUN-FULL-E2E",
        pull=p, pages=pg, expected_head=head, expected_base=base,
    ) == {
        "scope_valid": "true",
        "unrelated_label": "false",
        "full_qualification": "true",
        "docs_only": "false",
        "macos_required": "true",
        "android_required": "true",
        "pr_draft": "false",
    }

    p, pg = pr(["android/helper/Foo.kt"], draft=True, labels=[FULL_LABEL])
    assert classify_scope(
        event="pull_request", action="synchronize", label="",
        pull=p, pages=pg, expected_head=head, expected_base=base,
    ) == {
        "scope_valid": "true",
        "unrelated_label": "false",
        "full_qualification": "false",
        "docs_only": "false",
        "macos_required": "false",
        "android_required": "true",
        "pr_draft": "true",
    }

    p, pg = pr(["apps/macos/Sources/App/Foo.swift"])
    assert classify_scope(
        event="pull_request", action="synchronize", label="",
        pull=p, pages=pg, expected_head=head, expected_base=base,
    ) == {
        "scope_valid": "true",
        "unrelated_label": "false",
        "full_qualification": "false",
        "docs_only": "false",
        "macos_required": "true",
        "android_required": "false",
        "pr_draft": "false",
    }

    p, pg = pr(["README.md", "docs/roadmap.md", "CONTRIBUTING.md", "AGENTS.md"])
    assert classify_scope(
        event="pull_request", action="opened", label="",
        pull=p, pages=pg, expected_head=head, expected_base=base,
    ) == {
        "scope_valid": "true",
        "unrelated_label": "false",
        "full_qualification": "false",
        "docs_only": "true",
        "macos_required": "false",
        "android_required": "false",
        "pr_draft": "false",
    }

    p, pg = pr(["docs/roadmap.md", "protocol/protocol.md"])
    assert classify_scope(
        event="pull_request", action="opened", label="",
        pull=p, pages=pg, expected_head=head, expected_base=base,
    ) == {
        "scope_valid": "true",
        "unrelated_label": "false",
        "full_qualification": "false",
        "docs_only": "false",
        "macos_required": "true",
        "android_required": "true",
        "pr_draft": "false",
    }

    p, pg = pr(["apps/macos/Sources/App/Foo.swift"], head_sha=other)
    assert classify_scope(
        event="pull_request", action="synchronize", label="",
        pull=p, pages=pg, expected_head=head, expected_base=base,
    ) == {
        "scope_valid": "false",
        "unrelated_label": "false",
        "full_qualification": "true",
        "docs_only": "false",
        "macos_required": "true",
        "android_required": "true",
        "pr_draft": "false",
    }

    p, pg = pr(["android/helper/Foo.kt"], base_sha=other)
    assert classify_scope(
        event="pull_request", action="synchronize", label="",
        pull=p, pages=pg, expected_head=head, expected_base=base,
    )["scope_valid"] == "false"

    p_bad_label, pg_bad_label = pr(["android/helper/Foo.kt"])
    p_bad_label["labels"] = [{}]
    assert classify_scope(
        event="pull_request", action="synchronize", label="",
        pull=p_bad_label, pages=pg_bad_label, expected_head=head, expected_base=base,
    )["scope_valid"] == "false"

    p_after_shift, pg_after_shift = pr(["android/helper/Foo.kt"], base_sha=other)
    p_orig, _ = pr(["android/helper/Foo.kt"], base_sha=base)
    assert classify_scope(
        event="pull_request", action="synchronize", label="",
        pull=p_orig, pages=pg_after_shift, expected_head=head, expected_base=base,
        pull_after=p_after_shift,
    )["scope_valid"] == "false"

    p, pg = pr(["android/helper/Foo.kt"], changed_files=2)
    assert classify_scope(
        event="pull_request", action="synchronize", label="",
        pull=p, pages=pg, expected_head=head, expected_base=base,
    ) == {
        "scope_valid": "false",
        "unrelated_label": "false",
        "full_qualification": "true",
        "docs_only": "false",
        "macos_required": "true",
        "android_required": "true",
        "pr_draft": "false",
    }

    p, pg = (
        {
            "head": {"sha": head},
            "draft": False,
            "labels": [],
            "changed_files": 1,
        },
        [[{
            "filename": "android/helper/New.kt",
            "previous_filename": "apps/macos/Old.swift",
            "status": "renamed",
        }]],
    )
    assert classify_scope(
        event="pull_request", action="synchronize", label="",
        pull=p, pages=pg, expected_head=head,
    )["macos_required"] == "true"

    with tempfile.TemporaryDirectory() as tmp:
        bad = Path(tmp) / "bad.json"
        bad.write_text("{not json", encoding="utf-8")
        try:
            _load_json(str(bad))
            raise AssertionError("expected JSON error")
        except json.JSONDecodeError:
            pass

    print("classify_ci_scope self-test: PASS")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--event", default="")
    parser.add_argument("--action", default="")
    parser.add_argument("--label", default="")
    parser.add_argument("--pull", default="")
    parser.add_argument("--pull-after", default="")
    parser.add_argument("--pages", default="")
    parser.add_argument("--expected-head", default="")
    parser.add_argument("--expected-base", default="")
    args = parser.parse_args()

    if args.self_test:
        return _self_test()

    try:
        pull = _load_json(args.pull) if args.pull else None
        pull_after = _load_json(args.pull_after) if args.pull_after else None
        pages = _load_json(args.pages) if args.pages else None
        result = classify_scope(
            event=args.event,
            action=args.action,
            label=args.label,
            pull=pull,
            pages=pages,
            expected_head=args.expected_head,
            expected_base=args.expected_base,
            pull_after=pull_after,
        )
    except Exception as error:
        result = _fail_closed(str(error))

    for key, value in result.items():
        print(f"{key}={value}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
