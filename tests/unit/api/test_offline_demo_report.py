"""Exercise the offline report against the real synthetic workflows."""

import asyncio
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
from scripts.run_full_day_forecast import build_full_day_forecast_fixture, run_full_day_forecast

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
@pytest.mark.parametrize(("mw", "variance"), [("3", "+1"), ("7", "+5"), ("2", "0")])
@pytest.mark.parametrize("coverage", [False, True])
def test_operator_csv_matrix(tmp_path: Path, mw: str, variance: str, coverage: bool) -> None:
    target = tmp_path / "selected.html"
    (tmp_path / "private.csv").write_bytes(_HEADER + _ROW + mw.encode() + b".0\n")
    default = tmp_path / "default.html"
    assert report.main(["--decision-aware", "positive", "--output", str(default)]) == 0
    with (
        patch.object(report, "run_full_day_forecast", wraps=run_full_day_forecast) as daily,
        patch.object(
            walkthrough, "_execute_walkthrough", wraps=walkthrough._execute_walkthrough
        ) as hour,
        patch.object(report, "_consumption_path", wraps=report._consumption_path) as select,
    ):
        assert report.main(_alternative(target) + (["--show-coverage"] if coverage else [])) == 0
    daily.assert_awaited_once()
    hour.assert_awaited_once()
    select.assert_called_once()
    html = target.read_text(encoding="utf-8")
    assert report_section(html) == report_section(default.read_text(encoding="utf-8"))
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
