"""Exercise the offline report against the real synthetic workflows."""

import asyncio
import hashlib
import os
import re
import sys
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal, Inexact, localcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from scripts import run_offline_demo_report as report
from scripts import run_proposal_walkthrough as walkthrough
from scripts.run_full_day_forecast import (
    build_full_day_forecast_fixture,
    build_reference_day_forecast_fixture,
    run_full_day_forecast,
)

from energy_trading.application.agents.market_monitoring import MarketMonitoringRequest
from energy_trading.application.orchestration.forecasting_success import ForecastingSuccess
from energy_trading.infrastructure.adapters.structured.csv.consumption import ConsumptionCsvAdapter


def test_positive_report(tmp_path: Path) -> None:

    output = tmp_path / "result.html"
    assert (
        report.main(["--decision-aware", "positive", "--show-coverage", "--output", str(output)])
        == 0
    )
    document = output.read_text(encoding="utf-8")
    assert "Synthetic offline demonstration" in document
    assert "+6.00" in document and "88.00 AMD" in document
    assert document.index(">SELL<") < document.index(">BUY<")
    assert document.count("<polyline") == 2


@pytest.fixture
def day() -> ForecastingSuccess:
    return asyncio.run(run_full_day_forecast())


def test_once_per_scenario_and_no_legacy_fallback(tmp_path: Path) -> None:
    output = tmp_path / "report.html"
    with (
        patch.object(report, "run_full_day_forecast", wraps=run_full_day_forecast) as daily,
        patch.object(
            walkthrough, "_execute_walkthrough", wraps=walkthrough._execute_walkthrough
        ) as hourly,
        patch.object(walkthrough, "run_proposal_walkthrough") as legacy,
        patch.object(walkthrough, "_coverage_terms", wraps=walkthrough._coverage_terms) as terms,
    ):
        assert report.main(["--decision-aware", "positive", "--output", str(output)]) == 0
    daily.assert_awaited_once()
    hourly.assert_awaited_once()
    assert (
        hourly.await_args is not None and hourly.await_args.kwargs["decision_outcome"] == "positive"
    )
    legacy.assert_not_called()
    terms.assert_not_called()
    text = output.read_text(encoding="utf-8")
    assert ">SELL<" in text and ">BUY<" not in text
    assert "Not evaluated" in text and "88.00 AMD" not in text
    assert "Outstanding purchase need</dt><dd>2 MWh" in text
    assert "+1 <small>MWh" in text and "other 23 intervals" in text
    assert "Operator authorized offline ingestion" in text


@pytest.mark.parametrize(
    ("decision", "message"),
    [
        (["negative"], "the operator declined ingestion."),
        ([], "the operator decision is missing."),
    ],
)
def test_ordinary_stop_only_displays_independent_day(
    tmp_path: Path, decision: list[str], message: str
) -> None:
    output = tmp_path / "stop.html"
    with (
        patch.object(walkthrough, "run_ingestion_graph") as ingest,
        patch.object(ConsumptionCsvAdapter, "ingest") as csv,
        patch.object(walkthrough._FixtureAssessmentPort, "assess") as assess,
        patch.object(walkthrough, "_reconcile_consumer_demand") as reconcile,
    ):
        assert (
            report.main(["--decision-aware", *decision, "--show-coverage", "--output", str(output)])
            == 0
        )
    for call in (ingest, csv, assess, reconcile):
        call.assert_not_called()
    text = output.read_text(encoding="utf-8")
    assert f"CONTRACT stopped: {message}" in text
    assert "Full-day market forecast" in text
    for label in (
        "Commercial overview",
        "One-hour position",
        "Hypothetical market proposals",
        "Expected margin",
        "Demand variance",
        "Purchase ceiling",
        "Operator authorized",
    ):
        assert label not in text


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["--decision-aware", "yes"],
        ["--decision-aware", "absent"],
        ["--decision-aware", "positive", "--decision-aware", "negative"],
        ["--decision", "positive"],
        ["--decision-aware", "positive", "--unknown"],
    ],
)
def test_invalid_authority_never_executes(args: list[str], tmp_path: Path) -> None:
    with patch.object(report, "run_full_day_forecast") as run, pytest.raises(SystemExit) as error:
        report.main([*args, "--output", str(tmp_path / "bad.html")])
    assert error.value.code == 2
    run.assert_not_called()


def test_full_roster_table_and_portable_markup(day: ForecastingSuccess) -> None:
    html = report._daily(build_full_day_forecast_fixture(), day)
    rows = re.findall(r'<tr><th scope="row">(.*?)</th><td>(.*?)</td><td>(.*?)</td></tr>', html)
    assert len(rows) == 24
    for hour, (time, power, amount) in enumerate(rows):
        assert time == f"{hour:02d}:00"
        assert float(power) == day.consumer_load_forecast[hour].value_mw
        assert Decimal(amount) == day.dam_price_forecast[hour].price.amount_per_mwh
    assert html.count('role="img"') == html.count("<desc ") == html.count("<title ") == 2
    assert "2026-09-30 23:30 UTC" in html and "T − 24 h" in html
    assert html.count("<circle ") == 48
    assert "<details>" in html and "<summary>" in html


