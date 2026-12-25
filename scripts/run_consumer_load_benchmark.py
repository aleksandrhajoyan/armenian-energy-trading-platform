"""Benchmark hourly instantaneous active power in MW for 1-31 UTC days on Windows."""

import argparse
import asyncio
import importlib.util
import re
import stat
import sys
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, NoReturn

from energy_trading.application.agents.consumer_load_forecast import ConsumerLoadForecastAgent
from energy_trading.application.errors import InvalidRequestError
from energy_trading.application.orchestration.consumer_load_history import (
    forecast_consumer_load_history_day,
    qualify_consumer_load_history_batch,
)
from energy_trading.infrastructure.adapters.structured.csv.consumption import (
    ConsumptionCsvAdapter,
    parse_operator_instant,
)
from energy_trading.infrastructure.adapters.structured.normalization import (
    PowerUnit,
    SourceValueNormalizationError,
)
from energy_trading.infrastructure.adapters.structured.time_series import IntervalGrid
from energy_trading.ml.consumer_load.historical_persistence import (
    HistoricalPersistenceResult,
    HistoricalSummary,
    evaluate_historical_persistence,
    qualify_historical_persistence,
)
from energy_trading.ml.consumer_load.previous_day_persistence import (
    PreviousDayPersistenceConsumerLoadForecastModel,
)

_SCRIPT = Path(__file__).resolve()
_ROOT = _SCRIPT.parents[1]
if TYPE_CHECKING or __package__:
    from scripts import _local_operator_files as local
else:
    # Direct isolated execution omits the script directory from the import path.
    spec = importlib.util.spec_from_file_location(
        "_local_operator_files", _SCRIPT.with_name("_local_operator_files.py")
    )
    if spec is None or spec.loader is None:
        raise SystemExit("Local file checks unavailable. Check the installation.")
    local = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(local)

_SOURCE = "historical-instantaneous-mw"
_DIAGNOSTICS = {
    "csv_operator_header": "Use the literal header consumer_id,timestamp,value_mw in that order.",
    "csv_operator_timestamp": "Use ISO timestamps with seconds and Z or a numeric UTC offset.",
    "csv_operator_power": "Use finite nonnegative decimal MW without units or separators.",
    "csv_operator_underflow": "A nonzero MW reading would become zero. Check source precision.",
    "csv_operator_consumer": "Remove whitespace around the consumer identifier.",
    "csv_row_shape_invalid": "Supply exactly three fields per row.",
    "csv_parse_failed": "Check CSV quoting and comma separators.",
    "csv_decode_failed": "Save the CSV as UTF-8.",
    "consumption_duplicate_timestamp": "Remove duplicate or conflicting UTC timestamps.",
    "consumption_interval_misaligned": "Supply observations on exact UTC hour boundaries.",
}
_HINTS = {
    "missing_24h_lag": "Supply the missing preceding-day readings.",
    "late_24h_lag": "The assumed issue and delay prevent a complete forecast day.",
    "missing_actual": "Supply the missing target readings.",
    "actual_unavailable_at_cutoff": "Some assumed finalizations fall after the truth cutoff.",
}


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        super().error("Supply each option once and use a CSV filename. See --help.")


def _arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = _Parser(
        description=__doc__,
        allow_abbrev=False,
        epilog=(
            "Use consumer_id,timestamp,value_mw with explicit ISO offsets. "
            "Include the preceding UTC day. Availability and finality are hypothetical. "
            "Keep the input stable throughout the run."
        ),
    )
    for name, help_text in (
        ("input-directory", "Trusted absolute local Windows directory outside worktrees."),
        ("instantaneous-mw-csv", "Plain UTF-8 CSV filename, at most 131072 bytes."),
        ("consumer-id", "Pseudonymous consumer matching all rows, up to 64 characters."),
        ("from-day", "First UTC evaluation day, YYYY-MM-DD."),
        ("through-day", "Last UTC evaluation day, inclusive, YYYY-MM-DD."),
        ("first-issue-at", "ISO instant on the preceding UTC day, repeated every 24 hours."),
        ("assume-final-after-minutes", "Hypothetical delay from each reading, 0 through 1440."),
        ("run-prefix", "Run identifier prefix, up to 61 characters. Each day adds -NN."),
    ):
        parser.add_argument("--" + name, action="append", required=True, help=help_text)
    args = parser.parse_args(argv)
    for key, values in vars(args).items():
        if len(values) != 1:
            parser.error("Repeated argument")
        setattr(args, key, values[0])
    if not args.instantaneous_mw_csv.lower().endswith(".csv"):
        parser.error("Unsupported format")
    return args


