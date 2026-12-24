"""Ambilight → Hue: überträgt die Ambilight-Farben eines Philips-Fernsehers auf Hue-Lampen."""

from __future__ import annotations

import json
import logging
import os
import signal
import sys
import threading
import time

from ha_config import TVSettings, hue_host_from_home_assistant, tv_from_home_assistant
from hue import (
    EntertainmentArea,
    HueAuthError,
    HueBridge,
    HueError,
    HueStream,
    LinkButtonNotPressed,
)
from mapping import compute_weights, layout_of, mix, parse_overrides
from tv import Frame, PhilipsTV, TVError

LOG = logging.getLogger("ambilight_hue")

DATA_DIR = os.environ.get("AMBIHUE_DATA_DIR", "/data")
OPTIONS_FILE = os.path.join(DATA_DIR, "options.json")
CREDENTIALS_FILE = os.path.join(DATA_DIR, "hue_credentials.json")

SEND_HZ = 50  # Hue empfiehlt 50-60 Nachrichten pro Sekunde
STATE_CHECK_SECONDS = 2.0
TV_SILENCE_LIMIT = 5.0  # so lange ohne Farben vom Fernseher -> Sitzung beenden
PAIR_TIMEOUT = 300
SIDE_NAMES = {"left": "links", "top": "oben", "right": "rechts", "bottom": "unten"}

DEFAULTS = {
    "entertainment_area": "",
    "brightness": 100,
    "smoothing": 0.3,
    "poll_rate": 20,
    "only_when_ambilight_on": True,
    "swap_left_right": False,
    "flip_vertical": False,
    "channel_overrides": [],
    "tv_host": "",
    "tv_username": "",
    "tv_password": "",
    "hue_host": "",
    "log_level": "info",
}

stop_event = threading.Event()


def load_options() -> dict:
    opts = dict(DEFAULTS)
    try:
        with open(OPTIONS_FILE, encoding="utf-8") as fh:
            opts.update({k: v for k, v in json.load(fh).items() if v is not None})
    except (OSError, ValueError):
        pass
    return opts


def wait(seconds: float) -> bool:
    """Wartet; gibt True zurück, wenn die App beendet werden soll."""
    return stop_event.wait(seconds)


# --- Einrichtung ------------------------------------------------------------------


def resolve_tv(opts: dict) -> TVSettings:
    from_ha = tv_from_home_assistant()
    host = opts["tv_host"] or (from_ha.host if from_ha else "")
    if not host:
        LOG.error(
            "Ich finde den Fernseher nicht. Bitte die Philips-TV-Integration in Home Assistant "
            "einrichten oder 'tv_host' in den Einstellungen der App eintragen."
        )
        sys.exit(1)
    if opts["tv_username"] and opts["tv_password"]:
        user, pw = opts["tv_username"], opts["tv_password"]
    elif from_ha and from_ha.host == host:
        user, pw = from_ha.username, from_ha.password
    else:
        user = pw = None
    api = from_ha.api_version if from_ha else 6
    LOG.info(
        "Fernseher: %s (API %s, %s)",
        host,
        api,
        "mit Zugangsdaten aus Home Assistant" if user and not opts["tv_username"] else
        "mit eigenen Zugangsdaten" if user else "ohne Zugangsdaten",
    )
    return TVSettings(host, user, pw, api)


def resolve_hue_host(opts: dict) -> str:
    host = opts["hue_host"] or hue_host_from_home_assistant()
    if not host:
        LOG.error(
            "Ich finde die Hue Bridge nicht. Bitte die Hue-Integration in Home Assistant "
            "einrichten oder 'hue_host' in den Einstellungen der App eintragen."
        )
        sys.exit(1)
    LOG.info("Hue Bridge: %s", host)
    return host


