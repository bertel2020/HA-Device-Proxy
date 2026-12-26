<p align="center">
  <img src="https://raw.githubusercontent.com/bertel2020/HA-Device-Proxy/main/device_proxy/icon.png" alt="Device Proxy" width="128">
</p>

<h1 align="center">Device Proxy</h1>

<p align="center">
  Serielle, USB-, Modbus-, EnOcean- und 1-Wire-Geräte mit mehreren Programmen teilen: ser2net, ein Modbus-Proxy, ein EnOcean-Proxy und ein owserver-Proxy als Home-Assistant-App.
</p>

<p align="center">
  <a href="https://www.home-assistant.io/"><img src="https://img.shields.io/badge/Home%20Assistant-App-18BCF2.svg?logo=home-assistant&logoColor=white" alt="Home Assistant App"></a>
  <a href="device_proxy/config.yaml"><img src="https://img.shields.io/badge/dynamic/yaml?url=https%3A%2F%2Fraw.githubusercontent.com%2Fbertel2020%2FHA-Device-Proxy%2Fmain%2Fdevice_proxy%2Fconfig.yaml&query=%24.version&label=version" alt="Version"></a>
  <img src="https://img.shields.io/badge/arch-aarch64%20%7C%20amd64-informational" alt="Architekturen">
  <a href="https://github.com/bertel2020/HA-Device-Proxy/actions/workflows/ci.yml"><img src="https://github.com/bertel2020/HA-Device-Proxy/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/bertel2020/HA-Device-Proxy" alt="Lizenz"></a>
</p>

<p align="center">
  <a href="https://buymeacoffee.com/bertel2020"><img src="https://img.shields.io/badge/Buy%20Me%20a%20Coffee-support-FFDD00?logo=buy-me-a-coffee&logoColor=black" alt="Buy Me a Coffee"></a>
  <a href="https://ko-fi.com/bertel2020"><img src="https://img.shields.io/badge/Ko--fi-support-FF5E5B?logo=ko-fi&logoColor=white" alt="Ko-fi"></a>
  <a href="https://paypal.me/RobertoMartins"><img src="https://img.shields.io/badge/PayPal-donate-00457C?logo=paypal&logoColor=white" alt="PayPal"></a>
</p>

<p align="center"><em><a href="https://github.com/bertel2020/HA-Device-Proxy/blob/main/README.md">English version</a></em></p>

