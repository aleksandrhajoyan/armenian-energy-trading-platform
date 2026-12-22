"""Generate one portable offline report from two independent synthetic executions."""

import argparse
import asyncio
import ctypes
import os
import re
import stat
import sys
from datetime import UTC, datetime
from decimal import Context, Decimal, localcontext
from fractions import Fraction
from functools import partial
from html import escape
from pathlib import Path, PureWindowsPath
from tempfile import NamedTemporaryFile
from typing import NoReturn

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import run_proposal_walkthrough as walkthrough
from scripts.run_full_day_forecast import (
    FullDayForecastFixture,
    build_full_day_forecast_fixture,
    build_reference_day_forecast_fixture,
    run_full_day_forecast,
)

from energy_trading.application.orchestration.forecasting_success import ForecastingSuccess
from energy_trading.application.orchestration.risk_and_bid_proposal_handoff import (
    RiskAndBidProposalHandoff,
)

_ROOT = Path(__file__).resolve().parents[1]
_TARGETS = tuple(datetime(2026, 10, 1, hour, tzinfo=UTC) for hour in range(24))
_ISSUE = datetime(2026, 9, 30, 23, 30, tzinfo=UTC)
_DECLARED_AT = datetime(2026, 10, 1, 9, tzinfo=UTC)


