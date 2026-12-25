"""Offline operator contract through the actual load stack."""

import os
import subprocess
import sys
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import pytest
from scripts import run_consumer_load_forecast as cli

from energy_trading.application.agents.consumer_load_forecast import ConsumerLoadForecastAgent
from energy_trading.application.errors import InvalidRequestError
from energy_trading.application.ports.structured_ingestion import StructuredIngestionResult
from energy_trading.domain.models import (
    AdapterDiagnostic,
    ConsumptionRecord,
    DiagnosticSeverity,
    DLQRecord,
)
from energy_trading.infrastructure.adapters.structured.csv.consumption import ConsumptionCsvAdapter
from energy_trading.ml.consumer_load.previous_day_persistence import (
    PreviousDayPersistenceConsumerLoadForecastModel,
)

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts/run_consumer_load_forecast.py"
HEADER = "consumer_id,timestamp,value_mw"
ROWS = [f"C001,2026-09-30T{h:02}:00:00Z,{h}.125" for h in range(24)]


def _args(directory: Path, filename: str = "private.csv") -> list[str]:
    return [
        "--input-directory",
        str(directory),
        "--instantaneous-mw-csv",
        filename,
        "--consumer-id",
        "C001",
        "--forecast-day",
        "2026-10-01",
        "--issue-at",
        "2026-09-30T23:30:00Z",
        "--declare-available-at",
        "2026-09-30T23:10:00Z",
        "--run-id",
        "offline-run-1",
    ]


def _write(directory: Path, rows: list[str], header: str = HEADER) -> Path:
    source = directory / "private.csv"
    source.write_text("\n".join([header, *rows]) + "\n", encoding="utf-8-sig")
    return source


def _process(directory: Path, *flags: str) -> subprocess.CompletedProcess[bytes]:
    safe = {"SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERPROFILE", "LOCALAPPDATA", "APPDATA"}
    return subprocess.run(
        [sys.executable, *flags, "-B", str(SCRIPT), *_args(directory)],
        env={k: v for k, v in os.environ.items() if k.upper() in safe},
        cwd=directory,
        capture_output=True,
        timeout=30,
        check=False,
    )


@pytest.mark.skipif(sys.platform != "win32", reason="Verified Windows operator directory")
@pytest.mark.parametrize("changed", [0, 16, 23])
def test_fresh_process_exactly_one_changed_target(tmp_path: Path, changed: int) -> None:
    tables = []
    for value in ("3.000", "7.000"):
        rows = ROWS.copy()
        rows[changed] = f"C001,2026-09-30T{changed:02}:00:00Z,{value}"
        _write(tmp_path, rows[::-1])
        run = _process(tmp_path)
        assert (run.returncode, run.stderr) == (0, b"")
        assert _process(tmp_path, "-I").stdout == run.stdout
        lines = run.stdout.decode("ascii").splitlines()
        hourly = [line.split() for line in lines if line.startswith("2026-10-01T")]
        assert len(hourly) == 24
        for h, row in enumerate(hourly):
            assert row[:2] == [f"2026-10-01T{h:02}:00:00Z", f"2026-09-30T{h:02}:00:00Z"]
            assert float(row[2]) == (float(value) if h == changed else h + 0.125)
        tables.append(lines)
    before, after = tables
    differences = [(a, b) for a, b in zip(before, after, strict=True) if a != b]
    ((left, right),) = differences
    assert left.split()[:2] == right.split()[:2]
    assert float(left.split()[2]) == 3 and float(right.split()[2]) == 7


@pytest.fixture
def directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    if sys.platform != "win32":
        monkeypatch.setattr(cli.local, "_local_volume", lambda drive: True)
        monkeypatch.setattr(cli.local, "_unredirected", Path.lstat)
    return tmp_path


