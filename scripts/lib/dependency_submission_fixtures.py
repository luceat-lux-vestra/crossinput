"""Disposable filesystem lifecycle fixtures for the Android dependency adapter."""

import tempfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

FIXTURE_ORIGINAL_BYTES = b"original fixture bytes"


def restore_fixture_entry(entry, target):
    """Restore only this fixture's own link, never overwrite a replacement."""
    target.lstat()
    if entry.is_symlink() and entry.readlink() == target:
        entry.unlink()
    if entry.is_symlink() or entry.exists():
        raise FileExistsError(f"Fixture restoration would overwrite {entry}")
    target.rename(entry)


@contextmanager
def redirected_fixture_entry(entry, target):
    """Restore a moved fixture while retaining any original failure."""
    is_directory = entry.is_dir()
    entry.rename(target)
    try:
        entry.symlink_to(target, target_is_directory=is_directory)
        yield
    except BaseException as failure:
        try:
            restore_fixture_entry(entry, target)
        except OSError as restore_error:
            raise failure from restore_error
        raise
    else:
        restore_fixture_entry(entry, target)


def check_fixture_redirect_rollback(require):
    """Validate entering the redirect guard fails safely for files and directories."""
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        for name in ("file", "directory"):
            entry = root / name
            if name == "directory":
                entry.mkdir()
                probe = entry / "entry"
            else:
                probe = entry
            probe.write_bytes(FIXTURE_ORIGINAL_BYTES)
            target = root / (name + "-external")
            failure = OSError("synthetic symlink creation failure")
            try:
                with (patch.object(Path, "symlink_to", side_effect=failure),
                      redirected_fixture_entry(entry, target)):
                    raise AssertionError("fixture redirect unexpectedly succeeded")
            except OSError as error:
                require(error is failure, "fixture redirect changed the original error")
            require(probe.read_bytes() == FIXTURE_ORIGINAL_BYTES,
                    "fixture redirect did not restore original bytes")
            require(not target.exists(), "fixture redirect left the entry moved")


def fixture_restore_fault(entry, target, restore_error):
    """Inject a failure only during the restoration rename."""
    rename = Path.rename

    def fail_restore(path, destination):
        if path == target and destination == entry:
            raise restore_error
        return rename(path, destination)

    return patch.object(Path, "rename", new=fail_restore)


def check_fixture_restore_failure(require):
    """Filesystem cleanup errors must retain the original failure."""
    for failure_type in (RuntimeError, KeyboardInterrupt, SystemExit, GeneratorExit):
        with tempfile.TemporaryDirectory() as directory:
            entry = Path(directory) / "entry"
            target = entry.with_name("moved")
            entry.write_bytes(FIXTURE_ORIGINAL_BYTES)
            failure = failure_type("synthetic fixture failure")
            restore_error = OSError("synthetic restore failure")
            try:
                with (fixture_restore_fault(entry, target, restore_error),
                      redirected_fixture_entry(entry, target)):
                    raise failure
            except (RuntimeError, KeyboardInterrupt, SystemExit, GeneratorExit) as error:
                require(error is failure, "fixture cleanup replaced the original error")
                require(error.__cause__ is restore_error, "fixture cleanup lost the restore error")
            else:
                raise AssertionError("fixture cleanup failure was not reported")
            require(target.read_bytes() == FIXTURE_ORIGINAL_BYTES,
                    "failed fixture cleanup discarded the moved entry")
            require(not entry.exists(), "failed fixture cleanup unexpectedly restored the entry")

    check_fixture_cleanup_propagation(require)


def check_fixture_cleanup_propagation(require):
    """A new interruption or unexpected cleanup defect must propagate."""
    for failure_type in (KeyboardInterrupt, SystemExit, ValueError):
        with tempfile.TemporaryDirectory() as directory:
            entry = Path(directory) / "entry"
            target = entry.with_name("moved")
            entry.write_bytes(FIXTURE_ORIGINAL_BYTES)
            failure = RuntimeError("synthetic fixture failure")
            cleanup_error = failure_type("synthetic cleanup interruption or defect")
            try:
                with (fixture_restore_fault(entry, target, cleanup_error),
                      redirected_fixture_entry(entry, target)):
                    raise failure
            except (KeyboardInterrupt, SystemExit, ValueError) as error:
                require(error is cleanup_error, "unexpected cleanup failure was replaced")
                require(error.__context__ is failure, "cleanup failure lost the original context")
            else:
                raise AssertionError("unexpected cleanup failure was not reported")
            require(target.read_bytes() == FIXTURE_ORIGINAL_BYTES,
                    "unexpected cleanup failure discarded the moved entry")


def check_fixture_occupied_restore(require):
    """Cleanup must never overwrite a replacement path."""
    with tempfile.TemporaryDirectory() as directory:
        entry = Path(directory) / "entry"
        target = entry.with_name("moved")
        entry.write_bytes(FIXTURE_ORIGINAL_BYTES)
        try:
            with redirected_fixture_entry(entry, target):
                entry.unlink()
                entry.write_bytes(b"replacement")
        except FileExistsError as error:
            require("Fixture restoration would overwrite" in str(error),
                    "unexpected occupied fixture restoration error")
        else:
            raise AssertionError("fixture restoration overwrote a replacement entry")
        require(entry.read_bytes() == b"replacement", "replacement fixture was modified")
        require(target.read_bytes() == FIXTURE_ORIGINAL_BYTES, "original fixture was modified")