@pytest.mark.parametrize("series", ["load", "price"])
@pytest.mark.parametrize("fault", ["missing", "duplicate", "order", "issue"])
def test_invalid_series(day: ForecastingSuccess, series: str, fault: str) -> None:
    def damage[T](values: tuple[T, ...]) -> tuple[T, ...]:
        if fault == "duplicate":
            return values[:-1] + values[-2:-1]
        if fault == "missing":
            return values[:-1]
        if fault == "order":
            return values[::-1]
        return values

    loads, prices = day.consumer_load_forecast, day.dam_price_forecast
    if series == "load":
        loads = damage(loads)
        if fault == "issue":
            loads = (
                *loads[:-1],
                loads[-1].model_copy(
                    update={"generated_at": loads[-1].generated_at - timedelta(hours=1)}
                ),
            )
    else:
        prices = damage(prices)
        if fault == "issue":
            prices = (
                *prices[:-1],
                prices[-1].model_copy(
                    update={"generated_at": prices[-1].generated_at - timedelta(hours=1)}
                ),
            )
    with pytest.raises(ValueError):
        report._daily(build_full_day_forecast_fixture(), ForecastingSuccess(loads, prices))


def test_wrong_currency_aborts_publication(day: ForecastingSuccess, tmp_path: Path) -> None:
    prices = day.dam_price_forecast
    usd = prices[0].price.model_copy(update={"currency": "USD"})
    altered = replace(
        day, dam_price_forecast=(prices[0].model_copy(update={"price": usd}), *prices[1:])
    )
    output = tmp_path / "bad.html"
    with patch.object(report, "run_full_day_forecast", return_value=altered):
        assert report.main(["--decision-aware", "positive", "--output", str(output)]) == 1
    assert not output.exists()


def test_charts_track_values_including_flat_histories(day: ForecastingSuccess) -> None:
    fixture = build_full_day_forecast_fixture()
    result = walkthrough._run_scenario(
        decision_outcome="positive", show_coverage=True, print_reconciliation=True
    )
    stock = report._render(fixture, day, result)
    loads = tuple(p.model_copy(update={"value_mw": 4.25}) for p in day.consumer_load_forecast)
    prices = tuple(
        p.model_copy(
            update={
                "price": p.price.model_copy(
                    update={"amount_per_mwh": Decimal("22.1234567890123456789")}
                )
            }
        )
        for p in day.dam_price_forecast
    )
    with localcontext() as ctx:
        ctx.prec = 3
        ctx.traps[Inexact] = True
        ctx.clear_flags()
        before = repr(ctx)
        flat = report._render(fixture, ForecastingSuccess(loads, prices), result)
        assert repr(ctx) == before and not any(ctx.flags.values())

    def lines(html: str) -> list[str]:
        return re.findall('<polyline points="([^"]+)"', html)

    assert len(lines(flat)) == 2
    for original, changed in zip(lines(stock), lines(flat), strict=True):
        assert original != changed
        pairs = [point.split(",") for point in changed.split()]
        assert len(pairs) == 24 and len({y for _, y in pairs}) == 1
        assert all(0 <= float(v) <= 100 for point in pairs for v in point)
    assert flat.count("<td>4.25</td><td>22.1234567890123456789</td>") == 24


@pytest.mark.parametrize(
    ("power", "variance", "price", "margin"),
    [
        ("3.0", "+1", "42.00", "+6.00"),
        ("7.0", "+5", "49.00", "-8.00"),
        ("2.0", "0", "42.00", "+6.00"),
    ],
)
def test_changed_evidence(
    tmp_path: Path, power: str, variance: str, price: str, margin: str
) -> None:
    csv = tmp_path / "changed.csv"
    csv.write_text(
        "consumer_id,timestamp,value_mw\nfixture-consumer,2026-09-30T16:00:00Z," + power + "\n",
        encoding="utf-8",
    )
    original = walkthrough._market_snapshot

    def snapshot(
        *, workflow_id: str, request: MarketMonitoringRequest
    ) -> walkthrough._SyntheticMarketSnapshot:
        market = original(workflow_id=workflow_id, request=request)
        record = market.records[0]
        adjusted = record.price.model_copy(update={"amount_per_mwh": Decimal(price)})
        return replace(market, records=(record.model_copy(update={"price": adjusted}),))

    with (
        patch.object(walkthrough, "_CONSUMPTION_HISTORY_PATH", csv),
        patch.object(walkthrough, "_market_snapshot", side_effect=snapshot),
        patch.object(walkthrough, "_coverage_terms", wraps=walkthrough._coverage_terms) as coverage,
    ):
        output = tmp_path / "result.html"
        assert (
            report.main(
                ["--decision-aware", "positive", "--show-coverage", "--output", str(output)]
            )
            == 0
        )
    coverage.assert_called_once()
    text = output.read_text(encoding="utf-8")
    assert f">{variance} <small>MWh" in text and f">{margin} <small>AMD" in text
    assert f">{price} AMD/MWh" in text and f">{power} MW" in text
    assert "Outstanding purchase need</dt><dd>2 MWh" in text and "88.00 AMD" in text
    assert text.index(">SELL<") < text.index(">BUY<")
    assert "5.0 MW" in text and "46.00 AMD/MWh" in text
    assert "2.0 MW" in text and "44.00 AMD/MWh" in text
    assert str(tmp_path) not in text


def test_undetermined_and_unavailable_are_not_zero() -> None:
    original = walkthrough._run_scenario(
        decision_outcome="positive", show_coverage=True, print_reconciliation=True
    )
    handoff = original.handoff
    assert handoff is not None
    risk = handoff.risk_assessment
    margin = risk.expected_margin
    assert margin is not None
    zero = margin.model_copy(update={"amount": Decimal("0")})
    for value, label in [(zero, "0.00"), (None, "Unavailable")]:
        altered = replace(
            handoff, risk_assessment=risk.model_copy(update={"expected_margin": value})
        )
        result = replace(original, handoff=altered, coverage=None, reconciliation=None)
        assert "Undetermined" in report._overview(result)
        assert label in report._overview(result)
        assert "Unavailable" in report._position(result)
        assert "88.00" not in report._position(result)