def test_one_acquisition_one_inference_exact_evidence(
    directory: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rows = ROWS.copy()
    rows[0] = "C001,2026-09-30T04:00:00+04:00,0"
    rows[1] = "C001,2026-09-30T01:00:00Z,5e-324"
    source = _write(directory, rows[::-1])
    original = source.read_bytes()
    adapter = ConsumptionCsvAdapter
    agent = ConsumerLoadForecastAgent
    model = PreviousDayPersistenceConsumerLoadForecastModel
    batches: list[StructuredIngestionResult[ConsumptionRecord]] = []
    ingest = adapter.ingest

    async def read(reader: ConsumptionCsvAdapter) -> StructuredIngestionResult[ConsumptionRecord]:
        result = await ingest(reader)
        batches.append(result)
        return result

    args = _args(directory)
    args[9] = "2026-10-01T03:30:00+04:00"
    args[11] = "2026-10-01T03:10:00+04:00"
    with (
        patch.object(adapter, "ingest", autospec=True, side_effect=read) as acquire,
        patch.object(agent, "run", autospec=True, side_effect=agent.run) as run,
        patch.object(model, "forecast", autospec=True, side_effect=model.forecast) as forecast,
    ):
        assert cli.main(args) == 0
    acquire.assert_awaited_once()
    run.assert_awaited_once()
    forecast.assert_awaited_once()
    assert run.await_args is not None and forecast.await_args is not None
    request = run.await_args.args[1]
    assert request is forecast.await_args.kwargs["request"]
    assert request.history is batches[0].records
    assert [r.timestamp.hour for r in request.history] == list(reversed(range(24)))
    out, err = capsys.readouterr()
    assert not err and "private" not in out and str(directory) not in out
    for expected in (
        "Consumer C001",
        "Run offline-run-1",
        "Forecast day 2026-10-01 UTC",
        "Issued 2026-09-30T23:30:00Z",
        "available 2026-09-30T23:10:00Z",
        "24 of 24",
        "Instantaneous active power (MW)",
        "Previous-day persistence",
        "Offline baseline",
        "market eligibility",
    ):
        assert expected in out
    assert [line.split()[-1] for line in out.splitlines() if line.startswith("2026")][:2] == [
        "0.0",
        "5e-324",
    ]
    assert cli.main(_args(directory)) == 0
    assert capsys.readouterr() == (out, "")
    assert source.read_bytes() == original


def _reject(args: list[str], capsys: pytest.CaptureFixture[str], hint: str = "") -> None:
    with patch.object(ConsumerLoadForecastAgent, "run") as agent:
        assert cli.main(args) == 1
        agent.assert_not_called()
    out, err = capsys.readouterr()
    assert not out and hint in err
    assert err.startswith("Forecast unavailable.") and len(err.splitlines()) == 1
    for secret in (args[1], "private", "C002", "payload", "Traceback", "\x1b"):
        assert secret not in err


@pytest.mark.parametrize("hour", [0, 13, 23])
def test_missing_hour(directory: Path, capsys: pytest.CaptureFixture[str], hour: int) -> None:
    _write(directory, ROWS[:hour] + ROWS[hour + 1 :])
    _reject(_args(directory), capsys, f"T{hour:02}:00:00Z")


@pytest.mark.parametrize(
    "raw,hint",
    [
        (b"", "Empty"),
        (HEADER.encode(), "Empty"),
        (b"\xff", "UTF-8"),
        (b'"bad', "quoting"),
    ],
)
def test_no_readable_rows(
    directory: Path, capsys: pytest.CaptureFixture[str], raw: bytes, hint: str
) -> None:
    (directory / "private.csv").write_bytes(raw)
    _reject(_args(directory), capsys, hint)


@pytest.mark.parametrize(
    "header",
    [
        "consumer_id,timestamp,value_kwh",
        "consumer_id,timestamp,value_kw",
        "consumer_id,timestamp,MW",
        "consumer_id,timestamp,value",
        "Consumer_id,timestamp,value_mw",
        "consumer_id,timestmp,value_mw",
        "consumer_id, timestamp,value_mw",
        "consumer_id,timestamp,value_mw,extra",
        "timestamp,consumer_id,value_mw",
        "consumer_id;timestamp;value_mw",
        '"consumer_id",timestamp,value_mw',
    ],
)
def test_strict_schema(directory: Path, capsys: pytest.CaptureFixture[str], header: str) -> None:
    _write(directory, ROWS, header)
    _reject(_args(directory), capsys, "exact header")


@pytest.mark.parametrize(
    "additional,hint",
    [
        (ROWS[0], "duplicate"),
        ("C001,2026-09-30T00:00:00Z,100", "duplicate"),
        ("C001,2026-09-30T04:00:00+04:00,3", "duplicate"),
        ("C002,2026-09-30T10:00:00Z,3", "requested consumer"),
        ("C001,2026-09-29T23:00:00Z,3", "preceding UTC day"),
        ("C001,2026-09-30T23:25:00Z,3", "hour boundaries"),
        ("private,payload", "three"),
        (ROWS[0] + ",private", "three"),
        ("C001,2026-09-30T10:30:00Z,3", "hour boundaries"),
        (" C001,2026-09-30T01:00:00Z,1", "whitespace"),
    ],
)
def test_no_partial_success(
    directory: Path, capsys: pytest.CaptureFixture[str], additional: str, hint: str
) -> None:
    _write(directory, [*ROWS, additional])
    _reject(_args(directory), capsys, hint)


@pytest.mark.parametrize(
    "instant",
    [
        "2026-09-30",
        "2026-09-30T00:00:00",
        "2026-09-30T00:00:00-00:00",
        "09/30/2026 00:00:00",
        "2026-09-30T00:00:00+01:60",
        "2026-09-30T00:00:00.0000001Z",
        "2026-02-30T00:00:00Z",
        "0001-01-01T00:00:00+01:00",
        "9999-12-31T23:00:00-02:00",
    ],
)
def test_bad_timestamp(directory: Path, capsys: pytest.CaptureFixture[str], instant: str) -> None:
    _write(directory, [f"C001,{instant},1", *ROWS[1:]])
    _reject(_args(directory), capsys, "ISO")


@pytest.mark.parametrize(
    "value",
    [
        "-1",
        "-1e-999",
        "nan",
        "-Inf",
        "Infinity",
        "1e999",
        "1e-999",
        "1 MW",
        "1_000",
        "",
        '"1,23"',
        "\x1b[1mprivate",
    ],
)
def test_invalid_representation(
    directory: Path, capsys: pytest.CaptureFixture[str], value: str
) -> None:
    _write(directory, [f"C001,2026-09-30T00:00:00Z,{value}", *ROWS[1:]])
    _reject(_args(directory), capsys, "become zero" if value == "1e-999" else "MW")


@pytest.mark.parametrize(
    "index,value",
    [
        (5, "C002"),
        (5, "private\nC002"),
        (13, "private\x1b[31m"),
        (13, "private\u202e"),
        (13, "a" * 65),
        (7, "20261001"),
        (7, "2026-02-29"),
        (7, "0001-01-01"),
        (7, "9999-12-31"),
        (9, "2026-09-30T23:30:00"),
        (9, "2026-09-30T20:00:00Z"),
        (9, "2026-09-30T23:10:00Z"),
        (9, "2026-10-01T00:00:00Z"),
        (11, "2026-09-30T22:59:59Z"),
        (11, "2026-09-30T23:31:00Z"),
        (11, "2026-09-30T23:00:00-00:00"),
        (11, "0001-01-01T00:00:00+01:00"),
        (3, "../private.csv"),
        (3, "missing.csv"),
    ],
)
def test_invalid_inputs(
    directory: Path, capsys: pytest.CaptureFixture[str], index: int, value: str
) -> None:
    _write(directory, ROWS)
    args = _args(directory)
    args[index] = value
    _reject(args, capsys)


def test_size_limit(directory: Path, capsys: pytest.CaptureFixture[str]) -> None:
    source = _write(directory, ROWS)
    data = source.read_bytes().ljust(4096, b"\n")
    source.write_bytes(data)
    assert cli.main(_args(directory)) == 0
    capsys.readouterr()
    source.write_bytes(data + b"\n")
    _reject(_args(directory), capsys, "4096")


def test_cli_contract(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as help_result:
        cli.main(["--help"])
    assert help_result.value.code == 0
    assert "preceding UTC" in capsys.readouterr().out
    args = _args(tmp_path)
    for invalid in (
        args[:-2],
        args + ["--run-id", "private"],
        args + ["--private"],
        _args(tmp_path, "private.xlsx"),
    ):
        with (
            pytest.raises(SystemExit) as exc,
            patch.object(ConsumptionCsvAdapter, "ingest") as ingest,
        ):
            cli.main(invalid)
        assert exc.value.code == 2
        ingest.assert_not_called()
        out, err = capsys.readouterr()
        assert not out and "private" not in err and "--help" in err and str(tmp_path) not in err


@pytest.mark.parametrize("problem", ["warning", "info", "gap", "dlq", "source"])
def test_unclean_batch(directory: Path, capsys: pytest.CaptureFixture[str], problem: str) -> None:
    _write(directory, ROWS)
    original = ConsumptionCsvAdapter.ingest

    async def contaminated(
        reader: ConsumptionCsvAdapter,
    ) -> StructuredIngestionResult[ConsumptionRecord]:
        batch = await original(reader)
        diagnostic = AdapterDiagnostic(
            severity=DiagnosticSeverity.WARNING
            if problem == "warning"
            else DiagnosticSeverity.INFO,
            code="consumption_missing_interval_gap" if problem == "gap" else "private",
            message="private",
        )
        if problem == "source":
            return replace(batch, source_name="private")
        if problem == "dlq":
            dlq = DLQRecord(
                record_id="private",
                failed_at=datetime(2026, 9, 30, tzinfo=UTC),
                source_name="private",
                adapter_name="private",
                diagnostics=(diagnostic,),
                payload_reference="private-payload",
            )
            return replace(batch, dlq_records=(dlq,))
        return replace(batch, diagnostics=(diagnostic,))

    with patch.object(ConsumptionCsvAdapter, "ingest", autospec=True, side_effect=contaminated):
        _reject(_args(directory), capsys)


@pytest.mark.parametrize(
    "error", [RuntimeError("private\npayload"), InvalidRequestError("private")]
)
def test_no_retry_or_exception_leak(
    directory: Path, capsys: pytest.CaptureFixture[str], error: Exception
) -> None:
    _write(directory, ROWS)
    with patch.object(ConsumptionCsvAdapter, "ingest", side_effect=error) as ingest:
        _reject(_args(directory), capsys, "read")
        ingest.assert_awaited_once()
    with patch.object(
        PreviousDayPersistenceConsumerLoadForecastModel, "forecast", side_effect=error
    ) as forecast:
        assert cli.main(_args(directory)) == 1
        forecast.assert_awaited_once()
        out, err = capsys.readouterr()
        assert not out and "private" not in err and "payload" not in err and "Traceback" not in err
