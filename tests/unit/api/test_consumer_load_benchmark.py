"""End-to-end acceptance of the historical Windows operator."""

import os
import stat
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
from scripts import _local_operator_files as local
from scripts import run_consumer_load_benchmark as cli

from energy_trading.application.agents.consumer_load_forecast import ConsumerLoadForecastAgent
from energy_trading.application.errors import InvalidRequestError
from energy_trading.application.ports.consumer_load_forecast_model import (
    ConsumerLoadForecastModelRequest,
)
from energy_trading.application.ports.structured_ingestion import StructuredIngestionResult
from energy_trading.domain.models import ConsumptionRecord, LoadForecastPoint
from energy_trading.infrastructure.adapters.structured.csv.consumption import ConsumptionCsvAdapter
from energy_trading.ml.consumer_load.previous_day_persistence import (
    PreviousDayPersistenceConsumerLoadForecastModel,
)

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts/run_consumer_load_benchmark.py"
HEADER = "consumer_id,timestamp,value_mw"
ROWS = [
    f"C001,{d}T{h:02}:00:00Z,{v}"
    for d, v in (("2026-09-30", 10), ("2026-10-01", 12), ("2026-10-02", 11))
    for h in range(24)
]


def args(folder: Path) -> list[str]:
    return [
        "--input-directory",
        str(folder),
        "--instantaneous-mw-csv",
        "private.csv",
        "--consumer-id",
        "C001",
        "--from-day",
        "2026-10-01",
        "--through-day",
        "2026-10-02",
        "--first-issue-at",
        "2026-09-30T23:30:00Z",
        "--assume-final-after-minutes",
        "10",
        "--run-prefix",
        "benchmark-C001",
    ]


def write(folder: Path, rows: list[str], header: str = HEADER) -> Path:
    path = folder / "private.csv"
    path.write_text("\n".join([header, *rows]) + "\n", encoding="utf-8-sig")
    return path


@pytest.mark.skipif(sys.platform != "win32", reason="Native Windows local input")
def test_complete_and_partial_real_cli(tmp_path: Path) -> None:
    safe = {"SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERPROFILE", "LOCALAPPDATA", "APPDATA"}
    for partial in (False, True):
        original = write(tmp_path, ROWS[:-1] if partial else ROWS).read_bytes()
        outputs = []
        for cwd, flags in ((ROOT, ()), (tmp_path, ()), (tmp_path, ("-I",))):
            run = subprocess.run(
                [sys.executable, *flags, "-B", str(SCRIPT), *args(tmp_path)],
                env={k: v for k, v in os.environ.items() if k.upper() in safe},
                cwd=cwd,
                capture_output=True,
                timeout=30,
                check=False,
            )
            assert (run.returncode, run.stderr) == (0, b"")
            outputs.append(run.stdout)
        assert len(set(outputs)) == 1
        assert (tmp_path / "private.csv").read_bytes() == original
        text = outputs[0].decode("ascii")
        assert ("47/48" if partial else "48/48") in text
        assert ("1.510638" if partial else "1.5 MW") in text
        assert ("PARTIAL COVERAGE" in text) == partial
        assert "hypothetical" in text.lower()
        assert (
            len(
                [
                    line
                    for line in text.splitlines()
                    if line.startswith("2026-10-") and "T" in line[:11]
                ]
            )
            == 48
        )


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    if sys.platform != "win32":
        monkeypatch.setattr(local, "_local_volume", lambda drive: True)
        monkeypatch.setattr(local, "_unredirected", Path.lstat)
    return tmp_path


def reject(options: list[str], capsys: pytest.CaptureFixture[str], hint: str = "") -> None:
    with patch.object(ConsumerLoadForecastAgent, "run") as agent:
        assert cli.main(options) == 1
        agent.assert_not_called()
    out, err = capsys.readouterr()
    assert not out and len(err.splitlines()) == 1 and hint in err
    for secret in ("private", "payload", options[1], "Traceback", "\x1b"):
        assert secret not in err


