"""Colored, leveled (LOG_LEVEL) logging that is thread-safe."""
import math
import os
import re
import shutil
import sys
import threading
import time
import unicodedata
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime

import config
from . import control


class Colors:
    RESET = "\033[0m"
    GREEN = "\033[92m"
    YELLOW = "\033[93m"
    RED = "\033[91m"
    CYAN = "\033[96m"
    BOLD = "\033[1m"
    DIM = "\033[2m"


# LOG_LEVEL values from config.py
LEVELS = {"DEBUG": 10, "PROGRESS": 15, "INFO": 20, "WARNING": 30, "ERROR": 40}

# Message type -> level. "ok" (success) counts as INFO.
_MSG_LEVEL = {"debug": 10, "progress": 15, "info": 20, "ok": 20, "warn": 30, "error": 40}

_lock = threading.Lock()
_last_progress: dict = {}
_invalid_warned = False
_drawn_rows = 0
_ansi_color = re.compile(r"\x1b\[[0-9;]*m")


@dataclass
class QuestRow:
    name: str
    status: str = "Queued"
    remaining: int | None = None


_live_rows: dict[str, QuestRow] = {}


def _interactive() -> bool:
    return sys.stdout.isatty() and os.environ.get("TERM") != "dumb"


def _cell(text: str, width: int) -> str:
    used = 0
    for i, char in enumerate(text):
        size = 0 if unicodedata.combining(char) else 1 + (unicodedata.east_asian_width(char) in ("W", "F"))
        if used + size > width:
            return text[:i] + " " * (width - used)
        used += size
    return text + " " * (width - used)


def _render(message: str | None = None) -> None:
    """Write events above the live table. Caller holds _lock."""
    global _drawn_rows
    output = []
    if _drawn_rows:
        output.append(f"\r\033[{_drawn_rows}A\033[J")
    if message is not None:
        output.append(message + "\n")
    _drawn_rows = 0
    if _live_rows:
        columns, lines = shutil.get_terminal_size()
        width = max(1, columns - 1)
        name_width = max(1, min(48, width - 21))
        quests = list(_live_rows.values())
        done = sum(row.status == "Done" for row in quests)
        rows = [f"Discord Quests · {len(quests)} quests · {done} done",
                f"{_cell('Quest', name_width)}  {'Status':<8}  {'Time left':>9}"]
        available = max(0, lines - 1 - len(rows))
        if len(quests) > available:
            quests.sort(key=lambda row: row.status not in ("Watching", "Running"))
        for row in quests[:available]:
            eta = "-"
            if row.remaining is not None:
                minutes, seconds = divmod(row.remaining, 60)
                eta = f"{minutes:02d}:{seconds:02d}"
            rows.append(f"{_cell(row.name, name_width)}  {row.status:<8}  {eta:>9}")
        for line in rows[:max(0, lines - 1)]:
            output.append(_cell(line, width).rstrip() + "\n")
            _drawn_rows += 1
    sys.stdout.write("".join(output))
    sys.stdout.flush()


@contextmanager
def quest_table(entries):
    if not (_interactive() and enabled("INFO")):
        log(f"Discord Quests · {len(entries)} queued")
        yield
        return
    try:
        with _lock:
            for key, name in entries:
                _live_rows[key] = QuestRow("".join(c if c.isprintable() else " " for c in name))
            _render()
        yield
    finally:
        with _lock:
            _live_rows.clear()
            _render()


def quest_status(key: str, name: str, status: str) -> None:
    with _lock:
        row = _live_rows.get(key)
        if row is not None:
            row.status = status
            row.remaining = None
            _render()
            return
    log(f"{name} · {status}", "info")


def _threshold() -> int:
    global _invalid_warned
    name = str(getattr(config, "LOG_LEVEL", "INFO")).strip().upper()
    if name in LEVELS:
        return LEVELS[name]
    if not _invalid_warned:
        _invalid_warned = True
        print(f"{Colors.YELLOW}[WARN]{Colors.RESET} LOG_LEVEL '{config.LOG_LEVEL}' is invalid "
              f"(choose from: {', '.join(LEVELS)}), using INFO", flush=True)
    return LEVELS["INFO"]


def enabled(level_name: str) -> bool:
    """True if a message at level_name would be printed."""
    return LEVELS[level_name.upper()] >= _threshold()


def _format_log(msg: str, level: str) -> str:
    if level == "debug":
        ts = datetime.now().strftime("%H:%M:%S")
        msg = f"{ts} [{threading.current_thread().name}] {msg}"
    elif level in ("warn", "error"):
        label, color = ("Warning", Colors.YELLOW) if level == "warn" else ("Error", Colors.RED)
        msg = f"{color}{label}{Colors.RESET}  {msg}"
    return msg if _interactive() else _ansi_color.sub("", msg)


def log(msg: str, level: str = "info") -> None:
    if _MSG_LEVEL.get(level, 20) < _threshold():
        return
    with _lock:
        _render(_format_log(msg, level))


def log_progress(key: str, msg: str, force: bool = False) -> None:
    """Progress line, limited to 1 line per PROGRESS_LOG_INTERVAL seconds per key."""
    if not enabled("PROGRESS"):
        return
    now = time.monotonic()
    with _lock:
        if not force and now - _last_progress.get(key, 0) < config.PROGRESS_LOG_INTERVAL:
            return
        _last_progress[key] = now
    log(msg, "progress")


class QuestCountdown:
    """Display estimated time left during a quest's normal polling waits."""

    def __init__(self, key: str, remaining: float):
        self.key = key
        with _lock:
            self.live = key in _live_rows
        self.last_shown = None
        self.update(remaining)

    def update(self, remaining: float) -> None:
        self.deadline = time.monotonic() + max(0, remaining)
        if self.live:
            self._show()

    def _show(self) -> None:
        remaining = max(0, math.ceil(self.deadline - time.monotonic()))
        if remaining != self.last_shown:
            with _lock:
                _live_rows[self.key].remaining = remaining
                _render()
            self.last_shown = remaining

    def sleep(self, interval: float) -> None:
        if not self.live:
            control.sleep(interval)
            return
        end = time.monotonic() + interval
        while (wait := end - time.monotonic()) > 0:
            if control.sleep(min(1, wait) if self.last_shown else wait):
                return
            self._show()
