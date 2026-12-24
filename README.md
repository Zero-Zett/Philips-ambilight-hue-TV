# Ambilight → Hue für Home Assistant

Eine Home-Assistant-App, die die Ambilight-Farben eines Philips-Fernsehers live
an Hue-Lampen überträgt, auch mit der Hue Bridge Pro.

## Installation

1. In Home Assistant: **Einstellungen → Apps → App Store**.
2. Oben rechts **⋮ → Repositories**, diese Adresse einfügen und **Hinzufügen** klicken:

   ```
   https://github.com/Zero-Zett/Philips-ambilight-hue-TV
   ```
3. Die App **Ambilight → Hue** in der Liste suchen, **Installieren** und dann
   **Starten**.
4. Den Reiter **Dokumentation** der App lesen: Dort steht die einmalige
   Einrichtung (Entertainment-Bereich in der Hue App anlegen, Knopf auf der
   Bridge drücken).

Läuft auf Home Assistant OS auf einem PC oder Mini-PC (amd64).

## So funktioniert es

```
Philips-TV ──HTTPS (JointSpace, ~20×/s)──▶ App ──DTLS (Hue Entertainment, 50×/s)──▶ Hue Bridge ──▶ Lampen
```

- Der Fernseher liefert über `/6/ambilight/processed` die aktuelle Farbe jeder
  Ambilight-LED.
- Jeder Kanal des Hue-Entertainment-Bereichs bekommt eine gewichtete Mischung der
  LEDs, die seiner Position am nächsten sind.
- Wenn der Fernseher in den Standby geht oder das Ambilight aus ist, beendet die
  App die Übertragung, und die Bridge stellt die Lampen auf ihren vorherigen
  Zustand zurück.

## Entwicklung

`tests/mock_env.py` bildet einen Philips-Fernseher (HTTPS mit Digest-Anmeldung)
und eine Hue Bridge nach. Zusammen mit `openssl s_server -dtls1_2 -psk …` als
Ersatz für den Streaming-Port 2100 lässt sich der ganze Ablauf ohne echte Geräte
testen. Siehe `tests/run_e2e.sh`.
