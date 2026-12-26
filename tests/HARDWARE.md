# Testmatrix für echte Hardware

Was sich nur auf Home Assistant OS mit echten Geräten prüfen lässt. Alles andere prüfen
`pytest`, `tests/integration/check_ser2net.py` (ser2net im Image, in der CI) und die
Dauerläufe `tools/soak_test.py` (Modbus), `tools/soak_enocean.py` (EnOcean mit Ersatz) und
`tools/soak_onewire.py` (1-Wire); die Oberfläche öffnet `tools/smoke.mjs` Seite für Seite.
Die Spalte **Automatisch** sagt, was davon schon ohne Hardware abgedeckt ist; geprüft wird
hier, was dort nicht nachgestellt werden kann: echte Treiber, USB, der Supervisor, Ingress
und die Geräte selbst.

## Vor dem Durchgang festhalten

| | |
| --- | --- |
| Datum | |
| App-Version (Panel oben links) | |
| ser2net-Version | |
| Home Assistant OS / Core | |
| Hardware (Raspberry Pi, NUC, VM …) | |
| Geräte und Adapter | |

Nach jedem Fall: Panel → Ereignisse und das App-Protokoll (Einstellungen → Apps → Device
Proxy → Protokoll) auf Fehler ansehen. Ein Fall gilt nur als bestanden, wenn dort nichts
Unerwartetes steht.

## Seriell und USB (ser2net)

| # | Fall | Schritte | Erwartet | Automatisch | Ergebnis |
| --- | --- | --- | --- | --- | --- |
| S1 | USB-Stick anlegen | Verbindung hinzufügen, Gerät aus der Liste wählen (Z-Wave- oder Zigbee-Stick) | Vorlage passt, Name ohne USB-Rohtext, Gerät unter `/dev/serial/by-id/…`, Status „Läuft“ | Namen und Vorlagen: pytest | |
| S2 | Client verbindet | Z-Wave JS bzw. die Integration auf `tcp://<host>:<port>` stellen | Client erscheint in der Detailansicht, Daten fließen (Live-Ansicht) | ser2net im Image: CI | |
| S3 | Stromzähler (SML/D0) | Lesekopf anlegen, Vorlage eHZ, „Werkzeuge → Zähler prüfen“ | Protokoll erkannt, gültige Telegramme, Zählerstand stimmt mit dem Display | Zähler-Analyse: pytest | |
| S4 | Baudrate suchen | Werkzeuge → Baudrate erkennen bei einem Zähler mit unbekannter Rate | Richtige Rate unter den Kandidaten oben | Erkennung: pytest | |
| S5 | Gerät abziehen | Stick im laufenden Betrieb abziehen, 1 min warten | Status „Gerät fehlt“, Ereignis, Meldung in HA nach der eingestellten Wartezeit | Zustand: pytest | |
| S6 | Wieder anstecken, gleicher Port | Stick wieder einstecken | Verbindung läuft von selbst wieder, Clients verbinden neu | | |
| S7 | Anderer USB-Port | Stick an einem anderen Port einstecken | Hinweis „Adapter steckt offenbar an einer anderen Stelle“, „Übernehmen“ setzt den Pfad | `test_moved.py` | |
| S8 | Zwei gleiche Adapter | Zwei Adapter ohne Seriennummer | Beide werden unterschieden (by-path), keiner wird verwechselt | | |
| S9 | Wartung | Detailansicht → Wartung, eigenen Rechner eintragen, mit einem Tool verbinden | Nur dieser Rechner kommt hinein, nach Ablauf wieder alle | pytest | |
| S10 | Aufzeichnung groß | Aufzeichnung „beide Richtungen“, Dateigröße 50 MB, ein paar Stunden laufen lassen, dann herunterladen | Download vollständig, Panel bleibt währenddessen bedienbar | Download in Blöcken: pytest | |
| S11 | Client blockieren | Einstellungen → Clients, einen Rechner blockieren, der an einem seriellen Port hängt, und neu verbinden | Er wird getrennt und kommt nicht mehr hinein, andere Clients verbinden neu; nach „Freigeben“ geht es wieder | Netzlisten: pytest | |

## Modbus

