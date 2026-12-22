"""Offline launcher contracts. Import and exercise without a Tk display."""

import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
from scripts import launch_offline_demo as demo
from scripts import run_offline_demo_report as report


@pytest.mark.parametrize("decision", ["negative", "missing"])
def test_stops_supply_only_authority_and_independent_day(decision: str) -> None:
    selection = demo.Selection(decision=decision)
    expected = ["--daily-profile", "reference", "--decision-aware"]
    if decision == "negative":
        expected.append("negative")
    assert selection.arguments() == expected


def test_fresh_decision_per_attempt(storage: Path) -> None:
    selection = demo.Selection()
    with pytest.raises(ValueError, match="decision"):
        selection.arguments()
    selection.decision = "positive"
    with pytest.raises(ValueError, match="Confirm"):
        selection.arguments()
    selection.acknowledged = True
    session = demo.Launcher(selection)
    with patch.object(subprocess, "Popen", side_effect=OSError("private")) as popen:
        assert "start" in session.start()
        popen.assert_called_once()
    assert not session.running
    assert selection == demo.Selection()


@pytest.fixture
def storage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(demo, "demo_directory", lambda: tmp_path)
    if sys.platform != "win32":
        monkeypatch.setattr(report, "_local_volume", lambda drive: True)
        monkeypatch.setattr(report, "_unredirected", Path.lstat)
        monkeypatch.setattr(demo, "PYTHON", Path(sys.executable))
    return tmp_path


@pytest.mark.parametrize("mw", [0, 2, 3, 7])
@pytest.mark.parametrize("coverage", [False, True])
def test_positive(mw: int, coverage: bool) -> None:
    (label,) = [label for label in demo.SCENARIOS if label.startswith(f"{mw} MW")]
    expected = [
        "--daily-profile",
        "reference",
        "--decision-aware",
        "positive",
        "--synthetic-consumption-csv",
        f"scenario-{mw}mw.csv",
        "--declare-consumption-available-at",
        "2026-10-01T09:00:00Z",
    ]
    selection = demo.Selection(label, "positive", True, coverage)
    assert selection.arguments() == expected + (["--show-coverage"] if coverage else [])
    selection.change_scenario("2 MW — Equal to commitment")
    assert selection == demo.Selection("2 MW — Equal to commitment")


def test_unknown_and_unselected() -> None:
    with patch.object(subprocess, "Popen") as spawn:
        for selection in (
            demo.Selection("../file", "positive", True),
            demo.Selection(coverage=True),
            demo.Selection(decision="positive"),
        ):
            assert demo.Launcher(selection).start()
            assert not selection.acknowledged and not selection.decision
        spawn.assert_not_called()


@pytest.mark.parametrize("choice", ["missing", "negative", "positive"])
def test_process_lifecycle(storage: Path, choice: str) -> None:
    session = demo.Launcher(demo.Selection(decision=choice, acknowledged=True, coverage=True))
    with (
        patch.object(subprocess, "Popen") as spawn,
        patch.object(demo, "open_report") as opening,
        patch.object(report, "_consumption_path", side_effect=AssertionError),
        patch.object(Path, "open", side_effect=AssertionError),
        patch.dict(os.environ, ENERGY_RUN_OPENAI_INTEGRATION="1", LANGSMITH_TRACING="true"),
    ):
        spawn.return_value.poll.side_effect = [None, 0]
        assert "Running" in session.start()
        assert (session.running, session.selection) == (True, demo.Selection())
        assert session.poll() is None
        session.start()
        spawn.assert_called_once()
        opening.assert_not_called()
        (args,) = spawn.call_args.args
        kwargs = spawn.call_args.kwargs
        assert kwargs["shell"] is False and kwargs["cwd"] == demo.ROOT
        assert "ENERGY_RUN_OPENAI_INTEGRATION" not in kwargs["env"]
        assert "LANGSMITH_TRACING" not in kwargs["env"]
        assert args[:4] == [str(demo.PYTHON), "-I", "-B", str(demo.REPORT)]
        assert (
            demo.REPORT
            == Path(__file__).resolve().parents[3] / "scripts/run_offline_demo_report.py"
        )
        assert ("--show-coverage" in args) == (choice == "positive")
        assert ("--synthetic-consumption-csv" in args) == (choice == "positive")
        assert args[-2] == "--output"
        path = Path(args[-1])
        assert path.parent == storage and path.match("Aram-report-*.html")
        assert not path.exists()
        with open(path, "xb") as f:
            f.write(b"new")
        result = session.poll()
        assert result and "created" in result
        assert not session.running and session.poll() is None
        opening.assert_called_once_with(path)
        session.selection.decision = "negative"
        assert "Running" in session.start()
        second = Path(spawn.call_args.args[0][-1])
        assert second != path and not second.exists()
        spawn.return_value.poll.side_effect = [1]
        assert session.poll()
        opening.assert_called_once_with(path)


