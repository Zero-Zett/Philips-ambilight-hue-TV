"""Hue Bridge: Kopplung, Entertainment-Bereiche und DTLS-Streaming."""

from __future__ import annotations

import socket
import struct
import time
from dataclasses import dataclass, field

import requests
import urllib3
from mbedtls import tls

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

STREAM_PORT = 2100
MAX_CHANNELS = 20


class HueError(Exception):
    pass


class LinkButtonNotPressed(HueError):
    pass


class HueAuthError(HueError):
    pass


@dataclass
class Channel:
    channel_id: int
    x: float
    y: float
    z: float
    name: str = ""


@dataclass
class EntertainmentArea:
    id: str
    name: str
    status: str
    channels: list[Channel] = field(default_factory=list)


class HueBridge:
    def __init__(self, host: str, app_key: str | None = None, timeout: float = 5.0) -> None:
        self.host = host
        self.app_key = app_key
        self.timeout = timeout
        self.session = requests.Session()
        self.session.verify = False
        self.session.trust_env = False  # Geräte im Heimnetz: keine Proxy- oder Zertifikats-Variablen

    # --- Kopplung -----------------------------------------------------------------
    def pair(self, devicetype: str) -> tuple[str, str]:
        """Gibt (app_key, client_key) zurück, sobald der Knopf gedrückt wurde."""
        try:
            resp = self.session.post(
                f"https://{self.host}/api",
                json={"devicetype": devicetype, "generateclientkey": True},
                timeout=self.timeout,
            )
            data = resp.json()
        except (requests.RequestException, ValueError) as err:
            raise HueError(f"Hue Bridge nicht erreichbar ({type(err).__name__})") from err
        item = data[0] if isinstance(data, list) and data else {}
        if "success" in item:
            return item["success"]["username"], item["success"]["clientkey"]
        err = item.get("error", {})
        if err.get("type") == 101:
            raise LinkButtonNotPressed()
        raise HueError(f"Kopplung fehlgeschlagen: {err.get('description', data)}")

    # --- CLIP v2 ------------------------------------------------------------------
    def _v2(self, method: str, path: str, body: dict | None = None) -> list:
        try:
            resp = self.session.request(
                method,
                f"https://{self.host}/clip/v2/resource/{path}",
                headers={"hue-application-key": self.app_key or ""},
                json=body,
                timeout=self.timeout,
            )
        except requests.RequestException as err:
            raise HueError(f"Hue Bridge nicht erreichbar ({type(err).__name__})") from err
        if resp.status_code in (401, 403):
            raise HueAuthError("Hue Bridge lehnt den Zugangsschlüssel ab")
        try:
            data = resp.json()
        except ValueError as err:
            raise HueError(f"Ungültige Antwort der Hue Bridge (HTTP {resp.status_code})") from err
        errors = data.get("errors") or []
        if resp.status_code >= 400 or errors:
            text = "; ".join(e.get("description", "?") for e in errors) or f"HTTP {resp.status_code}"
            raise HueError(text)
        return data.get("data", [])

    def entertainment_areas(self) -> list[EntertainmentArea]:
        areas = []
        names = self._service_names()
        for cfg in self._v2("GET", "entertainment_configuration"):
            channels = []
            for ch in cfg.get("channels", []):
                pos = ch.get("position", {})
                member_names = [
                    names.get(m.get("service", {}).get("rid"), "")
                    for m in ch.get("members", [])
                ]
                channels.append(
                    Channel(
                        channel_id=int(ch["channel_id"]),
                        x=float(pos.get("x", 0)),
                        y=float(pos.get("y", 0)),
                        z=float(pos.get("z", 0)),
                        name=", ".join(sorted({n for n in member_names if n})),
                    )
                )
            areas.append(
                EntertainmentArea(
                    id=cfg["id"],
                    name=cfg.get("metadata", {}).get("name", cfg["id"]),
                    status=cfg.get("status", ""),
                    channels=channels,
                )
            )
        return areas

    def _service_names(self) -> dict[str, str]:
        """Entertainment-Dienst-ID -> Lampenname (nur für verständliche Logs)."""
        try:
            devices = {d["id"]: d.get("metadata", {}).get("name", "") for d in self._v2("GET", "device")}
            return {
                e["id"]: devices.get(e.get("owner", {}).get("rid"), "")
                for e in self._v2("GET", "entertainment")
            }
        except (HueError, KeyError):
            return {}

    def start(self, area_id: str) -> None:
        self._v2("PUT", f"entertainment_configuration/{area_id}", {"action": "start"})

    def stop(self, area_id: str) -> None:
        self._v2("PUT", f"entertainment_configuration/{area_id}", {"action": "stop"})


def build_message(area_id: str, seq: int, colors: dict[int, tuple[int, int, int]]) -> bytes:
    """HueStream-Nachricht Version 2.0, Farbraum RGB, je Farbe 16 Bit."""
    header = b"HueStream" + bytes([2, 0, seq & 0xFF, 0, 0, 0, 0]) + area_id.encode("ascii")
    body = b"".join(
        struct.pack(">BHHH", cid, *rgb) for cid, rgb in list(colors.items())[:MAX_CHANNELS]
    )
    return header + body


class HueStream:
    """DTLS-1.2-Verbindung mit PSK, wie vom Hue Entertainment API verlangt."""

    def __init__(self, host: str, app_key: str, client_key: str, area_id: str) -> None:
        self.host = host
        self.area_id = area_id
        self._seq = 0
        conf = tls.DTLSConfiguration(
            pre_shared_key=(app_key, bytes.fromhex(client_key)),
            ciphers=("TLS-PSK-WITH-AES-128-GCM-SHA256",),
            validate_certificates=False,
            lowest_supported_version=tls.DTLSVersion.DTLSv1_2,
            highest_supported_version=tls.DTLSVersion.DTLSv1_2,
        )
        self._ctx = tls.ClientContext(conf)
        self._sock = None

    def connect(self, timeout: float = 10.0, port: int = STREAM_PORT) -> None:
        raw = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        raw.settimeout(1.0)
        sock = self._ctx.wrap_socket(raw, server_hostname=None)
        sock.connect((self.host, port))
        deadline = time.monotonic() + timeout
        while True:
            try:
                sock.do_handshake()
                break
            except (tls.WantReadError, tls.WantWriteError, socket.timeout):
                pass
            except Exception as err:  # noqa: BLE001 - mbedtls hat viele Fehlerklassen
                sock.close()
                raise HueError(f"DTLS-Verbindung fehlgeschlagen: {err}") from err
            if time.monotonic() > deadline:
                sock.close()
                raise HueError("DTLS-Verbindung zur Hue Bridge: Zeitüberschreitung")
        self._sock = sock

    def send(self, colors: dict[int, tuple[int, int, int]]) -> None:
        if self._sock is None:
            raise HueError("Nicht verbunden")
        msg = build_message(self.area_id, self._seq, colors)
        self._seq = (self._seq + 1) & 0xFF
        try:
            self._sock.send(msg)
        except Exception as err:  # noqa: BLE001
            raise HueError(f"Senden an die Hue Bridge fehlgeschlagen: {err}") from err

    def close(self) -> None:
        if self._sock is not None:
            try:
                self._sock.close()
            except Exception:  # noqa: BLE001
                pass
            self._sock = None
