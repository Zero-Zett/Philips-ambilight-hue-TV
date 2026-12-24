# Ambilight → Hue

Diese App holt die Farben, die dein Philips-Fernseher gerade als Ambilight zeigt,
und schickt sie live an deine Hue-Lampen. Sie benutzt dafür den schnellen
Entertainment-Weg der Hue Bridge, denselben wie die Hue Sync Box. Dadurch
funktioniert sie auch mit der **Hue Bridge Pro**, mit der die eingebaute Funktion
„Ambilight + Hue“ des Fernsehers nicht mehr klappt.

## Einmalige Einrichtung

### 1. Entertainment-Bereich in der Hue App anlegen

1. Hue App öffnen → **Einstellungen** → **Entertainment-Bereiche** → **+**.
2. Einen Namen wählen, zum Beispiel **Fernseher**.
3. Die Lampen auswählen, die mitleuchten sollen. Das können Lampen aus beliebigen
   Räumen sein.
4. Die Lampen in der Raumansicht so hinschieben, wie sie wirklich um den
   Fernseher stehen (links, rechts, oben). Die Höhe bestimmt, ob eine Lampe eher
   die Farbe vom oberen Bildrand bekommt.

### 2. Am Fernseher

- Ambilight einschalten und auf einen Modus stellen, der dem Bild folgt (z. B.
  „Video folgen“ oder „Standard“).
- Die alte Funktion **Ambilight + Hue** im Menü des Fernsehers ausschalten,
  damit sie sich nicht einmischt.

### 3. App starten

App starten und das **Protokoll** öffnen. Beim ersten Start steht dort:

> BITTE JETZT DEN GROSSEN KNOPF AUF DER HUE BRIDGE DRÜCKEN!

Den Knopf auf der Bridge Pro drücken. Du hast 5 Minuten Zeit dafür. Danach
merkt sich die App den Zugang.

Adresse und Zugangsdaten des Fernsehers liest die App aus der
Philips-TV-Integration, die Adresse der Bridge aus der Hue-Integration. Beides
ist in deinem Home Assistant schon eingerichtet. Die App liest dafür den
Home-Assistant-Konfigurationsordner, ändert dort aber nichts.

## Im Alltag

- Fernseher an und Ambilight an: Die Lampen folgen dem Bild.
- Fernseher aus (Standby) oder Ambilight aus: Die App gibt die Lampen frei, und
  die Hue Bridge stellt den Zustand von vorher wieder her.
- Mit der Ambilight-Taste der Fernbedienung schaltest du also auch die Lampen
  ein und aus.

## Einstellungen

| Einstellung | Bedeutung |
|---|---|
| Entertainment-Bereich | Name aus der Hue App. Leer = der erste vorhandene. |
| Helligkeit | 1–100 %. |
| Glättung | 0 = sofort, 0.9 = sehr weich. Bei Flackern höher stellen. |
| Abfragen pro Sekunde | Wie oft der Fernseher gefragt wird (Standard 20). |
| Nur bei eingeschaltetem Ambilight | Siehe „Im Alltag“. |
| Links/rechts tauschen, Oben/unten tauschen | Falls die Seiten vertauscht sind. |
| Feste Zuordnungen | Zum Beispiel `3=links` oder `5=alle` (Durchschnitt aller LEDs). Die Kanalnummern stehen beim Start im Protokoll. |
| Adressen und Zugangsdaten | Nur nötig, wenn die Integrationen in Home Assistant fehlen. |

## Wenn etwas nicht klappt

- **„Fernseher aus oder nicht erreichbar“**, obwohl er an ist: Am Fernseher unter
  Einstellungen → Netzwerk die Option „Mit WLAN einschalten“ bzw. „Netzwerk im
  Standby“ aktivieren und prüfen, ob die Philips-TV-Integration in Home Assistant
  funktioniert.
- **„Fernseher lehnt die Zugangsdaten ab“**: Die Philips-TV-Integration in Home
  Assistant neu koppeln (PIN am Fernseher) und die App neu starten.
- **„Es gibt noch keinen Entertainment-Bereich“**: Schritt 1 oben.
- **Farben auf der falschen Seite**: „Links und rechts tauschen“ einschalten.
- **Ruckelig**: „Glättung“ auf 0.5 stellen. Wenn die Farben zu träge sind,
  kleiner stellen.
- **Neu koppeln**: App deinstallieren und neu installieren. Dabei wird der
  gespeicherte Bridge-Zugang gelöscht.
