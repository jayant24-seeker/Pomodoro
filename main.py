from __future__ import annotations

import argparse
import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

try:
    from tkinter import BooleanVar, IntVar, PhotoImage, Spinbox, StringVar, Tk, Toplevel
    from tkinter import ttk

    _TK_AVAILABLE = True
except Exception:
    BooleanVar = IntVar = PhotoImage = Spinbox = StringVar = Tk = Toplevel = object  # type: ignore
    ttk = Any  # type: ignore
    _TK_AVAILABLE = False


# ---------------------------- CONSTANTS ------------------------------- #
PINK = "#475569"
RED = "#334155"
GREEN = "#1D4ED8"
YELLOW = "#F5F6F8"
FONT_NAME = "Helvetica"
WORK_MIN = 25
SHORT_BREAK_MIN = 5
LONG_BREAK_MIN = 20


@dataclass(frozen=True)
class Settings:
    work_min: int = WORK_MIN
    short_break_min: int = SHORT_BREAK_MIN
    long_break_min: int = LONG_BREAK_MIN
    cycles_before_long_break: int = 4
    auto_start_next: bool = True


class PomodoroApp:
    def __init__(self) -> None:
        self.root = Tk()
        self.root.title("Pomodoro")
        self.root.configure(bg=YELLOW)
        self.root.resizable(False, False)

        self._settings_path = Path.home() / ".pomodoro_settings.json"
        self.settings = self._load_settings()

        self._after_id: str | None = None
        self._end_time: float | None = None
        self._remaining_seconds: int = self.settings.work_min * 60
        self._running: bool = False
        self._mode: str = "WORK"
        self._completed_work_sessions: int = 0
        self._last_display_seconds: int | None = None

        self._build_ui()
        self._bind_shortcuts()
        self._apply_mode("WORK", reset_remaining=True)

    # ---------------------------- UI SETUP ------------------------------- #
    def _build_ui(self) -> None:
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass

        style.configure("App.TFrame", background=YELLOW)
        style.configure("Card.TFrame", background="#FFFFFF")
        style.configure("Title.TLabel", background="#FFFFFF", foreground="#0F172A", font=(FONT_NAME, 22, "bold"))
        style.configure("Meta.TLabel", background="#FFFFFF", foreground="#64748B", font=(FONT_NAME, 11))
        style.configure("Time.TLabel", background="#FFFFFF", foreground="#0F172A", font=(FONT_NAME, 52, "bold"))
        style.configure("Mode.TLabel", background="#FFFFFF", foreground=GREEN, font=(FONT_NAME, 12, "bold"))
        style.configure("Image.TLabel", background="#FFFFFF")
        style.configure("TButton", font=(FONT_NAME, 11), padding=(12, 8))
        style.configure("Primary.TButton", font=(FONT_NAME, 11, "bold"), background="#0F172A", foreground="#FFFFFF")
        style.map(
            "Primary.TButton",
            background=[("pressed", "#0B1220"), ("active", "#111C33")],
            foreground=[("disabled", "#CBD5E1")],
        )

        style.configure("Pomodoro.Horizontal.TProgressbar", troughcolor="#E2E8F0", background=GREEN)

        outer = ttk.Frame(self.root, style="App.TFrame", padding=(22, 22, 22, 22))
        outer.grid(row=0, column=0, sticky="nsew")

        card = ttk.Frame(outer, style="Card.TFrame", padding=(22, 18, 22, 18))
        card.grid(row=0, column=0, sticky="nsew")
        card.columnconfigure(0, weight=1)

        top = ttk.Frame(card, style="Card.TFrame")
        top.grid(row=0, column=0, sticky="ew")
        top.columnconfigure(0, weight=1)

        self.title_var = StringVar(value="Pomodoro")
        title = ttk.Label(top, textvariable=self.title_var, style="Title.TLabel")
        title.grid(row=0, column=0, sticky="w")

        settings_btn = ttk.Button(top, text="Settings", command=self._open_settings)
        settings_btn.grid(row=0, column=1, sticky="e")

        self.mode_var = StringVar(value="WORK")
        self.meta_var = StringVar(value="")

        meta_row = ttk.Frame(card, style="Card.TFrame")
        meta_row.grid(row=1, column=0, sticky="ew", pady=(10, 0))
        meta_row.columnconfigure(0, weight=1)

        mode = ttk.Label(meta_row, textvariable=self.mode_var, style="Mode.TLabel")
        mode.grid(row=0, column=0, sticky="w")
        meta = ttk.Label(meta_row, textvariable=self.meta_var, style="Meta.TLabel")
        meta.grid(row=0, column=1, sticky="e")

        center = ttk.Frame(card, style="Card.TFrame")
        center.grid(row=2, column=0, sticky="nsew", pady=(14, 0))
        center.columnconfigure(0, weight=1)

        self._photo = self._load_tomato_image()
        if self._photo is not None:
            image_label = ttk.Label(center, image=self._photo, style="Image.TLabel")
            image_label.grid(row=0, column=0, pady=(0, 10))

        self.time_var = StringVar(value="00:00")
        time_label = ttk.Label(center, textvariable=self.time_var, style="Time.TLabel")
        time_label.grid(row=1, column=0)

        self.progress = ttk.Progressbar(center, mode="determinate", maximum=1.0, style="Pomodoro.Horizontal.TProgressbar")
        self.progress.grid(row=2, column=0, sticky="ew", pady=(10, 0))

        self.check_var = StringVar(value="")
        checks = ttk.Label(center, textvariable=self.check_var, style="Meta.TLabel")
        checks.grid(row=3, column=0, pady=(10, 0))

        actions = ttk.Frame(card, style="Card.TFrame")
        actions.grid(row=3, column=0, sticky="ew", pady=(18, 0))
        actions.columnconfigure(0, weight=1)
        actions.columnconfigure(1, weight=1)
        actions.columnconfigure(2, weight=1)

        self.start_pause_text = StringVar(value="Start")
        self.start_pause_btn = ttk.Button(actions, textvariable=self.start_pause_text, style="Primary.TButton", command=self.start_pause)
        self.start_pause_btn.grid(row=0, column=0, sticky="ew", padx=(0, 8))

        reset_btn = ttk.Button(actions, text="Reset", command=self.reset)
        reset_btn.grid(row=0, column=1, sticky="ew", padx=(0, 8))

        skip_btn = ttk.Button(actions, text="Skip", command=self.skip)
        skip_btn.grid(row=0, column=2, sticky="ew")

    def _bind_shortcuts(self) -> None:
        self.root.bind("<space>", lambda _e: self.start_pause())
        self.root.bind("r", lambda _e: self.reset())
        self.root.bind("s", lambda _e: self.skip())

    def _load_tomato_image(self) -> PhotoImage | None:
        try:
            asset_path = Path(__file__).resolve().parent / "tomato.png"
            if asset_path.exists():
                return PhotoImage(file=str(asset_path))
        except Exception:
            return None
        return None

    def run(self) -> None:
        self.root.mainloop()

    # ---------------------------- TIMER RESET ------------------------------- #
    def reset(self) -> None:
        self._cancel_tick()
        self._running = False
        self._end_time = None
        self._completed_work_sessions = 0
        self.check_var.set("")
        self.start_pause_text.set("Start")
        self._apply_mode("WORK", reset_remaining=True)

    # ---------------------------- TIMER MECHANISM ------------------------------- #
    def start_pause(self) -> None:
        if self._running:
            self._pause()
            return
        self._start()

    def _start(self) -> None:
        self._running = True
        self.start_pause_text.set("Pause")
        self._end_time = time.monotonic() + self._remaining_seconds
        self._tick()

    def _pause(self) -> None:
        if self._end_time is not None:
            self._remaining_seconds = max(0, int(round(self._end_time - time.monotonic())))
        self._running = False
        self.start_pause_text.set("Resume")
        self._end_time = None
        self._cancel_tick()
        self._render()

    def skip(self) -> None:
        self._cancel_tick()
        self._running = False
        self._end_time = None
        self._remaining_seconds = 0
        self._on_timer_end(count_as_completed=False)

    def _apply_mode(self, mode: str, *, reset_remaining: bool) -> None:
        self._mode = mode
        if mode == "WORK":
            self.mode_var.set("Focus")
            self._mode_color(GREEN)
            duration = self.settings.work_min * 60
        elif mode == "SHORT_BREAK":
            self.mode_var.set("Break")
            self._mode_color(PINK)
            duration = self.settings.short_break_min * 60
        else:
            self.mode_var.set("Long break")
            self._mode_color(RED)
            duration = self.settings.long_break_min * 60

        if reset_remaining:
            self._remaining_seconds = duration
        self._mode_duration_seconds = duration
        self._last_display_seconds = None
        self._render()
        self._update_window_title()

    def _mode_color(self, color: str) -> None:
        style = ttk.Style()
        style.configure("Mode.TLabel", foreground=color)
        style.configure("Pomodoro.Horizontal.TProgressbar", background=color)

    def _on_timer_end(self, *, count_as_completed: bool = True) -> None:
        try:
            self.root.bell()
        except Exception:
            pass

        if self._mode == "WORK" and count_as_completed:
            self._completed_work_sessions += 1
            self.check_var.set(" ".join(["✓"] * self._completed_work_sessions))

        next_mode = self._next_mode()
        self._apply_mode(next_mode, reset_remaining=True)

        if self.settings.auto_start_next:
            self._start()
        else:
            self._running = False
            self.start_pause_text.set("Start")

    def _next_mode(self) -> str:
        if self._mode == "WORK":
            if self._completed_work_sessions % max(1, self.settings.cycles_before_long_break) == 0:
                return "LONG_BREAK"
            return "SHORT_BREAK"
        return "WORK"

    # ---------------------------- COUNTDOWN MECHANISM ------------------------------- #
    def _tick(self) -> None:
        if not self._running:
            return
        if self._end_time is None:
            return

        remaining = max(0, int(round(self._end_time - time.monotonic())))
        self._remaining_seconds = remaining
        self._render()

        if remaining <= 0:
            self._running = False
            self.start_pause_text.set("Start")
            self._end_time = None
            self._cancel_tick()
            self._on_timer_end()
            return

        self._after_id = self.root.after(200, self._tick)

    def _cancel_tick(self) -> None:
        if self._after_id is not None:
            try:
                self.root.after_cancel(self._after_id)
            except Exception:
                pass
        self._after_id = None

    def _render(self) -> None:
        if self._last_display_seconds == self._remaining_seconds:
            return
        self._last_display_seconds = self._remaining_seconds

        minutes = self._remaining_seconds // 60
        seconds = self._remaining_seconds % 60
        self.time_var.set(f"{minutes:02d}:{seconds:02d}")

        total = max(1, getattr(self, "_mode_duration_seconds", 1))
        done = total - self._remaining_seconds
        self.progress["value"] = max(0.0, min(1.0, done / total))

        cycle_total = max(1, self.settings.cycles_before_long_break)
        cycle_pos = (self._completed_work_sessions % cycle_total) + 1
        if not self._running and self.start_pause_text.get() == "Resume":
            self.meta_var.set("Paused")
        elif not self._running and self.start_pause_text.get() == "Start" and self._remaining_seconds == self._mode_duration_seconds:
            self.meta_var.set("Ready")
        elif self._mode == "WORK":
            self.meta_var.set(f"Session {cycle_pos}/{cycle_total}")
        else:
            self.meta_var.set(f"Completed {self._completed_work_sessions}")

    def _update_window_title(self) -> None:
        label = self.mode_var.get()
        self.root.title(f"Pomodoro · {label}")

    def _load_settings(self) -> Settings:
        try:
            raw = json.loads(self._settings_path.read_text(encoding="utf-8"))
            return Settings(
                work_min=int(raw.get("work_min", WORK_MIN)),
                short_break_min=int(raw.get("short_break_min", SHORT_BREAK_MIN)),
                long_break_min=int(raw.get("long_break_min", LONG_BREAK_MIN)),
                cycles_before_long_break=int(raw.get("cycles_before_long_break", 4)),
                auto_start_next=bool(raw.get("auto_start_next", True)),
            )
        except Exception:
            return Settings()

    def _save_settings(self) -> None:
        try:
            self._settings_path.write_text(
                json.dumps(
                    {
                        "work_min": int(self.settings.work_min),
                        "short_break_min": int(self.settings.short_break_min),
                        "long_break_min": int(self.settings.long_break_min),
                        "cycles_before_long_break": int(self.settings.cycles_before_long_break),
                        "auto_start_next": bool(self.settings.auto_start_next),
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
        except Exception:
            pass

    def _open_settings(self) -> None:
        win = Toplevel(self.root)
        win.title("Settings")
        win.resizable(False, False)
        win.configure(bg=YELLOW)

        work_var = IntVar(value=self.settings.work_min)
        short_var = IntVar(value=self.settings.short_break_min)
        long_var = IntVar(value=self.settings.long_break_min)
        cycles_var = IntVar(value=self.settings.cycles_before_long_break)
        auto_var = BooleanVar(value=self.settings.auto_start_next)

        frame = ttk.Frame(win, padding=(16, 16, 16, 16))
        frame.grid(row=0, column=0)

        ttk.Label(frame, text="Work (min)").grid(row=0, column=0, sticky="w")
        Spinbox(frame, from_=1, to=180, width=6, textvariable=work_var).grid(row=0, column=1, sticky="e")

        ttk.Label(frame, text="Short break (min)").grid(row=1, column=0, sticky="w", pady=(8, 0))
        Spinbox(frame, from_=1, to=60, width=6, textvariable=short_var).grid(row=1, column=1, sticky="e", pady=(8, 0))

        ttk.Label(frame, text="Long break (min)").grid(row=2, column=0, sticky="w", pady=(8, 0))
        Spinbox(frame, from_=1, to=120, width=6, textvariable=long_var).grid(row=2, column=1, sticky="e", pady=(8, 0))

        ttk.Label(frame, text="Cycles before long break").grid(row=3, column=0, sticky="w", pady=(8, 0))
        Spinbox(frame, from_=1, to=12, width=6, textvariable=cycles_var).grid(row=3, column=1, sticky="e", pady=(8, 0))

        ttk.Checkbutton(frame, text="Auto-start next session", variable=auto_var).grid(row=4, column=0, columnspan=2, sticky="w", pady=(10, 0))

        btn_row = ttk.Frame(frame)
        btn_row.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(14, 0))
        btn_row.columnconfigure(0, weight=1)
        btn_row.columnconfigure(1, weight=1)

        def on_cancel() -> None:
            win.destroy()

        def on_save() -> None:
            self.settings = Settings(
                work_min=max(1, int(work_var.get())),
                short_break_min=max(1, int(short_var.get())),
                long_break_min=max(1, int(long_var.get())),
                cycles_before_long_break=max(1, int(cycles_var.get())),
                auto_start_next=bool(auto_var.get()),
            )
            self._save_settings()
            self.reset()
            win.destroy()

        ttk.Button(btn_row, text="Cancel", command=on_cancel).grid(row=0, column=0, sticky="ew", padx=(0, 8))
        ttk.Button(btn_row, text="Save", style="Primary.TButton", command=on_save).grid(row=0, column=1, sticky="ew")


def main() -> None:
    parser = argparse.ArgumentParser(add_help=True)
    parser.add_argument("--desktop", action="store_true")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", default=5000, type=int)
    parser.add_argument("--debug", action="store_true")
    args = parser.parse_args()

    if args.desktop:
        if not _TK_AVAILABLE:
            raise SystemExit("Tkinter is not available in this Python environment. Run without --desktop to use the web app.")
        app = PomodoroApp()
        app.run()
        return

    from web_app import create_app

    create_app().run(host=args.host, port=args.port, debug=args.debug)


if __name__ == "__main__":
    main()







