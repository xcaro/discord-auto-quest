"""Colored, leveled (LOG_LEVEL) logging that is thread-safe."""
import math
import os
import re
import shutil
import sys
import threading
import time
import unicodedata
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

_PREFIX = {
    "info": f"{Colors.CYAN}[INF]{Colors.RESET}",
    "ok": f"{Colors.GREEN}[  OK]{Colors.RESET}",
    "warn": f"{Colors.YELLOW}[WARN]{Colors.RESET}",
    "error": f"{Colors.RED}[ ERR]{Colors.RESET}",
    "progress": f"{Colors.DIM}[PROG]{Colors.RESET}",
    "debug": f"{Colors.DIM}[DBG ]{Colors.RESET}",
}

_lock = threading.Lock()
_last_progress: dict = {}
_invalid_warned = False
_live_rows: dict = {}
_drawn_rows = 0
_row_tokens = re.compile(r"\x1b\[[0-9;]*m|.")


def _fit_row(row: str, columns: int) -> str:
    """Keep each status on one physical terminal row, including wide names."""
    for token in _row_tokens.finditer(row):
        char = token.group()
        if char.startswith("\033["):
            continue
        columns -= 2 if unicodedata.east_asian_width(char) in ("W", "F") else 1
        if columns < 0:
            return row[:token.start()] + Colors.RESET
    return row


def _render(message: str | None = None) -> None:
    """Write permanent output above the live rows. Caller holds _lock."""
    global _drawn_rows
    output = []
    if _drawn_rows:
        output.append(f"\r\033[{_drawn_rows}A\033[J")
    if message is not None:
        output.append(message + "\n")
    _drawn_rows = 0
    if _live_rows:
        columns, lines = shutil.get_terminal_size()
        for row in _live_rows.values():
            if _drawn_rows >= lines - 1:
                break
            output.append(_fit_row(row, columns - 1) + "\n")
            _drawn_rows += 1
    sys.stdout.write("".join(output))
    sys.stdout.flush()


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
    ts = datetime.now().strftime("%H:%M:%S")
    prefix = _PREFIX.get(level, f"[{level.upper()}]")
    if level == "debug":
        t = threading.current_thread().name
        if t != "MainThread":
            msg = f"[{t}] {msg}"
    return f"{Colors.DIM}{ts}{Colors.RESET} {prefix} {msg}"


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

    def __init__(self, name: str, remaining: float):
        self.name = "".join(c if c.isprintable() else " " for c in name)
        self.live = sys.stdout.isatty() and os.environ.get("TERM") != "dumb"
        self.last_shown = None
        self.update(remaining)

    def update(self, remaining: float) -> None:
        self.deadline = time.monotonic() + max(0, remaining)
        if enabled("INFO"):
            self._show()

    def _show(self) -> None:
        remaining = max(0, math.ceil(self.deadline - time.monotonic()))
        if remaining != self.last_shown:
            minutes, seconds = divmod(remaining, 60)
            message = f"~{minutes:02d}:{seconds:02d} remaining  [{self.name}]"
            if self.live:
                with _lock:
                    _live_rows[self] = _format_log(message, "info")
                    _render()
            else:
                log(message, "info")
            self.last_shown = remaining

    def close(self) -> None:
        with _lock:
            if self in _live_rows:
                del _live_rows[self]
                _render()

    def sleep(self, interval: float) -> None:
        if not enabled("INFO"):
            control.sleep(interval)
            return
        end = time.monotonic() + interval
        while (wait := end - time.monotonic()) > 0:
            if control.sleep(min(1, wait) if self.last_shown else wait):
                return
            self._show()
