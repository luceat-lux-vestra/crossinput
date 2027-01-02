"""Canonical path confinement for static reads inside a selected checkout.

Explicit evidence/output paths are not repository-relative and do not use this
helper. This is a static inspection boundary, not an atomic defense against
concurrent replacement of files or directories after resolution.
"""
import os
import stat
from collections import deque
from pathlib import Path


class RepositoryPathError(RuntimeError):
    """A repository-relative path cannot be safely resolved."""


class RepositoryEscapeError(RepositoryPathError):
    """A canonical path crosses the selected root boundary."""


def link_parts(target, root_alias, canonical_root, relative):
    if not target.is_absolute():
        return target.parts
    # An absolute internal link can use the explicitly selected spelling or
    # its canonical location, but not a third-party alias outside that root.
    for prefix in sorted((canonical_root, root_alias), key=lambda path: len(path.parts), reverse=True):
        if target.is_relative_to(prefix):
            return target.relative_to(prefix).parts
    raise RepositoryEscapeError(f"{relative}: path resolves outside selected root")


def selected_directory(root):
    """Preserve the OS meaning of an explicit root, including link/../ paths."""
    alias = Path(root).absolute()
    selected = alias.stat()
    if not stat.S_ISDIR(selected.st_mode):
        raise RepositoryPathError("selected root is not a directory")
    canonical = alias.resolve(strict=True)
    if not os.path.samestat(selected, canonical.stat()):
        raise RepositoryPathError("selected root differs from native resolution")
    return alias, canonical


def verify_native_resolution(original, resolved, links, parent_steps, relative):
    """Validate kernel pathname semantics only after the static chain is confined."""
    # Path strips lexical dots and trailing separators. An invalid target such
    # as regular-file/../valid.yml or valid.yml/ must not become a successful
    # read just because its manually resolved spelling is inside the root.
    for directory in parent_steps:
        # A native parent step requires an existing directory even when the
        # final normalized entry is absent. Static confinement is already done.
        if not directory.is_dir():
            raise RepositoryPathError(f"{relative}: invalid native parent step")
    for link, intermediate in links:
        try:
            link.stat()
        except FileNotFoundError:
            # A final confined dangling link (including a chain of final
            # links) is absence. A dangling ancestor cannot qualify a child.
            if intermediate:
                raise RepositoryPathError(f"{relative}: dangling intermediate link") from None
            continue
    try:
        native = original.stat()
    except FileNotFoundError:
        # Callers decide whether a genuinely absent repository entry is
        # required. A valid internal directory alias may also lack that entry.
        try:
            resolved.stat()
        except FileNotFoundError:
            return
        raise RepositoryPathError(f"{relative}: native repository path is absent")
    if not os.path.samestat(native, resolved.stat()):
        raise RepositoryPathError(f"{relative}: native repository path differs from resolution")


def contained_parent(current, canonical_root, relative):
    """Permit a native parent component only within the selected checkout."""
    if current == canonical_root:
        raise RepositoryEscapeError(f"{relative}: path resolves outside selected root")
    return current.parent


def contained_component(candidate, canonical_root, relative):
    """Resolve a non-link component without leaving the canonical root."""
    current = candidate.resolve()
    if not current.is_relative_to(canonical_root):
        raise RepositoryEscapeError(f"{relative}: path resolves outside selected root")
    return current


def walk_repository_path(root_alias, canonical_root, relative):
    """Expand the static link chain, recording targets for native validation."""
    current = canonical_root
    pending = deque(relative.parts)
    links = []
    parent_steps = []
    while pending:
        part = pending.popleft()
        if part == "..":
            parent_steps.append(current)
            current = contained_parent(current, canonical_root, relative)
            continue
        candidate = current / part
        if candidate.is_symlink():
            links.append((candidate, bool(pending)))
            if len(links) > 40:
                raise RepositoryPathError(f"{relative}: excessive repository symlinks")
            target = candidate.readlink()
            pending.extendleft(reversed(link_parts(target, root_alias, canonical_root, relative)))
            if target.is_absolute():
                current = canonical_root
            continue
        current = contained_component(candidate, canonical_root, relative)
    return current, links, parent_steps


def repository_path(root, *parts):
    """Resolve each component before reading; no external symlink traversal."""
    relative = Path(*parts)
    if relative.is_absolute() or ".." in relative.parts:
        raise RepositoryPathError(f"{relative}: unsafe repository-relative path")
    try:
        root_alias, canonical_root = selected_directory(root)
        current, links, parent_steps = walk_repository_path(root_alias, canonical_root, relative)
        verify_native_resolution(root_alias / relative, current, links, parent_steps, relative)
    except RepositoryPathError:
        raise
    except (OSError, RuntimeError) as error:
        raise RepositoryPathError(f"{relative}: cannot resolve repository path") from error
    return current