@pytest.mark.parametrize(
    "fault", ["missing", "empty", "directory", "redirected", "browser", 1, 2, -1]
)
def test_completion_checks(storage: Path, fault: str | int) -> None:
    session = demo.Launcher(demo.Selection(decision="positive", acknowledged=True))
    with (
        patch.object(subprocess, "Popen") as spawn,
        patch.object(demo, "open_report") as opening,
    ):
        session.start()
        output = Path(spawn.call_args.args[0][-1])
        spawn.return_value.poll.return_value = fault if isinstance(fault, int) else 0
        if fault == "directory":
            output.mkdir()
        elif fault != "missing":
            output.write_bytes(b"" if fault == "empty" else b"keep")
        opening.side_effect = OSError("private")
        if fault == "redirected":
            with patch.object(report, "_unredirected", side_effect=ValueError("private")):
                message = session.poll()
        else:
            message = session.poll()
        assert message and "private" not in message and not session.running
        if fault == "browser":
            assert "created" in message and output.name in message
            assert output.read_bytes() == b"keep"
        else:
            opening.assert_not_called()


@pytest.mark.parametrize("fault", ["PYTHON", "REPORT", "collision", "remote", "missing"])
def test_no_start_on_bad_setup(storage: Path, fault: str, monkeypatch: pytest.MonkeyPatch) -> None:
    old = storage / "Aram-report-abcd.html"
    old.write_bytes(b"old")
    if fault == "collision":
        monkeypatch.setattr(demo, "uuid4", lambda: Mock(hex="abcd"))
    elif fault == "remote":
        monkeypatch.setattr(report, "_local_volume", lambda drive: False)
    elif fault == "missing":
        monkeypatch.setattr(demo, "demo_directory", lambda: storage / "missing")
    else:
        monkeypatch.setattr(demo, fault, storage / "missing")
    session = demo.Launcher(demo.Selection(decision="negative"))
    with patch.object(subprocess, "Popen") as spawn:
        assert session.start() and not session.running
        spawn.assert_not_called()
        assert old.read_bytes() == b"old" and not session.selection.decision


def test_wrapper() -> None:
    raw = (demo.ROOT / "scripts/launch_offline_demo.cmd").read_bytes()
    # Git normalizes text to LF on portable checkouts.
    if b"\r" in raw:
        assert b"\n" not in raw.replace(b"\r\n", b"")
    cmd = raw.decode("ascii").lower()
    assert r'"%~dp0..\.venv\scripts\pythonw.exe"' in cmd
    assert r'"%~dp0launch_offline_demo.py"' in cmd
    assert "%*" not in cmd and "%1" not in cmd and "pip " not in cmd
    assert "if not exist" in cmd and "pause" in cmd


@pytest.mark.skipif(sys.platform != "win32", reason="Native Windows storage and locked interpreter")
def test_real_process_matches_direct_report(storage: Path) -> None:
    assert demo.PYTHON == demo.ROOT / ".venv/Scripts/python.exe"
    (storage / "scenario-3mw.csv").write_bytes(
        (demo.ROOT / "scripts/fixtures/proposal_consumption_history.csv").read_bytes()
    )
    direct = storage / "direct.html"
    subprocess.run(
        [
            str(demo.PYTHON),
            "-I",
            "-B",
            str(demo.REPORT),
            "--daily-profile",
            "reference",
            "--decision-aware",
            "positive",
            "--synthetic-consumption-csv",
            "scenario-3mw.csv",
            "--declare-consumption-available-at",
            "2026-10-01T09:00:00Z",
            "--output",
            str(direct),
        ],
        check=True,
        env=demo.offline_environment(),
        cwd=storage,
    )
    session = demo.Launcher(demo.Selection(decision="positive", acknowledged=True))
    with patch.object(demo, "open_report") as opening:
        assert "Running" in session.start()
        child = session._child
        assert child is not None
        child.wait(timeout=90)
        assert session.poll()
        opening.assert_called_once()
        assert Path(opening.call_args.args[0]).read_bytes() == direct.read_bytes()