def _worktrees() -> set[Path]:
    roots = {_ROOT}
    if not (_ROOT / ".git").is_dir():
        raise ValueError
    try:
        entries = tuple((_ROOT / ".git" / "worktrees").iterdir())
    except FileNotFoundError:
        return roots
    for entry in entries:
        marker = Path((entry / "gitdir").read_text(encoding="utf-8").strip())
        if not marker.is_absolute() or marker.name != ".git":
            raise ValueError
        roots.add(marker.parent)
    return roots


def _input(directory: str, filename: str) -> Path:
    folder = Path(directory)
    if (
        not folder.is_absolute()
        or not local._plain_name(filename)
        or not all(local._plain_name(part) for part in folder.parts[1:])
        or not local._local_volume(folder.drive)
    ):
        raise ValueError
    roots = _worktrees()
    if any(folder.is_relative_to(root) for root in roots):
        raise ValueError
    for parent in (*reversed(folder.parents), folder):
        if (
            not stat.S_ISDIR(local._unredirected(parent).st_mode)
            or parent.resolve(strict=True) in roots
        ):
            raise ValueError
    path = folder / filename
    info = local._unredirected(path)
    if not stat.S_ISREG(info.st_mode) or info.st_size > 131072:
        raise ValueError
    return path


def _stamp(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


def _number(mw: float | None) -> str:
    return "N/A" if mw is None else format(mw, ".12g")


def _metrics(summary: HistoricalSummary) -> tuple[str, str, str]:
    return (
        _number(summary.mae.mae_mw if summary.mae else None),
        _number(summary.mean_signed_error_mw),
        _number(summary.max_absolute_error_mw),
    )


def _render(result: HistoricalPersistenceResult) -> str:
    first, last = result.days[0].plan, result.days[-1].plan
    pooled = result.pooled
    mae, bias, maximum = _metrics(pooled)
    lines = [
        "ARAM | Historical Consumer Load Benchmark",
        f"Consumer {first.consumer_id} | Previous-day persistence (T-24h)",
        "Hourly instantaneous active power (MW) | One immutable version per reading",
        f"Historical window UTC   {first.targets[0].lag_at.date()} through {last.day}",
        f"Evaluation UTC          {first.day} through {last.day} "
        f"({len(result.days)} {'day' if len(result.days) == 1 else 'days'})",
        "",
        "HYPOTHETICAL AVAILABILITY AND FINALITY",
        "Each reading is assumed available and final "
        f"{first.delay_minutes} minutes after its timestamp.",
        f"First issue {_stamp(first.issue_at)} | Repeat every 24h | "
        "Lag availability must precede issue.",
        "Truth cutoff is the following UTC midnight, inclusive.",
        "",
        "OVERALL COVERAGE" + (" | PARTIAL COVERAGE" if pooled.excluded else " | COMPLETE"),
        f"Intended hours      {pooled.intended}",
    ]
    for label, count, ratio in zip(
        ("Eligible inputs", "Produced forecasts", "Eligible actuals", "Scored forecasts"),
        (pooled.eligible_inputs, pooled.produced, pooled.eligible_truth, pooled.scoreable),
        pooled.coverage,
        strict=True,
    ):
        lines.append(f"{label:20}{count}/{pooled.intended}  ({ratio:.2%})")
    lines.extend(
        [
            f"Excluded targets    {pooled.excluded}",
            "",
            "POOLED METRICS | Equal weight per scored hour",
            f"Mean absolute error     {mae} MW",
            f"Mean signed error       {bias} MW",
            f"Maximum absolute error  {maximum} MW",
            "Signed error = forecast minus actual. "
            "Positive means overforecast, negative underforecast.",
            "",
            "DAILY RESULTS | MW | Coverage counts and percentages use all 24 intended hours",
            "UTC day      Inputs       Forecasts    Actuals      "
            "Scored       Excl   MAE   Bias   Max abs",
        ]
    )
    for day in result.days:
        s = day.summary
        ratios = " ".join(
            f"{n:2} {r:8.2%} "
            for n, r in zip(
                (s.eligible_inputs, s.produced, s.eligible_truth, s.scoreable),
                s.coverage,
                strict=True,
            )
        )
        lines.append(f"{day.plan.day}   {ratios}  {s.excluded:2}     " + "   ".join(_metrics(s)))
    lines.extend(["", "EXCLUSIONS | A target may have more than one reason"])
    if not pooled.exclusions:
        lines.append("None")
    for reason, n in pooled.exclusions:
        lines.append(f"{reason}  {n}  {_HINTS[reason]}")
    for day in result.days:
        if day.summary.exclusions:
            lines.append(
                f"{day.plan.day}  " + "  ".join(f"{r}={n}" for r, n in day.summary.exclusions)
            )
    lines.extend(["", "HOURLY EVIDENCE | MW"])
    for day in result.days:
        plan = day.plan
        lines.extend(
            [
                f"Run {plan.run_id} | Issued {_stamp(plan.issue_at)} | "
                f"Truth through {_stamp(plan.truth_cutoff)}",
                "Target UTC            Required lag UTC          "
                "Forecast       Actual        Error  Status",
            ]
        )
        for hour in day.hours:
            t = hour.target
            status = ", ".join(t.reasons) or "scored"
            prediction = _number(hour.forecast.value_mw if hour.forecast else None)
            actual = _number(t.actual.value_mw if t.actual else None)
            lines.append(
                f"{_stamp(t.timestamp)}  {_stamp(t.lag_at)}  {prediction:>12} {actual:>12} "
                f"{_number(hour.signed_error_mw):>12}  {status}"
            )
    lines.extend(
        [
            "",
            "LIMITATIONS",
            "Retrospective numerical benchmark only. Availability and finality are hypothetical.",
            "Historical receipt, revisions and operational replay are unverified.",
            "No market eligibility, production accuracy or profitability is established.",
        ]
    )
    return "\n".join(lines)


async def _benchmark(args: argparse.Namespace) -> HistoricalPersistenceResult:
    for value, limit in ((args.consumer_id, 64), (args.run_prefix, 61)):
        if len(value) > limit or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", value):
            raise InvalidRequestError(
                "Use ASCII IDs starting with a letter or digit (consumer 64, prefix 61 max)."
            )
    try:
        start, last = date.fromisoformat(args.from_day), date.fromisoformat(args.through_day)
        count = (last - start).days + 1
        if (
            start.isoformat() != args.from_day
            or last.isoformat() != args.through_day
            or start == date.min
            or last == date.max
            or not 1 <= count <= 31
        ):
            raise ValueError
        issue = parse_operator_instant(args.first_issue_at)
        if issue.date() != start - timedelta(days=1):
            raise ValueError
    except (SourceValueNormalizationError, ValueError, OverflowError):
        raise InvalidRequestError(
            "Use 1-31 representable UTC days and an explicit ISO issue on the preceding UTC day."
        ) from None
    if (
        not re.fullmatch(r"[0-9]{1,4}", args.assume_final_after_minutes)
        or int(args.assume_final_after_minutes) > 1440
    ):
        raise InvalidRequestError("Supply an integer delay from 0 to 1440 minutes.")
    delay = int(args.assume_final_after_minutes)
    try:
        path = _input(args.input_directory, args.instantaneous_mw_csv)
    except (OSError, RuntimeError, ValueError):
        raise InvalidRequestError(
            "Use a regular CSV of at most 131072 bytes in a trusted local Windows "
            "directory outside worktrees. Check access and redirection."
        ) from None
    try:
        source = ConsumptionCsvAdapter(
            path=path,
            source_name=_SOURCE,
            source_power_unit=PowerUnit.MW,
            strict_operator=True,
            interval_grid=IntervalGrid(timedelta(hours=1), datetime.combine(start, time.min, UTC)),
        )
        batch = await source.ingest()
    except Exception:
        raise InvalidRequestError("Cannot read the CSV. Check access and UTF-8 encoding.") from None
    try:
        records = qualify_consumer_load_history_batch(
            batch=batch,
            expected_source=_SOURCE,
            consumer_id=args.consumer_id,
            from_day=start,
            through_day=last,
        )
    except InvalidRequestError:
        for diagnostic in batch.diagnostics:
            if diagnostic.code in _DIAGNOSTICS:
                raise InvalidRequestError(_DIAGNOSTICS[diagnostic.code]) from None
        raise
    days = qualify_historical_persistence(
        records=records,
        consumer_id=args.consumer_id,
        from_day=start,
        through_day=last,
        first_issue_at=issue,
        delay_minutes=delay,
        run_ids=tuple(f"{args.run_prefix}-{i:02}" for i in range(1, count + 1)),
    )
    agent = ConsumerLoadForecastAgent(PreviousDayPersistenceConsumerLoadForecastModel())
    forecasts = []
    for day in days:
        forecasts.append(
            await forecast_consumer_load_history_day(
                agent=agent,
                consumer_id=day.consumer_id,
                forecast_run_id=day.run_id,
                day=day.day,
                issue_at=day.issue_at,
                delay_minutes=delay,
                targets=day.eligible_targets,
                history=day.history,
            )
        )
    return evaluate_historical_persistence(days=days, forecasts=tuple(forecasts))


def main(argv: list[str] | None = None) -> int:
    args = _arguments(argv)
    try:
        report = _render(asyncio.run(_benchmark(args)))
    except InvalidRequestError as error:
        print(f"Benchmark unavailable. {error.message}", file=sys.stderr)
        return 1
    except Exception:
        print("Benchmark unavailable. Check the input and local installation.", file=sys.stderr)
        return 1
    print(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
