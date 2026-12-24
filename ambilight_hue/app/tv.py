"""Zugriff auf die JointSpace-Schnittstelle eines Philips-Fernsehers."""

from __future__ import annotations

import requests
import urllib3
from requests.auth import HTTPDigestAuth

# Der Fernseher benutzt ein selbst ausgestelltes Zertifikat.
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

SIDES = ("left", "top", "right", "bottom")

RGB = tuple[int, int, int]
Frame = dict[str, list[RGB]]


class TVError(Exception):
    """Der Fernseher hat nicht oder nicht sinnvoll geantwortet."""


def parse_ambilight(data: dict) -> Frame:
    """Wandelt die Antwort von ambilight/processed in {Seite: [(r, g, b), ...]} um."""
    if not isinstance(data, dict):
        raise TVError("Unerwartetes Ambilight-Format")
    layer = data.get("layer1")
    if layer is None:
        layers = [v for k, v in data.items() if k.startswith("layer") and isinstance(v, dict)]
        if not layers:
            raise TVError("Keine Ambilight-Daten in der Antwort")
        layer = layers[0]
    frame: Frame = {}
    for side in SIDES:
        pixels = layer.get(side) or {}
        if not isinstance(pixels, dict):
            continue
        ordered = sorted(pixels.items(), key=lambda kv: int(kv[0]))
        values = []
        for _, px in ordered:
            values.append((int(px.get("r", 0)), int(px.get("g", 0)), int(px.get("b", 0))))
        if values:
            frame[side] = values
    if not frame:
        raise TVError("Ambilight-Daten sind leer")
    return frame


class PhilipsTV:
    def __init__(
        self,
        host: str,
        username: str | None = None,
        password: str | None = None,
        api_version: int = 6,
        timeout: float = 2.0,
    ) -> None:
        self.host = host
        self.session = requests.Session()
        self.session.verify = False
        self.session.trust_env = False  # Geräte im Heimnetz: keine Proxy- oder Zertifikats-Variablen
        if username and password:
            self.base = f"https://{host}:1926/{api_version}/"
            self.session.auth = HTTPDigestAuth(username, password)
        else:
            self.base = f"http://{host}:1925/{api_version}/"
        self.timeout = timeout

    def _get(self, path: str) -> dict:
        try:
            resp = self.session.get(self.base + path, timeout=self.timeout)
        except requests.RequestException as err:
            raise TVError(f"Fernseher nicht erreichbar ({type(err).__name__})") from err
        if resp.status_code == 401:
            raise TVError("Fernseher lehnt die Zugangsdaten ab (HTTP 401)")
        if resp.status_code != 200:
            raise TVError(f"HTTP {resp.status_code} bei {path}")
        try:
            return resp.json()
        except ValueError as err:
            raise TVError(f"Ungültige Antwort bei {path}") from err

    def power_state(self) -> str | None:
        return self._get("powerstate").get("powerstate")

    def ambilight_power(self) -> str | None:
        """'On', 'Off' oder None, wenn der Fernseher es nicht verrät."""
        try:
            return self._get("ambilight/power").get("power")
        except TVError:
            return None

    def processed(self) -> Frame:
        return parse_ambilight(self._get("ambilight/processed"))