@pytest.mark.parametrize("n", [1, 2, 7, 31])
def test_complete_file_sizes_and_chronology(
    folder: Path, capsys: pytest.CaptureFixture[str], n: int
) -> None:
    start = datetime(2026, 9, 30, tzinfo=UTC)
    rows = [f"C001,{(start + timedelta(hours=h)).isoformat()},{h}" for h in range(24 * (n + 1))]
    options = args(folder)
    options[9] = (start + timedelta(days=n)).date().isoformat()
    outputs = []
    for order in (rows, rows[::2] + rows[1::2]):
        write(folder, order)
        assert cli.main(options) == 0
        outputs.append(capsys.readouterr().out)
    assert outputs[0] == outputs[1] and f"{24 * n}/{24 * n}" in outputs[0]
    assert "24 MW" in outputs[0] and "-24 MW" in outputs[0]


@pytest.mark.parametrize(
    "missing", [(0,), (24, 25, 28, 29, 30, 71), (0, 24), tuple(range(24)), tuple(range(24, 48))]
)
def test_one_open_exact_lag_views_and_missing_truth(
    folder: Path, missing: tuple[int, ...], capsys: pytest.CaptureFixture[str]
) -> None:
    path = write(folder, [r for h, r in enumerate(ROWS) if h not in missing][::-1])
    adapter = ConsumptionCsvAdapter
    model = PreviousDayPersistenceConsumerLoadForecastModel
    ingest = adapter.ingest
    batches: list[StructuredIngestionResult[ConsumptionRecord]] = []
    read = Path.open

    async def observe(
        source: ConsumptionCsvAdapter,
    ) -> StructuredIngestionResult[ConsumptionRecord]:
        batch = await ingest(source)
        batches.append(batch)
        return batch

    with (
        patch.object(Path, "open", autospec=True, side_effect=read) as opened,
        patch.object(adapter, "ingest", autospec=True, side_effect=observe) as acquire,
        patch.object(
            ConsumerLoadForecastAgent,
            "run",
            autospec=True,
            side_effect=ConsumerLoadForecastAgent.run,
        ) as run,
        patch.object(model, "forecast", autospec=True, side_effect=model.forecast) as forecast,
    ):
        assert cli.main(args(folder)) == (1 if len(missing) == 24 and missing[0] == 24 else 0)
    assert sum(c.args[0] == path for c in opened.call_args_list) == 1
    acquire.assert_awaited_once()
    start = datetime(2026, 9, 30, tzinfo=UTC)
    original = {r.timestamp: r for r in batches[0].records}
    expected = [
        (
            day,
            tuple(
                start + timedelta(hours=h)
                for h in range(24 * day, 24 * day + 24)
                if h not in missing
            ),
        )
        for day in range(2)
    ]
    requests = [(day, times) for day, times in expected if times]
    assert run.await_count == forecast.await_count == len(requests)
    for (day, times), a, m in zip(
        requests, run.await_args_list, forecast.await_args_list, strict=True
    ):
        req = a.args[1]
        assert req is m.kwargs["request"]
        assert req.forecast_run_id == f"benchmark-C001-0{day + 1}"
        assert req.target_timestamps == tuple(t + timedelta(days=1) for t in times)
        assert all(
            r is original[t] and t < req.generated_at
            for r, t in zip(req.history, times, strict=True)
        )
    out, err = capsys.readouterr()
    if missing == tuple(range(24, 48)):
        assert not out and "No scoreable" in err
    elif missing == tuple(range(24)):
        assert "N/A   N/A   N/A" in out and "24/48" in out
    else:
        assert not err and "missing_24h_lag" in out
        if 24 in missing:
            assert "missing_actual" in out