def load_credentials(host: str) -> tuple[str, str] | None:
    try:
        with open(CREDENTIALS_FILE, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    if data.get("host") == host and data.get("app_key") and data.get("client_key"):
        return data["app_key"], data["client_key"]
    return None


def save_credentials(host: str, app_key: str, client_key: str) -> None:
    tmp = CREDENTIALS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump({"host": host, "app_key": app_key, "client_key": client_key}, fh)
    os.replace(tmp, CREDENTIALS_FILE)


def forget_credentials() -> None:
    try:
        os.remove(CREDENTIALS_FILE)
    except OSError:
        pass


def pair_with_bridge(bridge: HueBridge) -> tuple[str, str] | None:
    LOG.warning("=" * 64)
    LOG.warning("BITTE JETZT DEN GROSSEN KNOPF AUF DER HUE BRIDGE DRÜCKEN!")
    LOG.warning("Ich warte bis zu %d Minuten darauf.", PAIR_TIMEOUT // 60)
    LOG.warning("=" * 64)
    deadline = time.monotonic() + PAIR_TIMEOUT
    while time.monotonic() < deadline:
        try:
            keys = bridge.pair("ambilight_hue#homeassistant")
            LOG.info("Gekoppelt! Die Hue Bridge kennt die App jetzt.")
            return keys
        except LinkButtonNotPressed:
            pass
        except HueError as err:
            LOG.warning("%s", err)
        if wait(2):
            return None
    LOG.error("Der Knopf wurde nicht gedrückt. Neuer Versuch in einer Minute.")
    return None


def pick_area(bridge: HueBridge, wanted: str) -> EntertainmentArea | None:
    areas = bridge.entertainment_areas()
    if not areas:
        LOG.error(
            "Auf der Hue Bridge gibt es noch keinen Entertainment-Bereich. Bitte in der Hue App "
            "unter Einstellungen > Entertainment-Bereiche einen anlegen (z. B. 'Fernseher') und "
            "die Lampen um den Fernseher herum hineinlegen."
        )
        return None
    if wanted:
        match = [a for a in areas if a.name.strip().lower() == wanted.strip().lower()]
        if not match:
            LOG.error(
                "Entertainment-Bereich '%s' gibt es nicht. Vorhanden: %s",
                wanted,
                ", ".join(f"'{a.name}'" for a in areas),
            )
            return None
        area = match[0]
    else:
        area = areas[0]
        if len(areas) > 1:
            LOG.info(
                "Mehrere Entertainment-Bereiche gefunden (%s). Ich nehme '%s'. "
                "Einen anderen kannst du in den Einstellungen der App wählen.",
                ", ".join(f"'{a.name}'" for a in areas),
                area.name,
            )
    return area


def describe_area(area: EntertainmentArea) -> None:
    LOG.info("Entertainment-Bereich '%s' mit %d Kanälen:", area.name, len(area.channels))
    for ch in area.channels:
        side = "links" if ch.x < -0.33 else "rechts" if ch.x > 0.33 else "Mitte"
        height = "oben" if ch.z > 0.33 else "unten" if ch.z < -0.33 else "mittig"
        LOG.info(
            "  Kanal %d: %s (x=%.2f, Höhe=%.2f -> %s, %s)",
            ch.channel_id,
            ch.name or "Lampe",
            ch.x,
            ch.z,
            side,
            height,
        )


# --- Fernseher beobachten ------------------------------------------------------------


def tv_ready(tv: PhilipsTV, opts: dict) -> tuple[bool, str]:
    try:
        power = tv.power_state()
    except TVError as err:
        return False, f"Fernseher aus oder nicht erreichbar ({err})"
    if power and power.lower() != "on":
        return False, f"Fernseher ist im Zustand '{power}'"
    if opts["only_when_ambilight_on"]:
        amb = tv.ambilight_power()
        if amb and amb.lower() != "on":
            return False, "Ambilight ist am Fernseher ausgeschaltet"
    return True, "Fernseher an"


class TVPoller(threading.Thread):
    """Holt so schnell wie erlaubt die aktuellen Ambilight-Farben."""

    def __init__(self, tv: PhilipsTV, opts: dict) -> None:
        super().__init__(daemon=True)
        self.tv = tv
        self.opts = opts
        self.interval = 1.0 / max(1, int(opts["poll_rate"]))
        self.frame: Frame | None = None
        self.last_ok = time.monotonic()
        self.ready = True
        self.reason = ""
        self.halt = threading.Event()
        self.lock = threading.Lock()
        self.frames = 0

    def run(self) -> None:
        next_check = time.monotonic() + STATE_CHECK_SECONDS
        while not self.halt.is_set() and not stop_event.is_set():
            started = time.monotonic()
            try:
                frame = self.tv.processed()
                with self.lock:
                    self.frame = frame
                    self.last_ok = time.monotonic()
                    self.frames += 1
            except TVError as err:
                LOG.debug("Ambilight-Abfrage fehlgeschlagen: %s", err)
            if time.monotonic() >= next_check:
                ok, reason = tv_ready(self.tv, self.opts)
                self.ready, self.reason = ok, reason
                next_check = time.monotonic() + STATE_CHECK_SECONDS
            rest = self.interval - (time.monotonic() - started)
            if rest > 0:
                self.halt.wait(rest)


# --- Übertragung -----------------------------------------------------------------------


def run_session(tv: PhilipsTV, bridge: HueBridge, keys: tuple[str, str], area: EntertainmentArea, opts: dict) -> None:
    overrides = parse_overrides(opts["channel_overrides"])
    channels = [(c.channel_id, c.x, c.z) for c in area.channels]
    brightness = max(1, min(100, int(opts["brightness"]))) / 100.0
    alpha = 1.0 - max(0.0, min(0.95, float(opts["smoothing"])))

    bridge.start(area.id)
    stream = HueStream(bridge.host, keys[0], keys[1], area.id)
    poller = TVPoller(tv, opts)
    try:
        stream.connect()
        LOG.info("Übertragung läuft: Ambilight -> '%s'", area.name)
        poller.start()

        weights = None
        weights_layout = None
        current = {cid: [0.0, 0.0, 0.0] for cid, _, _ in channels}
        period = 1.0 / SEND_HZ
        last_report = time.monotonic()
        next_send = time.monotonic()

        while not stop_event.is_set():
            with poller.lock:
                frame = poller.frame
                silent_for = time.monotonic() - poller.last_ok
            if not poller.ready:
                LOG.info("Übertragung beendet: %s.", poller.reason)
                return
            if silent_for > TV_SILENCE_LIMIT:
                LOG.info("Übertragung beendet: Fernseher liefert keine Farben mehr.")
                return

            if frame:
                layout = layout_of(frame)
                if layout != weights_layout:
                    weights = compute_weights(
                        channels, layout, opts["swap_left_right"], opts["flip_vertical"], overrides
                    )
                    weights_layout = layout
                    LOG.info(
                        "Ambilight-LEDs: %s",
                        ", ".join(f"{SIDE_NAMES[s]} {n}" for s, n in layout.items()),
                    )
                for cid, w in weights.items():
                    target = mix(frame, w)
                    cur = current[cid]
                    for k in range(3):
                        cur[k] += (target[k] - cur[k]) * alpha

            out = {
                cid: tuple(int(round(min(255.0, v) / 255.0 * brightness * 65535)) for v in rgb)
                for cid, rgb in current.items()
            }
            stream.send(out)

            now = time.monotonic()
            if now - last_report > 60:
                LOG.debug("Farben vom Fernseher: %.1f pro Sekunde", poller.frames / (now - last_report))
                poller.frames = 0
                last_report = now

            next_send += period
            delay = next_send - time.monotonic()
            if delay > 0:
                stop_event.wait(delay)
            else:
                next_send = time.monotonic()
    finally:
        poller.halt.set()
        stream.close()
        try:
            bridge.stop(area.id)
        except HueError as err:
            LOG.debug("Stoppen des Entertainment-Bereichs: %s", err)
        LOG.info("Hue-Lampen sind wieder frei.")


# --- Hauptschleife --------------------------------------------------------------------


def main() -> None:
    opts = load_options()
    logging.basicConfig(
        level=getattr(logging, str(opts["log_level"]).upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )
    signal.signal(signal.SIGTERM, lambda *_: stop_event.set())
    signal.signal(signal.SIGINT, lambda *_: stop_event.set())

    try:
        parse_overrides(opts["channel_overrides"])
    except ValueError as err:
        LOG.error("Fehler in 'channel_overrides': %s", err)
        sys.exit(1)

    tv_settings = resolve_tv(opts)
    tv = PhilipsTV(tv_settings.host, tv_settings.username, tv_settings.password, tv_settings.api_version)
    hue_host = resolve_hue_host(opts)

    keys = load_credentials(hue_host)
    shown_area = ""
    setup_checked = False
    last_wait_reason = ""

    while not stop_event.is_set():
        if keys is None:
            keys = pair_with_bridge(HueBridge(hue_host))
            if keys is None:
                if wait(60):
                    break
                continue
            save_credentials(hue_host, *keys)
        bridge = HueBridge(hue_host, keys[0])

        if not setup_checked:
            # Gleich beim Start zeigen, ob die Hue-Seite fertig eingerichtet ist,
            # auch wenn der Fernseher gerade aus ist.
            try:
                found = pick_area(bridge, opts["entertainment_area"])
                if found:
                    describe_area(found)
                    shown_area = found.id
                setup_checked = True
            except HueAuthError:
                LOG.error("Die Hue Bridge kennt die App nicht mehr. Ich kopple neu.")
                forget_credentials()
                keys = None
                continue
            except HueError as err:
                LOG.warning("Hue Bridge: %s", err)
                wait(15)
                continue

        ok, reason = tv_ready(tv, opts)
        if not ok:
            if reason != last_wait_reason:
                LOG.info("Warte: %s.", reason)
                last_wait_reason = reason
            if wait(3):
                break
            continue
        last_wait_reason = ""

        # Bereich vor jeder Sitzung frisch laden, falls er in der Hue App geändert wurde.
        try:
            area = pick_area(bridge, opts["entertainment_area"])
        except HueAuthError:
            LOG.error("Die Hue Bridge kennt die App nicht mehr. Ich kopple neu.")
            forget_credentials()
            keys = None
            continue
        except HueError as err:
            LOG.warning("Hue Bridge: %s", err)
            wait(15)
            continue
        if area is None:
            if wait(30):
                break
            continue
        if area.id != shown_area:
            describe_area(area)
            shown_area = area.id

        try:
            run_session(tv, bridge, keys, area, opts)
        except HueError as err:
            LOG.warning("Hue Bridge: %s. Neuer Versuch in 10 Sekunden.", err)
            wait(10)

    LOG.info("App beendet.")


if __name__ == "__main__":
    main()