Device Proxy ist eine Home-Assistant-App (früher Add-on), die ein Gerät für mehrere Programme gleichzeitig nutzbar macht. Serielle und USB-Geräte (Lesekopf am Stromzähler, Z-Wave- oder Zigbee-Stick, RS232-Geräte) werden mit [ser2net 4](https://github.com/cminyard/ser2net) über TCP geteilt. Modbus-Geräte (Modbus TCP, Modbus RTU an RS485, RTU über TCP) teilt der eigene Modbus-Proxy der App mit mehreren Modbus-TCP-Clients. EnOcean-Gateways (FAM-USB, FAM14, FGW14-USB, USB300, MGW-ETH, Symcon LAN …) teilt ihr eigener EnOcean-Proxy, mit Nachlieferung bei Neustarts von Home Assistant. Einen 1-Wire-Bus teilt die App über einen owserver (OWFS): einen im Netz oder ihren eigenen an einem USB-Adapter dieses Rechners oder an einem LINK-Master (Link45) hinter einer seriellen Brücke, mit den Geräten am Bus und wer was fragt.

Eingerichtet wird alles in einer Weboberfläche in der Seitenleiste, ohne YAML und ohne Kommandozeile. Der Reiter **Konfiguration** der App im Supervisor bleibt mit Absicht leer; alles steckt im Seitenleisten-Eintrag **Device Proxy**. Status, Live-Daten, Aufzeichnung und Ereignisse zeigen, was auf der Leitung passiert.

## Einblicke

<p align="center">
  <img src="screenshots/de/overview.png" alt="Übersicht der Verbindungen" width="100%">
</p>

| Modbus-Gerät | Verbindung bearbeiten |
| --- | --- |
| ![Modbus-Gerät](screenshots/de/modbus.png) | ![Verbindung bearbeiten](screenshots/de/edit.png) |

| Live und Aufzeichnung | Import |
| --- | --- |
| ![Live und Aufzeichnung](screenshots/de/trace.png) | ![Import](screenshots/de/import.png) |

<p align="center">
  <img src="screenshots/de/enocean.png" alt="EnOcean-Gateway" width="100%">
</p>

<p align="center">
  <img src="screenshots/de/onewire.png" alt="1-Wire-Bus" width="100%">
</p>

## Warum Device Proxy?

Viele Geräte nehmen nur eine Verbindung an: der USB-Lesekopf am Zähler, der Z-Wave-Stick, der Modbus-TCP-Port des Wechselrichters, ein RS485-Bus. Sobald ein zweites Programm die Daten will (ein zweites Home Assistant, evcc, ein Energiemanager, ein Diagnosewerkzeug), kommen sie sich in die Quere oder eines verliert.

Device Proxy sitzt dazwischen. Die App hält das Gerät, lässt mehrere Clients darauf zugreifen, wo das Protokoll es verlangt der Reihe nach, und zeigt, wer verbunden ist und ob Daten fließen. Was früher in einer `ser2net.yaml` oder in den Optionen verschiedener Apps stand, ist an einer Stelle.

## Highlights

- **Verbindungen in einer Weboberfläche**, nach Art gruppiert in eigener Reihenfolge: Gerät aus einer Liste mit stabilen Namen, Vorlagen (Zähler SML oder D0, Z-Wave- oder Zigbee-Stick, Modbus), alle wichtigen ser2net-Optionen und eine Vorschau der `ser2net.yaml` beim Tippen. Speichern baut nur diese Verbindung neu auf; die anderen behalten ihre Clients.
- **Modbus-Proxy**: ein Modbus-Gerät oder RS485-Bus für mehrere Modbus-TCP-Clients. Anfragen gehen nacheinander ans Gerät, jede Antwort zurück an den, der gefragt hat; Timeouts, Wiederholungen und Pausen sind einstellbar, mit Startwerten für Wechselrichter von SolarEdge, Huawei (SUN2000), Fronius, SMA, Kostal (Plenticore), Sungrow und Victron (GX). Schreiben standardmäßig nur aus Home Assistant und den Apps, auf Wunsch je Client auf bestimmte Register begrenzt, Zwischenspeicher für Lesezugriffe (mit Tipp, wenn Clients wirklich dasselbe lesen), Fehlerantworten je Unit und Register, Bus-Scan, Register lesen und als Entität in Home Assistant anlegen, ganz ohne YAML, und ein Zugriffstest, der sagt, ob ein Client lesen oder schreiben darf und welche Regel entscheidet. Er kann auch nur mithören, auf einem RS485-Bus mit eigenem Master, und das Gehörte bereitstellen.
- **EnOcean-Gateways**: ein FAM-USB, FAM14, FGW14-USB, USB300, MGW-ETH oder Symcon LAN gleichzeitig für die Integration EnOcean Eltako, eo_man und PCT14. Ganze Telegramme der Reihe nach, Antworten an das fragende Programm, Telegramme aus einem Neustart von Home Assistant mit Empfangszeit nachgeliefert, Erkennung durch die Integration samt Modell des Gateways. Live-Telegramme mit Absender und Art, eine Senderliste mit eigenen Namen und CSV-Export, Funkzeit gegenüber dem 1-%-Limit, Gateway-Test, Base-ID ändern (mit den übrigen Änderungen), geprüftes Senden, Aufzeichnung mit Sperre für PCT14. Ein zweites Gateway mit derselben Base-ID springt bei einem Ausfall ein, ohne dass die Programme neu verbinden. Löst die App EnOcean Proxy ab.
- **1-Wire-Busse**: ein owserver (OWFS) für die 1-Wire-Integration von Home Assistant, owhttpd und andere Systeme auf dem üblichen Port 4304, aus einem owserver im Netz oder von einem USB-Adapter (DS9490R, DS1490F) an Home Assistant mit dem eigenen owserver der App, der neu gestartet und dessen Adapter zurückgesetzt wird, wenn der DS2490 hängt, oder von einem LINK oder Link45 von iButtonLink hinter einer seriellen Brücke wie einem Lantronix XPort, ebenfalls mit dem eigenen owserver der App. Jede Anfrage geht unverändert durch. Die Geräte am Bus mit eigenen Namen, genauem Chip und den Werten, die deine Programme lesen; fehlende und neue Geräte werden markiert, fehlende gemeldet, iButtons in der Lesemulde kommen und gehen. Fehler fallen auf: die 85 °C einer nicht fertigen Wandlung, parasitär versorgte Sensoren, Werte, die sich nicht bewegen, Ausreißer, CRC- und Busfehler des owserver. Sofortiges Absuchen des Busses beim Verkabeln, Anfragen und Fehler je Rechner, jeder Lesezugriff mit Wert in den Live-Daten, ein Protokoll der Schreibzugriffe (wer welchen Ausgang geschaltet hat) und Schreiben nur von den Rechnern, die du nennst.
- **Status auf einen Blick**: Gerät vorhanden, Clients mit Adresse und Bytes, Datenrate, letzte Daten, Leitungsfehler vom Treiber, Modbus-Anfragen und Antwortzeiten; Clients, die nicht mehr lesen, werden erkannt; nach einer fehlgeschlagenen Modbus-Anfrage steht da, was gefragt wurde und ob etwas zu tun ist.
- **Live-Daten und Aufzeichnung** ohne Client-Platz, bei Modbus dekodiert und bei Z-Wave in Worten; auf Wunsch in rotierende Dateien, ohne jemanden zu trennen, oder nur rund um einen Fehler. Aufzeichnungen öffnen sich in der Oberfläche als Zeitleiste mit Suche und Filtern; Modbus-Aufzeichnungen lassen sich vergleichen, als Gerät abspielen und als pcap für Wireshark herunterladen.
- **Netzwerkgeräte**: HTTP oder anderes TCP unverändert an ein Gerät weitergereicht und aufgezeichnet, Passwörter und Tokens in der Anzeige verdeckt; auf Wunsch nur eine Verbindung zugleich, mit einer Vorlage für Zigbee-Koordinatoren im Netzwerk.
- **Schleichende Verschlechterung**: eine Meldung, wenn ein Modbus-Gerät langsamer antwortet oder öfter ausfällt als in den Wochen davor.
- **Werkzeuge für Zähler**: SML (mit CRC-Prüfung) und D0 auswerten, Baudrate erkennen.
- **Sichern und Wiederherstellen** der ganzen Konfiguration als eine Datei (**Einstellungen → Sichern und Übertragen**) sowie **Import und Export**: ser2net-4-`ser2net.yaml`, ser2net-3-`ser2net.conf`, die Optionen der App ha-modbusproxy oder eine modbus-proxy-Datei, jeweils mit Vorschau. Oder die eigene `ser2net.yaml` direkt verwenden.
- **Wenn ein Gerät hängt**: Verbindung neu starten, ihren USB-Adapter zurücksetzen oder den Strom über einen Schalter in Home Assistant trennen; von Hand, aus Home Assistant oder automatisch, wenn keine Daten kommen.
- **Vor und nach dem Speichern**: Formular und Rückfragen nennen die laufenden Verbindungen, die eine Änderung neu aufbaut oder beendet, und wie viele Clients das trennt; arbeitet nach einer Änderung eine Verbindung nicht mehr, die vorher lief, stellt ein Klick den Stand davor wieder her.
- **Ereignisse und Historie** (30 Tage, Abbrüche und Verfügbarkeit), Konfig-Historie mit Unterschieden und Wiederherstellen.
- **Benachrichtigungen** in Home Assistant, optional aufs Handy, und **Entitäten über MQTT-Discovery**: ein Gerät je Verbindung mit Zustand und Schalter.
- Deutsch und Englisch, hell und dunkel (nach dem Theme von Home Assistant), Handy-tauglich.

## Schnellstart

**Voraussetzung:** Home Assistant OS. Device Proxy ist eine App und braucht den Supervisor, unter Home Assistant Container läuft sie nicht.

1. Dieses Repository mit dem Button unten zu Home Assistant hinzufügen, oder unter **Einstellungen → Apps → App-Store → ⋮ → Repositories** mit `https://github.com/bertel2020/HA-Device-Proxy`.

   [![Repository zu My Home Assistant hinzufügen](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fbertel2020%2FHA-Device-Proxy)

2. **Device Proxy** installieren und starten. Home Assistant lädt ein fertiges Image für amd64 oder aarch64.
3. In der Seitenleiste **Device Proxy** öffnen und eine Verbindung hinzufügen, in drei Schritten: Gerät oder Art wählen, die Angaben prüfen, **Anlegen und starten**. Der dritte Schritt und später **Übersicht → Adressen** auf der Seite der Verbindung zeigen die Adresse für die Integration, etwa `tcp://127.0.0.1:3333`, Modbus-Host und Port oder für die 1-Wire-Integration den Host und Port 4304.
4. Bisher ser2net oder ha-modbusproxy im Einsatz? **Importieren** auf der Seite **Verbindungen** (auch beim Hinzufügen und unter **Einstellungen → Sichern und Übertragen**) übernimmt die vorhandene Konfiguration mit Vorschau.

Alle Seiten, alle Einstellungen und Hilfe, wenn etwas nicht geht: **[Anleitung](device_proxy/DOCS.de.md)**. Home Assistant zeigt im Reiter „Dokumentation“ der App die [englische Fassung](device_proxy/DOCS.md).

## Sicherheit in Kürze

- Die Ports sind roher TCP ohne Anmeldung. Standardmäßig nehmen sie Clients von Home Assistant, seinen Apps und aus dem eigenen Netz des Hosts („Mein Netz“) an; die Vorlagen für Z-Wave und Zigbee beschränken sie auf Home Assistant und seine Apps. Unter **Einstellungen → Wer darf sich verbinden** lässt sich das auf Home Assistant (und Apps) einschränken, und weitere Heimnetze lassen sich festlegen.
- Modbus-Verbindungen lassen standardmäßig nur Home Assistant und die Apps schreiben; andere Clients dürfen nur lesen. Die Seite der Verbindung zeigt, wer wirklich schreiben darf, und **Werkzeuge → Zugriff prüfen** sagt es für jede Adresse. Wer sich verbinden darf, folgt bei allen Arten **Einstellungen → Wer darf sich verbinden**, solange eine Verbindung keine eigene Vorgabe hat.
- Die Admin-Schnittstelle von ser2net ist nur innerhalb der App erreichbar; die Weboberfläche nur über Home Assistant (Ingress).
- Ein Rechner, der sich zum ersten Mal verbindet, wird gemeldet. Unter **Einstellungen → Clients** bekommt er einen Namen oder wird für alle Verbindungen blockiert.
- 1-Wire-Verbindungen lassen jeden Client schreiben, wie owserver selbst; **Nur diese** oder **Niemand** beschränken das, und abgewiesene Schreibversuche erreichen den Bus nie.
- Die Diagnose lässt IP-Adressen, Hostnamen, die MQTT-Anmeldung und Personennamen weg, auch die Namen der 1-Wire-Geräte.
- Ein Sicherheitsproblem gefunden? Bitte vertraulich melden, siehe [SECURITY.md](SECURITY.md).

## Änderungen

Die Versionshinweise stehen auf Deutsch in [device_proxy/CHANGELOG.de.md](device_proxy/CHANGELOG.de.md) und auf Englisch in [device_proxy/CHANGELOG.md](device_proxy/CHANGELOG.md); Home Assistant zeigt die englischen vor einem Update an.

## Entwicklung

```bash
python -m pip install -r requirements_test.txt
ruff check .
mypy
python -m pytest
```

Die Weboberfläche wird aus `panel-src/` gebaut (dort `npm ci && node build.mjs`); `tools/dev_server.py` startet sie auf einem Desktop mit Beispielverbindungen und spielt mit `--replay datei.json` einen Testfall ab, der aus den Live-Daten einer Verbindung heruntergeladen wurde. `tools/smoke.mjs` öffnet jede ihrer Seiten in Headless Chrome, auf Deutsch am Desktop und auf Englisch am Handy, und schlägt bei Skriptfehlern, leeren oder zu breiten Seiten an (braucht Google Chrome und Node 22; läuft auch in der CI). `tools/screenshots.mjs` erzeugt die Screenshots oben, `tools/render_images.py` zeichnet `icon.png` und `logo.png`, `tools/social-preview.html` das GitHub-Vorschaubild `screenshots/social-preview.png` (Befehl zum Rendern steht oben in der Datei). `tools/soak_test.py` (Modbus), `tools/soak_enocean.py` (EnOcean mit Ersatz-Gateway) und `tools/soak_onewire.py` (1-Wire mit einem owserver, der wegfällt oder hängt) lassen die Proxys minutenlang unter Last und Fehlern laufen und prüfen feste Grenzwerte; [tests/HARDWARE.md](tests/HARDWARE.md) listet die Prüfungen, die echte Geräte brauchen.

### Übersetzungen

Jede Sprache ist eine Datei, `device_proxy/app/device_proxy/locales/<code>.json`, mit Weboberfläche, Meldungen und den Namen der Home-Assistant-Entitäten. Für eine neue Sprache `en.json` in eine Datei mit dem zweistelligen Sprachcode kopieren (z. B. `fr.json`), `name` setzen und die Werte übersetzen; Schlüssel und `{Platzhalter}` bleiben, wie sie sind. Was fehlt, erscheint auf Englisch. Danach `node build.mjs` in `panel-src/` ausführen, dann steht die Sprache in beiden Sprachauswahlen. Der Abschnitt `errors` übersetzt die englischen Fehlermeldungen der App über Muster; siehe `de.json`.

## Dank

Der EnOcean-Teil baut auf der Arbeit anderer auf:

- [grimmpp](https://github.com/grimmpp) (Philipp Grimm) für [home-assistant-eltako](https://github.com/grimmpp/home-assistant-eltako), [eltako14bus](https://github.com/grimmpp/eltako14bus) und [esp2_gateway_adapter](https://github.com/grimmpp/esp2_gateway_adapter), den Ursprung der Eltako-Unterstützung. `eltako14bus` geht auf Christian Amsüss und Energy Harvesting Solutions (2016–2020) zurück.
- [chrysn](https://github.com/chrysn), Johannes Bosecker, Cedric Van Labeke und LHBL2003, die zu `home-assistant-eltako` beigetragen haben.
- Kimmo Huoman ([kipe/enocean](https://github.com/kipe/enocean), über den Fork [mak-gitdev/enocean](https://github.com/mak-gitdev/enocean)) für die EnOcean-Protokollbibliothek.

## Haftungsausschluss

Device Proxy ist ein privat entwickeltes, kostenloses Open-Source-Projekt und wird ohne Gewähr und ohne Garantie bereitgestellt. Die Nutzung erfolgt auf eigene Verantwortung; insbesondere kann keine Garantie für fehlerfreien Betrieb, für die Erreichbarkeit der geteilten Geräte oder für die Richtigkeit der durchgereichten Daten übernommen werden. **Device Proxy reicht Daten und Befehle von Clients an deine Geräte weiter, auch Schreibzugriffe auf Modbus-Geräte wie Wechselrichter oder Wärmepumpen. Prüfe, wer sich verbinden und schreiben darf, bevor du ein Gerät im Netz freigibst.**

## Lizenz

Dieses Projekt steht unter der [MIT-Lizenz](LICENSE).
Copyright 2026 Roberto / bertel2020.
ser2net und gensio (beide GPL-2.0, siehe deren Repositories) werden aus ihren Releases ins Image gebaut.