def test_portable_and_deterministic(tmp_path: Path) -> None:
    first, second = tmp_path / "a.html", tmp_path / "b.html"
    for target in (first, second):
        assert report.main(["--decision-aware", "positive", "--output", str(target)]) == 0
    assert first.read_bytes() == second.read_bytes()
    text = first.read_text(encoding="utf-8")
    assert text.startswith("<!doctype html>") and text.endswith("</html>\n")
    assert 'charset="utf-8"' in text and "default-src 'none'" in text
    for token in ("<script", "http:", "https:", "src=", "href=", "url(", "@import", "file:"):
        assert token not in text.lower()
    marker = '"><img src=x>&'
    assert (
        report._metric(marker, marker, marker, marker).count("&quot;&gt;&lt;img src=x&gt;&amp;")
        == 4
    )


def test_output_rejections_preserve_existing_files(tmp_path: Path) -> None:
    existing = tmp_path / "prior.html"
    existing.write_bytes(b"keep")
    root = Path(__file__).resolve().parents[3]
    with patch.object(report, "run_full_day_forecast") as run:
        for path in (
            existing,
            root / "blocked.html",
            root / "scripts" / ".." / "blocked.html",
            tmp_path / "wrong.txt",
            tmp_path / "missing" / "out.html",
            None,
        ):
            args = ["--decision-aware", "positive"]
            if path is not None:
                args.extend(["--output", str(path)])
            with pytest.raises(SystemExit) as error:
                report.main(args)
            assert error.value.code == 2
        run.assert_not_called()
    assert existing.read_bytes() == b"keep"


