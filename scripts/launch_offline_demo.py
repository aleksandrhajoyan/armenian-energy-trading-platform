"""Windows presentation controls for the standalone synthetic report."""

from __future__ import annotations

import ctypes
import os
import stat
import subprocess
import sys
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
REPORT = ROOT / "scripts" / "run_offline_demo_report.py"
SCENARIOS = {
    "0 MW — Zero demand": "scenario-0mw.csv",
    "2 MW — Equal to commitment": "scenario-2mw.csv",
    "3 MW — Baseline": "scenario-3mw.csv",
    "7 MW — Higher demand": "scenario-7mw.csv",
}
AVAILABLE = "2026-10-01T09:00:00Z"


@dataclass
class Selection:
    scenario: str = "3 MW — Baseline"
    decision: str = ""
    acknowledged: bool = False
    coverage: bool = False

    def change_scenario(self, scenario: str) -> None:
        self.scenario = scenario
        self.reset()

    def reset(self) -> None:
        self.decision = ""
        self.acknowledged = self.coverage = False

    def arguments(self) -> list[str]:
        if self.scenario not in SCENARIOS:
            raise ValueError("Choose a listed consumption scenario.")
        args = ["--daily-profile", "reference", "--decision-aware"]
        if self.decision == "missing":
            return args
        if self.decision == "negative":
            return [*args, "negative"]
        if self.decision != "positive":
            raise ValueError("Choose an operator decision.")
        if not self.acknowledged:
            raise ValueError("Confirm when the synthetic snapshot was available.")
        args.extend(
            [
                "positive",
                "--synthetic-consumption-csv",
                SCENARIOS[self.scenario],
                "--declare-consumption-available-at",
                AVAILABLE,
            ]
        )
        if self.coverage:
            args.append("--show-coverage")
        return args


def offline_environment() -> dict[str, str]:
    allowed = {"SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERPROFILE", "LOCALAPPDATA", "APPDATA"}
    return {k: v for k, v in os.environ.items() if k.upper() in allowed}


def demo_directory() -> Path:
    return Path.home() / "AramOfflineDemo"


def open_report(path: Path) -> None:
    if sys.platform != "win32":
        raise OSError
    os.startfile(path)


