"""Ordnet jedem Hue-Kanal die passenden Ambilight-LEDs zu.

Koordinaten wie im Hue-Entertainment-Bereich, vom Sofa aus gesehen:
x = -1 (links) ... +1 (rechts), z = -1 (Boden) ... +1 (Decke).

Ambilight-LEDs werden im Uhrzeigersinn gezählt (von vorne gesehen):
links von unten nach oben, oben von links nach rechts,
rechts von oben nach unten, unten von rechts nach links.
"""

from __future__ import annotations

import math

from tv import Frame

Weights = list[tuple[str, int, float]]  # (Seite, LED-Index, Gewicht)

OVERRIDE_SIDES = {"left", "top", "right", "bottom", "all"}
OVERRIDE_ALIASES = {
    "links": "left",
    "oben": "top",
    "rechts": "right",
    "unten": "bottom",
    "alle": "all",
    "mitte": "all",
}


def pixel_positions(layout: dict[str, int], swap_left_right=False, flip_vertical=False):
    points = []
    for side, count in layout.items():
        for i in range(count):
            t = (i + 0.5) / count * 2 - 1
            if side == "left":
                x, z = -1.0, t
            elif side == "top":
                x, z = t, 1.0
            elif side == "right":
                x, z = 1.0, -t
            elif side == "bottom":
                x, z = -t, -1.0
            else:
                continue
            if swap_left_right:
                x = -x
            if flip_vertical:
                z = -z
            points.append((side, i, x, z))
    return points


def parse_overrides(entries: list[str]) -> dict[int, str]:
    """'3=links' -> {3: 'left'}. Ungültige Einträge werden mit ValueError gemeldet."""
    result: dict[int, str] = {}
    for entry in entries or []:
        if "=" not in entry:
            raise ValueError(f"Zuordnung '{entry}' hat nicht die Form Kanal=Seite")
        key, value = (part.strip().lower() for part in entry.split("=", 1))
        value = OVERRIDE_ALIASES.get(value, value)
        if value not in OVERRIDE_SIDES:
            raise ValueError(f"Unbekannte Seite '{value}' in '{entry}'")
        try:
            result[int(key)] = value
        except ValueError as err:
            raise ValueError(f"Kanal '{key}' in '{entry}' ist keine Zahl") from err
    return result


def compute_weights(
    channels: list[tuple[int, float, float]],
    layout: dict[str, int],
    swap_left_right: bool = False,
    flip_vertical: bool = False,
    overrides: dict[int, str] | None = None,
    sigma: float = 0.45,
) -> dict[int, Weights]:
    """channels: [(kanal_id, x, z), ...] -> {kanal_id: [(seite, index, gewicht), ...]}"""
    overrides = overrides or {}
    points = pixel_positions(layout, swap_left_right, flip_vertical)
    result: dict[int, Weights] = {}
    for channel_id, cx, cz in channels:
        forced = overrides.get(channel_id)
        if forced:
            chosen = [p for p in points if forced == "all" or p[0] == forced]
            if not chosen:  # z. B. "unten" bei einem Fernseher ohne untere LEDs
                chosen = points
            weights = [(p[0], p[1], 1.0) for p in chosen]
        else:
            weights = []
            for side, i, px, pz in points:
                d2 = (px - cx) ** 2 + (pz - cz) ** 2
                weights.append((side, i, math.exp(-d2 / (2 * sigma * sigma))))
        total = sum(w for _, _, w in weights) or 1.0
        result[channel_id] = [(s, i, w / total) for s, i, w in weights if w / total > 0.002]
    return result


def layout_of(frame: Frame) -> dict[str, int]:
    return {side: len(px) for side, px in frame.items()}


def mix(frame: Frame, weights: Weights) -> tuple[float, float, float]:
    r = g = b = 0.0
    for side, i, w in weights:
        pr, pg, pb = frame[side][i]
        r += pr * w
        g += pg * w
        b += pb * w
    return r, g, b