| # | Fall | Schritte | Erwartet | Automatisch | Ergebnis |
| --- | --- | --- | --- | --- | --- |
| M1 | Modbus TCP | Wechselrichter oder Wärmepumpe über TCP anlegen, HA-Modbus-Integration auf den Proxy stellen | Werte in HA stimmen, Antwortzeit plausibel | `soak_test.py tcp` | |
| M2 | Mehrere Clients | Zusätzlich evcc oder ein zweites Tool auf denselben Port | Beide bekommen ihre Antworten, keine Timeouts beim Gerät | `soak_test.py` | |
| M3 | Modbus RTU (RS485-Adapter) | USB-RS485-Adapter, Link „Modbus RTU“, Baudrate des Geräts | Lesen klappt, keine CRC-Fehler in der Live-Ansicht | `soak_test.py rtu` (Pseudo-Terminal, Linux) | |
| M4 | Mithören am Bus | Link „RS485 mithören“ an einem Bus mit eigenem Master | Register erscheinen, Clients lesen sie, Schreiben wird abgelehnt (Ausnahme 01) | `test_listen.py` | |
| M5 | Schreibschutz | Neue Verbindung: Schreiben aus HA klappt, von einem anderen Rechner im LAN nicht | Werkzeuge → „Zugriff prüfen“ sagt dasselbe; Ereignis „Schreiben abgelehnt“ | pytest | |
| M6 | Gerät aus | Gerät vom Strom oder Netz trennen, nach 1 min wieder an | „Nicht erreichbar“, Clients bekommen sofort Ausnahme 0B/0A, danach läuft es von selbst wieder | `soak_test.py` (Ausfälle) | |
| M7 | Hostname statt IP | Gerät per Name eintragen, Namen absichtlich falsch schreiben | „Hostname … nicht gefunden (DNS)“, Proxy läuft weiter | pytest | |
| M8 | Bus-Scan | Werkzeuge → Bus scannen | Gefundene Units, bei SunSpec-Geräten Hersteller und Modell | pytest | |
| M9 | Hinweis nach kurzem Ausfall | Wie M6; danach „Details“ am letzten Fehler öffnen | „Vorübergehender Ausfall“, kein Vorschlag für eine Einstellung; scheiterte schon das Verbinden, das Link-Symbol statt „Details“ | pytest, `faults.test.mjs` | |
| M10 | Unit antwortet nicht mehr | An einem Bus mit mehreren Units eine vom Strom nehmen, die schon geantwortet hat, ein paar Abfragen abwarten | „Unit … antwortet nicht mehr“ mit der Zeit der letzten Antwort, die anderen laufen weiter | pytest, `faults.test.mjs` | |

## EnOcean

| # | Fall | Schritte | Erwartet | Automatisch | Ergebnis |
| --- | --- | --- | --- | --- | --- |
| E1 | Ersatz-Gateway | Zweites Gateway mit gleicher Base-ID als Ersatz eintragen | „Ersatz bereit“, Base-ID „gleich“ | `test_fallback.py` | |
| E2 | Umschalten bei Ausfall | Haupt-Gateway abziehen bzw. vom Netz nehmen | Nach kurzer Zeit „läuft über Ersatz“, Schalter in HA reagieren weiter | `soak_enocean.py` | |
| E3 | Zurückschalten | Haupt-Gateway wieder anschließen | Nach der eingestellten stabilen Laufzeit wieder Haupt-Gateway, keine doppelten Telegramme in HA | `soak_enocean.py` | |
| E4 | Nachliefern | App neu starten, während Sensoren senden | Integration bekommt die Telegramme aus der Zwischenzeit | (bereits auf HA OS getestet) | |
| E5 | Funkbelegung | Viele Befehle in kurzer Zeit (Szene mit vielen Aktoren) | Funkbelegung steigt, Warnung bei 80 % des 1-%-Limits | pytest | |

## 1-Wire (owserver im Netz)