class Launcher:
    """One outstanding report process. All calls run on the Tk thread."""

    def __init__(self, selection: Selection) -> None:
        self.selection = selection
        self._child: subprocess.Popen[bytes] | None = None
        self._output: Path | None = None
        self._decision = ""

    @property
    def running(self) -> bool:
        return self._child is not None

    def start(self) -> str:
        if self.running:
            return "Running offline workflow…"
        try:
            args = self.selection.arguments()
        except ValueError as error:
            return str(error)
        finally:
            self._decision = self.selection.decision
            self.selection.reset()

        if not PYTHON.is_file() or not REPORT.is_file():
            return "Report tools are missing. Check the local installation."
        try:
            # Apply the report's stricter Windows checks even on stops without a CSV.
            from scripts import run_offline_demo_report as report

            path = demo_directory() / f"Aram-report-{uuid4().hex}.html"
            self._output = report._destination(report._local_output(path))
            if self._output != path:
                raise ValueError
        except (OSError, ValueError, RuntimeError):
            return "Check the local AramOfflineDemo folder and choose Run again."
        try:
            self._child = subprocess.Popen(
                [str(PYTHON), "-I", "-B", str(REPORT), *args, "--output", str(path)],
                cwd=ROOT,
                env=offline_environment(),
                shell=False,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError:
            return "Could not start the report. Check the local installation."
        return "Running offline workflow…"

    def poll(self) -> str | None:
        if self._child is None:
            return None
        code = self._child.poll()
        if code is None:
            return None
        self._child = None
        path, self._output = self._output, None
        if code != 0 or path is None:
            if code == 2:
                return "Report rejected. Check the destination and launcher settings."
            if code == 1 and self._decision == "positive":
                return "Report failed. Check the prepared CSV and folder permissions."
            return "Report process stopped. Check the local setup before trying again."

        from scripts import run_offline_demo_report as report

        try:
            report._local_output(path)
            info = report._unredirected(path)
            if (
                path.parent != demo_directory()
                or not stat.S_ISREG(info.st_mode)
                or not info.st_size
            ):
                raise ValueError
        except (OSError, ValueError, RuntimeError):
            return "Could not verify the new report. Nothing was opened."
        try:
            open_report(path)
        except OSError:
            return f"Report created. Open this file in AramOfflineDemo manually:\n{path.name}"
        if self._decision == "negative":
            return "Report created. Ingestion declined."
        if self._decision == "missing":
            return "Report created. Ingestion stopped without a decision."
        return "Report created. Opening requested."


def main() -> None:
    import tkinter as tk
    from tkinter import ttk

    ctypes.windll.user32.SetProcessDPIAware()
    root = tk.Tk()
    root.withdraw()
    root.title("ARAM  |  Offline demonstration")
    # Leave room for the title bar and taskbar on compact or scaled displays.
    scale = min(root.winfo_fpixels("1i") / 96, (root.winfo_screenheight() - 100) / 620)
    root.tk.call("tk", "scaling", scale * 96 / 72)

    def px(n: int) -> int:
        return round(n * scale)

    paper, surface, line = "#0a1321", "#111f32", "#304660"
    ink, muted, teal, amber = "#f3f7ff", "#afc1d5", "#46e1cb", "#ffcd75"
    body = ("Segoe UI", 11)
    heading = ("Segoe UI Semibold", 12)
    root.configure(bg=paper)
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(".", font=body, background=surface, foreground=ink, focuscolor=teal)
    for widget in ("TRadiobutton", "TCheckbutton"):
        style.configure(
            widget,
            padding=(px(4), px(6)),
            indicatormargin=(0, 0, px(10), 0),
            indicatorsize=px(16),
            indicatorbackground=paper,
            indicatorforeground=paper,
        )
        style.map(
            widget,
            background=[("active", "#1b3149")],
            foreground=[("disabled", "#91a5bc")],
            indicatorbackground=[("selected", teal), ("disabled", line)],
        )
    style.configure(
        "TCombobox",
        padding=px(8),
        arrowsize=px(16),
        arrowcolor=ink,
        bordercolor=line,
        lightcolor=line,
        darkcolor=line,
    )
    style.map(
        "TCombobox",
        fieldbackground=[("readonly", paper), ("disabled", surface)],
        foreground=[("disabled", muted), ("readonly", ink)],
        selectbackground=[("readonly", paper)],
        selectforeground=[("readonly", ink)],
        bordercolor=[("focus", teal)],
    )
    for key, value in (
        ("background", surface),
        ("foreground", ink),
        ("selectBackground", teal),
        ("selectForeground", paper),
        ("font", body),
    ):
        root.option_add("*TCombobox*Listbox." + key, value)
    style.configure(
        "TButton",
        font=heading,
        padding=px(11),
        background=teal,
        foreground=paper,
        borderwidth=0,
        focuscolor=paper,
    )
    style.map(
        "TButton",
        background=[("disabled", line), ("pressed", "#2cb6a4"), ("active", "#81f3df")],
        foreground=[("disabled", muted)],
    )
    selection = Selection()
    session = Launcher(selection)
    decision = tk.StringVar(root)
    coverage = tk.BooleanVar(root)
    acknowledged = tk.BooleanVar(root)
    status = tk.StringVar(root, "Ready")
    root.columnconfigure(0, weight=1)
    root.rowconfigure(1, weight=1)
    gap = px(24)

    header = tk.Frame(root, bg=paper)
    header.grid(row=0, column=0, sticky="ew", padx=gap, pady=px(20))
    mark = tk.Canvas(header, bg=paper, width=px(38), height=px(34), highlightthickness=0)
    mark.create_polygon(*(px(n) for n in (0, 32, 17, 2, 24, 2, 7, 32)), fill=teal)
    mark.create_polygon(
        *(px(n) for n in (12, 32, 23, 12, 35, 32, 28, 32, 23, 23, 19, 32)), fill=teal
    )
    mark.pack(side="left", padx=(0, px(8)))
    tk.Label(header, text="ARAM", font=("Segoe UI", 20, "bold"), fg=ink, bg=paper).pack(side="left")
    tk.Label(header, text="Energy Trading Decision Support", font=body, fg=muted, bg=paper).pack(
        side="left", padx=px(14)
    )
    tk.Label(
        header,
        text="Synthetic offline demonstration\nNo market execution",
        justify="right",
        font=("Segoe UI Semibold", 10),
        fg=amber,
        bg=paper,
    ).pack(side="right")

    form = tk.Frame(root, bg=surface, padx=gap, pady=px(18))
    form.grid(row=1, column=0, sticky="nsew", padx=gap)
    form.columnconfigure(0, weight=1)
    form.columnconfigure(1, weight=1)

    def label(row: int, col: int, text: str) -> None:
        tk.Label(form, text=text, font=heading, bg=surface, fg=ink).grid(
            row=row, column=col, sticky="w", pady=(0, px(6))
        )

    label(0, 0, "Consumption scenario")
    label(0, 1, "Daily forecast")
    scenario = ttk.Combobox(form, state="readonly", font=body, width=27, values=tuple(SCENARIOS))
    scenario.set(selection.scenario)
    scenario.grid(row=1, column=0, sticky="ew", padx=(0, gap))
    tk.Label(
        form,
        text="Synthetic reference day\n1 October 2026",
        font=body,
        fg=muted,
        bg=surface,
        justify="left",
    ).grid(row=1, column=1, sticky="w")
    for row in (2, 7):
        tk.Frame(form, bg=line, height=1).grid(
            row=row, column=0, columnspan=2, sticky="ew", pady=px(15)
        )
        form.rowconfigure(row, weight=1)
    label(3, 0, "Operator decision")

    def refresh() -> None:
        busy = session.running
        enabled = decision.get() == "positive" and not busy
        for radio in radios:
            radio.configure(state="disabled" if busy else "normal")
        for check in (include, declaration):
            check.configure(state="normal" if enabled else "disabled")
        scenario.configure(
            state="disabled" if busy or decision.get() in ("negative", "missing") else "readonly"
        )
        run.configure(
            state="disabled" if busy else "normal",
            text="Running offline workflow…" if busy else "Run and open report",
        )

    def clear_options() -> None:
        coverage.set(False)
        acknowledged.set(False)
        status.set("Ready")
        feedback.configure(fg=muted)
        refresh()

    def changed(event: tk.Event[tk.Misc]) -> None:
        selection.change_scenario(scenario.get())
        decision.set("")
        clear_options()

    scenario.bind("<<ComboboxSelected>>", changed)
    radios = []
    for row, (value, text) in enumerate(
        (
            ("positive", "Authorize offline ingestion"),
            ("negative", "Decline offline ingestion"),
            ("missing", "Demonstrate missing decision"),
        ),
        4,
    ):
        radio = ttk.Radiobutton(
            form, variable=decision, value=value, text=text, command=clear_options, takefocus=True
        )
        radio.grid(row=row, column=0, columnspan=2, sticky="w")
        radios.append(radio)
    include = ttk.Checkbutton(
        form,
        text="Include hypothetical purchase coverage",
        variable=coverage,
        command=lambda: acknowledged.set(False),
    )
    include.grid(row=8, column=0, columnspan=2, sticky="w")
    declaration = ttk.Checkbutton(
        form,
        text="I declare the synthetic snapshot available at 09:00 UTC on 1 October 2026.",
        variable=acknowledged,
    )
    declaration.grid(row=9, column=0, columnspan=2, sticky="w")

    def show(message: str) -> None:
        status.set(message)
        feedback.configure(fg=teal if message.startswith(("Running", "Report created.")) else amber)
        refresh()
        if session.running:
            root.after(100, check_child)

    def check_child() -> None:
        result = session.poll()
        if result is None:
            root.after(100, check_child)
        else:
            show(result)
            radios[0].focus_set()

    def submit() -> None:
        if session.running:
            return
        selection.decision = decision.get()
        selection.acknowledged = acknowledged.get()
        selection.coverage = coverage.get()
        message = session.start()
        decision.set("")
        clear_options()
        show(message)

    def close() -> None:
        if session.running:
            status.set("Please wait for the current report before closing.")
        else:
            root.destroy()

    run = ttk.Button(root, text="Run and open report", command=submit)
    run.grid(row=2, column=0, sticky="ew", padx=gap, pady=(px(18), px(6)))
    feedback = tk.Label(root, textvariable=status, bg=paper, fg=muted, font=body, height=2)
    feedback.grid(row=3, column=0, sticky="ew", pady=(0, px(10)))
    refresh()
    root.protocol("WM_DELETE_WINDOW", close)
    root.update_idletasks()
    width = max(px(740), root.winfo_reqwidth())
    height = root.winfo_reqheight()
    root.minsize(width, height)
    root.geometry(
        f"{width}x{height}+{(root.winfo_screenwidth() - width) // 2}"
        f"+{max(0, (root.winfo_screenheight() - height) // 2 - 30)}"
    )
    root.deiconify()
    scenario.focus_set()
    root.mainloop()


if __name__ == "__main__":
    try:
        sys.path.insert(0, str(ROOT))
        # Load shared path checks at startup, before accepting an operator action.
        import_module("scripts.run_offline_demo_report")
        main()
    except Exception:
        ctypes.windll.user32.MessageBoxW(
            None, "Check the local Python environment and report files.", "ARAM could not start", 16
        )
        raise SystemExit(1) from None