def test_failed_execution_and_failed_publication(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    output = tmp_path / "out.html"
    args = ["--decision-aware", "positive", "--output", str(output)]
    with patch.object(walkthrough, "_run_scenario", side_effect=ValueError("private marker")):
        assert report.main(args) == 1
    assert "private marker" not in capsys.readouterr().err
    with patch.object(os, "link", side_effect=OSError("bad link")):
        assert report.main(args) == 1
    assert not list(tmp_path.iterdir())
    output.write_bytes(b"concurrent winner")
    with pytest.raises(FileExistsError):
        report._publish(output, b"new")
    assert output.read_bytes() == b"concurrent winner"
    assert list(tmp_path.iterdir()) == [output]


_AVAILABLE = "2026-10-01T09:00:00Z"
_HEADER = b"consumer_id,timestamp,value_mw\n"
_ROW = b"fixture-consumer,2026-09-30T16:00:00Z,"


def _alternative(output: Path, name: str = "private.csv") -> list[str]:
    return [
        "--decision-aware",
        "positive",
        "--synthetic-consumption-csv",
        name,
        "--declare-consumption-available-at",
        _AVAILABLE,
        "--output",
        str(output),
    ]


@pytest.fixture
def operator_storage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Use native checks on Windows and real lstat metadata on other platforms."""
    if sys.platform != "win32":
        monkeypatch.setattr(report, "_local_volume", lambda drive: drive == tmp_path.drive)
        monkeypatch.setattr(report, "_unredirected", Path.lstat)


@pytest.mark.usefixtures("operator_storage")
def test_operator_csv_changes_only_the_hour(tmp_path: Path) -> None:
    (tmp_path / "private.csv").write_bytes(_HEADER + _ROW + b"7.0\n")
    target = tmp_path / "scenario.html"
    assert report.main([*_alternative(target), "--show-coverage"]) == 0
    html = target.read_text(encoding="utf-8")
    assert ">7 <small>MWh" in html and ">+5 <small>MWh" in html
    assert ">+6.00 <small>AMD" in html and "88.00 AMD" in html
    assert "Operator-supplied synthetic consumption CSV" in html
    assert html.index("separate reference dataset") < html.index("Full-day market forecast")
    assert "private.csv" not in html and str(tmp_path) not in html


@pytest.mark.usefixtures("operator_storage")
@pytest.mark.parametrize("reference", [False, True])
@pytest.mark.parametrize(("mw", "variance"), [("3", "+1"), ("7", "+5"), ("2", "0"), ("0", "-2")])
@pytest.mark.parametrize("coverage", [False, True])
def test_operator_csv_matrix(
    tmp_path: Path, mw: str, variance: str, coverage: bool, reference: bool
) -> None:
    target = tmp_path / "selected.html"
    (tmp_path / "private.csv").write_bytes(_HEADER + _ROW + mw.encode() + b".0\n")
    default = tmp_path / "default.html"
    profile = _REFERENCE if reference else []
    assert report.main(["--decision-aware", "positive", *profile, "--output", str(default)]) == 0
    with (
        patch.object(report, "run_full_day_forecast", wraps=run_full_day_forecast) as daily,
        patch.object(
            walkthrough, "_execute_walkthrough", wraps=walkthrough._execute_walkthrough
        ) as hour,
        patch.object(report, "_consumption_path", wraps=report._consumption_path) as select,
    ):
        assert (
            report.main(_alternative(target) + profile + (["--show-coverage"] if coverage else []))
            == 0
        )
    daily.assert_awaited_once()
    hour.assert_awaited_once()
    select.assert_called_once()
    html = target.read_text(encoding="utf-8")
    assert report_section(html) == report_section(default.read_text(encoding="utf-8"))
    if reference:
        assert ">16:00</th><td>3.625</td><td>48.00</td>" in html
        assert html.count("Synthetic reference day") == 1
        assert "Only the one-hour forecast uses this file." in html
    assert "Forecast demand</dt>" in html
    assert f">{mw} <small>MWh" in html and f">{variance} <small>MWh" in html
    assert "Undetermined" not in html and f">{mw}.0 MW</dd>" in html
    assert "42.00 AMD/MWh" in html and "+6.00" in html
    assert "Outstanding purchase need</dt><dd>2 MWh" in html
    assert "5.0 MW" in html and "46.00 AMD/MWh" in html
    assert "explicitly declared consumption availability at 09:00 UTC on 1 October 2026" in html
    assert "independent market snapshot" in html
    if coverage:
        assert html.index(">SELL<") < html.index(">BUY<")
        assert "2.0 MW" in html and "44.00 AMD/MWh" in html and "88.00 AMD" in html
    else:
        assert ">SELL<" in html and ">BUY<" not in html and "88.00 AMD" not in html
        assert html.count("Not evaluated") == 2


def report_section(html: str) -> str:
    return html.split('<section aria-labelledby="daily">')[1].split("</section>")[0]


@pytest.mark.usefixtures("operator_storage")
def test_operator_csv_alias_offset_boundary_and_determinism(tmp_path: Path) -> None:
    data = (
        b"\xef\xbb\xbfconsumer_id,timestamp,Consumption_MW\n\n"
        b"fixture-consumer,2026-09-30T20:00:00+04:00,0\n"
    )
    documents = []
    for name in ("one", "two"):
        source = tmp_path / f"{name}&private.csv"
        source.write_bytes(data.ljust(4096, b"\n"))
        dest = tmp_path / f"{name}.html"
        assert report.main(_alternative(dest, source.name)) == 0
        documents.append(dest.read_bytes())
    assert documents[0] == documents[1]
    assert b">-2 <small>MWh" in documents[0] and b"private" not in documents[0]


@pytest.mark.usefixtures("operator_storage")
@pytest.mark.parametrize(
    "payload",
    [
        b"",
        _HEADER,
        b"\xff",
        _HEADER + b'"bad',
        _HEADER + b"wrong,width",
        _HEADER + _ROW + b"3\n" + _ROW + b"3\n",
        _HEADER + _ROW + b"3\nfixture-consumer,2026-09-30T15:00:00Z,2\n",
        _HEADER + _ROW + b"3\n" + _ROW + b"private-cell\n",
        _HEADER + _ROW.replace(b"fixture", b"other") + b"7",
        _HEADER + _ROW.replace(b"16:00", b"16:01") + b"7",
        _HEADER + _ROW.replace(b"Z", b"") + b"7",
        _HEADER.replace(b"value_mw", b"Consumption_kW") + _ROW + b"7",
        _HEADER.replace(b"value_mw", b"value_mwh") + _ROW + b"7",
        _HEADER.replace(b"value_mw", b"value_mw,Consumption_MW") + _ROW + b"7,7",
        _HEADER.replace(b"value_mw", b"value_mw,extra") + _ROW + b"7,private-cell",
        *(_HEADER + _ROW + v for v in (b"-1", b"inf", b"NaN", b"1e999", b"private-cell")),
        (_HEADER + _ROW + b"7\n").ljust(4097, b"\n"),
    ],
)
def test_operator_csv_rejected(
    tmp_path: Path, payload: bytes, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "private.csv"
    source.write_bytes(payload)
    with (
        patch.object(walkthrough, "run_forecasting_graph") as forecast,
        patch.object(report, "_publish") as publish,
        patch.object(walkthrough, "ConsumptionCsvAdapter", wraps=ConsumptionCsvAdapter) as adapter,
    ):
        assert report.main(_alternative(tmp_path / "fail.html")) == 1
    forecast.assert_not_called()
    publish.assert_not_called()
    if len(payload) > 4096:
        adapter.assert_not_called()
    else:
        adapter.assert_called_once()
        assert adapter.call_args.kwargs["path"] == source
    assert list(tmp_path.iterdir()) == [source] and source.read_bytes() == payload
    assert (
        capsys.readouterr().err
        == "Offline execution or result validation failed. No report published.\n"
    )


@pytest.mark.usefixtures("operator_storage")
@pytest.mark.parametrize("decision", [["negative"], []])
def test_operator_csv_stop_never_resolves(tmp_path: Path, decision: list[str]) -> None:
    dest = tmp_path / "stop.html"
    with (
        patch.object(report, "_consumption_path") as resolve,
        patch.object(walkthrough, "ConsumptionCsvAdapter") as adapter,
    ):
        assert report.main(["--decision-aware", *decision, *_alternative(dest)[2:]]) == 0
    resolve.assert_not_called()
    adapter.assert_not_called()
    text = dest.read_text(encoding="utf-8")
    assert "Full-day market forecast" in text and "CONTRACT stopped" in text
    assert "Operator-supplied" not in text and "private.csv" not in text


def test_operator_csv_syntax(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    args = _alternative(tmp_path / "bad.html")
    csv, declaration = args[2:4], args[4:6]
    with patch.object(report, "_local_output") as probe:
        for options in (
            csv,
            declaration,
            csv + csv + declaration,
            csv + declaration * 2,
            csv + declaration + [declaration[0], "other"],
            csv + [declaration[0]],
            csv + declaration + ["private.csv"],
            *[
                csv + [declaration[0], time]
                for time in ("", "bad", _AVAILABLE[:-1], "2026-10-01T10:00:00Z")
            ],
            *[
                [csv[0], name, *declaration]
                for name in (
                    "",
                    "bad.txt",
                    "../private.csv",
                    r"dir\private.csv",
                    r"C:private.csv",
                    r"\\server\share\private.csv",
                    "https://remote/file.csv",
                    "x:private.csv",
                    "CON.csv",
                    "LPT1.csv",
                    "nul.csv",
                    "a?.csv",
                    "private.csv ",
                )
            ],
        ):
            with pytest.raises(SystemExit) as caught:
                report.main([*args[:2], *options, *args[6:]])
            assert caught.value.code == 2
    probe.assert_not_called()
    assert "private.csv" not in capsys.readouterr().err


def test_operator_csv_remote_before_resolution(tmp_path: Path) -> None:
    with (
        patch.object(report, "_local_volume", return_value=False),
        patch.object(report, "_unredirected") as probe,
        patch.object(report, "_destination") as destination,
    ):
        for output in (tmp_path / "mapped.html", Path(r"\\server\share\remote.html")):
            with pytest.raises(SystemExit) as caught:
                report.main(_alternative(output))
            assert caught.value.code == 2
    probe.assert_not_called()
    destination.assert_not_called()


@pytest.mark.parametrize("decision", [["positive"], ["negative"], []])
def test_operator_csv_non_windows_fails_closed(
    tmp_path: Path, decision: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    if sys.platform == "win32":
        monkeypatch.setattr(report, "sys", SimpleNamespace(platform="linux"))
    assert not report._local_volume("C:")
    output = tmp_path / "unsupported.html"
    with (
        patch.object(report, "_unredirected") as probe,
        patch.object(report, "_destination") as destination,
        pytest.raises(SystemExit) as caught,
    ):
        report.main(["--decision-aware", *decision, *_alternative(output)[2:]])
    assert caught.value.code == 2
    probe.assert_not_called()
    destination.assert_not_called()
    assert not output.exists()


@pytest.mark.usefixtures("operator_storage")
def test_operator_csv_storage_failures(tmp_path: Path) -> None:
    output = tmp_path / "fail.html"
    args = _alternative(output)
    source = tmp_path / "private.csv"
    assert report.main(args) == 1
    directory = tmp_path / "folder.csv"
    directory.mkdir()
    assert report.main(_alternative(output, directory.name)) == 1
    source.write_bytes(_HEADER + _ROW + b"7")
    with patch.object(Path, "open", side_effect=PermissionError("private")):
        assert report.main(args) == 1
    assert not output.exists()
    with pytest.raises(ValueError, match="must differ"):
        report._consumption_path(source, source.name)
    output.write_bytes(b"preserve")
    with pytest.raises(SystemExit):
        report.main(args)
    assert output.read_bytes() == b"preserve" and source.read_bytes() == _HEADER + _ROW + b"7"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows reparse point attributes")
def test_operator_csv_windows_reparse(tmp_path: Path) -> None:
    output = tmp_path / "fail.html"
    args = _alternative(output)
    source = tmp_path / "private.csv"
    source.write_bytes(_HEADER + _ROW + b"7")
    assert report._consumption_path(output, source.name) == source
    with patch.object(Path, "lstat", autospec=True) as metadata:
        metadata.return_value.st_file_attributes = 1024
        metadata.return_value.st_mode = 0o100644
        with pytest.raises(ValueError):
            report._consumption_path(output, source.name)
        with pytest.raises(SystemExit):
            report.main(args)
    assert not output.exists()


_REFERENCE = ["--daily-profile", "reference"]


def test_reference_report(tmp_path: Path) -> None:
    args = ["--decision-aware", "positive", "--show-coverage", *_REFERENCE]
    first, second = tmp_path / "one.html", tmp_path / "two.html"
    with (
        patch.object(report, "build_full_day_forecast_fixture") as stock,
        patch.object(report, "run_full_day_forecast", wraps=run_full_day_forecast) as daily,
        patch.object(walkthrough, "_run_scenario", wraps=walkthrough._run_scenario) as hour,
    ):
        assert report.main([*args, "--output", str(first)]) == 0
        stock.assert_not_called()
        daily.assert_awaited_once()
        hour.assert_called_once()
    assert report.main([*args, "--output", str(second)]) == 0
    assert first.read_bytes() == second.read_bytes()
    html = first.read_text(encoding="utf-8")
    assert "Synthetic reference day" in report_section(html)
    assert "16:00" in report_section(html).split("<figure")[0]
    assert "2026-09-30 23:30 UTC" in html and "2026-10-01 10:00 UTC" in html
    assert "T − 24 h" in html
    assert ">16:00</th><td>3.625</td><td>48.00</td>" in html
    assert "3.0 MW</dd>" in html and "42.00 AMD/MWh</dd>" in html
    assert "+6.00" in html and "88.00 AMD" in html
    assert html.index(">SELL<") < html.index(">BUY<")
    for token in ("<script", "http:", "https:", "src=", "href=", "url(", "@import", "file:"):
        assert token not in html.lower()
    with pytest.raises(SystemExit, match="2"):
        report.main([*args, "--output", str(first)])
    assert first.read_bytes() == second.read_bytes()


@pytest.mark.parametrize(
    "selection",
    [
        ["--daily-profile", "stock"],
        ["--daily-profile"],
        [*_REFERENCE, *_REFERENCE],
        ["--daily-prof", "reference"],
        ["--daily-profile", "Reference"],
    ],
)
def test_profile_usage_errors_precede_execution(tmp_path: Path, selection: list[str]) -> None:
    target = tmp_path / "bad.html"
    with (
        patch.object(report, "run_full_day_forecast") as daily,
        patch.object(walkthrough, "_run_scenario") as hour,
        pytest.raises(SystemExit, match="2"),
    ):
        report.main(["--decision-aware", "positive", "--output", str(target), *selection])
    daily.assert_not_called()
    hour.assert_not_called()
    assert not target.exists()


@pytest.mark.usefixtures("operator_storage")
@pytest.mark.parametrize(
    ("decision", "reason"),
    [
        (["negative"], "the operator declined ingestion."),
        ([], "the operator decision is missing."),
    ],
)
def test_reference_stops(tmp_path: Path, decision: list[str], reason: str) -> None:
    output = tmp_path / "stop.html"
    args = _alternative(output)
    args[1:2] = decision
    with (
        patch.object(report, "_consumption_path") as resolve,
        patch.object(ConsumptionCsvAdapter, "ingest") as ingest,
        patch.object(walkthrough, "run_ingestion_graph") as graph,
    ):
        assert report.main([*_REFERENCE, *args]) == 0
    for call in (resolve, ingest, graph):
        call.assert_not_called()
    html = output.read_text(encoding="utf-8")
    assert reason in html and "Synthetic reference day" in html
    assert ">16:00</th><td>3.625</td><td>48.00</td>" in html
    for text in (
        "Commercial overview",
        "One-hour position",
        "Hypothetical market proposals",
        "Operator-supplied",
        "2026-10-01 10:00 UTC",
        "Expected margin",
    ):
        assert text not in html


def test_failed_reference_does_not_fall_back(tmp_path: Path) -> None:
    fixture = build_reference_day_forecast_fixture()
    plan = fixture.plan
    load = plan.consumer_load_request
    damaged = replace(plan, consumer_load_request=replace(load, history=load.history[:-1]))
    target = tmp_path / "missing.html"
    with (
        patch.object(
            report,
            "build_reference_day_forecast_fixture",
            return_value=replace(fixture, plan=damaged),
        ),
        patch.object(report, "build_full_day_forecast_fixture") as stock,
        patch.object(walkthrough, "_run_scenario") as hour,
    ):
        assert (
            report.main([*_REFERENCE, "--decision-aware", "positive", "--output", str(target)]) == 1
        )
    stock.assert_not_called()
    hour.assert_not_called()
    assert not target.exists()


def _check_reference_chart_and_table(html: str, day: ForecastingSuccess) -> None:
    rows = re.findall(r'<tr><th scope="row">(.*?)</th><td>(.*?)</td><td>(.*?)</td></tr>', html)
    powers = [Decimal(str(point.value_mw)) for point in day.consumer_load_forecast]
    prices = [point.price.amount_per_mwh for point in day.dam_price_forecast]
    assert len(rows) == 24
    for hour, (time, power, amount) in enumerate(rows):
        assert time == f"{hour:02d}:00"
        assert (Decimal(power), Decimal(amount)) == (powers[hour], prices[hour])
    figures = re.findall(r"<figure .*?</figure>", html, re.DOTALL)
    for figure, values, top in zip(figures, (powers, prices), (5.2, 64.0), strict=True):
        (line,) = re.findall(r'<polyline points="([^"]+)"', figure)
        circles = re.findall(r'<circle cx="([^"]+)%" cy="([^"]+)%"', figure)
        assert len(circles) == 24
        for hour, (pair, dot, value) in enumerate(zip(line.split(), circles, values, strict=True)):
            assert pair == ",".join(dot)
            x, y = map(Decimal, dot)
            tolerance = Decimal("0.000005")
            assert abs(x - Decimal(100 * hour) / 23) <= tolerance
            assert abs(y - 100 * (1 - value / Decimal(str(top)))) <= tolerance
    assert powers[3] == powers[4] == min(powers)
    assert powers[9] == max(powers[:12])
    assert powers.index(max(powers)) == 19
    assert prices.index(min(prices)) == 4
    assert prices.index(max(prices)) == 17
    assert prices[19] < prices[20] > prices[21]


@pytest.mark.parametrize("series", ["load", "price"])
def test_independent_reference_perturbation(tmp_path: Path, series: str) -> None:
    original = build_reference_day_forecast_fixture()
    plan = original.plan
    load = plan.consumer_load_request
    price = plan.dam_price_request
    if series == "load":
        power = load.history[16].model_copy(update={"value_mw": 3.875})
        changed = replace(
            plan,
            consumer_load_request=replace(
                load, history=(*load.history[:16], power, *load.history[17:])
            ),
        )
    else:
        amount = price.history[16].price.model_copy(update={"amount_per_mwh": Decimal("49.25")})
        dam = price.history[16].model_copy(update={"price": amount})
        changed = replace(
            plan,
            dam_price_request=replace(
                price, history=(*price.history[:16], dam, *price.history[17:])
            ),
        )
    documents = []
    forecasts = []
    for index, fixture in enumerate((original, replace(original, plan=changed))):
        target = tmp_path / f"case-{index}.html"
        with (
            patch.object(
                report, "build_reference_day_forecast_fixture", return_value=fixture
            ) as build,
            patch.object(report, "_render", wraps=report._render) as render,
        ):
            assert (
                report.main(
                    [
                        *_REFERENCE,
                        "--decision-aware",
                        "positive",
                        "--show-coverage",
                        "--output",
                        str(target),
                    ]
                )
                == 0
            )
        build.assert_called_once_with()
        day: ForecastingSuccess = render.call_args.args[1]
        html = target.read_text(encoding="utf-8")
        _check_reference_chart_and_table(html, day)
        documents.append(html.replace(report_section(html), ""))
        forecasts.append((*day.consumer_load_forecast, *day.dam_price_forecast))
    assert documents[0] == documents[1]
    before, after = forecasts
    assert [i for i in range(48) if before[i] != after[i]] == [16 if series == "load" else 40]
    if series == "load":
        assert day.consumer_load_forecast[16].value_mw == 3.875
    else:
        assert day.dam_price_forecast[16].price.amount_per_mwh == Decimal("49.25")


def test_reference_zero_load_chart() -> None:
    fixture = build_reference_day_forecast_fixture()
    load = fixture.plan.consumer_load_request
    zero = tuple(p.model_copy(update={"value_mw": 0.0}) for p in load.history)
    plan = replace(fixture.plan, consumer_load_request=replace(load, history=zero))
    fixture = replace(fixture, plan=plan)
    day = asyncio.run(run_full_day_forecast(fixture=fixture))
    html = report._daily(fixture, day, reference=True)
    assert html.count("<td>0.0</td>") == 24
    assert html.split("</figure>")[0].count('cy="50.00000%"') == 24


@pytest.mark.usefixtures("operator_storage")
def test_editorial_title_uses_returned_load_and_mode(tmp_path: Path) -> None:
    name = "scenario-0mw.csv"
    (tmp_path / name).write_bytes(_HEADER + _ROW + b"7.0\n")
    for mode, flags in (("Standard", []), ("Coverage requested", ["--show-coverage"])):
        target = tmp_path / f"{mode}.html"
        assert report.main([*_REFERENCE, *_alternative(target, name), *flags]) == 0
        html = target.read_text(encoding="utf-8")
        assert f"<title>ARAM · 7 MW · {mode} · 2026-10-01</title>" in html
        assert name not in html


@pytest.mark.usefixtures("operator_storage")
@pytest.mark.parametrize(
    ("mw", "headline", "signed"),
    [
        ("7", "Forecast demand exceeds the sale by 5 MWh.", "+5"),
        ("3", "Forecast demand exceeds the sale by 1 MWh.", "+1"),
        ("2", "Forecast demand matches the confirmed sale.", "0"),
        ("0", "Forecast demand is 2 MWh below the confirmed sale.", "-2"),
    ],
)
def test_editorial_interpretation(tmp_path: Path, mw: str, headline: str, signed: str) -> None:
    (tmp_path / "private.csv").write_bytes(_HEADER + _ROW + mw.encode() + b".0\n")
    dest = tmp_path / "report.html"
    assert report.main([*_REFERENCE, *_alternative(dest), "--show-coverage"]) == 0
    html = dest.read_text(encoding="utf-8")
    assert f"<title>ARAM · {mw} MW · Coverage requested · 2026-10-01</title>" in html
    assert headline in re.sub("<[^>]+>", "", html.split("<h1>")[1].split("</h1>")[0])
    overview = html.split('<section aria-labelledby="daily">')[0]
    assert f">{signed} <small>MWh" in overview and f">{mw}.0 MW</dd>" in overview
    assert "45.00 AMD/MWh" in overview and "42.00 AMD/MWh" in overview
    assert "+6.00 <small>AMD" in overview and "No market execution" in overview
    assert "3.625 MW" not in overview and "48.00 AMD/MWh" not in overview
    assert "Hypothetical coverage" in overview and "no automatic purchase" in overview
    daily = report_section(html)
    assert "16:00 UTC / 3.625 MW" in daily and "16:00 UTC / 48.00 AMD/MWh" in daily
    assert "42.00 AMD/MWh" not in daily and "45.00 AMD/MWh" not in daily


@pytest.mark.parametrize(
    ("args", "title", "headline"),
    [
        (["negative"], "Ingestion declined", "The operator declined offline ingestion."),
        ([], "Decision missing", "No operator decision was supplied."),
    ],
)
def test_editorial_stop(tmp_path: Path, args: list[str], title: str, headline: str) -> None:
    dest = tmp_path / "report.html"
    cli = [*_REFERENCE, "--decision-aware", *args, "--show-coverage", "--output", str(dest)]
    assert report.main(cli) == 0
    html = dest.read_text(encoding="utf-8")
    assert f"<title>ARAM · {title} · 2026-10-01</title>" in html
    assert f"<h1>{headline}</h1>" in html
    assert "16:00 UTC / 3.625 MW" in report_section(html)
    for label in ("Commercial position", "Coverage requested", "42.00 AMD/MWh", "45.00 AMD/MWh"):
        assert label not in html


def test_editorial_missing_comparison_and_ineligible_buy() -> None:
    result = walkthrough._run_scenario(
        decision_outcome="positive", show_coverage=True, print_reconciliation=True
    )
    assert result.handoff is not None
    handoff = result.handoff
    fixture = build_reference_day_forecast_fixture()
    day = asyncio.run(run_full_day_forecast(fixture=fixture))
    for amount, expected in ((None, "Unavailable"), (Decimal(0), "0.00 <small>AMD")):
        margin = handoff.risk_assessment.expected_margin
        assert margin is not None
        updated = None if amount is None else margin.model_copy(update={"amount": amount})
        assessment = handoff.risk_assessment.model_copy(update={"expected_margin": updated})
        altered = replace(
            handoff, risk_assessment=assessment, bid_proposals=handoff.bid_proposals[:1]
        )
        case = replace(result, handoff=altered, reconciliation=None, coverage=None)
        html = report._render(fixture, day, case, reference=True)
        assert "<h1>Demand variance is undetermined.</h1>" in html
        assert "Undetermined" in html and expected in html
        assert "Coverage requested" in html and "No BUY proposal returned" in html
        assert ">BUY<" not in html and "88.00 AMD" not in html
        with localcontext() as ctx:
            ctx.prec = 3
            ctx.traps[Inexact] = True
            ctx.clear_flags()
            assert report._render(fixture, day, case, reference=True) == html
            assert not any(ctx.flags.values())


def test_editorial_changed_market_and_single_execution(tmp_path: Path) -> None:
    original = walkthrough._market_snapshot

    def snapshot(
        *, workflow_id: str, request: MarketMonitoringRequest
    ) -> walkthrough._SyntheticMarketSnapshot:
        market = original(workflow_id=workflow_id, request=request)
        record = market.records[0]
        price = record.price.model_copy(update={"amount_per_mwh": Decimal("49.00")})
        return replace(market, records=(record.model_copy(update={"price": price}),))

    dest = tmp_path / "changed.html"
    with (
        patch.object(walkthrough, "_market_snapshot", side_effect=snapshot) as market,
        patch.object(report, "run_full_day_forecast", wraps=run_full_day_forecast) as daily,
        patch.object(
            walkthrough, "_execute_walkthrough", wraps=walkthrough._execute_walkthrough
        ) as hour,
        patch.object(
            ConsumptionCsvAdapter, "ingest", autospec=True, side_effect=ConsumptionCsvAdapter.ingest
        ) as csv,
        patch.object(
            walkthrough._FixtureAssessmentPort,
            "assess",
            autospec=True,
            side_effect=walkthrough._FixtureAssessmentPort.assess,
        ) as assessment,
        patch.object(walkthrough, "_coverage_terms", wraps=walkthrough._coverage_terms) as terms,
    ):
        args = [
            *_REFERENCE,
            "--decision-aware",
            "positive",
            "--show-coverage",
            "--output",
            str(dest),
        ]
        assert report.main(args) == 0
    for call in (daily, hour, csv, assessment):
        call.assert_awaited_once()
    market.assert_called_once()
    terms.assert_called_once()
    html = dest.read_text(encoding="utf-8")
    assert "49.00 AMD/MWh" in html and ">-8.00 <small>AMD" in html
    assert "42.00 AMD/MWh" not in html and "48.00 AMD/MWh" in report_section(html)


def test_editorial_highlights_returned_points_only_in_reference_day() -> None:
    fixture = build_reference_day_forecast_fixture()
    day = asyncio.run(run_full_day_forecast(fixture=fixture))
    result = walkthrough._run_scenario(
        decision_outcome="positive", show_coverage=True, print_reconciliation=True
    )
    loads, prices = day.consumer_load_forecast, day.dam_price_forecast
    load = loads[16].model_copy(update={"value_mw": 4.125})
    price = prices[16].price.model_copy(update={"amount_per_mwh": Decimal("47.125")})
    changed = replace(
        day,
        consumer_load_forecast=(*loads[:16], load, *loads[17:]),
        dam_price_forecast=(
            *prices[:16],
            prices[16].model_copy(update={"price": price}),
            *prices[17:],
        ),
    )
    original = report._render(fixture, day, result, reference=True)
    html = report._render(fixture, changed, result, reference=True)
    daily = report_section(html)
    assert html.replace(daily, "") == original.replace(report_section(original), "")
    assert "16:00 UTC / 4.125 MW" in daily and "16:00 UTC / 47.125 AMD/MWh" in daily
    for chart in daily.split("<figure ")[1:]:
        markers = re.findall(r"<circle [^>]+>", chart)
        assert [i for i, m in enumerate(markers) if 'class="selected"' in m] == [16]
        assert chart.count('class="guide"') == 1
        assert 'class="hour">16</text>' in chart


# SHA-256 of the eight published Chunk 281 documents, before the profile option.
@pytest.mark.usefixtures("operator_storage")
@pytest.mark.parametrize(
    ("case", "digest"),
    [
        ("2mw", "5c12150d5b10e5caa6d098057ee6483a257823afb580dde9dbcd88e9aef08d8c"),
        ("3mw", "7db4609911c65a20356e10b119b4694be2027b254887514251aa44e2ee99811d"),
        ("7mw-standard", "89b87821857bd522901f25154c8f8210b1c002e4a52114be7dc6a140d94058b1"),
        ("7mw", "0f3fc8f5f7de5e7a114b69fb4b956c38fa0ac3d9995cac128f62937987c362c4"),
        ("missing", "0a355f197240d1090f2c75b2b72c4fc9aed0645c5b6544f07e58c7c14f4d89cf"),
        ("negative", "e884b7e5519143e96f1730ae8080c4fe5c2d2b7e80c0d32e9b61a8a710a6288b"),
        ("positive", "0c2e1dce05de2ace4edd96c6b0ad366890ade1b8f81992236c50176a9294feb9"),
        ("standard", "2aedbf295ca245e94aa15d0469f2028ebf839e0dc0243c3e6993947de4d9405f"),
    ],
)
def test_no_profile_historical_bytes(tmp_path: Path, case: str, digest: str) -> None:
    dest = tmp_path / "original.html"
    args = ["--decision-aware"]
    if case != "missing":
        args.append("negative" if case == "negative" else "positive")
    if "standard" not in case:
        args.append("--show-coverage")
    if "mw" in case:
        (tmp_path / "private.csv").write_bytes(_HEADER + _ROW + case[0].encode() + b".0\n")
        args.extend(_alternative(dest)[2:-2])
    assert report.main([*args, "--output", str(dest)]) == 0
    assert hashlib.sha256(dest.read_bytes()).hexdigest() == digest
