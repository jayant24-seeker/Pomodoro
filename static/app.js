(() => {
  function parseJsonScript(id) {
    const node = document.getElementById(id);
    if (!node) return null;
    try {
      return JSON.parse(node.textContent || "null");
    } catch (_) {
      return null;
    }
  }

  const initialSettings = parseJsonScript("initial-settings") || {};
  const SETTINGS = {
    work_min: 25,
    short_break_min: 5,
    long_break_min: 20,
    cycles_before_long_break: 4,
    auto_start_next: true,
    ...initialSettings,
  };

  const el = {
    modeLabel: document.getElementById("modeLabel"),
    metaLabel: document.getElementById("metaLabel"),
    timeLabel: document.getElementById("timeLabel"),
    progressFill: document.getElementById("progressFill"),
    checks: document.getElementById("checks"),

    startPause: document.getElementById("startPause"),
    reset: document.getElementById("reset"),
    skip: document.getElementById("skip"),

    openSettings: document.getElementById("openSettings"),
    overlay: document.getElementById("modalOverlay"),
    closeSettings: document.getElementById("closeSettings"),
    cancelSettings: document.getElementById("cancelSettings"),
    settingsForm: document.getElementById("settingsForm"),
    notifyBtn: document.getElementById("notifyBtn"),
    settingsStatus: document.getElementById("settingsStatus"),

    todayMinutes: document.getElementById("todayMinutes"),
    todaySessions: document.getElementById("todaySessions"),
    weekMinutes: document.getElementById("weekMinutes"),
  };

  const initialStats = parseJsonScript("initial-stats") || {};
  if (initialStats.today) {
    if (typeof initialStats.today.focus_minutes !== "undefined") el.todayMinutes.textContent = initialStats.today.focus_minutes;
    if (typeof initialStats.today.focus_sessions !== "undefined") el.todaySessions.textContent = initialStats.today.focus_sessions;
  }
  if (initialStats.week && typeof initialStats.week.focus_minutes !== "undefined") {
    el.weekMinutes.textContent = initialStats.week.focus_minutes;
  }

  const MODE = {
    WORK: "WORK",
    SHORT_BREAK: "SHORT_BREAK",
    LONG_BREAK: "LONG_BREAK",
  };

  let mode = MODE.WORK;
  let running = false;
  let endAtMs = null;
  let remainingSec = SETTINGS.work_min * 60;
  let modeTotalSec = remainingSec;
  let completedWorkSessions = 0;
  let lastRenderedSec = null;

  function formatTime(sec) {
    const m = Math.floor(sec / 60);
    const s = sec % 60;
    return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  }

  function modeLabel(m) {
    if (m === MODE.WORK) return "Focus";
    if (m === MODE.SHORT_BREAK) return "Break";
    return "Long break";
  }

  function modeAccent(m) {
    if (m === MODE.WORK) return "#1d4ed8";
    if (m === MODE.SHORT_BREAK) return "#475569";
    return "#334155";
  }

  function setCssAccent(color) {
    document.documentElement.style.setProperty("--accent", color);
  }

  function render(force = false) {
    if (!force && lastRenderedSec === remainingSec) return;
    lastRenderedSec = remainingSec;

    el.modeLabel.textContent = modeLabel(mode);
    setCssAccent(modeAccent(mode));

    el.timeLabel.textContent = formatTime(remainingSec);

    const done = Math.max(0, modeTotalSec - remainingSec);
    const pct = Math.max(0, Math.min(1, done / Math.max(1, modeTotalSec)));
    el.progressFill.style.width = `${Math.round(pct * 1000) / 10}%`;

    const cycleTotal = Math.max(1, SETTINGS.cycles_before_long_break);
    const cyclePos = (completedWorkSessions % cycleTotal) + 1;

    if (!running && el.startPause.textContent === "Resume") {
      el.metaLabel.textContent = "Paused";
    } else if (!running && remainingSec === modeTotalSec && el.startPause.textContent === "Start") {
      el.metaLabel.textContent = "Ready";
    } else if (mode === MODE.WORK) {
      el.metaLabel.textContent = `Session ${cyclePos}/${cycleTotal}`;
    } else {
      el.metaLabel.textContent = `Completed ${completedWorkSessions}`;
    }

    el.checks.textContent = Array.from({ length: completedWorkSessions }, () => "✓").join(" ");
  }

  function applyMode(nextMode, resetRemaining = true) {
    mode = nextMode;
    if (mode === MODE.WORK) modeTotalSec = SETTINGS.work_min * 60;
    else if (mode === MODE.SHORT_BREAK) modeTotalSec = SETTINGS.short_break_min * 60;
    else modeTotalSec = SETTINGS.long_break_min * 60;

    if (resetRemaining) remainingSec = modeTotalSec;

    lastRenderedSec = null;
    render(true);
    document.title = `Pomodoro · ${modeLabel(mode)}`;
  }

  function playBeep() {
    try {
      const ctx = new (window.AudioContext || window.webkitAudioContext)();
      const o = ctx.createOscillator();
      const g = ctx.createGain();
      o.type = "sine";
      o.frequency.value = 880;
      o.connect(g);
      g.connect(ctx.destination);
      g.gain.setValueAtTime(0.0001, ctx.currentTime);
      g.gain.exponentialRampToValueAtTime(0.08, ctx.currentTime + 0.01);
      g.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + 0.25);
      o.start();
      o.stop(ctx.currentTime + 0.26);
      o.onended = () => ctx.close();
    } catch (_) {
      // ignore
    }
  }

  function notify(title, body) {
    if (!("Notification" in window)) return;
    if (Notification.permission !== "granted") return;
    try {
      new Notification(title, { body });
    } catch (_) {
      // ignore
    }
  }

  async function requestNotifications() {
    if (!("Notification" in window)) {
      alert("Notifications are not supported in this browser.");
      return;
    }
    const p = await Notification.requestPermission();
    if (p === "granted") {
      alert("Notifications enabled.");
    }
  }

  async function postLog({ completed, durationSec }) {
    try {
      const res = await fetch("/api/log", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          mode,
          duration_sec: durationSec,
          completed,
          ended_at: new Date().toISOString(),
        }),
      });
      const data = await res.json();
      if (data && data.stats) {
        el.todayMinutes.textContent = data.stats.today.focus_minutes;
        el.todaySessions.textContent = data.stats.today.focus_sessions;
        el.weekMinutes.textContent = data.stats.week.focus_minutes;
      }
    } catch (_) {
      // ignore
    }
  }

  function nextModeFor(finishedMode, completedSessions) {
    if (finishedMode === MODE.WORK) {
      const n = Math.max(1, SETTINGS.cycles_before_long_break);
      if (completedSessions > 0 && completedSessions % n === 0) return MODE.LONG_BREAK;
      return MODE.SHORT_BREAK;
    }
    return MODE.WORK;
  }

  function onEnd({ countAsCompleted }) {
    playBeep();
    notify("Pomodoro", `${modeLabel(mode)} finished`);

    const finishedMode = mode;
    const finishedDuration = modeTotalSec;
    if (finishedMode === MODE.WORK && countAsCompleted) {
      completedWorkSessions += 1;
    }

    postLog({
      completed: finishedMode === MODE.WORK && countAsCompleted,
      durationSec: finishedDuration,
    });

    applyMode(nextModeFor(finishedMode, completedWorkSessions), true);

    if (SETTINGS.auto_start_next) {
      start();
    } else {
      running = false;
      endAtMs = null;
      el.startPause.textContent = "Start";
      render(true);
    }
  }

  function tick() {
    if (!running || endAtMs == null) return;

    const now = Date.now();
    const rem = Math.max(0, Math.round((endAtMs - now) / 1000));
    remainingSec = rem;
    render();

    if (rem <= 0) {
      running = false;
      endAtMs = null;
      el.startPause.textContent = "Start";
      render(true);
      onEnd({ countAsCompleted: true });
      return;
    }

    setTimeout(tick, 200);
  }

  function start() {
    if (running) return;
    running = true;
    el.startPause.textContent = "Pause";
    endAtMs = Date.now() + remainingSec * 1000;
    tick();
    render(true);
  }

  function pause() {
    if (!running) return;
    running = false;
    if (endAtMs != null) {
      remainingSec = Math.max(0, Math.round((endAtMs - Date.now()) / 1000));
    }
    endAtMs = null;
    el.startPause.textContent = "Resume";
    render(true);
  }

  function startPause() {
    if (running) pause();
    else start();
  }

  function reset() {
    running = false;
    endAtMs = null;
    completedWorkSessions = 0;
    el.startPause.textContent = "Start";
    applyMode(MODE.WORK, true);
  }

  function skip() {
    running = false;
    endAtMs = null;
    remainingSec = 0;
    el.startPause.textContent = "Start";
    render(true);
    onEnd({ countAsCompleted: false });
  }

  function openSettings() {
    el.overlay.hidden = false;
    el.settingsForm.work_min.value = SETTINGS.work_min;
    el.settingsForm.short_break_min.value = SETTINGS.short_break_min;
    el.settingsForm.long_break_min.value = SETTINGS.long_break_min;
    el.settingsForm.cycles_before_long_break.value = SETTINGS.cycles_before_long_break;
    el.settingsForm.auto_start_next.checked = !!SETTINGS.auto_start_next;
    if (el.settingsStatus) el.settingsStatus.textContent = "";
  }

  function closeSettings() {
    el.overlay.hidden = true;
  }

  async function saveSettings(e) {
    e.preventDefault();

    if (el.settingsStatus) el.settingsStatus.textContent = "Saving…";

    const payload = {
      work_min: Number(el.settingsForm.work_min.value),
      short_break_min: Number(el.settingsForm.short_break_min.value),
      long_break_min: Number(el.settingsForm.long_break_min.value),
      cycles_before_long_break: Number(el.settingsForm.cycles_before_long_break.value),
      auto_start_next: el.settingsForm.auto_start_next.checked,
    };

    const invalid = Object.values(payload).some((val) => typeof val === "number" && (!Number.isFinite(val) || val <= 0));
    if (invalid) {
        if (el.settingsStatus) el.settingsStatus.textContent = "Please enter valid durations.";
        return;
    }

    try {
      const res = await fetch("/api/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });

      if (!res.ok) {
        if (el.settingsStatus) el.settingsStatus.textContent = "Save failed. Please try again.";
        return;
      }

      const saved = await res.json();
      Object.assign(SETTINGS, saved);

      if (el.settingsStatus) el.settingsStatus.textContent = "Saved.";
      closeSettings();
      reset();
    } catch (_) {
      if (el.settingsStatus) el.settingsStatus.textContent = "Could not reach server.";
    }
  }

  el.startPause.addEventListener("click", startPause);
  el.reset.addEventListener("click", reset);
  el.skip.addEventListener("click", skip);

  el.openSettings.addEventListener("click", openSettings);
  el.closeSettings.addEventListener("click", closeSettings);
  el.cancelSettings.addEventListener("click", closeSettings);
  el.overlay.addEventListener("click", (e) => {
    if (e.target === el.overlay) closeSettings();
  });

  el.settingsForm.addEventListener("submit", saveSettings);
  el.notifyBtn.addEventListener("click", requestNotifications);

  window.addEventListener("keydown", (e) => {
    if (!el.overlay.hidden) {
      if (e.key === "Escape") closeSettings();
      return;
    }

    if (e.key === " ") {
      e.preventDefault();
      startPause();
    } else if (e.key.toLowerCase() === "r") {
      reset();
    } else if (e.key.toLowerCase() === "s") {
      skip();
    }
  });

  applyMode(MODE.WORK, true);
  render(true);
})();