def test_controlled_forecasts_drive_report(
    folder: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(folder, ROWS)

    async def injected(
        agent: ConsumerLoadForecastAgent, request: ConsumerLoadForecastModelRequest
    ) -> tuple[LoadForecastPoint, ...]:
        return tuple(
            LoadForecastPoint(
                consumer_id="C001",
                generated_at=request.generated_at,
                forecast_run_id=request.forecast_run_id,
                target_timestamp=t,
                value_mw=20.0,
            )
            for t in request.target_timestamps
        )

    with patch.object(ConsumerLoadForecastAgent, "run", autospec=True, side_effect=injected):
        assert cli.main(args(folder)) == 0
    output = capsys.readouterr().out
    assert output.count("8.5 MW") == 2
    assert "9 MW" in output
    assert next(line for line in output.splitlines() if line.startswith("2026-10-01T00")).split()[
        2:
    ] == ["20", "12", "8", "scored"]


@pytest.mark.parametrize("n,delay", [(24, 10), (23, 30), (23, 60), (0, 1440)])
def test_timing_and_calls(
    folder: Path, capsys: pytest.CaptureFixture[str], n: int, delay: int
) -> None:
    write(folder, ROWS)
    options = args(folder)
    options[13] = str(delay)
    if not n:
        reject(options, capsys, "No scoreable")
        return
    with patch.object(
        ConsumerLoadForecastAgent, "run", autospec=True, side_effect=ConsumerLoadForecastAgent.run
    ) as run:
        assert cli.main(options) == 0
    assert run.await_count == 2
    for call in run.await_args_list:
        req = call.args[1]
        assert len(req.history) == n
        assert all(r.timestamp + timedelta(minutes=delay) < req.generated_at for r in req.history)
    report = capsys.readouterr().out
    assert f"{2 * n}/48" in report
    assert ("late_24h_lag" in report) == (n < 24)


def test_equivalent_offsets_and_tiny_values(
    folder: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rows = [r.rsplit(",", 1)[0] + ",0" for r in ROWS]
    rows[0] = "C001,2026-09-30T04:00:00+04:00,5e-324"
    rows[24] = "C001,2026-10-01T00:00:00Z,5e-324"
    rows[48] = "C001,2026-10-02T00:00:00Z,5e-324"
    write(folder, rows)
    options = args(folder)
    options[11] = "2026-10-01T03:30:00+04:00"
    assert cli.main(options) == 0
    out = capsys.readouterr().out
    assert "e-324" in out and out.count("0 MW") == 3
    rows[0] = "C001,2026-09-30T00:00:00Z,5e-324"
    write(folder, rows)
    assert cli.main(args(folder)) == 0
    assert capsys.readouterr().out == out


@pytest.mark.parametrize(
    "bad",
    [
        "-1",
        "-1e-999",
        "1e999",
        "NaN",
        "Inf",
        "1e-999",
        "1 MW",
        "2 kWh",
        "1_000",
        "3,4",
        "",
        "\x1bprivate",
    ],
)
def test_bad_representation(folder: Path, capsys: pytest.CaptureFixture[str], bad: str) -> None:
    write(folder, ROWS[:-1] + [ROWS[-1].rsplit(",", 1)[0] + "," + bad])
    reject(args(folder), capsys)


@pytest.mark.parametrize(
    "header",
    [
        "consumer_id,value_mw,timestamp",
        "consumer_id,timestamp,load",
        "consumer_id,timestamp,value_mwh",
        "consumer_id,timestamp,Consumption_MW",
        '"consumer_id",timestamp,value_mw',
        "consumer_id,timestamp,value_mw,available_at",
    ],
)
def test_header(folder: Path, capsys: pytest.CaptureFixture[str], header: str) -> None:
    write(folder, ROWS, header)
    reject(args(folder), capsys, "header")


@pytest.mark.parametrize(
    "extra",
    [
        ROWS[24],
        "C001,2026-10-01T04:00:00+04:00,1",
        "C001,2026-10-01T00:00:00Z,1",
        "C002,2026-10-01T00:00:00Z,1",
        "C001,2026-10-03T00:00:00Z,1",
        "C001,2026-09-29T23:00:00Z,1",
        "C001,2026-10-01T00:01:00Z,1",
        "C001,2026-10-01T00:00:00,1",
        "C001,2026-10-01T00:00:00-00:00,1",
        "C001,2026-10-01T00:00:00+02:60,1",
        "C001,2026-10-01T00:00:00.0000001Z,1",
        "private,payload",
    ],
)
def test_invalid_acquisition(folder: Path, capsys: pytest.CaptureFixture[str], extra: str) -> None:
    write(folder, ROWS + [extra])
    reject(args(folder), capsys)


def test_byte_limits_and_malformed_file(folder: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = write(folder, ROWS)
    data = path.read_bytes().ljust(131072, b"\n")
    path.write_bytes(data)
    assert cli.main(args(folder)) == 0
    capsys.readouterr()
    path.write_bytes(data + b"\n")
    with patch.object(ConsumptionCsvAdapter, "ingest") as acquire:
        reject(args(folder), capsys, "131072")
        acquire.assert_not_called()
    path.write_bytes(b"\xff")
    reject(args(folder), capsys, "UTF-8")
    path.write_bytes((HEADER + "\n" + "x\n" * 65000).encode())
    reject(args(folder), capsys, "three fields")


@pytest.mark.parametrize(
    "idx,value",
    [
        (5, "a" * 65),
        (15, "a" * 62),
        (5, "private\x1b"),
        (15, "../"),
        (7, "0001-01-01"),
        (9, "9999-12-31"),
        (9, "2026-11-01"),
        (7, "20261001"),
        (9, "2026-09-30"),
        (11, "2026-10-01T00:00:00Z"),
        (11, "2026-09-30T23:00:00"),
        (13, "1441"),
        (13, "-1"),
        (13, "1.0"),
        (13, "True"),
    ],
)
def test_options_before_io(
    folder: Path, capsys: pytest.CaptureFixture[str], idx: int, value: str
) -> None:
    options = args(folder)
    options[idx] = value
    with patch.object(ConsumptionCsvAdapter, "ingest") as acquire:
        reject(options, capsys)
        acquire.assert_not_called()


def test_cli_syntax(folder: Path, capsys: pytest.CaptureFixture[str]) -> None:
    options = args(folder)
    for invalid in (
        options[:-2],
        options + options[:2],
        options + ["--private"],
        ["--input-dir", *options[1:]],
        options[:3] + ["private.xlsx"] + options[4:],
    ):
        with pytest.raises(SystemExit) as exc:
            cli.main(invalid)
        assert exc.value.code == 2
        out, err = capsys.readouterr()
        assert not out and "private" not in err and str(folder) not in err


@pytest.mark.parametrize(
    "name", ["../a.csv", "NUL.csv", "a:b.csv", "a\\b.csv", "lpt1.csv", "a?.csv", "x.csv."]
)
def test_bad_name_never_probed(folder: Path, name: str) -> None:
    with patch.object(local, "_unredirected") as probe, pytest.raises(ValueError):
        cli._input(str(folder), name)
    probe.assert_not_called()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows file policy")
def test_local_root_and_redirection_guards(folder: Path) -> None:
    with patch.object(local, "_unredirected") as probe:
        for location in (r"\\host\share", r"\\?\C:\dir", r"C:\test\..\dir", "relative", str(ROOT)):
            with pytest.raises(ValueError):
                cli._input(location, "private.csv")
        with (
            patch.object(local, "_local_volume", return_value=False),
            patch.object(Path, "resolve") as resolve,
            pytest.raises(ValueError),
        ):
            cli._input(str(folder), "private.csv")
        resolve.assert_not_called()
        with patch.object(cli, "_worktrees", return_value={folder}), pytest.raises(ValueError):
            cli._input(str(folder / "child"), "private.csv")
        probe.assert_not_called()
    path = write(folder, ROWS)
    native = Path.lstat
    for redirected in (folder, path):

        def inspect(p: Path, bad: Path = redirected) -> object:
            if p == bad:
                return Mock(
                    st_mode=stat.S_IFREG, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT
                )
            return native(p)

        with patch.object(Path, "lstat", inspect), pytest.raises(ValueError):
            cli._input(str(folder), path.name)
    absent = folder / "absent"
    with pytest.raises((ValueError, OSError)):
        cli._input(str(absent), path.name)
    assert not absent.exists()
    with pytest.raises(ValueError):
        cli._input(str(folder.parent), folder.name)


@pytest.mark.parametrize("bad", [InvalidRequestError("private\npayload"), RuntimeError("private")])
def test_failure_after_first_day_is_atomic(
    folder: Path, capsys: pytest.CaptureFixture[str], bad: Exception
) -> None:
    write(folder, ROWS)
    original = PreviousDayPersistenceConsumerLoadForecastModel.forecast

    async def fail(
        model: PreviousDayPersistenceConsumerLoadForecastModel,
        *,
        request: ConsumerLoadForecastModelRequest,
    ) -> tuple[LoadForecastPoint, ...]:
        if request.forecast_run_id.endswith("-02"):
            raise bad
        return await original(model, request=request)

    with patch.object(
        PreviousDayPersistenceConsumerLoadForecastModel, "forecast", autospec=True, side_effect=fail
    ) as spy:
        assert cli.main(args(folder)) == 1
    out, err = capsys.readouterr()
    assert spy.await_count == 2 and not out and "inference" in err and "private" not in err