def _stamp(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")


def _money(value: Decimal, *, signed: bool = False) -> str:
    # Keep sub-cent precision if present. Avoid expanding extreme exponents.
    if not value:
        return "0.00"
    sign = "+" if signed else ""
    if not -6 <= value.adjusted() <= 20:
        return format(value, sign + "E")
    whole, _, fraction = format(value, sign + "f").partition(".")
    return whole + "." + fraction.ljust(2, "0")


def _chart(
    key: str, title: str, unit: str, targets: tuple[datetime, ...], values: tuple[Decimal, ...]
) -> str:
    """Use exact ratios for coordinates. Only bounded SVG positions become floats."""
    if any(not v.is_finite() or abs(v.adjusted()) > 1000 for v in values):
        raise ValueError("Unsupported chart range")
    low, high = min(values), max(values)
    if low == high:
        pad = abs(low) / 10 or Decimal(1)
        low, high = low - pad, high + pad
    # A zero reference keeps magnitudes comparable without sharing an axis.
    low, high = min(low, Decimal(0)), max(high, Decimal(0))
    step = Decimal(1).scaleb((high - low).adjusted() - 1)
    bottom = (low // step - (low % step != 0)) * step
    top = (high // step + (high % step != 0)) * step
    if bottom == 0:
        top = ((top / step + 3) // 4) * 4 * step
    span = Fraction(top) - Fraction(bottom)
    points = []
    dots = []
    labels = []
    for index, (target, value) in enumerate(zip(targets, values, strict=True)):
        x = 100 * ((target - targets[0]) / (targets[-1] - targets[0]))
        y = float(100 * (Fraction(top) - Fraction(value)) / span)
        points.append(f"{x:.5f},{y:.5f}")
        dots.append(f'<circle cx="{x:.5f}%" cy="{y:.5f}%" r="3"/>')
        if index in (0, 4, 8, 12, 16, 20, 23):
            labels.append(
                f'<text x="{x:.5f}%" y="100%" dy="23" text-anchor="middle">{target:%H}</text>'
            )
    ticks = []
    for i in range(5):
        tick = top - (top - bottom) * i / 4
        label = format(tick.normalize(), "f") if -3 <= tick.adjusted() <= 5 else f"{tick:.1E}"
        ticks.append(
            f'<line x2="100%" y1="{25 * i}%" y2="{25 * i}%"/>'
            f'<text x="-12" y="{25 * i}%" dy="5" text-anchor="end">{label}</text>'
        )
    key = escape(key)
    path = " ".join(points)
    return f"""<figure class="{key}">
    <figcaption><i></i>{escape(title)} <span>{escape(unit)}</span></figcaption>
    <div class="plot"><svg role="img" aria-labelledby="{key}-title {key}-desc">
    <title id="{key}-title">{escape(title)} ({escape(unit)})</title>
    <desc id="{key}-desc">00–23 UTC. See the hourly table for exact values.</desc>
    {"".join(ticks)}{"".join(labels)}
    <svg viewBox="0 0 100 100" preserveAspectRatio="none" width="100%" height="100%">
    <polygon points="0,100 {path} 100,100" fill="currentColor" fill-opacity=".085"/>
    <polyline points="{path}" fill="none" stroke="currentColor" stroke-width="2.5"
        stroke-linejoin="round" vector-effect="non-scaling-stroke"/></svg>
    {"".join(dots)}</svg></div><div class="axis">Delivery hour (UTC)</div></figure>"""


def _daily(
    fixture: FullDayForecastFixture, day: ForecastingSuccess, *, reference: bool = False
) -> str:
    load = day.consumer_load_forecast
    prices = day.dam_price_forecast
    for series in (load, prices):
        if tuple(p.target_timestamp for p in series) != _TARGETS:
            raise ValueError("Unexpected target roster")
        if any(p.generated_at != _ISSUE for p in series):
            raise ValueError("Unexpected issue time")
    if any(p.price.currency != "AMD" for p in prices):
        raise ValueError("Unexpected price currency")
    targets = tuple(p.target_timestamp.astimezone(UTC) for p in load)
    power = tuple(Decimal(str(p.value_mw)) for p in load)
    amounts = tuple(p.price.amount_per_mwh for p in prices)
    rows = "".join(
        f'<tr><th scope="row">{t:%H:%M}</th><td>{mw}</td><td>{_money(amount)}</td></tr>'
        for t, mw, amount in zip(targets, power, amounts, strict=True)
    )
    disclosure = ""
    if reference:
        disclosure = """
    <p class="note"><b>Synthetic reference day.</b> These 24 forecasts use invented histories.
    The one-hour scenario has separate evidence, so values at 16:00 may differ.
    Predictive performance has not been measured.</p>"""
    return f"""<section aria-labelledby="daily">
    <div class="heading"><h2 id="daily">Full-day market forecast</h2>
    <span>Issued {_stamp(load[0].generated_at)}</span></div>{disclosure}
    <div class="panel">
    <div class="charts">
    {_chart("load", "Consumer load forecast", "MW", targets, power)}
    {_chart("price", "Day-ahead market price forecast", "AMD/MWh", targets, amounts)}
    </div>
    <details><summary>View all 24 hourly forecasts</summary>
    <table><caption>Delivery on {targets[0]:%Y-%m-%d}</caption>
    <thead><tr><th>Hour (UTC)</th><th>Load (MW)</th><th>DAM price (AMD/MWh)</th></tr></thead>
    <tbody>{rows}</tbody></table></details></div>
    <p class="note"><b>Previous-day persistence (T − 24 h)</b> · Each forecast uses the observation
    at that hour one day earlier.</p>
    <p class="snap">Synthetic histories available on {fixture.load_snapshot_available_at:%Y-%m-%d}
    · Load {fixture.load_snapshot_available_at:%H:%M} UTC
    · DAM price {fixture.dam_price_snapshot_available_at:%H:%M} UTC</p></section>"""


def _metric(label: str, value: str, unit: str, tone: str = "") -> str:
    suffix = f" <small>{escape(unit)}</small>" if unit else ""
    return (
        f"<div><dt>{escape(label)}</dt>"
        f'<dd class="{escape(tone)}">{escape(value)}{suffix}</dd></div>'
    )


def _overview(result: walkthrough._ScenarioResult, *, reference: bool = False) -> str:
    handoff = result.handoff
    if handoff is None:
        return f"""<section class="stop panel"><h2>One-hour walkthrough stopped</h2>
        <p>{escape(result.stop_message)}</p>
        Offline ingestion did not start. The independent full-day forecast follows.</section>"""
    position = result.position
    reconciliation = result.reconciliation
    forecast = handoff.forecasting_success.consumer_load_forecast
    issue = _stamp(forecast[0].generated_at) if forecast else "unavailable"
    energy = walkthrough._format_reconciliation_energy
    demand = energy(reconciliation.forecast_energy_mwh) if reconciliation else "Undetermined"
    variance = (
        energy(reconciliation.signed_variance_mwh, signed=True)
        if reconciliation
        else "Undetermined"
    )
    sale = energy(
        Decimal(str(reconciliation.sale.committed_mwh))
        if reconciliation
        else position.committed_mwh
    )
    margin = handoff.risk_assessment.expected_margin
    amount = _money(margin.amount, signed=True) if margin else "Unavailable"
    tone = (
        "loss" if margin and margin.amount < 0 else "gain" if margin and margin.amount > 0 else ""
    )
    explanation = ""
    if result.declared_consumption_available_at is not None:
        explanation = """<p class="note"><b>Operator-supplied synthetic consumption CSV.</b>
        The one-hour forecast uses the selected CSV.
        The 24-hour forecast uses a separate reference dataset.</p>"""
        if reference:
            explanation = """<p class="note"><b>Operator-supplied synthetic consumption CSV.</b>
            Only the one-hour forecast uses this file.</p>"""
    return f"""<section aria-labelledby="overview">
    <div class="heading"><h2 id="overview">Commercial overview</h2>
    <span>{position.interval_start:%H:%M}–{position.interval_end:%H:%M} UTC
    · Forecast issued {issue}</span></div>
    <dl class="panel metrics">
    {_metric("Forecast demand", demand, "MWh" if reconciliation else "")}
    {_metric("Confirmed sale", sale, "MWh")}
    {_metric("Demand variance", variance, "MWh" if reconciliation else "")}
    {_metric("Expected margin", amount, margin.currency if margin else "", tone)}
    </dl>{explanation}</section>"""


def _proposals(handoff: RiskAndBidProposalHandoff) -> str:
    rows = []
    for bid in handoff.bid_proposals:
        side = bid.side.value
        limit = bid.limit_price
        rows.append(f"""<tr>
        <th scope="row"><strong class="{escape(side)}">{escape(side.upper())}</strong></th>
        <td>{bid.quantity_mw} MW</td>
        <td>{_money(limit.amount_per_mwh)} {escape(limit.currency)}/MWh</td>
        <td>{bid.delivery_timestamp.astimezone(UTC):%H:%M} UTC</td></tr>""")
    if not rows:
        return "<p>No proposals returned.</p>"
    return f"""<table class="bids"><caption>Hypothetical market proposals</caption>
    <thead><tr><th>Side</th><th>Quantity</th><th>Limit price</th><th>Delivery</th></tr></thead>
    <tbody>{"".join(rows)}</tbody></table>"""


def _position(result: walkthrough._ScenarioResult) -> str:
    handoff = result.handoff
    if handoff is None:
        return ""
    position = result.position
    success = handoff.forecasting_success
    loads, prices = success.consumer_load_forecast, success.dam_price_forecast
    load = f"{loads[0].value_mw} MW" if loads else "Missing"
    price = "Missing"
    if prices:
        dam = prices[0].price
        price = f"{_money(dam.amount_per_mwh)} {dam.currency}/MWh"
    ceiling = cost = "Not evaluated" if not result.coverage_requested else "Unavailable"
    if result.coverage is not None:
        _, _, ceiling, cost = walkthrough._coverage_terms(result.coverage)
    terms = (
        ("Commercial evidence cutoff", _stamp(walkthrough._PROPOSAL_CUTOFF)),
        ("One-hour load forecast", load),
        ("One-hour DAM forecast", price),
        ("Outstanding purchase need", f"{position.outstanding_purchase_mwh} MWh"),
        ("Purchase ceiling", ceiling),
        ("Full coverage at BUY limit", cost),
    )
    facts = "".join(
        f"<div><dt>{label}</dt><dd>{escape(value)}</dd></div>" for label, value in terms
    )
    coverage = (
        "Coverage uses the BUY limit. Expected margin uses the forecast price."
        if result.coverage_requested
        else "Coverage was not requested. A coverage BUY is not applicable."
    )
    return f"""<section class="commercial">
    <div><h2>One-hour position</h2><dl class="terms">{facts}</dl>
    <p>The purchase need is the stipulated uncovered portion of the confirmed sale.
    Demand variance adds no automatic purchase requirement.</p></div>
    <div>{_proposals(handoff)}
    <p>Fixture policy supplies the independent SELL and any eligible coverage BUY.
    {coverage} Expected margin is an estimate, not realized profit.</p></div></section>"""


def _render(
    fixture: FullDayForecastFixture,
    day: ForecastingSuccess,
    result: walkthrough._ScenarioResult,
    *,
    reference: bool = False,
) -> str:
    with localcontext(Context(prec=50)):
        daily = _daily(fixture, day, reference=reference)
        overview = _overview(result, reference=reference)
        position = _position(result)
    evidence = ""
    decision = ""
    if result.handoff is not None:
        if result.decision != "positive":
            raise ValueError("Unexpected handoff")
        decision = '<span class="authorized">Operator authorized offline ingestion</span>'
        availability = """Both snapshots were available at 09:00 UTC
        on the delivery day."""
        declared = result.declared_consumption_available_at
        if declared is not None:
            availability = (
                f"The operator explicitly declared consumption availability at {declared:%H:%M} "
                "UTC on 1 October 2026 for this synthetic scenario. "
                "The independent market snapshot was available at 09:00 UTC."
            )
        history = "The CSV adapter normalized synthetic consumption."
        forecasts = "Separate persistence forecasts feed the walkthrough."
        evidence = f"""<p><b>One-hour evidence.</b> {history}
        A fixture supplied the market observation. {availability} {forecasts}
        Reconciliation compares forecast energy with the confirmed sale.
        A prior confirmation supplies the sale. The assessment calculates expected margin
        from fixture terms and the DAM forecast. Risk and strategy use fixtures.
        Weather and news returned no records.</p>"""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>ARAM | Offline energy report · {_TARGETS[0]:%Y-%m-%d}</title>
<style>{_STYLE}</style></head>
<body><header><div class="wrap mast">
<div class="brand"><svg width="40" height="34" viewBox="0 0 40 34" aria-hidden="true">
<path fill="#41e0ca" d="M0 32 17 2h7L7 32Zm12 0 14-24 14 24h-8l-6-11-6 11Z"/></svg>
ARAM</div><span class="product">Energy Trading Decision Support</span>
<span class="synthetic">Synthetic offline demonstration</span></div></header>
<main class="wrap"><div class="title"><h1>Delivery day <time>{_TARGETS[0]:%d %B %Y}</time></h1>
{decision}</div>{overview}{daily}{position}
<footer><h2>Evidence and scope</h2>{evidence}
<p>This synthetic report separates the daily forecast from the one-hour decision.
Only the 16:00–17:00 UTC interval is in commercial scope.
No proposals were evaluated for the other 23 intervals.
Operator permission covers offline ingestion only. No trade submission, fill,
clearing or settlement.
Partner-data calibration and market validation remain pending.</p></footer></main></body></html>
"""


_STYLE = """
*{box-sizing:border-box}
:root{color-scheme:dark;--paper:#0a1321;--surface:#111f32;--line:#2b3e55;--muted:#afc1d5;
--ink:#f3f7ff;--aqua:#46e1cb;--blue:#76b5ff;--amber:#ffcd75}
body{margin:0;background:var(--paper);color:var(--muted);
font:clamp(15px,1vw,19px)/1.48 "Segoe UI",Arial,sans-serif;
font-variant-numeric:tabular-nums;overflow-wrap:anywhere}
::selection{background:#27587b;color:white}
.wrap{width:min(92%,1780px);margin:auto}
header{border-bottom:1px solid var(--line);background:#0e1a2b}
.mast,.brand,.heading,.title,figcaption{display:flex;align-items:center;gap:1em}
.mast{padding:1.1em 0}
.brand{color:var(--ink);font-size:1.6em;font-weight:750;letter-spacing:.12em;gap:.38em}
.product{border-left:1px solid #415776;padding-left:1.1em;color:#d5e0ee;font-weight:500}
.synthetic{margin-left:auto;color:var(--amber);font-weight:600;font-size:.92em;
background:#2c271f;border:1px solid #675132;padding:.32em .83em;border-radius:6px}
.heading,.title{justify-content:space-between;flex-wrap:wrap;gap:.35em}
.title{margin:1.5em 0 1.25em}
h1,h2,dl,dd,figure,p{margin:0}
h1{font-weight:400;font-size:1.85em;letter-spacing:-.025em}
time{font-weight:650;color:var(--ink);margin-left:.28em}
.authorized{color:var(--aqua);font-weight:600}
h2,caption{font-weight:620;font-size:1.32em;letter-spacing:-.015em;color:var(--ink);text-align:left}
.heading{margin-bottom:.8em}
section+section,footer{margin-top:1.65em}
.panel{border:1px solid var(--line);border-radius:12px;background:var(--surface)}
.metrics,.charts,.commercial{display:grid;grid-template-columns:repeat(2,minmax(0,1fr))}
.metrics{grid-template-columns:repeat(4,minmax(0,1fr));padding:1.15em 0}
.metrics div{padding:0 1.6em;border-left:1px solid var(--line)}
.metrics div:first-child{border:0}
.metrics dt{font-weight:500}
dd{color:var(--ink)}
.metrics dd{font-size:clamp(30px,2.45vw,48px);font-weight:600;letter-spacing:-.025em;
line-height:1.28;margin-top:.12em}
small{font-size:.53em;letter-spacing:0;color:#bacbde;font-weight:500}
.gain,.buy{color:var(--aqua)}
.loss{color:#ff8a9c}
.sell,.stop h2{color:var(--amber)}
.stop{padding:1.2em 1.5em}
.stop p{color:var(--ink);font-size:1.15em;margin:.2em 0}
figure{padding:1.25em 1.6em 1em;color:var(--aqua)}
.price{color:var(--blue);border-left:1px solid var(--line)}
figcaption{color:var(--ink);font-size:1.12em;font-weight:600;gap:.55em}
figcaption i{width:.82em;height:.22em;background:var(--aqua);flex-shrink:0}
.price i{background:var(--blue)}
figcaption span{margin-left:auto;font-size:.85em;font-weight:500;color:var(--muted);
white-space:nowrap}
.plot{margin:1.65em 1em 1.85em 3.45em;height:clamp(160px,12vw,245px)}
.plot>svg{width:100%;height:100%;overflow:visible;display:block}
line{stroke:#334861;stroke-width:1}
circle{fill:var(--surface);stroke:currentColor;stroke-width:1.8}
text{fill:#bbccde;font-size:.88em}
.axis{text-align:center;color:var(--muted);font-size:.87em}
details{border-top:1px solid var(--line)}
summary{cursor:pointer;color:#ccdeef;font-weight:550;padding:.75em 1.6em;list-style:none}
summary::after{content:"";float:right;width:.5em;height:.5em;border:solid var(--aqua);
border-width:0 2px 2px 0;transform:rotate(45deg);margin-top:.32em}
details[open] summary::after{transform:rotate(225deg);margin-top:.55em}
summary:hover{background:#1b3047}
summary:focus-visible{outline:3px solid var(--aqua);outline-offset:-3px}
.snap{font-size:.92em;margin-top:.18em}
.note,.commercial p,footer p{font-size:.94em;margin-top:.8em}
b{font-weight:600;color:#d6e5f7}
.commercial{gap:3em;border-block:1px solid var(--line);padding:1.5em 0}
.commercial h2,caption{margin-bottom:.65em}
.terms>div{display:flex;justify-content:space-between;gap:1em;padding:.42em 0;
border-bottom:1px solid var(--line)}
.terms dd{text-align:right;font-weight:550}
table{width:100%;border-collapse:collapse;text-align:right;color:var(--ink)}
th,td{padding:.62em .45em;border-bottom:1px solid var(--line)}
th:first-child{text-align:left;padding-left:0}
th:last-child,td:last-child{padding-right:0}
th{font-weight:500}
thead{color:var(--muted);font-size:.94em}
.bids td{padding-block:1em}
details table{width:94%;margin:1em auto}
details tbody tr:nth-child(odd){background:#16263b}
footer{padding-bottom:2em}
footer p{max-width:75ch}
@media(min-width:1021px){
footer:has(p+p){display:grid;grid-template-columns:1fr 1fr;column-gap:3em}
footer h2{grid-column:1/-1}
}
@media(max-width:1020px){
.charts,.commercial{grid-template-columns:1fr;gap:0}
.commercial{gap:1.5em}
.price{border-left:0;border-top:1px solid var(--line)}
.plot{height:190px}
.metrics div{padding:0 .9em}
}
@media(max-width:760px){
body{font-size:15px}
.mast{flex-wrap:wrap;gap:.6em}
.brand{font-size:1.28em}
.brand svg{width:32px}
.product{font-size:.89em;flex:1 0 52%;padding-left:.7em}
.synthetic{margin:0;font-size:.88em}
.title{margin:1em 0}
h1{font-size:1.46em}
.metrics{grid-template-columns:repeat(2,minmax(0,1fr));padding:0}
.metrics div{padding:.85em}
.metrics div:nth-child(odd){border-left:0}
.metrics div:nth-child(n+3){border-top:1px solid var(--line)}
.metrics dt{font-size:.91em}
.metrics dd{font-size:1.77em}
.heading span{font-size:.91em}
figure{padding:1em .85em}
figcaption{font-size:1em}
.plot{margin-left:3.1em;height:148px}
summary{padding:.85em}
table{font-size:.88em}
th,td{padding:.6em .25em}
.terms>div{font-size:.94em}
.terms dd{max-width:52%}
h2,caption{font-size:1.22em}
.bids caption{font-size:1.36em}
section+section{margin-top:1.35em}
}
"""


def _plain_name(name: str) -> bool:
    return (
        bool(name)
        and not name.endswith((" ", "."))
        and not re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
        and not PureWindowsPath(name).is_reserved()
    )


def _local_volume(drive: str) -> bool:
    # Inspect the DOS device mapping before any filesystem probe, including resolve().
    if sys.platform != "win32" or not re.fullmatch(r"[a-zA-Z]:", drive):
        return False
    device = ctypes.create_unicode_buffer(1024)
    return bool(
        ctypes.windll.kernel32.QueryDosDeviceW(drive, device, len(device))
        and re.fullmatch(r"\\Device\\HarddiskVolume[0-9]+", device.value)
    )


def _unredirected(path: Path) -> os.stat_result:
    # lstat can follow non-name-surrogate reparse points on Windows.
    attributes = ctypes.windll.kernel32.GetFileAttributesW(str(path))
    if attributes == -1 or attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError("Expected a local path without redirection")
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError("Redirected paths are unsupported")
    return info


def _local_output(path: Path) -> Path:
    # Only the opt-in route requires a verified local Windows directory.
    if not path.anchor:
        path = Path.cwd() / path
    if (
        not path.is_absolute()
        or not _local_volume(path.drive)
        or not all(_plain_name(part) for part in path.parts[1:])
    ):
        raise ValueError("Expected a local path")
    for parent in reversed(path.parents):
        if not stat.S_ISDIR(_unredirected(parent).st_mode):
            raise ValueError("Invalid parent")
    return path


def _consumption_path(output: Path, name: str) -> Path:
    # The operator controls this directory throughout the run. The adapter opens by path.
    source = output.with_name(name)
    if source == output:
        raise ValueError("Input and output must differ")
    info = _unredirected(source)
    if not stat.S_ISREG(info.st_mode) or info.st_size > 4096:
        raise ValueError("Expected a small regular CSV file")
    return source


def _destination(path: Path) -> Path:
    if (
        path.suffix.lower() != ".html"
        or path.drive.startswith("\\\\")
        or ":" in str(path)[len(path.drive) :]
        or str(path).startswith("//")
    ):
        raise ValueError("Expected a local HTML path")
    parent = path.parent.resolve(strict=True)
    if parent.drive.startswith("\\\\") or parent.is_relative_to(_ROOT) or not parent.is_dir():
        raise ValueError("Invalid parent")
    target = parent / path.name
    if os.path.lexists(target):
        raise FileExistsError
    return target


def _publish(target: Path, document: bytes) -> None:
    # Publish a complete sibling file without replacing even a concurrent winner.
    with NamedTemporaryFile(dir=target.parent, delete_on_close=False) as staging:
        staging.write(document)
        staging.close()
        os.link(staging.name, target)


class _ReportParser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        # argparse can include arbitrary command-line values in syntax errors.
        super().error("Invalid report arguments. See --help for supported options.")


def main(argv: list[str] | None = None) -> int:
    parser = _ReportParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--decision-aware",
        required=True,
        nargs="?",
        choices=("positive", "negative"),
        action="append",
    )
    parser.add_argument("--show-coverage", action="store_true")
    parser.add_argument(
        "--daily-profile",
        choices=("reference",),
        action="append",
        help="Use invented reference histories for the independent 24-hour forecast only.",
    )
    parser.add_argument("--output", required=True, type=Path, action="append")
    parser.add_argument(
        "--synthetic-consumption-csv",
        action="append",
        metavar="NAME.csv",
        help="One synthetic observation in a sibling CSV (4096 bytes maximum).",
    )
    parser.add_argument(
        "--declare-consumption-available-at",
        action="append",
        metavar="UTC",
        help="Required with the CSV. Declare exactly 2026-10-01T09:00:00Z.",
    )
    args = parser.parse_args(argv)
    if args.daily_profile and len(args.daily_profile) != 1:
        parser.error("Specify at most one daily profile.")
    reference = args.daily_profile is not None
    if len(args.decision_aware) != 1 or len(args.output) != 1:
        parser.error("Specify exactly one decision and one destination.")
    names = args.synthetic_consumption_csv or []
    times = args.declare_consumption_available_at or []
    if names or times:
        if (
            len(names) != 1
            or not _plain_name(names[0])
            or Path(names[0]).suffix.lower() != ".csv"
            or times != [_DECLARED_AT.strftime("%Y-%m-%dT%H:%M:%SZ")]
        ):
            parser.error("Invalid synthetic consumption declaration.")
    try:
        path = args.output[0]
        output = _destination(_local_output(path) if names else path)
    except (ValueError, RuntimeError, OSError):
        parser.error(
            "Choose an unused local .html file in an existing directory outside the checkout."
        )
    consumption = (
        walkthrough._DeclaredConsumption(
            resolve_path=partial(_consumption_path, output, names[0]), available_at=_DECLARED_AT
        )
        if names
        else None
    )
    try:
        with localcontext(Context(prec=28)):
            fixture = (
                build_reference_day_forecast_fixture()
                if reference
                else build_full_day_forecast_fixture()
            )
            day = asyncio.run(run_full_day_forecast(fixture=fixture))
            result = walkthrough._run_scenario(
                decision_outcome=args.decision_aware[0] or "absent",
                show_coverage=args.show_coverage,
                print_reconciliation=True,
                consumption=consumption,
            )
            document = _render(fixture, day, result, reference=reference).encode("utf-8")
    except Exception:
        print(
            "Offline execution or result validation failed. No report published.", file=sys.stderr
        )
        return 1
    try:
        _publish(output, document)
    except OSError:
        print(
            "Cannot publish report. Check file access and choose an unused local path.",
            file=sys.stderr,
        )
        return 1
    print("Offline report created.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
