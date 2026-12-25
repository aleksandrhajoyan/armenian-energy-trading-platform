"""Forecast one UTC day from 24 instantaneous MW observations in a local Windows CSV."""

import argparse
import asyncio
import importlib.util
import re
import stat
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, NoReturn

from energy_trading.application.agents.consumer_load_forecast import ConsumerLoadForecastAgent
from energy_trading.application.errors import InvalidRequestError
from energy_trading.application.orchestration.consumer_load_day import forecast_consumer_load_day
from energy_trading.application.ports.structured_ingestion import StructuredIngestionPort
from energy_trading.domain.models import ConsumptionRecord
from energy_trading.infrastructure.adapters.structured.csv.consumption import (
    ConsumptionCsvAdapter,
    parse_operator_instant,
)
from energy_trading.infrastructure.adapters.structured.normalization import (
    PowerUnit,
    SourceValueNormalizationError,
)
from energy_trading.infrastructure.adapters.structured.time_series import IntervalGrid
from energy_trading.ml.consumer_load.previous_day_persistence import (
    PreviousDayPersistenceConsumerLoadForecastModel,
)

_SCRIPT = Path(__file__).resolve()
_ROOT = _SCRIPT.parents[1]
if TYPE_CHECKING or __package__:
    from scripts import _local_operator_files as local
else:
    # Isolated direct execution omits the script directory from the import path.
    spec = importlib.util.spec_from_file_location(
        "_local_operator_files", _SCRIPT.with_name("_local_operator_files.py")
    )
    if spec is None or spec.loader is None:
        raise SystemExit("Local file checks unavailable. Check the installation.")
    local = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(local)

_SOURCE = "operator-instantaneous-mw"
_DIAGNOSTICS = {
    "csv_operator_header": "Use the exact header consumer_id,timestamp,value_mw in that order.",
    "csv_operator_timestamp": "Use ISO timestamps with seconds and Z or a numeric UTC offset.",
    "csv_operator_power": "Supply finite nonnegative MW without unit text or thousands separators.",
    "csv_operator_underflow": "A nonzero MW reading would become zero. Check the source precision.",
    "csv_operator_consumer": "Supply a consumer identifier without surrounding whitespace.",
    "csv_row_shape_invalid": "Supply exactly three comma-separated fields in every row.",
    "csv_row_validation_failed": "Check each consumer, timestamp and MW reading.",
    "csv_parse_failed": "Check CSV quoting and comma separators.",
    "csv_decode_failed": "Save the CSV in UTF-8.",
    "consumption_duplicate_timestamp": "Remove duplicate or conflicting UTC timestamps.",
    "consumption_interval_misaligned": "Supply observations on exact UTC hour boundaries.",
}


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        if message == "Unsupported format":
            super().error("Only instantaneous MW CSV input is supported. See --help.")
        super().error("Invalid arguments. Supply each option once. See --help.")


def _arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = _Parser(
        description=__doc__,
        allow_abbrev=False,
        epilog=(
            "Use consumer_id,timestamp,value_mw and the preceding UTC day's 00:00 through "
            "23:00 samples. Use YYYY-MM-DDTHH:MM:SSZ or an explicit +/-HH:MM offset. "
            "Declare the whole snapshot available before issue and issue before UTC midnight."
        ),
    )
    for option, help_text in (
        ("input-directory", "Absolute trusted Windows directory outside worktrees."),
        ("instantaneous-mw-csv", "Plain UTF-8 CSV filename, at most 4096 bytes."),
        ("consumer-id", "Pseudonymous consumer matching all rows."),
        ("forecast-day", "Forecast day in UTC, YYYY-MM-DD."),
        ("issue-at", "Explicit forecast issue instant."),
        ("declare-available-at", "When this exact complete snapshot was available."),
        ("run-id", "Explicit identifier for this forecast run."),
    ):
        parser.add_argument("--" + option, help=help_text, required=True, action="append")
    args = parser.parse_args(argv)
    for key, values in vars(args).items():
        if len(values) != 1:
            parser.error("Repeated option")
        setattr(args, key, values[0])
    if not args.instantaneous_mw_csv.lower().endswith(".csv"):
        parser.error("Unsupported format")
    return args


def _worktrees() -> tuple[Path, ...]:
    """Read registrations from the primary checkout without visiting linked worktrees."""
    roots = [_ROOT]
    if not (_ROOT / ".git").is_dir():
        raise ValueError
    registry = _ROOT / ".git" / "worktrees"
    try:
        registrations = tuple(registry.iterdir())
    except FileNotFoundError:
        return tuple(roots)
    for entry in registrations:
        marker = Path((entry / "gitdir").read_text(encoding="utf-8").strip())
        if not marker.is_absolute() or marker.name != ".git":
            raise ValueError
        roots.append(marker.parent)
    return tuple(roots)