| # | Fall | Schritte | Erwartet | Automatisch | Ergebnis |
| --- | --- | --- | --- | --- | --- |
| W1 | Quelle | 1-Wire-Verbindung mit dem owserver der alten VM als Quelle anlegen | „erreichbar“, Geräte am Bus wie `owdir` auf der VM, der DS1420 des Adapters (Familie 81) dabei | `test_onewire.py` | |
| W2 | Home Assistant | 1-Wire-Integration mit Host von HA und Port der Verbindung einrichten | Sensoren mit Werten; ein Client „Home Assistant“, Lesezugriffe mit Wert in den Live-Daten | Dev-Server | |
| W3 | Weitere Systeme | Ein zweites System (owhttpd, Skript mit pyownet) auf die App umstellen | Beide bekommen Werte, je Rechner eine Zeile in den Clients | `test_onewire.py` | |
| W4 | Schreiben | Schreibzugriff „Nur diese“ ohne den Rechner, dann einen Ausgang (DS2408/DS2413) schalten | Abgewiesen mit EACCES, Ausgang unverändert, Ereignis nennt Client und Pfad | `test_onewire.py` | |
| W5 | owserver weg | owserver auf der VM stoppen, nach einer Minute wieder starten | „nicht erreichbar“ und Benachrichtigung, danach wieder „erreichbar“ ohne Eingriff | `test_onewire.py` | |
| W6 | Adapter an HA | In Proxmox `04fa:2490` an die HA-VM durchreichen, Quelle auf „USB-Adapter an diesem Rechner“ | Formular nennt den Adapter; nach dem Speichern „erreichbar“, dieselben Geräte wie W1, eigener owserver „läuft“, Clients behalten Adresse und Port | `test_onewire.py` (mit nachgebautem owserver) | |
| W7 | Kernel-Treiber | Vor dem Speichern: steht im Formular „Kernel-Treiber ds2490“? Nach dem Start | owserver übernimmt den Adapter, keine Fehlermeldung „Could not open“ in den letzten Meldungen | | |
| W8 | USB-Reset von Hand | Auf der Seite der Verbindung „USB-Reset“ | Ereignis mit der USB-Stelle, Bus nach wenigen Sekunden wieder erreichbar | `test_kinds.py` | |
| W9 | Adapter hängt | Adapter kurz abziehen (oder warten, bis der DS2490 hängt) | owserver-Neustart nach etwa 1 min, USB-Reset nach weiteren etwa 2 min, danach wieder erreichbar; Ereignisse dazu | `test_onewire.py` | |
| W11 | Sensor fehlt | Einen Sensor abklemmen, gut eine Minute warten, wieder anklemmen | „fehlt seit …“, Ereignis und Benachrichtigung mit Namen; danach „wieder da“; „Vergessen“ nimmt ein dauerhaft entferntes heraus | `test_onewire_bus.py` | |
| W12 | Namen | „Namen bearbeiten“, Namen vergeben, App neu starten | Namen bleiben, Ereignisse nennen sie | `test_kinds.py` | |
| W13 | Werte und Fehler | HA liest die Sensoren | „Letzter Wert“ wie in HA; bei langem Bus/parasitärer Versorgung ggf. Chip „85 °C“; Busfehler-Zeile aus `/statistics/errors` plausibel | `test_onewire_bus.py` | |
| W14 | HTTP-Port (owhttpd) | HTTP-Port 2121 setzen, im Browser oder per Symcon-Modul `http://<HA>:2121/` und einen Sensor öffnen | Seite von owhttpd mit den Geräten, Wert wie in HA; der Rechner erscheint als Client; mit Schreibzugriff „Niemand“ lässt sich kein Ausgang schalten | `test_onewire.py` | |
| W10 | Ohne Adapter | Quelle USB, aber Adapter nicht durchgereicht | Hinweis „Kein 1-Wire-USB-Adapter gefunden“, owserver startet mit Pausen neu, sonst läuft alles weiter | | |

## Netzwerkgerät mit HTTPS

Weg A: nur „Gerät spricht HTTPS“, das Programm benutzt `http://`. Weg B: dazu „Programm verbindet
sich mit HTTPS“, das Programm benutzt `https://`.

