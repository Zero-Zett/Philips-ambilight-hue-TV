"""Liest Adressen und Zugangsdaten aus den Integrationen, die in Home Assistant schon eingerichtet sind."""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass

_LOG = logging.getLogger("ambilight_hue")

HA_CONFIG_DIR = os.environ.get("AMBIHUE_HA_CONFIG", "/homeassistant")


@dataclass
class TVSettings:
    host: str
    username: str | None
    password: str | None
    api_version: int


def _entries(domain: str) -> list[dict]:
    path = os.path.join(HA_CONFIG_DIR, ".storage", "core.config_entries")
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as err:
        _LOG.debug("Kann %s nicht lesen: %s", path, err)
        return []
    entries = data.get("data", {}).get("entries", [])
    return [e for e in entries if e.get("domain") == domain and not e.get("disabled_by")]


def tv_from_home_assistant() -> TVSettings | None:
    for entry in _entries("philips_js"):
        d = entry.get("data", {})
        if d.get("host"):
            return TVSettings(
                host=d["host"],
                username=d.get("username"),
                password=d.get("password"),
                api_version=int(d.get("api_version", 6)),
            )
    return None


def hue_host_from_home_assistant() -> str | None:
    entries = _entries("hue")
    # Bevorzugt die Bridge mit API v2 (die Bridge Pro hat immer v2).
    entries.sort(key=lambda e: -int(e.get("data", {}).get("api_version", 1)))
    for entry in entries:
        host = entry.get("data", {}).get("host")
        if host:
            return host
    return None
