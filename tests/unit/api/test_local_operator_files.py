"""Local name, volume and unredirected file checks for independent operator commands."""

import stat
import sys
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
from scripts import _local_operator_files as local
from scripts import run_consumer_load_forecast as cli
from scripts import run_offline_demo_report as report


def test_report_lookup_remains_patchable() -> None:
    assert report._plain_name is local._plain_name
    with patch.object(local, "_local_volume", return_value=False) as check:
        assert not report._local_volume("C:")
        check.assert_called_once_with("C:", platform=sys.platform)
    assert report._unredirected is local._unredirected


@pytest.mark.parametrize(
    "name",
    [
        "",
        ".",
        "..",
        "../bad.csv",
        "a\\b.csv",
        "x:y.csv",
        "NUL.csv",
        "CON.csv",
        "lpt1.csv",
        "COM1.csv",
        "name.csv ",
        "name.csv.",
        "a?.csv",
        "a*.csv",
        "a\n.csv",
        "\\\\net\\file.csv",
    ],
)
def test_unsafe_names_do_not_reach_filesystem(name: str, tmp_path: Path) -> None:
    assert not local._plain_name(name)
    with patch.object(local, "_unredirected") as probe, pytest.raises(ValueError):
        cli._input(str(tmp_path), name)
    probe.assert_not_called()


@pytest.mark.parametrize(
    "folder",
    [
        r"\\host\share\dir",
        r"\\?\C:\dir",
        r"\\.\C:\dir",
        "relative",
        "C:folder",
        r"C:\test\..\dir",
        r"C:\dir:stream",
        r"C:\nul\dir",
    ],
)
def test_directory_rejected_before_probe(folder: str) -> None:
    with patch.object(local, "_unredirected") as probe, pytest.raises(ValueError):
        cli._input(folder, "a.csv")
    probe.assert_not_called()


def test_unverified_drive_rejected_before_probing(tmp_path: Path) -> None:
    with (
        patch.object(local, "_local_volume", return_value=False),
        patch.object(local, "_unredirected") as probe,
        patch.object(Path, "resolve") as resolve,
        pytest.raises(ValueError),
    ):
        cli._input(str(tmp_path), "private.csv")
    probe.assert_not_called()
    resolve.assert_not_called()


@pytest.mark.skipif(sys.platform != "win32", reason="Native Windows storage")
def test_registered_worktree_rejected_without_entering_it(tmp_path: Path) -> None:
    with patch.object(local, "_unredirected") as probe:
        with pytest.raises(ValueError):
            cli._input(str(cli._ROOT / "scripts"), "private.csv")
        with patch.object(cli, "_worktrees", return_value=(tmp_path,)), pytest.raises(ValueError):
            cli._input(str(tmp_path / "child"), "private.csv")
    probe.assert_not_called()


@pytest.mark.skipif(sys.platform != "win32", reason="Native Windows storage")
@pytest.mark.parametrize("parent", [False, True])
def test_redirected_parent_or_input(tmp_path: Path, parent: bool) -> None:
    source = tmp_path / "input.csv"
    source.touch()
    original = local._unredirected

    def inspect(path: Path) -> object:
        if path == (tmp_path if parent else source):
            with patch.object(
                Path,
                "lstat",
                return_value=Mock(
                    st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT, st_mode=stat.S_IFREG
                ),
            ):
                return original(path)
        return original(path)

    with patch.object(local, "_unredirected", side_effect=inspect), pytest.raises(ValueError):
        cli._input(str(tmp_path), source.name)


@pytest.mark.skipif(sys.platform != "win32", reason="Native Windows storage")
def test_directory_and_missing_file(tmp_path: Path) -> None:
    with pytest.raises((OSError, ValueError)):
        cli._input(str(tmp_path / "missing"), "file.csv")
    assert not (tmp_path / "missing").exists()
    (tmp_path / "folder.csv").mkdir()
    with pytest.raises(ValueError):
        cli._input(str(tmp_path), "folder.csv")