| # | Fall | Schritte | Erwartet | Automatisch | Ergebnis |
| --- | --- | --- | --- | --- | --- |
| H1 | Weg A | Echtes HTTPS-Gerät (Router, Wechselrichter, Drucker) anlegen, „Merken“, im Browser `http://<HA>:<Port>/` öffnen | Seite des Geräts, Anfragen und Antworten lesbar in der Aufzeichnung, Fingerabdruck und Ablauf in der Karte „Zertifikate“ | `test_tcp_tls.py` | |
| H2 | Weg B | „Programm verbindet sich mit HTTPS“ dazu, „Selbst erzeugt“; vor und nach dem Import von `device-proxy.crt` `https://<HA>:<Port>/` öffnen | Erst Zertifikatswarnung, danach keine; Aufzeichnung lesbar; Adresse zum Kopieren beginnt mit `https://` | `test_tcp_tls.py`, `test_web_tls.py` | |
| H3 | Import im Programm | Ein Programm ohne Browser (Integration, Skript) auf Weg B umstellen, ihm das Zertifikat geben | Werte kommen; ohne Vertrauen Warnung „TLS-Handshake … fehlgeschlagen“ bei der Verbindung | | |
| H4 | `/ssl` | „Aus /ssl“ mit den Dateien von Home Assistant, unter dem Namen im Zertifikat öffnen; Dateien erneuern lassen | Kein Browser-Hinweis; nach der Erneuerung ohne Neustart das neue Zertifikat | `test_tcp_tls.py` (erneuerte Dateien) | |
| H5 | Gerät wechselt sein Zertifikat | Am Gerät ein neues Zertifikat erzeugen, Programm verbinden | Abgelehnt, „Braucht Aufmerksamkeit“; „Neues Zertifikat übernehmen“ zeigt alt und neu, danach läuft es | `test_tcp_tls.py` | |
| H6 | Prüfen | Gerät mit gültigem Zertifikat unter seinem Namen eintragen, „Prüfen“; danach unter seiner IP | Unter dem Namen verbunden, unter der IP abgelehnt (wenn sie nicht im Zertifikat steht) | | |
| H7 | HA-Backup | Sicherung und Wiederherstellung mit einer Verbindung auf Weg B | Gleiches Zertifikat der App, Programme vertrauen ihm weiter | | |

## App, Supervisor, Ingress

| # | Fall | Schritte | Erwartet | Automatisch | Ergebnis |
| --- | --- | --- | --- | --- | --- |
| A1 | App-Neustart | App neu starten | Alle Verbindungen laufen wieder, Clients verbinden neu, Ereignis-Historie bleibt | | |
| A2 | HA-Neustart / Host-Neustart | Home Assistant bzw. den Host neu starten | Wie A1, USB-Geräte werden wiedergefunden | | |
| A3 | Update der App | Update auf die neue Version einspielen | Konfiguration bleibt, keine Verbindung ändert ihr Verhalten (Modbus-Schreibzugriff alter Verbindungen bleibt „Alle“) | Migration: pytest | |
| A4 | Backup und Wiederherstellung | Backup in den Einstellungen herunterladen, eine Verbindung ändern, Backup zurückspielen | Rückfrage nennt, was neu aufgebaut wird; danach alter Stand | pytest | |
| A5 | HA-Backup | Vollständiges HA-Backup und Wiederherstellung | Konfiguration da; Aufzeichnungen und EnOcean-Aufzeichnungen sind bewusst nicht im Backup | | |
| A6 | „Stand davor wiederherstellen“ | Bei einer laufenden Verbindung absichtlich einen falschen Port/Host speichern | Hinweis in Übersicht und Detailansicht, ein Klick stellt her, Verbindung läuft wieder | pytest, Dev-Server | |
| A7 | Ingress lange offen | Panel 1 h offen lassen, dann weiterbedienen | Keine Fehlermeldung, Daten aktuell (HTTP-Zeitlimit 60 s schließt nur leere Verbindungen) | pytest | |
| A8 | Ingress und großer Download | Während eines großen Aufzeichnungs-Downloads Panel in zweitem Tab bedienen | Beide Tabs bleiben bedienbar | pytest | |
| A9 | Wer darf sich verbinden | Erreichbarkeit von „Heimnetz“ auf „Nur Home Assistant und Apps“ und zurück | Rückfrage nennt alle betroffenen Verbindungen; ein Rechner im LAN kommt danach nicht mehr bzw. wieder hinein | pytest | |
| A10 | Volle Platte | (nur wenn gefahrlos möglich) `/config` fast voll | Speichern sagt „nicht gespeichert“, Verbindungen laufen weiter, Aufzeichnung pausiert mit Hinweis | pytest | |
| A11 | Handy | Panel in der HA-App auf dem Handy | Alle Seiten bedienbar, nichts läuft seitlich über | Browser 375 px | |
| A12 | Screenreader | VoiceOver oder TalkBack über Verbindungen, Bearbeiten, Einstellungen | Felder und Auswahlgruppen werden sinnvoll vorgelesen, Pfeiltasten wechseln die Auswahl | | |
| A13 | Watchdog | Watchdog auf der Seite der App einschalten; einen Modbus-Port vorher durch ein anderes Programm belegen und die App starten | App läuft und wird nicht neu gestartet; die Verbindung meldet den belegten Port; Zustand des Containers „healthy“ | `tests/test_health.py` | |
