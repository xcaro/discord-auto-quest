"""Build client information in memory for the current run."""
import base64
import copy
import json
from typing import Optional

import requests

import config
from .build_number import fetch_latest_build_number
from .logger import log

CHROME_VERSIONS_URL = (
    "https://googlechromelabs.github.io/chrome-for-testing/last-known-good-versions.json"
)

DEFAULT_AGENT = {
    "build_number": 504649,
    "browser": {"chrome_version": "131.0.6778.85"},
    "desktop": {
        "client_version": "1.0.9175",
        "electron_version": "32.2.7",
        "chromium_version": "128.0.6613.186",
        "native_build_number": 59498,
        "os_version": "10.0.26100",
    },
}


def fetch_chrome_version() -> Optional[str]:
    try:
        r = requests.get(CHROME_VERSIONS_URL, timeout=15)
        if r.status_code == 200:
            return r.json()["channels"]["Stable"]["version"]
        log(f"Could not fetch Chrome version ({r.status_code})", "warn")
    except Exception as e:
        log(f"Error fetching Chrome version: {e}", "warn")
    return None


def ensure_agent() -> dict:
    """Fetch the build for this run, using the bundled values if offline."""
    agent = copy.deepcopy(DEFAULT_AGENT)
    agent["profile"] = config.AGENT_PROFILE
    build_number = fetch_latest_build_number()
    if build_number is not None:
        agent["build_number"] = build_number
    if agent["profile"] == "browser":
        chrome_version = fetch_chrome_version()
        if chrome_version:
            agent["browser"]["chrome_version"] = chrome_version
    _log_summary(agent)
    return agent


def _log_summary(agent: dict) -> None:
    if agent["profile"] == "browser":
        detail = f"Chrome {agent['browser']['chrome_version']}"
    else:
        d = agent["desktop"]
        detail = f"Discord {d['client_version']} / Electron {d['electron_version']}"
    log(f"Agent: {agent['profile']} | {detail} | build {agent['build_number']}", "debug")


# ── Build headers ─────────────────────────────────────────────────────────────
def _chrome_major(agent: dict) -> str:
    return agent["browser"]["chrome_version"].split(".")[0]


def user_agent(agent: dict) -> str:
    if agent["profile"] == "desktop":
        d = agent["desktop"]
        return (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
            f"discord/{d['client_version']} Chrome/{d['chromium_version']} "
            f"Electron/{d['electron_version']} Safari/537.36"
        )
    return (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
        f"Chrome/{_chrome_major(agent)}.0.0.0 Safari/537.36"
    )


def super_properties(agent: dict) -> str:
    if agent["profile"] == "desktop":
        d = agent["desktop"]
        obj = {
            "os": "Windows",
            "browser": "Discord Client",
            "release_channel": "stable",
            "client_version": d["client_version"],
            "os_version": d["os_version"],
            "os_arch": "x64",
            "app_arch": "x64",
            "system_locale": config.LOCALE,
            "browser_user_agent": user_agent(agent),
            "browser_version": d["electron_version"],
            "client_build_number": agent["build_number"],
            "native_build_number": d["native_build_number"],
            "client_event_source": None,
        }
    else:
        obj = {
            "os": "Windows",
            "browser": "Chrome",
            "device": "",
            "system_locale": config.LOCALE,
            "has_client_mods": False,
            "browser_user_agent": user_agent(agent),
            "browser_version": f"{_chrome_major(agent)}.0.0.0",
            "os_version": "10",
            "referrer": "",
            "referring_domain": "",
            "referrer_current": "",
            "referring_domain_current": "",
            "release_channel": "stable",
            "client_build_number": agent["build_number"],
            "client_event_source": None,
        }
    return base64.b64encode(json.dumps(obj).encode()).decode()
