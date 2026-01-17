from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from flask import Flask, jsonify, render_template, request, Response


@dataclass(frozen=True)
class Settings:
    work_min: int = 25
    short_break_min: int = 5
    long_break_min: int = 20
    cycles_before_long_break: int = 4
    auto_start_next: bool = True


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


class Store:
    def __init__(self) -> None:
        self._path = Path.home() / ".pomodoro_web.json"

    def load(self) -> dict[str, Any]:
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return raw
        except Exception:
            pass
        return {}

    def save(self, data: dict[str, Any]) -> None:
        try:
            self._path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except Exception:
            pass

    def load_settings(self) -> Settings:
        data = self.load()
        raw = data.get("settings")
        if not isinstance(raw, dict):
            return Settings()

        def _int(key: str, default: int) -> int:
            try:
                return max(1, int(raw.get(key, default)))
            except Exception:
                return default

        return Settings(
            work_min=_int("work_min", 25),
            short_break_min=_int("short_break_min", 5),
            long_break_min=_int("long_break_min", 20),
            cycles_before_long_break=_int("cycles_before_long_break", 4),
            auto_start_next=bool(raw.get("auto_start_next", True)),
        )

    def save_settings(self, settings: Settings) -> None:
        data = self.load()
        data["settings"] = asdict(settings)
        data.setdefault("sessions", [])
        self.save(data)

    def append_session(self, record: dict[str, Any]) -> None:
        data = self.load()
        sessions = data.setdefault("sessions", [])
        if isinstance(sessions, list):
            sessions.append(record)
        data["sessions"] = sessions
        self.save(data)


def compute_stats(sessions: list[dict[str, Any]]) -> dict[str, Any]:
    def parse_dt(v: Any) -> datetime | None:
        if not isinstance(v, str):
            return None
        try:
            dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except Exception:
            return None

    now_local = datetime.now().astimezone()
    today = now_local.date()
    start_of_week = today - timedelta(days=today.weekday())

    today_focus_seconds = 0
    today_focus_sessions = 0
    week_focus_seconds = 0

    for s in sessions:
        if not isinstance(s, dict):
            continue
        if s.get("mode") != "WORK":
            continue
        if s.get("completed") is not True:
            continue

        ended_at = parse_dt(s.get("ended_at"))
        if ended_at is None:
            continue

        try:
            duration_sec = int(s.get("duration_sec", 0))
        except Exception:
            duration_sec = 0

        d = ended_at.astimezone(now_local.tzinfo).date()
        if d == today:
            today_focus_seconds += max(0, duration_sec)
            today_focus_sessions += 1
        if d >= start_of_week:
            week_focus_seconds += max(0, duration_sec)

    return {
        "today": {
            "focus_minutes": round(today_focus_seconds / 60),
            "focus_sessions": today_focus_sessions,
        },
        "week": {
            "focus_minutes": round(week_focus_seconds / 60),
        },
    }


def create_app() -> Flask:
    app = Flask(__name__)
    store = Store()

    def load_sessions() -> list[dict[str, Any]]:
        data = store.load()
        raw = data.get("sessions")
        if isinstance(raw, list):
            return [s for s in raw if isinstance(s, dict)]
        return []

    def parse_dt(v: Any) -> datetime | None:
        if not isinstance(v, str):
            return None
        try:
            dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except Exception:
            return None

    @app.get("/")
    def index():
        settings = store.load_settings()
        sessions = load_sessions()
        stats = compute_stats(sessions)
        return render_template(
            "index.html",
            initial_settings=asdict(settings),
            initial_stats=stats,
        )

    @app.get("/history")
    def history():
        sessions = load_sessions()
        enriched: list[dict[str, Any]] = []
        for s in sessions:
            ended_at = parse_dt(s.get("ended_at"))
            ended_local = ended_at.astimezone().strftime("%Y-%m-%d %H:%M") if ended_at else "-"
            ended_ts = ended_at.timestamp() if ended_at else 0.0
            try:
                duration_sec = int(s.get("duration_sec", 0))
            except Exception:
                duration_sec = 0
            enriched.append(
                {
                    "mode": s.get("mode") or "-",
                    "duration_min": round(max(0, duration_sec) / 60),
                    "completed": bool(s.get("completed", False)),
                    "ended_local": ended_local,
                    "ended_ts": ended_ts,
                }
            )
        enriched.sort(key=lambda r: float(r.get("ended_ts", 0.0)), reverse=True)
        enriched = enriched[:200]

        stats = compute_stats(sessions)
        return render_template("history.html", sessions=enriched, stats=stats)

    @app.get("/api/settings")
    def get_settings():
        return jsonify(asdict(store.load_settings()))

    @app.post("/api/settings")
    def update_settings():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"error": "Invalid JSON"}), 400

        def _int(key: str, default: int) -> int:
            try:
                return max(1, int(payload.get(key, default)))
            except Exception:
                return default

        settings = Settings(
            work_min=_int("work_min", 25),
            short_break_min=_int("short_break_min", 5),
            long_break_min=_int("long_break_min", 20),
            cycles_before_long_break=_int("cycles_before_long_break", 4),
            auto_start_next=bool(payload.get("auto_start_next", True)),
        )
        store.save_settings(settings)
        return jsonify(asdict(settings))

    @app.post("/api/log")
    def log_session():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"error": "Invalid JSON"}), 400

        ended_at = payload.get("ended_at")
        if not isinstance(ended_at, str) or not ended_at:
            ended_at = _now_utc().isoformat().replace("+00:00", "Z")

        record = {
            "mode": payload.get("mode"),
            "duration_sec": payload.get("duration_sec"),
            "completed": bool(payload.get("completed", False)),
            "ended_at": ended_at,
        }
        store.append_session(record)

        stats = compute_stats(load_sessions())
        return jsonify({"ok": True, "stats": stats})

    @app.get("/api/stats")
    def get_stats():
        return jsonify(compute_stats(load_sessions()))

    @app.get("/api/sessions")
    def get_sessions():
        return jsonify(load_sessions())

    @app.get("/api/export")
    def export_sessions():
        payload = {
            "settings": asdict(store.load_settings()),
            "sessions": load_sessions(),
            "exported_at": _now_utc().isoformat().replace("+00:00", "Z"),
        }
        return Response(
            json.dumps(payload, indent=2),
            mimetype="application/json",
            headers={"Content-Disposition": "attachment; filename=pomodoro-export.json"},
        )

    return app


if __name__ == "__main__":
    create_app().run(host="127.0.0.1", port=5000, debug=True)