def _input(directory: str, name: str) -> Path:
    folder = Path(directory)
    if (
        not folder.is_absolute()
        or not local._plain_name(name)
        or not all(local._plain_name(part) for part in folder.parts[1:])
        or not local._local_volume(folder.drive)
    ):
        raise ValueError
    roots = _worktrees()
    if any(folder.is_relative_to(root) for root in roots):
        raise ValueError
    for parent in (*reversed(folder.parents), folder):
        if not stat.S_ISDIR(local._unredirected(parent).st_mode):
            raise ValueError
        # Also reject short-name aliases after checking each component for redirection.
        if parent.resolve(strict=True) in roots:
            raise ValueError
    path = folder / name
    info = local._unredirected(path)
    if not stat.S_ISREG(info.st_mode) or info.st_size > 4096:
        raise ValueError
    return path


def _stamp(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


async def _report(args: argparse.Namespace) -> str:
    for identifier in (args.consumer_id, args.run_id):
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", identifier):
            raise InvalidRequestError(
                "Use 1-64 ASCII letters, digits, dots, dashes or underscores for IDs. "
                "Start with a letter or digit."
            )
    try:
        day = date.fromisoformat(args.forecast_day)
        if day.isoformat() != args.forecast_day:
            raise ValueError
        issue = parse_operator_instant(args.issue_at)
        available = parse_operator_instant(args.declare_available_at)
    except (SourceValueNormalizationError, ValueError):
        raise InvalidRequestError(
            "Check the forecast date and both ISO timestamps. Include seconds and a UTC offset."
        ) from None
    try:
        path = _input(args.input_directory, args.instantaneous_mw_csv)
    except (OSError, RuntimeError, ValueError):
        raise InvalidRequestError(
            "Use a regular CSV of at most 4096 bytes in a trusted local Windows directory "
            "outside worktrees. Check the filename, permissions and redirection."
        ) from None

    source: StructuredIngestionPort[ConsumptionRecord] = ConsumptionCsvAdapter(
        path=path,
        source_name=_SOURCE,
        source_power_unit=PowerUnit.MW,
        strict_operator=True,
        interval_grid=IntervalGrid(
            timedelta(hours=1), datetime.combine(day, datetime.min.time(), UTC)
        ),
    )
    try:
        batch = await source.ingest()
    except Exception:
        raise InvalidRequestError("Could not read the CSV. Check access and encoding.") from None
    agent = ConsumerLoadForecastAgent(PreviousDayPersistenceConsumerLoadForecastModel())
    try:
        points = await forecast_consumer_load_day(
            batch=batch,
            expected_source=_SOURCE,
            consumer_id=args.consumer_id,
            forecast_run_id=args.run_id,
            forecast_day=day,
            snapshot_available_at=available,
            generated_at=issue,
            agent=agent,
        )
    except InvalidRequestError:
        for diagnostic in batch.diagnostics:
            if diagnostic.code in _DIAGNOSTICS:
                raise InvalidRequestError(_DIAGNOSTICS[diagnostic.code]) from None
        raise

    lines = [
        "ARAM | Consumer Load Forecast",
        f"Consumer {args.consumer_id} | Run {args.run_id} | Forecast day {day} UTC",
        f"Issued {_stamp(issue)} | Complete snapshot available {_stamp(available)} (declared)",
        "Local CSV | Instantaneous active power (MW) | "
        f"{len(batch.records)} of 24 observations accepted",
        "Previous-day persistence (T-24h) | 24 validated forecast points",
        "",
        "Target UTC             Observation UTC        Forecast MW",
    ]
    for point in points:
        target = point.target_timestamp
        lines.append(
            f"{_stamp(target):23}{_stamp(target - timedelta(hours=24)):23}{point.value_mw}"
        )
    lines.extend(
        [
            "",
            "Offline baseline. Predictive accuracy has not been measured.",
            "Operator declarations do not prove historical receipt, revision history "
            "or market eligibility.",
        ]
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    args = _arguments(argv)
    try:
        report = asyncio.run(_report(args))
    except InvalidRequestError as error:
        print(f"Forecast unavailable. {error.message}", file=sys.stderr)
        return 1
    except Exception:
        print("Forecast unavailable. Check the input and local installation.", file=sys.stderr)
        return 1
    print(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
