# Device Proxy

*[English version](DOCS.md)*

Die App teilt Geräte mit mehreren Programmen gleichzeitig:

- **Serielle und USB-Geräte**, die an Home Assistant hängen, über TCP-Ports mit
  [ser2net 4](https://github.com/cminyard/ser2net). Integrationen von Home Assistant, andere Apps
  und Programme im Netz verbinden sich mit diesen Ports, statt das Gerät selbst zu öffnen –
  etwa Z-Wave JS (`tcp://host:port`), ZHA und andere Integrationen auf Basis von pyserial
  (`socket://host:port`) oder eine Zähler-Integration (Host und Port).
- **Modbus-Geräte** über den eigenen Modbus-Proxy der App: ein Gerät, das nur eine Verbindung
  annimmt (viele Wechselrichter, Wärmepumpen, Batterien, Energiezähler), oder ein RS485-Bus mit
  Modbus RTU bekommt einen Modbus-TCP-Port, den mehrere Clients gleichzeitig nutzen – wie die
  App ha-modbusproxy, dazu Modbus RTU (siehe [Modbus-Geräte](#modbus-geräte)).
- **EnOcean-Gateways** (FAM-USB, FAM14, FGW14-USB, USB300, MGW-ETH …) über den eigenen
  EnOcean-Proxy der App: mehrere Programme (Home Assistant, eo_man, PCT14) teilen sich ein
  Gateway (siehe [EnOcean-Gateways](#enocean-gateways)).
- **1-Wire-Busse** über einen owserver (OWFS): die Programme, die die Sensoren lesen, verbinden
  sich mit der App statt mit dem owserver, auf Wunsch auch über HTTP wie mit owhttpd, und die App
  zeigt, welche Geräte am Bus hängen und wer was fragt (siehe [1-Wire-Busse](#1-wire-busse)).

Eingerichtet wird alles auf der Seite der App in der Seitenleiste (**Device Proxy**). Die App hat
keine eigenen Optionen; ihr Reiter **Konfiguration** im Supervisor bleibt deshalb mit Absicht leer.
Stattdessen **Device Proxy** in der Seitenleiste öffnen.

Diese Anleitung ist eine Übersetzung der [englischen Fassung](DOCS.md). Home Assistant zeigt im
Reiter „Dokumentation“ der App die englische Fassung an.

## Erste Schritte

1. Die App installieren und starten; **Device Proxy** in der Seitenleiste öffnen.
2. Entweder die vorhandene Konfiguration **importieren** (auf der Seite **Verbindungen** oder
   beim Hinzufügen: ser2net-4-`ser2net.yaml`, ser2net-3-`ser2net.conf` oder die Optionen von
   ha-modbusproxy), oder **eine Verbindung hinzufügen**, in drei Schritten: ein gefundenes Gerät
   oder die Art wählen; die nötigen Angaben prüfen (Vorlage, Name, Gerät oder Adresse, Port, wer
   sich verbinden darf; alles Weitere steht auf Standard und lässt sich je Bereich öffnen); **Anlegen
   und starten**. Der dritte Schritt zeigt die Adresse zum Eintragen und wartet auf den ersten
   Client.
3. Die Clients auf die Adresse einstellen, die die Verbindung zeigt (**Übersicht → Adressen**):

| Client | Adresse |
|---|---|
| Integrationen von Home Assistant | `127.0.0.1` und der Port |
| Andere Apps (z. B. Z-Wave JS UI) | `172.30.32.1` und der Port – im Supervisor-Netz ist 127.0.0.1 die App selbst |
| Andere Rechner | die LAN-Adresse des Hosts und der Port |

Speichern baut nur diese Verbindung neu auf; alle anderen behalten ihre Clients. Das Formular
warnt, wenn der gewählte Port schon von einem anderen Programm belegt ist (z. B. einem noch
laufenden ha-modbusproxy); speichern geht trotzdem, die Verbindung startet, sobald der Port frei
ist.


## Suche

Die Lupe oben oder ⌘K (unter Windows und Linux Strg K) öffnet die Suche auf jeder Seite. Die
Tasten greifen, wenn der Fokus in der App liegt: Hat ihn Home Assistant, vorher in die Seite
klicken. Über einem anderen Dialog öffnet sie nicht. ↑ und ↓ wählen einen Treffer, Enter öffnet
ihn, Tab wechselt zur nächsten Gruppe (Umschalt+Tab zur vorigen), Esc schließt. Am Handy füllt die
Suche die Breite, ein Treffer wird angetippt.

| Gruppe | Treffer über | Ziel |
|---|---|---|
| **Verbindungen** | Name, Art, Port, Gerätepfad oder Adresse | Übersicht der Verbindung |
| **Geräte**: 1-Wire | Name, ID, Chip | Reiter **Geräte** der Verbindung |
| **Geräte**: EnOcean | Name, ID | Reiter **Sender** |
| **Geräte**: Modbus | Unit-ID | Reiter **Register** |
| **Seiten** | Titel einer Hauptseite oder eines Abschnitts der Einstellungen | die Seite |
| **Aktionen** | **Verbindung hinzufügen**, **Verbindungen importieren**; je Verbindung **Live ansehen** und **Einstellungen öffnen** | die Stelle, an der du es tust |

Groß- und Kleinschreibung ist egal; von mehreren Wörtern müssen alle vorkommen. Jede Gruppe zeigt
höchstens sechs Treffer; fehlt einer, mehr tippen. Ohne Eingabe stehen nur Seiten und die beiden
allgemeinen Aktionen da; die Aktionen einer Verbindung erscheinen erst, wenn die Wörter zu ihr
passen. Nach dem Öffnen eines Geräts wird seine Zeile ins Bild geholt und kurz markiert. Die Suche
startet und ändert selbst nichts, sie bringt dich nur hin.

Was sie nicht findet:

- **EnOcean:** nur Sender, die seit dem Start der App gehört wurden. Ein benannter, seither aber
  stiller Sender fehlt, weil er zu keiner Verbindung gehört.
- **Modbus**-Geräte haben keine Namen; es erscheinen die Unit-IDs, die seit dem Start der App
  angesprochen wurden.
- **Z-Wave und Zigbee:** keine Geräte, die App reicht die Daten nur durch.
- Lässt sich die Liste der EnOcean-Sender nicht abrufen, zeigt die Suche alles andere, ohne
  Meldung.

## Verbindungen

**Braucht Aufmerksamkeit** steht oben, sobald etwas nicht stimmt, je Zeile mit dem nächsten
Schritt: ein fehlendes Gerät (mit **Übernehmen**, wenn der Adapter woanders steckt), ein nicht
erreichbares (**Adresse prüfen**), ein belegter Port, ein Gateway, das über seinen Ersatz läuft,
ein Client, der nicht liest, eine Verbindung mit Hinweis (**Gesehen** bei Modbus) und ein neuer
Rechner (**Bekannt** oder **Blockieren**). Ein Eintrag verschwindet von selbst, sobald er erledigt
ist. Am Handy stehen die ersten drei in Kurzform da, der Rest hinter „weitere anzeigen“.

**Die Liste** darunter zeigt die Verbindungen nach Art gruppiert (Seriell, Modbus, EnOcean,
1-Wire, Netzwerk). Jede Zeile hat links einen Balken in der Farbe ihres Status (grün läuft, blau
Ersatz oder reserviert, orange wartet oder mit Hinweis, rot Fehler, grau aus) und zeigt Zustand,
Clients, die Paketrate (was vom Gerät in der letzten Minute kam: Telegramme bei EnOcean,
Antworten bei Modbus und 1-Wire, sonst Datenpakete), die Datenrate vom Gerät (Mittel der letzten Minute) mit ihrer Kurve, die letzten Daten und den Schalter. Neben dem Zustand stehen kleine Hinweise
wie „zeichnet auf“, die Funkzeit bei EnOcean oder fehlende 1-Wire-Geräte. Alle Zeilen sind gleich
hoch: was nicht passt, wird gekürzt oder weggelassen und steht auf der Seite der Verbindung, wie
auch die Zähler (Telegramme, Anfragen, Lesezugriffe). Am Handy und in schmalen Fenstern hat jede
Verbindung eine kurze Zeile mit Zustand, Port, Clients, Datenrate, Paketrate und Schalter. Die Knöpfe darüber
filtern nach Art, nach **Problemen** oder nach **Hinweisen**. Für eine eigene Reihenfolge der
Arten ziehst du eine Gruppe am Griff ⠿ ihrer Überschrift, oder du wählst den Griff mit Tab und
verschiebst sie mit den Pfeiltasten; die App merkt sich die Reihenfolge für alle Browser und
Geräte. Innerhalb einer Art stehen ein Gateway und sein Ersatz vorn beieinander, der Ersatz
eingerückt darunter mit **Ersatz für …**, die übrigen folgen nach Namen; eine Zeile bleibt an ihrem
Platz, wenn ein Problem kommt oder geht und wenn du die Verbindung aus- oder einschaltest.

**Vorlagen** füllen die Felder aus; alles bleibt änderbar. **Gerät**: die Liste zeigt jeden
seriellen Adapter mit seinem stabilen Namen (`/dev/serial/by-id/…`), Hersteller, Produkt und
Seriennummer. Gleiche Adapter ohne Seriennummer (viele CH340) werden über ihren USB-Port
unterschieden (`/dev/serial/by-path/…`); die App warnt bei ihnen.

**Eine serielle Brücke im Netz**: unter **Gerät → Woher die Daten kommen → Netzwerk (TCP)** holt
eine Verbindung ihre Daten von einer seriellen Brücke statt von einem Gerät dieses Hosts, z. B.
einem ESPHome-Stream-Server, einem Tasmota-Lesekopf oder einem USR-TCP232. Solche Brücken nehmen
meist nur einen Client an; die App verbindet sich mit der Brücke (nur solange sie selbst Clients
hat) und teilt sie. Baudrate und Format werden an der Brücke eingestellt; die Werkzeuge, die das
Gerät selbst brauchen (Baudrate erkennen, Leitungsfehler, FTDI-Latenz), gibt es dann nicht.

**Ein Adapter an einem anderen Port**: die App merkt sich, welchen Adapter jede Verbindung hatte
(Hersteller, Produkt und Seriennummer). Fehlt das Gerät und steckt ein freier Adapter derselben
Art (an einem anderen USB-Port, in der VM unter einer anderen Nummer), sagen das die Seite **Verbindungen** und
die Seite der einzelnen Verbindung, mit einem Button zum Übernehmen; bei mehreren solchen Adaptern wählst
du den richtigen. Ein Adapter mit Seriennummer wird nur angeboten, wenn die Seriennummer passt.

Die Optionen von ser2net stehen in den Bereichen **Serielle Schnittstelle**, **Umgang mit Clients** und **Weitere Optionen**, alle optional: Flusskontrolle (RTS/CTS,
XON/XOFF), Modemleitungen (`local`), DTR/RTS beim Öffnen, RS485, Timeout, Wiederholzeit,
erlaubte Clients (`remaddr`), Banner, Texte beim Öffnen und Schließen, `nodelay`, eine
Bind-Adresse, FTDI-Latenz und weitere ser2net-Optionen als Zeilen `name: wert`. Unter **Vorschau** steht der entstehende Teil der `ser2net.yaml`.

Solche Einstellungen sind im ganzen Editor und auf der Einstellungsseite Zeilen: links Name und
Erklärung, rechts ein schmales Feld mit Einheit oder ein Schalter. Wo 0 „aus“ oder „nie“ heißt,
schaltet ein Schalter die Einstellung mit einem sinnvollen Wert ein. Ein Wert, der vom Standard
abweicht, ist mit **geändert** markiert, mit einem Link zurück zum Standard. Ein zugeklappter Bereich zeigt in einer Zeile, was dort eingestellt ist.

### Die Seite einer Verbindung

Oben stehen Name, Zustand, die Adresse für Home Assistant und der Ein-/Aus-Schalter, darunter die
Reiter. Jeder Reiter hat eine eigene Adresse, Neuladen bleibt also darauf, und „Zurück“ verlässt
die Verbindung.

Unter **Aufzeichnungen** stehen die Dateien aller Verbindungen in einer Liste. Du filterst nach
Verbindung, nach **Zustand** (Alle, Läuft, Fertig) und suchst nach Dateiname oder Verbindung; ein
Klick auf eine Spaltenüberschrift sortiert, ein zweiter dreht die Richtung (am Handy wählst du die
Reihenfolge unter **Sortieren**). Was gerade aufzeichnet, trägt einen roten Punkt und lässt sich mit
**Stoppen** beenden. Ausgewählte Dateien lädst du zusammen als ZIP herunter oder löschst sie;
**Alle löschen** löscht nach einer Rückfrage alle fertigen Dateien; bei Fehlern
gesicherte Ausschnitte und EnOcean-Aufzeichnungen nur, wenn du sie dort anhakst. Mit Filter oder
Suche heißt der Knopf **Angezeigte löschen** und löscht nur die angezeigten. Laufende
Aufzeichnungen werden dabei nie gelöscht. Ausgeblendete Dateien einer Auswahl bleiben unberührt.
Dieselbe Liste, auf eine Verbindung beschränkt, steht in ihrem Reiter **Live und Aufzeichnung**.

Die Listen der **EnOcean-Sender**, der **1-Wire-Geräte** und der **Register als Entitäten** lassen
sich genauso sortieren und durchsuchen.

| Reiter | Inhalt |
|---|---|
| **Übersicht** | Zustand und Zähler, **Daten vom Gerät** mit Kurve (sobald Daten kamen; Mauszeiger oder Antippen zeigt Uhrzeit und Wert), Clients, letzte Ereignisse, Adressen; bei Modbus auch **In Home Assistant verwenden** |
| **Live und Aufzeichnung** (am Handy **Live**) | die Live-Daten, **In Datei aufzeichnen**, **Aufzeichnung bei Fehlern**, die Dateien dieser Verbindung |
| **Register** (Modbus) | Fehlerantworten, Zahlen je Unit-ID, Register lesen und schreiben, Register als Entitäten, Schreibzugriffe |
| **Sender** (EnOcean) | wer gefunkt hat |
| **Geräte** (1-Wire) | die Geräte am Bus, Schreibzugriffe |
| **Werkzeuge** | die Werkzeuge der Art, **Neu starten**, **Wartung** (fehlt, wenn es dort nichts zu tun gibt) |
| **Einstellungen** | zeigt und ändert die Einrichtung: je Bereich eine Zeile mit dem, was gilt; **Ändern** öffnet seine Felder, **Speichern** und **Verwerfen** erscheinen, sobald etwas geändert ist; darunter **Löschen** |

### Wer sich verbinden darf

Die **Einstellungen** sind elf kurze Seiten in vier Gruppen (Zugriff, Home Assistant, Daten,
App), jede mit eigener Adresse; am Handy zuerst als Liste, die zu jeder Seite zeigt, was gilt.
Änderungen sammeln sich über alle Seiten und werden in einer Leiste gemeinsam **gespeichert** oder
**verworfen**; ändert sich, wer sich verbinden darf, fragt das Speichern vorher nach. Handlungen
mit Clients, Sprache und Darstellung und die Wahl der `ser2net.yaml` gelten sofort.

**Einstellungen → Wer darf sich verbinden** gilt für alle Verbindungen ohne eigene Bind-Adresse oder
`remaddr`:

- **Nur Home Assistant** – 127.0.0.1, nur dieser Host.
- **Home Assistant und Apps** – auch die anderen Apps (z. B. Z-Wave JS UI), 127.0.0.0/8,
  172.30.32.0/23 und fd0c:ac1e:2100::/48 (IPv6), aber nichts aus dem LAN.
- **Heimnetz** (Standard) – Home Assistant, seine Apps und die Netze unter **Erlaubte Netze**.
  „Mein Netz“ (das Netz des Hosts, vom Supervisor gelesen) ist vorgegeben; weitere Netze wie
  `192.168.80.0/24` lassen sich hinzufügen, oder die privaten Bereiche. Eine leere Liste lässt
  nur Home Assistant und die Apps herein. Installationen von vor dieser Liste behalten die
  privaten Bereiche (10/8, 172.16/12, 192.168/16).
- **Jeder** – keine Grenze. ser2net hat keine Anmeldung: wer den Port erreicht, kann das Gerät
  lesen und steuern.

Ein **Z-Wave- oder Zigbee-Stick** und ein **Zigbee-Koordinator** im Netzwerk beginnen mit einer eigenen
Vorgabe, weil sie ohne Anmeldung Befehle annehmen:
nur Home Assistant und die Apps (`127.0.0.1, 172.30.32.0/23` unter **Erlaubte Clients**). Ist das Feld leer, entscheidet **Wer darf sich verbinden**.

Die Vorlage **Zigbee** erlaubt einen Client, denn ein Zigbee-Netz hat genau ein Programm, das den
Koordinator führt. ZHA verbindet sich mit `socket://host:port`, Zigbee2MQTT mit `tcp://host:port`.
Sie stellt 115200 Baud ein, das passt für die meisten Sticks; ein Stick, der Hardware-Flusskontrolle
braucht, bekommt RTS/CTS unter **Serielle Schnittstelle**. Hängt dein Koordinator im Netzwerk, lies
[Zigbee-Koordinator im Netzwerk](#zigbee-koordinator-im-netzwerk).

### Mehrere Clients an einem Gerät

Eine Verbindung kann mehrere Clients zulassen. Jeder Client bekommt alle Daten des Geräts; was
die Clients senden, geht unverändert und ungeordnet ans Gerät. Das passt zu Geräten, die nur
senden (Zähler, GPS). Bei Geräten, die auf Anfragen antworten (Z-Wave, viele Wärmepumpen), geht
es nur, solange jeweils ein Client sendet; für Modbus RTU stattdessen eine Modbus-Verbindung
nehmen, die die Anfragen ordnet.

Hört ein Client auf zu lesen, bremst ser2net **alle** Clients dieser Verbindung. Die App meldet
einen solchen Client; auf Wunsch trennt sie die Clients der Verbindung (ser2net kann keinen
einzelnen trennen), damit sie sich neu verbinden.

### Gerät offen halten

ser2net öffnet ein Gerät nur, solange ein Client verbunden ist. Mit **Gerät offen halten** bleibt
die App selbst verbunden, sodass Warnungen „keine Daten“, Leitungsfehler und die Werkzeuge auch
ohne Client funktionieren. Das belegt einen der Client-Plätze der Verbindung.

## Modbus-Geräte

Eine Modbus-Verbindung lauscht auf einem eigenen TCP-Port und spricht Modbus TCP mit ihren
Clients (die Modbus-Integration von Home Assistant, SolarEdge Modbus, evcc, ioBroker …). Alle
ihre Anfragen gehen nacheinander über eine einzige Verbindung ans Gerät; jede Antwort geht
zurück an den Client, der gefragt hat. Die App nummeriert die Anfragen zum Gerät selbst, sodass
eine verspätete Antwort auf eine abgelaufene Anfrage nie beim nächsten Client landet. Wartende
Clients kommen abwechselnd dran: ein Client, der ohne Pause fragt, kann die anderen nicht
aufhalten.


**Geräteprofile** tragen Port und Zeiten für Geräte eines Herstellers ein (SolarEdge, Huawei
SUN2000, Fronius, SMA, Kostal Plenticore, Sungrow, Victron GX). Es sind Startwerte, die änderbar
bleiben; die Unit-ID stellt der Client ein, das Profil nennt die übliche. Erkennt **Bus scannen**
einen Hersteller, bietet es dessen Zeiten an; der Port bleibt dabei, wie er ist.

**Verbindung zum Gerät**

| Art | Für | Einstellungen |
|---|---|---|
| Modbus TCP | ein Gerät im Netz | Adresse und Port (502) |
| Modbus RTU (seriell) | ein RS485-Adapter an diesem Host | Gerät, Baudrate und Format |
| RTU über TCP | ein RS485-Ethernet-Wandler im transparenten Modus | Adresse und Port |
| Am RS485 mithören | ein Bus, der schon einen Master hat | Gerät, Baudrate und Format, wie lange Werte gültig bleiben |

Bei Modbus RTU öffnet die App den Adapter selbst (nicht über ser2net) und hält die Pause von 3,5
Zeichen zwischen den Frames ein, die RTU verlangt. Unit 0 ist ein Broadcast: er wird gesendet,
niemand antwortet. RTU hat keine Transaktions-IDs, also muss eine Antwort zu ihrer Anfrage
passen (Unit, Funktion, Byte-Anzahl, das Echo eines Schreibzugriffs), und nach einem Timeout
oder einer kaputten Antwort bekommt die Leitung eine halbe Sekunde für späte Bytes, bevor die
nächste Anfrage kommt – eine verspätete Antwort landet nie beim falschen Client.

**Am RS485 mithören** ist für einen Bus, auf dem schon ein Master fragt, z. B. ein
Wechselrichter, der seinen Energiezähler abfragt, oder die Steuerung einer Wärmepumpe ihre
Module: ein zweiter Master würde sie stören. Die App hört nur zu, sie sendet nie auf dem Bus. Sie
trennt die Frames an ihrer CRC (die Pausen zwischen Frames gehen hinter USB-Adaptern verloren),
ordnet jedem Lesezugriff (Funktionen 3 und 4) seine Antwort zu und merkt sich die Register, auch
die, die der Master schreibt (6, 16). Modbus-TCP-Clients lesen sie: ein Lesezugriff wird
beantwortet, wenn jedes gefragte Register innerhalb von „Werte gültig für“ (Standard 60 s) zu
hören war, sonst mit Fehler 0B, wie von einem Gateway, dessen Gerät weg ist. Lesen lässt sich nur,
was der Master liest; Schreiben wird mit Fehler 01 abgewiesen. Die Status-Karte zeigt die
gehörten Frames und welche Register welcher Units bekannt sind.

**Clients nebeneinander**: Die Tabelle der Clients zeigt je Client die Anfragen, den Anteil an der
Zeit des Geräts, die mittlere Antwortzeit und wie lange seine Anfragen auf ein freies Gerät warten,
jeweils seit er verbunden ist. Ein Satz darunter sagt, ob sich die Clients ausbremsen: Ein Gerät
beantwortet eine Anfrage nach der anderen, die Clients sind reihum dran, also wartet eine Anfrage
normalerweise höchstens auf je eine der anderen. Bei EnOcean und seriellen Verbindungen gibt es
das nicht, dort stehen sich Clients nicht in einer Warteschlange gegenüber.
Die Tabelle zeigt außerdem die Anfragen der letzten Minute und wie sich die Antwortzeiten des Geräts verteilen (≤10 ms bis über 1 s).

**Einstellungen**: Port für die Clients (Standard 502; jede Verbindung braucht ihren eigenen),
Anzahl der Clients, Antwort-Timeout, weitere Versuche, eine Pause nach dem Verbinden
(`connection_time` von ha-modbusproxy, für Geräte, die einen Moment brauchen) und eine Pause
zwischen Anfragen für langsame Geräte. Unter **Umgang mit Clients**: untätige Clients trennen und den ältesten Client ersetzen, wenn alle Plätze belegt sind. Erlaubte Clients und eine Bind-Adresse
stehen in der Karte **Zugriff im Netz** – **Wer darf sich verbinden** gilt wie bei seriellen Geräten.

**Prüfabfrage**: auf Wunsch liest die App nach einer eingestellten Zeit ohne Anfragen ein
Register (Unit, Funktion 3 oder 4, Adresse). Der Zustand „erreichbar“ stimmt dann auch ohne
Clients, und Geräte, die untätige Verbindungen schließen, behalten ihre. Eine Prüfabfrage ohne
Antwort (nach ihren Wiederholungen) markiert das Gerät sofort als nicht erreichbar.
Prüfabfragen werden getrennt gezählt, nicht als Anfragen.

**Zwischenspeicher**: lesen mehrere Clients dieselben Register (Home Assistant, evcc, eine
SolarEdge-Integration …), lässt eine Speicherzeit von z. B. 500 ms das Gerät jeden Lesezugriff
in dieser Zeit nur einmal beantworten; derselbe Lesezugriff, während einer unterwegs ist, wartet
auf dessen Antwort. Zwischengespeichert werden nur Lesezugriffe (Funktionen 1–4), nie
Fehlerantworten; ein Schreibzugriff leert den Speicher. Standardmäßig aus; eingeschaltet wird er unter **Zwischenspeicher → Lesewerte zwischenspeichern**. Ob er sich lohnt, misst der Proxy, solange er
aus ist: wie viele Lesezugriffe ein anderer Client in der Sekunde davor genauso gestellt hat
(siehe die Tipps unten).

**Verbindungen zum Gerät**: bei einem Netzwerkgerät, das mehrere Verbindungen gleichzeitig
zulässt (bis zu 4), können die Anfragen parallel über so viele Verbindungen laufen – schneller
bei vielen Clients. Bei Geräten, die nur eine Verbindung annehmen (die meisten Wechselrichter),
auf 1 lassen; Modbus RTU hat immer eine Leitung.

**Schreibzugriff**: Modbus hat keine Anmeldung – wer den Port erreicht, könnte Register ändern.
Je Verbindung: **Alle Clients** dürfen schreiben (wie bei ha-modbusproxy), **Nur diese**
Adressen oder Netze, oder **Niemand**. Eine neue Verbindung beginnt mit „Nur diese“: `127.0.0.1`
(Home Assistant) und `172.30.32.0/23` (andere Apps); aus ha-modbusproxy importierte Verbindungen
behalten „Alle Clients“, sodass sich für ihre Clients nichts ändert. Durch kommen nur bekannte
Lesezugriffe (Funktionen 1–4, 7, 11, 12, 17, 20, 24, das Diagnose-Echo und das Lesen der
Geräte-Identifikation), und nur mit genau der Länge dieser Anfrage; alles andere –
Schreibzugriffe, Herstellerfunktionen wie Huaweis 0x41 – bekommt Fehler 0x01 und wird gezählt
und protokolliert. Lesen bleibt allen erlaubten Clients offen. Eine Verbindung, die ohne dieses
Feld angelegt wird (über die API, per Skript), beginnt ebenfalls mit „Nur diese“; eine, die
gespeichert wurde, bevor es das Feld gab, behält „Alle Clients“. Die Seite der Verbindung zeigt,
wer wirklich schreiben darf: jeder Client, der sich verbinden darf, die eingetragenen, niemand,
wenn bei „Nur diese“ keiner eingetragen ist, die erlaubten Register und bei Units anderer
Verbindungen auch deren Regel.

**Erlaubte Register beim Schreiben** (bei Schreibzugriff „Alle Clients“ oder „Nur diese“):
Adressen und Bereiche, z. B. `40100-40120 47000`. Ein Schreibzugriff, der etwas außerhalb ändert
oder dessen Adressen sich nicht bestimmen lassen (eine eigene Funktion eines Herstellers), wird
mit Fehler 02 abgewiesen; so darf z. B. evcc die Laderegister eines Wechselrichters setzen, aber
sonst nichts. Coils und Register zählen gleichermaßen nach ihrer Adresse. Die Karte
**Schreibzugriffe** auf der Seite der Verbindung listet die letzten 200 Schreibzugriffe der
Clients: wann, wer, Unit, Funktion, Adresse, Werte und ob sie geschrieben, vom Gerät abgelehnt,
nicht erlaubt oder außerhalb der erlaubten Register waren.

**Register je Client**: eine Zeile je Client unter den Registern, eine Adresse oder ein Netz und
dann seine Register, `*` für alle oder `none` für keine; z. B. lässt `192.168.1.20 40100-40120` evcc
die Laderegister setzen, während `127.0.0.1 *` Home Assistant freie Hand lässt. Die erste passende
Zeile gilt statt der allgemeinen Register. Eine Zeile erlaubt niemandem das Schreiben: Wer überhaupt
schreiben darf, regelt weiter der Schreibzugriff. **Zugriff prüfen** nennt die Zeile, die gilt.

**Units anderer Verbindungen** (unter **Units**): ein Port für mehrere Geräte, denn viele
Energiemanager und evcc erwarten ein einziges Modbus-Gateway. Jede Zeile nennt eine hier
gefragte Unit, eine andere Modbus-Verbindung der App und die Unit dort, z. B. Unit 2 → „Zähler“
(Unit 1). Ein Client, der Unit 2 fragt, bekommt die Antwort vom Gerät dieser Verbindung, der
Reihe nach mit deren Clients und mit deren Zwischenspeicher; ein Schreibzugriff muss beiden
Verbindungen erlaubt sein (Schreibzugriff und Register). Nur eine Stufe: eine Verbindung, deren
Units woanders hingeleitet werden, leitet selbst keine weiter. Solange die andere Verbindung aus
ist, bekommt der Client Fehler 0A.

**Unit-IDs**: unter **Units** lässt sich die Unit, die ein Client fragt, umschreiben
(`client=gerät`, z. B. `1=3, 2=5`), für Clients, die immer Unit 1 fragen, während das Gerät auf
einer anderen antwortet. Wird aus `unit_id_remapping` von modbus-proxy übernommen.

**Wenn das Gerät nicht antwortet**, bekommt der Client den Modbus-Fehler 0x0B („gateway target
device failed to respond“), wenn es nicht erreichbar ist 0x0A („gateway path unavailable“) – die
Antworten, die ein Modbus-Gateway gibt; der Client bleibt verbunden. Nach drei Anfragen in Folge
ohne Antwort gilt das Gerät als nicht erreichbar (Ereignis, Benachrichtigung, Entität). Ein nicht
erreichbares Gerät wird alle 30 Sekunden erneut versucht; ein Gerät, das eine untätige Verbindung
geschlossen hat, wird mit der nächsten Anfrage wieder verbunden.

**Status**: erreichbar, Clients mit ihren Anfragen, Anfragen, beantwortet, Fehlerantworten,
Timeouts, Fehler, Warteschlange und Antwortzeit (Mittel und Maximum), der letzte Fehler; je
Unit-ID (jedes Gerät an einem RS485-Bus) Anfragen, Fehlerantworten, unbeantwortete Anfragen und
Antwortzeit. Nach 50 Anfragen gibt die Karte **Tipps** aus diesen Zahlen: ein kürzerer Timeout,
wenn das Gerät immer schnell antwortet (damit ein Ausfall früher auffällt), der Zwischenspeicher, wenn mindestens 10 % der Anfragen einen
Lesezugriff eines anderen Clients aus der Sekunde davor wiederholen (mit diesem Anteil), und was
eine lange Warteschlange oder viele Fehlerantworten bedeuten. Es sind Vorschläge, keine
Einstellungen: prüfe sie gegen die Dokumentation des Geräts.

**Details am letzten Fehler**: „Details“ zeigt bei einer fehlgeschlagenen Modbus-Anfrage Unit,
Funktion und Register, den Client, wie lange der Proxy gewartet hat, ob ein weiterer Versuch
geholfen hat, und die Anfragen davor (die App merkt sich die letzten 30 bis zum Neustart der
Verbindung). Bei Timeouts steht darunter, was zu tun ist:

- **Nichts zu tun** oder **Beobachten**, wenn nur wenige Anfragen betroffen waren; ohne
  Wiederholungen der Vorschlag, einen weiteren Versuch zu erlauben.
- **Vorübergehender Ausfall**, wenn drei oder mehr Anfragen nacheinander ohne Antwort blieben und
  das Gerät wieder antwortet. Solche Anfragen zählen nicht für die Vorschläge.
- **Eine Einstellung ändern**, wenn sonst mindestens 2 % der Anfragen betroffen sind (ab 50
  Anfragen): ein längerer Antwort-Timeout, eine Pause nach dem Verbinden oder zwischen Anfragen
  oder der Zwischenspeicher.
- **Etwas prüfen**: die Unit-ID oder Register, die noch nie geantwortet haben, eine Unit, die nicht
  mehr antwortet, oder die Prüfabfrage der App; ist das ganze Gerät nicht erreichbar, Strom,
  Netzwerk oder Kabel und Adresse.

Der Knopf neben einem Vorschlag trägt den Wert im Reiter **Einstellungen** ein, gespeichert wird
erst dort. Danach zählen die Vorschläge neu, und der Hinweis sagt, wie viele Anfragen seitdem ohne
Timeout blieben und ab wann das mehr als Zufall ist. Eine geänderte Pause zwischen Anfragen startet
die Verbindung neu: Zähler, letzter Fehler und Details beginnen dann leer.

**Läuft mit Hinweis**: Eine laufende Verbindung zeigt das statt „Läuft“, wenn ein bekanntes
1-Wire-Gerät fehlt oder bei Modbus seit dem letzten „Gesehen“ Fehlerantworten oder Timeouts dazugekommen
sind. Es zählt nicht als Problem; die Seite **Verbindungen** hat dafür den Filter **Hinweise**.

**Gesehen**: Ist ein Problem vorbei, etwa nach einem kurzen Ausfall des Geräts, markiert „Gesehen“
neben Timeouts, Fehlerantworten, Fehlern und abgewiesenen Schreibzugriffen diese als gesehen: sie
zählen wieder ab 0, mit „seit …“, und die Vorschläge zu Timeouts und der Tipp zu Fehlerantworten rechnen ab da
(erst nach 50 neuen Anfragen wieder); „ohne Antwort“ je Unit und je Client bleibt als Summe
stehen, ist aber erst wieder orange, wenn neue dazukommen. „Gesehen“ am letzten Fehler blendet ihn aus, bis ein
neuer kommt. Die Markierung hält die App, jeder Browser zeigt also dasselbe; sie gilt, bis die
Verbindung neu startet. Die Summen in der Statistik und die Karte **Fehlerantworten** behalten
alles. Ist das Gerät gerade nicht erreichbar, gibt es am letzten Fehler kein „Gesehen“, der
Fehler ist ja nicht vorbei. Die Zahl der Fehlerantworten und der Tipp dazu springen zur Karte
**Fehlerantworten** im Reiter **Register**, das Link-Symbol am letzten Fehler (wo es keine
Details gibt) zu den letzten Ereignissen im Reiter **Übersicht**.

Die Live-Ansicht und die Aufzeichnungen zeigen jede Anfrage und Antwort als Hex mit Unit, Funktion,
Register und Anzahl (z. B. `unit 1 · FC03 read holding registers · @40000 ×4`).

**Fehlerantworten**: die Karte listet, worauf das Gerät mit einer Ausnahme geantwortet hat, seit
die App läuft: Code und Name, Unit, Funktion, Register, wie oft, wann zuletzt und seit wann, und
welcher Client gefragt hat. Dieselbe Anfrage mit derselben Antwort zählt hoch, statt eine Zeile
anzuhängen (die 30 jüngsten Arten bleiben). So lässt sich ein harmloses `02 Adresse ungültig` –
ein Client fragt ein Register, das dieses Modell nicht hat – von `03 Wert ungültig` oder einem
Gerätefehler (`04` und höher) unterscheiden.

Werkzeuge auf der Seite einer Modbus-Verbindung (Lesen und Schreiben im Reiter **Register**,
Scan und Zugriffsprüfung im Reiter **Werkzeuge**):

- **Register lesen**: Unit, Funktion (Holding- oder Input-Register, Coils, Discrete Inputs),
  Adresse (ab 0, wie im Frame) und Anzahl; die Werte vorzeichenlos, vorzeichenbehaftet und als
  Hex. Die Anfrage wartet mit denen der Clients, bis sie dran ist, und nutzt den
  Zwischenspeicher nicht. **Werte deuten** liest die Register als 16-, 32- oder 64-Bit-Ganzzahlen,
  Gleitkommazahlen oder Text, mit Register- und Byte-Reihenfolge („swap“) und einem Faktor wie in
  der Modbus-Integration von Home Assistant, und liefert den passenden Sensor zum Kopieren in die
  `configuration.yaml`.
- **Register schreiben**: Funktion 5 oder 15 (Coils) oder 6 oder 16 (Register), Adresse und
  Wert(e), mehrere durch Kommas getrennt. Ein Dialog fragt vorher nach; danach wird der Wert
  zurückgelesen und verglichen. Jeder Schreibzugriff ist ein Ereignis im Protokoll. Das Werkzeug
  bleibt gesperrt, wenn der Schreibzugriff der Verbindung „Niemand“ ist.
- **Bus scannen**: welche Unit-IDs antworten (es liest Register 0, eine Fehlerantwort zählt auch
  als Antwort). Die gefundenen Units lassen sich in „Register lesen“ übernehmen. Danach wird jede
  gefundene Unit gefragt, wer sie ist: ihre Geräte-Identifikation (Funktion 43) und, bei
  Wechselrichtern und Zählern, das SunSpec-Common-Model an Register 40000, 0 oder 50000.
  Hersteller, Modell und Version werden angezeigt, dazu eine passende Integration, wo eine
  bekannt ist.

- **Zugriff prüfen**: IP-Adresse eines Clients, Unit, Funktion und Register; die Antwort sagt,
  ob er sich verbinden, lesen und schreiben darf und welche Regel entscheidet – die
  Bind-Adresse, die erlaubten Clients der Verbindung, **Wer darf sich verbinden**, der
  Schreibzugriff, die erlaubten Register oder eine Unit, die an eine andere Verbindung geht. Es
  wird nichts gesendet; ein Client auf diesem Rechner zählt als 127.0.0.1. Geprüft werden die
  gespeicherten Regeln, dieselben, die der Proxy anwendet.

Anfragen der Werkzeuge zählen nicht als die der Clients. Nur „Register schreiben“ ändert das
Gerät.

**Register als Entitäten**: Für ein Gerät ohne Integration kann die App Register selbst lesen
und als Sensoren über MQTT anbieten, ganz ohne YAML. Unter **Register lesen → Werte deuten**
den richtigen Typ, Swap und Faktor finden, dem Wert Name, Einheit und Geräteklasse geben und
**Als Entität anlegen** drücken. Die Liste steht unter **Register als Entitäten**, eine
Zeile je Entität (`Unit Funktion Adresse Typ Swap Faktor Einheit Klasse Name`, z. B.
`1 3 40083 int16 none 0.1 W power AC-Leistung`, `-` für keine Einheit oder Klasse), höchstens 50,
standardmäßig alle 30 Sekunden gelesen. Jedes Lesen geht der Reihe nach mit den Clients ans Gerät
und zählt nicht als deren Anfrage; bei einer Verbindung, die am RS485-Bus mithört, kommen die Werte
aus dem Gehörten, und es wird nichts gesendet. Solange das Gerät nicht erreichbar ist, sind die
Entitäten unbekannt. Eine Einheit, die nicht zur Geräteklasse passt, lehnt Home Assistant ab und
meldet das in seinem Log.

**Verwendung in Home Assistant**: die meisten Geräte haben eine eigene Integration (z. B.
SolarEdge Modbus). Sie unter **Einstellungen → Geräte & Dienste → Integration hinzufügen**
hinzufügen, die Netzwerkverbindung (Modbus TCP) wählen und Host und Port eintragen, die die
Detailseite zeigt (`127.0.0.1` und der Port der Verbindung, jeweils mit Kopier-Button). Die
Unit-ID (in manchen Integrationen Geräte-ID genannt) ist die des Geräts, meist 1. Nur wenn keine
Integration das Gerät unterstützt, einen Modbus-Hub in der `configuration.yaml` anlegen: die
Detailseite hat den Ausschnitt zum Kopieren (`type: tcp`, Host, Port); die Sensoren so ergänzen,
wie die Dokumentation der Modbus-Integration es beschreibt (`address` und `device_address`, die
Unit-ID).

Speichern startet nur Modbus-Verbindungen neu, deren Gerät oder Proxy-Einstellungen sich
geändert haben; ihre Clients verbinden sich neu. Name, Aufzeichnung und Benachrichtigungen ändern
sich ohne Neustart.

## EnOcean-Gateways

Eine EnOcean-Verbindung teilt ein EnOcean-Gateway (FAM-USB, FAM14, FGW14-USB, USB300/TCM310,
PioTek MGW-ETH, Symcon LAN …) mit mehreren Programmen: der
[Integration EnOcean Eltako](https://github.com/bertel2020/HA-Enocean-Eltako), der alten
Integration `eltako`, eo_man oder PCT14 über das Netz. Sie übernimmt alles, was die
[App EnOcean Proxy](https://github.com/bertel2020/HA-Enocean-Proxy) getan hat (ein Import der
Optionen dieser App wird nicht angeboten). Die App öffnet das Gateway selbst (nicht über ser2net)
und bietet es auf einem TCP-Port als rohe ESP2- oder ESP3-Frames an, wie ser2net es täte.

- Jedes Telegramm vom Gateway geht an jedes Programm. Telegramme, die ein Programm sendet, werden
  eingereiht und gehen einzeln und ganz ans Gateway, mit einer kurzen Pause (**Pause zwischen
  Sendungen**), sodass sich zwei Programme nie vermischen. Telegramme werden nicht an die anderen
  Programme gespiegelt.
- Die Antwort des Gateways auf einen Befehl (Base-ID, Einstellungen …) geht an das Programm, das
  gefragt hat; FAM14-Busverkehr (ESP2 ORG ≥ F0) geht an alle.
- Solange das Gateway weg ist, bleiben die Programme verbunden und ihre Telegramme werden
  verworfen; die App verbindet sich selbst neu (1, 2, 5, 10, 30 s).
- Ein Programm, das nicht mehr liest, wird getrennt, bevor sich seine Daten stauen (256 KiB).

**Vorlagen** setzen Protokoll, Modell, Baudrate und Art der Verbindung; alles bleibt änderbar:

| Vorlage | Protokoll | Modell | Verbindung |
|---|---|---|---|
| FAM-USB | ESP2 | `fam_usb` | USB, 9600 Baud |
| FAM14, FGW14-USB | ESP2 | `fam14`, `fgw14_usb` | USB, 57600 Baud |
| USB300 / TCM310 | ESP3 | `esp3` | USB, 57600 Baud |
| PioTek MGW-ETH | ESP3 | `mgw_eth` | TCP, Port 5100 (nur eine Sitzung: über diese App teilen) |
| Symcon LAN | ESP3 | `symcon_lan` | TCP, Port 5000 |

**Modell**: das Modell des Gateways geht mit der Erkennung an die Integration EnOcean Eltako
(Eltako FAM-USB, FGW14-USB oder FAM14, PioTek MGW-ETH, Symcon LAN oder ein anderes ESP2- oder
ESP3-Gateway). Die App kann es nicht selbst erkennen, da sie nur Bytes weiterreicht: die Vorlage
setzt es, und das Feld **Modell** unter „Gateway“ ändert es. Es muss zum Protokoll passen: ESP2
für `fam_usb`, `fgw14_usb`, `fam14` und `esp2`, ESP3 für `mgw_eth`, `symcon_lan` und `esp3`; das
Feld bietet nur die des gewählten Protokolls an. Leer geht die Erkennung ohne Modell. Gateways,
die vor Version 1.0.0 gespeichert wurden, bekommen das Modell ihrer Vorlage, wenn es passt.

**Wer sich verbinden darf**: neue Gateways folgen dieser Einstellung wie die anderen Arten,
sodass sich ein PC mit eo_man oder PCT14 im Heimnetz sofort verbinden kann. Um ein Gateway
einzuschränken, Adressen oder Netze unter **Erlaubte Clients** eintragen oder „Nur Home
Assistant und Apps“ drücken (`127.0.0.1, 172.30.32.0/23`). Home Assistant erreicht ein erkanntes
Gateway über den Hostnamen der App, also die LAN-Adresse des Hosts; es kommt deshalb von dieser
Adresse und nicht von 127.0.0.1. Eine Verbindung vom Host an seine eigene Adresse zählt trotzdem
als 127.0.0.1 (auch für den Status-Port und den Modbus-Proxy).

**Nachlieferung (Replay)**: die Integration EnOcean Eltako fragt nach jedem Verbinden danach
(`EOPX REPLAY TS`). Funktelegramme, die ankommen, während kein solches Programm verbunden ist,
z. B. während eines Neustarts von Home Assistant, werden aufbewahrt (standardmäßig 1000
Telegramme, 15 Minuten) und mit ihrer Empfangszeit übergeben. **Puffer auf Platte sichern**
bewahrt sie auch über einen Neustart dieser App hinweg auf (`/data/replay`).

**Erkennung und Status**: die App meldet ihre aktiven Gateways der Integration EnOcean Eltako mit
Name, Port, Protokoll und Modell, z. B. `{"name": "PioTek MGW-ETH", "port": 9100,
"protocol": "esp3", "model": "mgw_eth"}`; die Integration bietet jedes zur Einrichtung an, mit
eingeschalteter Nachlieferung. Ein Status zum Lesen (Port 9199, nur Home Assistant und die Apps)
versorgt die Gateway-Karten der Integration. Beides steht unter **Einstellungen → EnOcean**; dort
steht auch, wenn der Status-Port nicht geöffnet werden konnte. Zeigt die Integration „Proxy-Status
nicht erreichbar“, lässt er sich in der Terminal-App prüfen:
`curl http://<Hostname dieser App>:9199/api/status`. Aus dem LAN wird die Verbindung absichtlich
zurückgesetzt.

**Die Detailseite** zeigt in Klartext, was nicht stimmt (Gateway weg, Port belegt, Funkzeit,
Telegramme verworfen (auch wegen einer Sperre), Programme abgewiesen oder getrennt, kein Programm
verbunden), jedes Telegramm live mit Art und Absender (Suche, Richtung, ein Klick auf eine ID
zeigt nur diesen Absender, kopieren, in „Senden“ übernehmen), die Funkbelegung der letzten Stunde
gegenüber dem 1-%-Limit (eine Benachrichtigung bei 80 %), Zähler und den Nachlieferungspuffer,
und die Base-ID, sobald das Gateway sie genannt hat. Die Sender stehen im Reiter **Sender**, die
anderen Werkzeuge im Reiter **Werkzeuge**:

- **Sender** (ein eigener Reiter): jede seit dem Start gehörte Sender-ID mit ihrer Art (RPS, 1BS,
  4BS, VLD), wie viele Telegramme, wann zuletzt, über wie viele Repeater und, bei einem
  ESP3-Gateway, der Empfang in dBm (über −75 gut, unter −88 schwach); mit Ersatz-Gateway auch,
  welches Gateway sie gehört hat. „Neu“ markiert Sender, die erst mehr als 5 Minuten nach dem
  Start zu hören waren, sodass sich die ID eines neuen Tasters durch einmaliges Drücken findet;
  „eigen“ markiert den Base-ID-Bereich des Gateways.
  Mit **Namen bearbeiten** bekommt jeder Sender einen Namen, für alle Gateways, gemeinsam in
  einem Schritt gespeichert; **Als CSV herunterladen** gibt die Liste als Datei. Die Diagnose lässt
  die Namen weg.
- **Gateway-Test**: liest die Base-ID zehnmal; nichts geht über Funk.
- **Base-ID ändern**: setzt die Base-ID des Gateways (FF-80-00-00 bis FF-FF-FF-80, letztes Byte
  00 oder 80). Das Gateway speichert sie im Flash und erlaubt nur wenige Änderungen (10 bei
  TCM-300-Modulen wie dem USB300); ESP3-Gateways melden, wie viele übrig sind, angezeigt neben
  der Base-ID. Eingelernte Aktoren kennen die alte ID und müssen neu eingelernt werden.
- **Telegramm senden**: ein ganzes Telegramm als Hex, beim Tippen geprüft (Sync, Länge,
  ESP2-Prüfsumme, ESP3-CRCs), mit einem Button, der die Prüfsumme ergänzt oder korrigiert; die
  Antwort wird angezeigt.
- **Telegramme aufzeichnen (PCT14)**: eine einzelne Aufzeichnung jedes Telegramms in beide
  Richtungen als JSON-Zeilen (Zeit, Gateway, Richtung, Art, Programm, Hex) in den
  Aufzeichnungsordner, höchstens 50 MB; aufgelistet, heruntergeladen und gelöscht unter
  **Aufzeichnungen** und im Reiter **Live und Aufzeichnung**. Auf Wunsch darf währenddessen nur ein Programm senden, z. B. PCT14 beim Auslesen
  eines FAM14: die Telegramme der anderen Programme (auch Home Assistant) werden verworfen und
  danach nicht nachgesendet, die eigenen Werkzeuge der App senden währenddessen nicht.
  Auch die Prüfung für das Ersatz-Gateway ruht dann, und die Telegramme dieses Programms gehen
  nur an dieses Gateway, nie über das Ersatz-Gateway.

### Ersatz-Gateway

Ein zweites Gateway kann einspringen, wenn eines ausfällt. Beide müssen **dieselbe Base-ID**
melden: die Aktoren sind auf die Sender-IDs des ersten Gateways eingelernt (Base-ID + 0 … 127),
und nur ein Gateway mit dieser Base-ID sendet von ihnen. Die App setzt dafür keine Base-ID; sie
liest beide und vergleicht sie. Beide Gateways sprechen dasselbe Protokoll.

1. Das zweite Gateway als normale EnOcean-Verbindung einrichten und dort prüfen (Gateway-Test,
   Base-ID, Live-Telegramme).
2. Im Formular des ersten Gateways unter **Ersatz-Gateway** bei „Bei Ausfall übernimmt“ auswählen.
   Die App zeigt, ob die Base-IDs übereinstimmen, und fragt vor dem Speichern nach, weil das
   zweite Gateway seine Rolle wechselt.

Solange eine Verbindung Ersatz eines anderen Gateways ist, ist ihr Port geschlossen (verbundene
Clients werden getrennt), sie wird der Integration EnOcean Eltako nicht angeboten und ihre eigene
Nachlieferung ruht. Sie bleibt verbunden und liest jede Minute ihre Base-ID; ihre Seite,
Live-Telegramme, Gateway-Test und Funkzeit bleiben. Wird wieder „Kein Ersatz“ gewählt, ist sie
ein normales Gateway mit eigenem Port.

**Umschalten**: das erste Gateway liest alle 10 s seine Base-ID. Ist seine Verbindung weg oder
bleiben drei Lesezugriffe in Folge unbeantwortet („weg oder stumm“; „nur weg“ wartet, bis die
Verbindung abbricht), laufen seine Programme über das Ersatz-Gateway weiter: sie bleiben mit
demselben Port verbunden, ihre Telegramme sendet das Ersatz-Gateway, dessen Antworten und Funktelegramme kommen
zu ihnen zurück. Befehle, die in diesem Moment unbeantwortet sind, werden nicht wiederholt (das
Ereignis sagt, wie viele); das entscheidet die Integration. Das Ersatz-Gateway wird nur genutzt,
wenn es verbunden ist, zuletzt geantwortet hat und dieselbe Base-ID meldet; die App merkt sich
die Base-ID des ersten Gateways, sodass das auch geprüft wird, während es weg ist. Zurück zum
ersten Gateway: automatisch, sobald es 60 s stabil gelaufen ist und beim Ersatz nichts wartet,
oder nur von Hand. Hast du selbst auf den Ersatz geschaltet, geht es nur von Hand zurück. Fällt der
Ersatz aus, geht es sofort zurück zum ersten Gateway, auch wenn es noch nicht läuft; kommt der
Ersatz wieder, springt er erneut ein. Die drei Zeiten (prüfen alle 10 s, 3 Fehlversuche, 60 s
stabil) stellst du je Gateway im Formular unter **Ersatz-Gateway → Ändern** ein. Die Karte
**Gateways** auf der Seite des ersten Gateways zeigt beide, welches
in Benutzung ist, und schaltet von Hand um.

**Beide Gateways hören** (optional): die Programme bekommen die Funktelegramme beider Gateways,
für mehr Reichweite. Ein Telegramm, das das andere Gateway innerhalb von 200 ms gebracht hat,
wird verworfen (verglichen ohne Signalstärke und Repeater-Zahl), ebenso, was das ruhende Gateway
von den eigenen Sender-IDs hört: das ist das eigene Senden des anderen Gateways. Die Karte zeigt,
was zuerst über welches Gateway kam.

**Gateway tauschen** (das erste Gateway ist dauerhaft kaputt): auf der Karte
**Gateways**. Die Verbindung des ersten Gateways bleibt mit Port, erlaubten Clients,
Nachlieferung, Erkennung und Historie erhalten; nur die Hardware (Vorlage, Modell, Art der
Verbindung, Gerät oder Host und Port, Baudrate) wird zwischen den beiden Verbindungen getauscht.
Die Programme bleiben dabei verbunden, die Integration merkt nichts, und die Nachlieferung
überbrückt die kurze Lücke. Die alte Hardware wird danach ausgeschaltet (Standard), als Ersatz
behalten oder ihre Verbindung gelöscht. Beschreiben die Namen das Gateway, tauscht **Namen
mittauschen** sie mit. Die Konfig-Historie kann das rückgängig machen.

## 1-Wire-Busse

Eine 1-Wire-Verbindung teilt einen owserver (OWFS) und zeigt, was auf dem Bus passiert. Die
1-Wire-Integration von Home Assistant, owhttpd, Skripte mit pyownet und andere Systeme verbinden
sich mit dem Port der App statt mit dem owserver, mit demselben Protokoll. Vorgegeben ist Port
4304, der übliche Port des owserver, ein Programm braucht dann nur die neue Adresse.

### Quelle

- **owserver im Netz**: ein owserver auf einem anderen Rechner oder einer VM, etwa der, an dem
  heute der USB-Adapter hängt. Es geht jeder Adapter, den dieser owserver kann.
- **USB-Adapter an diesem Rechner**: ein DS9490R oder DS1490F (USB-ID 04fa:2490), der am Rechner
  von Home Assistant steckt oder in dessen VM durchgereicht ist. Die App startet dafür ihren
  eigenen owserver (siehe [Der eigene owserver der App](#der-eigene-owserver-der-app)). Das
  Formular sagt, ob es den Adapter findet; ihn kann nur eine Verbindung zugleich nutzen (eine
  abgeschaltete zweite darf als Ersatz bleiben).
- **LINK-Master im Netz**: ein LINK oder Link45 von iButtonLink (seriell) hinter einer
  seriellen Brücke wie einem Lantronix XPort, mit deren Adresse und Port (oft 10001). Auch dafür
  startet die App ihren eigenen owserver (siehe [Ein LINK-Master hinter einer seriellen
  Brücke](#ein-link-master-hinter-einer-seriellen-brücke)).

Jede Anfrage geht unverändert an den owserver, sein Cache, dauerhafte Verbindungen und alle
Nachrichtenarten funktionieren also wie bisher. Unterwegs zählt die App Anfragen und Fehler, misst
die Antwortzeit und zeigt jede Anfrage mit ihrem Pfad in den Live-Daten und in der Aufzeichnung (ein
Lesezugriff mit dem gelesenen Wert). Alle 30 Sekunden liest sie die Geräteliste vom owserver: Das
ist die Prüfung, ob er erreichbar ist. Antwortet der owserver nicht, steht die Verbindung auf
**nicht erreichbar**, und die App benachrichtigt dich, wenn **Benachrichtigen, wenn das Gerät
fehlt oder nicht antwortet** an ist.

### Geräte am Bus

Die Karte **Geräte am Bus** listet jedes Gerät, das der owserver nennt:

- **Name**: ein eigener, über **Namen bearbeiten**; Ereignisse und Benachrichtigungen nennen ihn.
- **Chip**: wie der owserver ihn nennt (einmal je Gerät gefragt), bis dahin der übliche Chip
  seiner Familie, markiert mit „(üblich)“. Familie 81 ist der ID-Chip im USB-Adapter.
- **Letzter Wert**: der, den deine Programme zuletzt gelesen haben; die App liest selbst keine
  Werte, der Bus hat also nichts zusätzlich zu tun. **+N Werte** zeigt alle anderen, die vom
  Gerät gelesen wurden, etwa die Ausgänge eines DS2408 oder Feuchte und Spannung eines DS2438.
- **Zustand**: was der App aufgefallen ist (unten).

Die App merkt sich die Geräte, auch über Neustarts. Eines, das zweimal hintereinander in der
Geräteliste fehlt (etwa eine Minute), steht auf **fehlt seit**, und die App benachrichtigt dich
mit seinem Namen, wenn **Benachrichtigen, wenn das Gerät fehlt oder nicht antwortet** an ist; ein
absichtlich entferntes nimmst du mit **Vergessen** heraus. Ein später dazugekommenes Gerät ist
einen Tag lang als **neu** markiert. iButtons in der Lesemulde eines DS1490F (Familien 01, 02,
04, 06, 08, 0A, 0C) kommen und gehen: Sie gelten nie als fehlend, die Liste sagt, wann einer
zuletzt aufgelegt war.

**Bus jetzt absuchen** sucht sofort auf dem Bus, statt die zwischengespeicherte Liste des owserver
zu nehmen, praktisch beim Verkabeln. Die Suche zählt nicht für „fehlt“.

### Fehler am Bus

- **85 °C**: der Wert eines DS18x20, dessen Wandlung nicht fertig wurde, meist parasitäre
  Versorgung, ein langer Bus oder ein Wackelkontakt. Gezählt, mit dem Zeitpunkt des letzten.
- **Parasitär versorgt**: Bei jedem Temperatursensor fragt die App den owserver einmal, ob er eine
  eigene Ader für VDD hat. Parasitäre Versorgung ist die übliche Ursache für 85 °C; der Hinweis
  sagt das.
- **Wert bewegt sich nicht**: dieselbe Temperatur 2 Stunden und 20 Abfragen lang (auch beim
  DS2438): ein zu lang eingestellter Cache oder ein hängender Sensor. Ein Sensor, der arbeitet,
  bewegt sich ab und zu um 1/16 °C.
- **Ausreißer**: eine einzelne Temperatur mehr als 10 °C daneben, die beim nächsten Lesen wieder
  zurück ist, etwa 127,94 °C: ein auf einer langen oder gestörten Leitung verfälschter
  Lesezugriff. Ab und zu ist harmlos, häufig deutet es auf den Bus.
- **Busfehler**: Die owserver-Karte zeigt die CRC- und Busfehler des owserver seit seinem Start,
  mit einem Hinweis, wenn sie steigen, dazu Name und Version des Adapters und die Version des
  owserver, wie der owserver sie meldet.
- **Fehler und Abgewiesene**: Fehler, abgewiesene Schreibzugriffe und abgewiesene Verbindungen
  zählt die App selbst. „Gesehen“ lässt sie wieder ab 0 zählen, „Gesehen“ am letzten Fehler
  blendet ihn bis zum nächsten aus; wie bei Modbus beschrieben.

85 °C und Ausreißer sind auch Ereignisse, höchstens einmal pro Stunde und Gerät.

### Clients und Schreibzugriff

Die meisten owserver-Programme öffnen für jede Anfrage eine neue Verbindung. Ein Client ist
deshalb ein Rechner, keine Verbindung: Er gilt ab seiner ersten Anfrage als verbunden, bis er
5 Minuten lang nichts gefragt hat, und **Rechner höchstens** begrenzt die Rechner. Eine
Verbindung, die innerhalb von 30 Sekunden keine Anfrage schickt, schließt die App. Schickt ein
Programm etwas, das keine vollständige owserver-Anfrage ist (etwa ein anderes Protokoll, oder es
schließt mitten in der Anfrage), steht in den Ereignissen „Keine owserver-Anfrage“ mit dem Rechner,
dem Grund und den ersten empfangenen Bytes; ein Programm, das so nie zum Client wird, findest du
damit. Ein reiner Port-Check (verbinden, nichts senden) bleibt still.

**Schreibzugriff**: owserver hat keine Anmeldung, wer ihn erreicht, darf Ausgänge schalten
(DS2408, DS2413) oder Einstellungen ändern. **Alle Clients** lässt es so. **Nur diese** lässt die
angegebenen Adressen schreiben, **Niemand** macht den Bus nur lesbar. Ein abgewiesener
Schreibversuch bekommt von der App den Fehler EACCES und erreicht den Bus nie; die Ereignisse
nennen Client und Pfad. Die Karte **Schreibzugriffe** listet die letzten 100 seit dem Start mit
Client, Gerät, Wert und Ergebnis, auch die abgewiesenen.

### HTTP-Port (owhttpd)

Manche Programme lesen den Bus nicht über das owserver-Protokoll, sondern über HTTP vom owhttpd aus
OWFS, üblich auf Port 2121 (etwa 1-Wire-Module für IP-Symcon). Für sie gibt es in der Verbindung
den **HTTP-Port (owhttpd)**; 0 heißt keiner. Die App startet dann owhttpd selbst und reicht die
Anfragen an ihn weiter; owhttpd fragt über die App, so wie jedes andere Programm. Am HTTP-Port gelten
dieselben **Erlaubten Clients**, **Rechner höchstens** und gesperrten Rechner wie am owserver-Port,
und das Programm erscheint mit seiner eigenen Adresse unter den Clients. Die gelesenen Werte, 85 °C
und die anderen Hinweise unter **Geräte am Bus** kommen genauso an.

Schreiben über HTTP geht nur mit **Schreibzugriff: Alle Clients**. Bei **Nur diese** und
**Niemand** läuft owhttpd nur lesend, weil die App hinter owhttpd nicht mehr sieht, welcher Rechner
schreibt. Die owserver-Karte zeigt, ob owhttpd läuft, und **Adressen** nennt die HTTP-Adresse.

### Umzug von einem owserver auf einem anderen Rechner

1. Eine 1-Wire-Verbindung mit der Adresse dieses owserver als Quelle anlegen.
2. Die Programme eins nach dem anderen auf die App umstellen: In Home Assistant die
   1-Wire-Integration mit dem Host von Home Assistant und dem Port der Verbindung einrichten. Jedes
   kann zur alten Adresse zurück, bis alle laufen.
3. Den USB-Adapter zu Home Assistant umziehen: In Proxmox den Adapter (USB-ID 04fa:2490) statt an
   die alte VM an die VM von Home Assistant durchreichen und die Quelle der Verbindung auf
   **USB-Adapter an diesem Rechner** stellen. Die Programme behalten Adresse und Port.
4. Den owserver auf dem alten Rechner abschalten.

### Der eigene owserver der App

Mit der Quelle **USB-Adapter an diesem Rechner** startet die App owserver selbst, nur auf
127.0.0.1; die Programme erreichen den Bus wie bisher über den Port der Verbindung. owserver
übernimmt den Adapter selbst vom Kernel-Treiber ds2490.

Der DS2490 in diesen Adaptern bleibt bekanntlich nach einer Weile stehen. Bleibt die Geräteliste
zweimal hintereinander ohne Antwort (etwa eine Minute), startet die App owserver neu; nach zwei
solchen Neustarts ohne Antwort setzt sie den Adapter per USB-Reset zurück, als würde er ab- und
angesteckt, höchstens einmal in 10 Minuten. **USB-Reset** auf der Seite der Verbindung und der
Knopf in Home Assistant machen das von Hand; die Clients und was die App über den Bus weiß,
bleiben. Die owserver-Karte zeigt, ob owserver läuft, seine Neustarts und Resets und seine
letzten Meldungen.

Unter **Quelle** legt **Messwerte zwischenspeichern** fest, wie lange der eigene owserver einen
Wert aus seinem Zwischenspeicher beantwortet, statt den Bus zu fragen (Standard 15 s;
ausgeschaltet geht jeder Lesezugriff an den Bus). Lesen mehrere Programme dieselben Sensoren, spart ein Wert um ihre Abfragezeit Buszeit;
Lesen über `/uncached/` geht immer an den Bus.

### Ein LINK-Master hinter einer seriellen Brücke

Mit der Quelle **LINK-Master im Netz** verbindet sich die App selbst mit der seriellen Brücke und
gibt ihrem eigenen owserver eine virtuelle serielle Schnittstelle; owserver spricht darüber mit
dem Master, als steckte er direkt. Die Brücke bekommt die Bytes des Masters unverändert. (Der
Netzwerk-LINK von owserver selbst spräche Telnet mit der Brücke, und eine Brücke im reinen
TCP-Modus reicht das als Datenmüll an den Master weiter.) Einstellungen an der Brücke:

- reines TCP (TCP-Server, kein Telnet/RFC 2217), der Port aus der Verbindung (XPort: oft 10001)
- 9600 Baud, 8N1, ohne Flusskontrolle, wie der LINK es erwartet
- nur ein Client: die App hält die Verbindung die ganze Zeit. Programme, die bisher direkt mit
  der Brücke gesprochen haben (etwa IP-Symcon), lesen den Bus stattdessen über die App: über den
  owserver-Port der Verbindung oder über den **HTTP-Port (owhttpd)**.

**Protokoll zum Master** legt fest, wie owserver mit ihm spricht: **LINK** mit den ASCII-Befehlen
von iButtonLink (`owserver --link`), **DS2480B** mit dem binären Protokoll eines DS2480B/DS9097U
(`owserver -d`). Der LINK und Link45 verstehen beides; IP-Symcon spricht sie als DS2480B an.
Antwortet der Master mit LINK nicht, DS2480B probieren. DS2480B ist auch die Einstellung für
einen DS2480B oder DS9097U hinter einer seriellen Brücke. Vor dem Start von owserver schickt die
App dem Master mit DS2480B statt des Carriage Return ein 0xE3; das holt einen DS2480B aus dem
Datenmodus zurück in den Befehlsmodus.

owserver startet erst, wenn die Brücke verbunden ist, und jedes Mal neu, wenn sie wieder da
ist. Vor jedem Start schickt die App dem Master ein Carriage Return; das beendet einen Byte-Modus
oder einen halben Befehl, den ein anderes Programm hinterlassen hat. Das BREAK, das owserver
selbst dafür sendet, kommt über eine Brücke im reinen TCP-Modus nicht an.

Die owserver-Karte zeigt, ob die **serielle Brücke** verbunden ist, und wenn nicht, warum,
dazu die an den Master gesendeten und von ihm empfangenen Bytes. Sendet die App, aber es kommt
nichts zurück, sagt die Karte das: Dann die Einstellungen der Brücke oben prüfen und ob der
Master steckt. Kommt jedes Byte unverändert zurück, sagt die Karte, dass die Brücke nur ein Echo
liefert: Meist hängt der Master in einem Modus, der alles auf den Bus durchreicht, und nur
einmal stromlos machen holt ihn heraus; sonst steht die serielle Schnittstelle des XPort auf
RS485 (2-Draht) statt RS232 und hört sich selbst. Antwortet der Bus nicht mehr, startet die App owserver neu wie bei USB; einen
USB-Reset gibt es hier nicht.

## Netzwerkgeräte (TCP, HTTP)

Zum Nachsehen, was mit einem Gerät im Netzwerk gesprochen wird: Die App nimmt die Verbindungen
an und reicht sie unverändert an das Gerät weiter. Anlegen unter **Verbindung hinzufügen →
Netzwerkgerät** mit Adresse und Port des Geräts und einem freien Port der App. Trage dann im
Programm (zum Beispiel in der Integration) die Adresse von Home Assistant und diesen Port statt
der des Geräts ein.

- Mit **HTTP** (Vorgabe) zeigt die Aufzeichnung je Anfrage Methode und Adresse und je Antwort
  Status, Dauer und Größe, darunter Header und Body als Text. Mit **Nur Bytes** geht jedes
  andere TCP-Protokoll. **HTTPS** wird durchgereicht, bleibt aber unlesbar, außer **Gerät
  spricht HTTPS** ist an (siehe unten).
- **Passwörter und Tokens** zeigt die App als Sternchen: in den Headern Authorization, Cookie
  und solchen mit Token, API-Key, Secret oder Auth im Namen sowie unter den üblichen Namen
  (`password`, `pwd`, `pass`, `token`, `apikey`, Sitzungs-IDs und ähnliche) in Adresse, Formular,
  JSON und XML; außerdem Benutzer und Passwort vor dem
  Host einer Adresse und lange Schlüssel nach `/api/`. Ein Geheimnis unter einem anderen
  Namen oder in gepacktem Inhalt erkennt sie nicht. **In der Aufzeichnungsdatei und im pcap-Export stehen sie im Klartext:** Gib solche
  Dateien nicht ungeprüft weiter.
- **Aufzeichnung bei Fehlern** startet, wenn das Gerät nicht erreichbar ist, die Verbindung abbricht,
  mit HTTP auch, wenn eine Antwort ausbleibt oder mit 5xx kommt.
- Hat eine Seite alles gesendet und kommen 60 Sekunden lang keine Bytes mehr, beendet die App
  die Verbindung. Spricht das Gerät HTTPS, hat es geantwortet und das Programm seine
  Verbindung geschlossen, gibt die App die zum Gerät schon nach 5 Sekunden frei. Mit
  **Nur eine Verbindung** endet die Verbindung, sobald eine Seite schließt.
- Kommt mehr, als die Aufzeichnung aufnimmt (etwa bei einem großen Download), wird alles
  weitergereicht; Live-Ansicht und Aufzeichnung vermerken, wie viel dort fehlt.
- Ob das Gerät erreichbar ist, weiß die App erst, wenn ein Programm sich verbindet: Sie fragt
  selbst nicht an. Ein Gerät, das nachts abschaltet, meldet sich deshalb täglich als nicht
  erreichbar.
- Der `Host`-Header einer Anfrage nennt die App statt des Geräts, und eine Weiterleitung des
  Geräts auf seine eigene Adresse führt an der App vorbei.

### HTTPS

Mit zwei Schaltern einer Verbindung nimmt die App an der Verschlüsselung teil, damit der
Aufzeichnung lesbar ist:

| Schalter | Programm zur App | App zum Gerät | Für |
|---|---|---|---|
| keiner | durchgereicht | durchgereicht | nur Bytes ansehen; HTTPS bleibt unlesbar |
| **Gerät spricht HTTPS** | unverschlüsselt | HTTPS | Programme, die `http://` können |
| dazu **Programm verbindet sich mit HTTPS** | HTTPS | HTTPS | Programme, die nur HTTPS können |

Beim Einschalten von **Gerät spricht HTTPS** wird aus Port 80 des Geräts 443; prüfe den Port,
falls dein Gerät einen anderen benutzt.

**Zertifikat des Geräts.** Es wird geprüft, bevor etwas von einem Programm an das Gerät geht.

- **Merken** (Vorgabe): Die App speichert den Fingerabdruck beim ersten Kontakt. Stelle diese
  erste Verbindung in einem Netz her, dem du vertraust. Ablauf und Name des Zertifikats spielen
  hier keine Rolle.
- **Prüfen:** Aussteller (die dem System der App bekannten Zertifizierungsstellen), Name (die für
  das Gerät eingetragene Adresse) und Ablauf müssen stimmen. Ein selbst signiertes Zertifikat
  wird abgelehnt.
- **Nicht prüfen:** Jedes Zertifikat wird angenommen, ein anderer Rechner könnte sich also
  unbemerkt als das Gerät ausgeben.

**Ein geändertes Zertifikat** (nur bei **Merken**), etwa nach einem Firmware-Update oder einer
Erneuerung durch das Gerät: Die App lehnt die Verbindung ab, meldet ein Ereignis und führt die
Verbindung unter **Braucht Aufmerksamkeit**. Wenn du weißt, warum es sich geändert hat, wähle
dort oder auf der Seite der Verbindung **Neues Zertifikat übernehmen**; angezeigt werden alter
und neuer Fingerabdruck und das Ablaufdatum. Der Knopf erscheint, sobald ein Programm versucht
hat, sich zu verbinden. Änderst du Adresse oder Port des Geräts, wird das gemerkte Zertifikat
verworfen und das nächste wie beim ersten Kontakt gespeichert.

**Beschädigte Datei der gemerkten Zertifikate.** Ist die Datei beschädigt, fängt die App nicht
stillschweigend neu an: Verbindungen mit **Merken** werden abgelehnt, bis du ein Zertifikat
übernimmst. Das Übernehmen ersetzt die Datei und vergisst damit die Zertifikate der anderen
Verbindungen, die dann erneut fragen; eine, bei der **Gerät spricht HTTPS** aus ist, fragt, sobald
du es einschaltest. Eine Verbindung, die ihr Gerät seit ihrem letzten Start erreicht hat, kennt ihr
Zertifikat noch und fragt nur, wenn es abweicht.

**Zertifikat der App** (nur bei **Programm verbindet sich mit HTTPS**):

- **Selbst erzeugt** (Vorgabe): ein selbst signiertes Zertifikat für alle Verbindungen,
  10 Jahre gültig, für `homeassistant.local`, `127.0.0.1`, `172.30.32.1` und die LAN-Adresse von
  Home Assistant. Unter einem davon müssen die Programme die App erreichen.
- **Aus /ssl:** Zertifikat und Schlüssel von Home Assistant (Vorgabe `fullchain.pem` und
  `privkey.pem`; ein Schlüssel mit Passwort geht nicht). Trage nur Namen von Dateien ein, die direkt
  in `/ssl` liegen; Unterordner gehen nicht. Die Programme müssen die App unter einem Namen aus
  diesem Zertifikat erreichen. Erneuerte Dateien werden ohne Neustart benutzt. Ohne brauchbare
  Dateien lauscht die Verbindung nicht und sagt warum; werden sie im laufenden Betrieb unbrauchbar,
  bleibt das benutzte Zertifikat.

**Dem Zertifikat der App vertrauen.** Wähle auf der **Übersicht** der Verbindung in der Karte
**Zertifikate** **Herunterladen** (`device-proxy.crt`, das Zertifikat ohne Schlüssel). Vergleiche
den Fingerabdruck mit dem in der Karte. Importiere es möglichst nur in das eine Programm, das es
braucht: in dessen eigener Einstellung für eine Zertifikats- oder CA-Datei. Nur wenn es keine hat,
importiere es als vertrauenswürdige Zertifizierungsstelle in den Zertifikatsspeicher des Browsers
oder Rechners, auf dem es läuft; dann vertraut ihm alles, was diesen Speicher benutzt. Ein Programm,
das nichts davon bietet, kann sich nur verbinden, wenn sich seine Zertifikatsprüfung abschalten
lässt. Ändert sich die LAN-Adresse von Home Assistant, sagt die Karte das und bietet **Neu
erzeugen** an; danach muss jedes Programm das neue Zertifikat importieren. Von selbst wird es nie
neu erzeugt. Zertifikat und Schlüssel sind Teil der Sicherungen von Home Assistant, damit Programme
der App nach dem Zurückspielen weiter vertrauen.

**Was der Schlüssel kann.** Wer den Schlüssel hat, etwa aus einer Sicherung, kann sich gegenüber
jedem Programm, das dem Zertifikat vertraut, als die App ausgeben und mitlesen und ändern, was es
sendet. Mit dem Schlüssel lassen sich auch weitere Zertifikate ausstellen, aber nur für die Namen
und Adressen, für die das Zertifikat der App gilt: `homeassistant.local` (und Namen darunter),
`127.0.0.1`, `172.30.32.1` und die LAN-Adresse. Für andere Websites taugt er nicht; Programme, die
Zertifikate prüfen, lehnen solche ab. `127.0.0.1` ist dabei der eigene Rechner des Programms, wo
immer es läuft. Bewahre Sicherungen sicher auf, und kommt eine in falsche Hände, entferne das
Zertifikat aus allen Programmen.

Die Adresse zum Kopieren beginnt mit `https://`, wenn sich die Programme mit HTTPS verbinden.
Ein Programm, das das Zertifikat ablehnt oder an so einem Port unverschlüsseltes HTTP spricht,
steht als Warnung da, höchstens einmal je Minute und Rechner.

**Grenzen**

- Die Aufzeichnung zeigt HTTPS im Klartext, Passwörter eingeschlossen, genau wie bei HTTP (siehe
  oben).
- Ohne **Programm verbindet sich mit HTTPS** läuft zwischen Programm und App alles
  unverschlüsselt. Als `Secure` markierte Cookies schickt ein Programm über HTTP nicht zurück,
  eine Anmeldung kann dann scheitern.
- Geräte, die ein Client-Zertifikat verlangen, gehen nicht.
- Die App spricht HTTP/1.1, nicht HTTP/2.
- Bei **Programm verbindet sich mit HTTPS** verliert ein Programm, das nur seine Senderichtung
  schließt und dann auf die Antwort wartet, diese Antwort: Eine verschlüsselte Verbindung kann
  nicht in nur einer Richtung enden.

### Zigbee-Koordinator im Netzwerk

Für Koordinatoren, die im Netzwerk hängen (LAN oder WLAN), etwa von SMLIGHT:

1. **Verbindung hinzufügen → Netzwerkgerät**, **Vorlage** **Zigbee-Koordinator** wählen und die
   Adresse des Koordinators eintragen. Die Vorlage setzt Port 6638 beim Gerät, einen freien Port
   der App ab 6638, **Nur Bytes**, unter **Erlaubte Clients** nur Home Assistant und die Apps und
   schaltet **Nur eine Verbindung** ein.
2. Trage in deinem Zigbee-Programm die Adresse von Home Assistant und den Port der App ein: in
   ZHA `socket://host:port`, in Zigbee2MQTT `tcp://host:port`. Nimm nicht die Adresse des
   Koordinators, sonst kann die App ihn nicht schützen. Läuft Zigbee2MQTT auf einem anderen
   Rechner, ergänze dessen Adresse unter **Erlaubte Clients**.

Ein Koordinator wird immer nur von einem Programm gesteuert. Den Schalter **Nur eine Verbindung**
gibt es bei jedem Netzwerkgerät unter **Zugriff → Zugriff im Netz**:

- Es gibt nur eine Verbindung zur selben Zeit, egal von welchem Rechner. **Max. Clients** gilt
  dann nicht.
- Eine zweite wartet bis zu 3 Sekunden auf den Platz. So kommt ein neu gestartetes Programm
  durch. Sonst wird sie abgewiesen und als Ereignis gemeldet. Die laufende Verbindung bleibt.
- Sobald eine Seite schließt, ist der Platz frei.
- Verschwindet ein Programm, ohne sich abzumelden (etwa bei Stromausfall), wird der Platz nach
  etwa 90 Sekunden frei.
- Wenn du den Schalter umlegst, startet die Verbindung neu.

Eine Aufzeichnung zeigt die rohen Bytes, nicht das entschlüsselte Zigbee. Firmware-Version,
Temperatur und Ähnliches liefert die SMLIGHT-Integration von Home Assistant, nicht diese App.

## Wartung: ein Rechner allein

Auf der Seite einer Verbindung lässt **Wartung** einen Rechner (seine IP-Adresse; die Hosts der
verbundenen Clients werden angeboten) die Verbindung 15 Minuten bis 4 Stunden allein nutzen,
z. B. für das Service-Programm des Herstellers, PCT14 oder ein Firmware-Update über RFC2217. Alle
anderen Clients, auch Home Assistant, werden währenddessen getrennt und abgewiesen; ein Balken
auf der Seite sagt, wie lange es noch dauert, und beendet es vorzeitig. Ist die Zeit um, und
spätestens bei einem Neustart der App, darf sich jeder erlaubte Client wieder verbinden. Bei den
Verbindungen von ser2net verbinden sich die Clients einmal am Anfang und einmal am Ende neu; ist
der Wartungs-Rechner beim Ablauf noch verbunden, wartet die Wartung, bis er geht (höchstens eine
Stunde länger), damit ein längeres Firmware-Update nicht abbricht. Mit **Gerät offen halten**
wird das Gerät während einer Wartung nicht offen gehalten.

## Neu starten und USB-Reset

Hängt ein Gerät, startet **Neu starten** auf der Seite einer Verbindung sie neu: Das Gerät wird
geschlossen und wieder geöffnet (bei Modbus, EnOcean und 1-Wire der Proxy), alle Clients werden getrennt
und verbinden sich wieder. Bei einem USB-Adapter dieses Rechners setzt **USB-Reset** den Adapter
zusätzlich zurück, als würde er ab- und wieder angesteckt, nur ohne den Strom zu unterbrechen.
Das hilft oft, wenn der Chip des Adapters hängt (FTDI, CP210x, CH340). Eine aufgehängte Firmware
im Gerät selbst braucht manchmal trotzdem einen Neustart ohne Strom, z. B. über eine schaltbare
Steckdose am USB-Hub. Nach dem Reset kann der Adapter eine andere tty-Nummer bekommen; mit dem
Pfad unter `/dev/serial/by-id` findet die Verbindung ihn wieder. Bei einem 1-Wire-Bus an einem
USB-Adapter dieses Rechners setzt **USB-Reset** den Adapter zurück, ohne die Verbindung neu zu
starten (siehe [Der eigene owserver der App](#der-eigene-owserver-der-app)).

Automatisch: Im Formular einer seriellen Verbindung legt **Dann** fest, was nach den Minuten
ohne Daten („Warnen bei keinen Daten seit“) geschieht: nur warnen, die Verbindung neu starten
oder USB-Reset und neu starten. Gezählt wird nur, solange das Gerät offen ist (ein Client
verbunden oder **Gerät offen halten**). Kommen auch nach drei Neustarts in Folge keine Daten,
bleibt es bei der Warnung, bis wieder Daten kommen. Jeder Neustart steht in der Historie.

**Stromzyklus**: Reichen Neustart und USB-Reset nicht, kann ein Schalter in Home Assistant den
Strom trennen, z. B. eine schaltbare Steckdose am USB-Hub. Er wird unter **Stromversorgung** im
Formular der Verbindung eingetragen (bei jeder Art von Verbindung). Neben **Neu starten**
erscheint dann der Knopf **Stromzyklus**: Das Gerät wird geschlossen, der Schalter geht für
5 Sekunden aus und wieder an, und das Gerät wird wieder geöffnet. Sind automatische Neustarts
eingestellt, folgt nach den drei erfolglosen Neustarts einmal der Stromzyklus. Fehlt das Gerät
so lange, wie die Minuten ohne Daten betragen, wird ebenfalls einmal der Strom geschaltet, denn
ein Neustart hilft da nicht. Wähle einen
Schalter, an dem nichts anderes hängt, und niemals den, der Home Assistant selbst versorgt.

Beides gibt es auch als Buttons in Home Assistant (siehe unten).

**Die ganze App**: Ist auf der Seite der App in Home Assistant der **Watchdog** eingeschaltet,
wird die App neu gestartet, wenn sie nicht gesund bleibt: ser2net antwortet nicht mehr, die App
hängt, ein EnOcean-Gateway nimmt auf seinem Port keine Clients an, oder ein Modbus-, 1-Wire- oder
Netzwerk-Port, der schon gelauscht hat, ist ausgefallen. Ein Port, den ein anderes Programm von
Anfang an belegt, zählt nicht, denn ein Neustart gäbe ihn nicht frei; die Verbindung meldet, dass
er nicht geöffnet werden kann.

## Status, Aufzeichnung und Leitungsfehler

- **Status**: Gerät vorhanden (und welcher Adapter es ist), Clients mit Adresse, Zeit und Bytes,
  Datenrate und die letzten Daten vom Gerät.
- **Live-Daten und Aufzeichnung**: ser2net hält jede Verbindung im Speicher fest und die App
  liest mit. Die Live-Ansicht geht jederzeit und belegt keinen Client-Platz. Die **Aufzeichnung**
  in Dateien (vom Gerät, zum Gerät oder beides) wird je Verbindung im Reiter **Live und
  Aufzeichnung** geschaltet, ohne ser2net anzufassen – kein Client wird getrennt. Dateien:
  `/addon_configs/<…>_device_proxy/trace/<name>-<Startdatum>.log`, je Einschalten und bei Erreichen
  der Größe eine neue Datei, die ältesten über dem Limit werden gelöscht (**Einstellungen → Aufbewahrung und Protokoll**).
- **Aufzeichnung bei Fehlern** (im Reiter **Live und Aufzeichnung**, je Verbindung, anfangs aus): Die App
  hält die letzten 30 Sekunden vor und sichert sie mit den 10 Sekunden danach, wenn etwas
  schiefgeht: Gerät fehlt oder ist nicht erreichbar, eine Modbus-Anfrage bekommt keine oder eine
  fehlerhafte Antwort, Leitungsfehler, keine Daten für die Minuten bei „Warnen bei keinen
  Daten seit“, Neustart von ser2net oder des Proxys und weitere, die du auswählst. **Jetzt sichern**
  macht es von Hand. Kein Client wird getrennt. Die Datei (`<name>-incident-<Datum>.log`, in der
  Liste bei den Aufzeichnungen) enthält die Frames und dazwischen die Ereignisse der App. Vorlauf
  und Nachlauf fassen je höchstens 256 KB, auf einer sehr vollen Leitung reicht die Datei also
  weniger weit zurück als eingestellt. Ein Fehler derselben Art beginnt erst wieder eine neue
  Datei, wenn er 5 Minuten lang nicht aufgetreten ist, ein dauerhaft stummes Gerät ergibt so
  eine Datei; je Verbindung bleiben höchstens 20. Wie Aufzeichnungen enthalten sie die Daten und
  die Adressen der Clients und sind nicht in den Backups von Home Assistant.
- **Datei ansehen** (das Auge in der Dateiliste): eine Aufzeichnung, auch eine bei Fehlern gesicherte, als
  Zeitleiste aus Frames, Ereignissen der App, Kommen und Gehen der Clients und bei Fehlern
  dem Auslöser. Suche nach Text, Hex, Register oder Sender-ID, Filter nach Richtung, Client,
  Unit oder Fehlern. Bei seriellen Verbindungen steht an den Daten kein Client, der Client-Filter
  zeigt dort nur die Zeilen, die ihn nennen. Ereignisse werden nach ihrem englischen Text und
  ihren Werten durchsucht. Von einer Datei über 8 MB werden die letzten 8 MB gezeigt, für den
  Rest lädst du sie herunter.
- **Für Wireshark** (**Als pcap** bei einer geöffneten Modbus-Datei): der Verkehr zwischen App
  und Gerät als Modbus-TCP-Pakete, von der Adresse des anfragenden Clients zu einem Platzhalter
  für das Gerät auf Port 502. RTU-Frames bekommen statt ihrer Prüfsumme einen
  Modbus-TCP-Kopf; defekte Antworten fehlen, ebenso aus dem Cache beantwortete Anfragen, die
  das Gerät nie erreichen. Die eigenen Anfragen der App und das an einem Bus Mitgehörte kommen
  von der erfundenen Adresse 10.0.0.2. Wie die Ansicht enthält der Export von einer größeren
  Datei die letzten 8 MB.
- **Z-Wave-Sticks** (Verbindungen aus der Vorlage Z-Wave): Die Live-Ansicht und geöffnete
  Dateien sagen in Worten, was die Frames der Serial API sind, etwa Funktion, Knoten,
  Befehlsklasse und ob eine Nachricht ankam; Suche und Knotenfilter arbeiten darauf. Die
  aufgezeichnete Datei selbst enthält nur die Bytes. Sticks, die Knoten mit zwei Bytes nummerieren
  (Long-Range-Regionen), werden an ihren Frames erkannt. Nicht entschlüsselt: verschlüsselte
  Inhalte.
- **Leitungsfehler** (Frame, Parität, Überlauf, Break) kommen vom Treiber des Adapters, solange
  das Gerät offen ist. Steigende Zahlen bedeuten meist eine falsche Baudrate oder ein falsches
  Format. Nicht jeder Treiber zählt sie. Ist die Ursache behoben, lässt „Gesehen“ sie auf der
  Seite wieder ab 0 zählen; der Sensor in Home Assistant und die Benachrichtigung zählen weiter
  seit dem Start.
- **FTDI-Latenz**: FTDI-Adapter warten 16 ms, bevor sie Daten weitergeben; „niedrige Latenz“
  setzt 1 ms (besser für Z-Wave). Lässt das System die App das nicht ändern, sagt die App das.

### Eine Aufzeichnung hinzufügen

**Aufzeichnungen → Aufzeichnung hinzufügen** (auch in der Suche) nimmt eine `.log`-Datei dieser
App, zum Beispiel aus einem Issue. Die App prüft sie und speichert sie unter einem Namen, der mit
`import-` beginnt; sie gehört zu keiner Verbindung und wird nicht wegrotiert. Höchstens 8 MB.
Eine Modbus-Aufzeichnung lässt sich gleich abspielen. Eine Datei, die bei **Verbindungen
importieren** landet, wird erkannt und weitergereicht. Testfälle (`.json`) lassen sich nicht
hinzufügen.

### Eine Aufzeichnung als Gerät abspielen

In der Ansicht einer Modbus-Aufzeichnung startet **Als Gerät abspielen** auf einem freien Port
einen Modbus-TCP-Server, der wie das aufgezeichnete Gerät antwortet. So lässt sich ein Fehler
ohne die Hardware nachstellen oder ein Programm ausprobieren, während das echte Gerät
weiterläuft. An ein Gerät geht dabei nichts.

- Jede Anfrage (Unit und Inhalt) bekommt ihre aufgezeichneten Antworten der Reihe nach, dann
  wieder von vorn. Mit **Mit Antwortzeiten und fehlenden Antworten** wartet die App wie das
  Gerät und schweigt, wo es geschwiegen hat.
- Nicht Aufgezeichnetes: Schreiben (Funktion 5, 6, 15, 16) wird bestätigt, sonst kommt eine
  Modbus-Exception; eine unbekannte Unit meldet „Gerät antwortet nicht“ (0x0B). Ein Lesen
  muss genau so aufgezeichnet sein, ein Teilbereich zählt nicht.
- Hat die Verbindung eine Unit-Zuordnung, gilt sie auch beim Abspielen: Clients fragen dieselbe
  Unit wie sonst.
- Verbinden darf, wer nach den Einstellungen verbinden darf. Es läuft immer nur eines, und
  nach einer Stunde endet es von selbst.

### Testverbindung

**Testverbindung anlegen** (in derselben Karte) macht aus einer Modbus-Aufzeichnung eine eigene,
dauerhafte Verbindung: Ihr Gerät ist die Aufzeichnung. So lassen sich Programme und auch der
Schreibzugriff ausprobieren, mit Clients, Schreibschutz und Live-Ansicht wie bei einer echten
Verbindung. Die App kopiert die Aufzeichnung dafür (höchstens die letzten 8 MB), das Original darf
also rotieren oder gelöscht werden. Unit-Zuordnung und Registerzeilen kommen von der Verbindung,
zu der die Datei gehört.

- Nach außen geht davon nichts: keine Entitäten, keine Benachrichtigungen, keine Statistik zur
  Verfügbarkeit, und die Units lassen sich nicht zwischen Test- und echten Verbindungen
  weiterleiten. In der Liste stehen Testverbindungen in einer eigenen Gruppe und zählen nicht als
  Problem. Programme, die du selbst mit ihrem Port verbindest, erhalten aufgezeichnete Werte.
- Wiederholungen stehen auf 0: Eine Wiederholung nähme sonst die nächste aufgezeichnete Antwort,
  statt das Schweigen des Geräts zu wiederholen.
- Eine Testverbindung bleibt eine Testverbindung, eine echte wird keine.
- **Test-Entitäten in Home Assistant anlegen** (braucht MQTT, anfangs aus): Die Registerentitäten
  erscheinen auf einem eigenen Gerät „Test: …“, ohne Langzeitstatistik; den normalen Verlauf
  schreibt Home Assistant trotzdem mit. Jede Abfrage verbraucht den nächsten aufgezeichneten Wert.
  Beim Ausschalten oder Löschen verschwinden Gerät und Entitäten.
- App-Sicherungen enthalten die Kopien nicht. Nach dem Zurückspielen meldet die Verbindung „Die
  Aufzeichnung fehlt“: löschen und neu anlegen. Eine Sicherung mit Testverbindung lässt sich in
  älteren Versionen nicht zurückspielen.

### Zwei Aufzeichnungen vergleichen

„Gestern ging es, heute nicht“: In der Ansicht einer Modbus-Aufzeichnung unter **Vergleichen**
eine andere Datei wählen, am besten von einem Tag, an dem alles lief. Verglichen wird je Anfrage
(Unit und Inhalt), das Wichtigste zuerst: fehlende Antworten, neue Exceptions, neue und nicht
mehr gestellte Anfragen, langsamere Antworten (mehr als doppelt so lang und mindestens 20 ms
mehr) und andere Werte, mit Adresse, altem und neuem Wert.

### Wenn ein Gerät langsam schlechter wird

Für jede Modbus-Verbindung merkt sich die App Stunde für Stunde, wie lange die Antworten dauern
und wie viele Anfragen keine gute Antwort bekommen. Alle 5 Minuten hält sie die letzten 24
Stunden gegen die zwei Wochen davor und meldet, wenn die Antworten mehr als doppelt so lang
dauern (und mindestens 20 ms länger) oder der Anteil der Ausfälle um mehr als 5 Prozentpunkte
höher ist. Oft stecken ein Kabel, ein Netzteil oder ein neuer Client dahinter.

- Gemeldet wird als Ereignis und als Benachrichtigung (abschaltbar unter Einstellungen →
  Benachrichtigungen: „Gerät wird langsamer oder fällt öfter aus“).
- Es braucht Anfragen an mindestens 3 Tagen davor. Nach einem Update dauert es also ein paar
  Tage, bis die App etwas sagen kann.
- Bleibt es dauerhaft langsam, wird das nach etwa einer Woche zum neuen Normalzustand.
- Ein Gerät, das nicht erreichbar ist, zählt nicht mit; das meldet die App als Ausfall. Auf
  Verbindungen, die nur mithören, wird nicht geachtet.

## Werkzeuge für Zähler

Im Reiter **Werkzeuge** einer Verbindung:

- **Zählerdaten prüfen** liest die letzten 30 Sekunden als SML (binär, die CRC jedes Telegramms
  geprüft) oder D0 (Text) und zeigt die Werte, z. B. den Bezug gesamt.
- **Baudrate erkennen** hört nacheinander jede Geschwindigkeit und jedes Format ab und bietet die
  besten Treffer zum Übernehmen an. ser2net gibt das Gerät währenddessen frei (bis etwa eine
  Minute): die Clients der Verbindung werden getrennt und verbinden sich danach neu. Ans Gerät
  wird nichts gesendet, es geht also mit Zählern, die ihre Daten von selbst schicken.

**Zählerstände als Entitäten** (im Reiter **Einstellungen** unter **App**, bei den eHZ-Vorlagen
standardmäßig an): mit MQTT bekommt das Gerät der Verbindung in Home Assistant „Zählerstand
Bezug“ und „Zählerstand Einspeisung“ in kWh und „Leistung“ in W, fertig für das
Energie-Dashboard. Die App liest sie aus den Daten, die der Zähler ohnehin sendet (SML nur aus
Telegrammen mit korrekter CRC), es braucht also keine zusätzliche Integration und keinen
Client-Platz; ser2net öffnet das Gerät aber nur, solange ein Client verbunden ist, also ohne
anderen Client **Gerät offen halten** einschalten.

## Ereignisse und Historie

**Ereignisse** ist eine Liste: die gespeicherte Historie, die live weiterläuft, das Neueste oben,
mit Filtern nach Verbindung, Zeitraum, Text und Stufe und einem Knopf zum Pausieren. Darüber steht
die Stabilität über höchstens 30 Tage in Kurzform (welche Verbindungen wie oft getrennt waren und
wie verfügbar sie sind); **Alle anzeigen** zeigt jede Verbindung mit Balken je Tag. Sich
wiederholende Ereignisse, etwa ein Stick, der immer wieder wegfällt, werden je Client zusammengefasst;
die Zeile nennt, wie oft und wann zuletzt. Bei
Modbus, EnOcean und 1-Wire erscheinen auch abgewiesene Clients: Plätze belegt, Netz nicht erlaubt, Wartung
oder blockiert. Bei seriellen Verbindungen entscheidet ser2net selbst und meldet das der App nicht.
Auch der Start und das Ende der App, MQTT und Probleme mit Konfiguration, Historie oder Blockliste
stehen hier. Warnung heißt, dass etwas Aufmerksamkeit braucht; eigene Handlungen sind Info. Die
Historie wird standardmäßig 30 Tage aufbewahrt. **Einstellungen → Konfig-Historie** hält die
letzten 25 Konfigurationen mit ihren Unterschieden; jede lässt sich wiederherstellen. Namen von
Clients und die Benachrichtigung über neue Rechner legen keinen Stand an und bleiben beim
Wiederherstellen eines Stands, wie sie sind.

**Vor dem Speichern** nennt das Formular einer Verbindung die laufenden Verbindungen, die beim
Speichern neu aufgebaut oder beendet werden, und wie viele Clients sich neu verbinden müssen
(„nur diese Verbindung“ stimmt nicht immer: ein Ersatz-Gateway oder **Wer darf sich verbinden**
betrifft auch andere). Ebenso die Rückfragen vor einer Änderung von **Wer darf sich verbinden** oder des
Heimnetzes, einem Import und dem Wiederherstellen einer Version oder Sicherung. **Nach dem
Speichern**: arbeitet eine Verbindung nicht mehr, die vorher lief (Gerät nicht erreichbar, Port
belegt), sagen das die Seite **Verbindungen** und die Seite der einzelnen Verbindung, mit **Stand davor
wiederherstellen** – die Konfiguration von vor der Änderung, in einem Schritt.

## Clients

**Einstellungen → Clients** zeigt neue, bekannte und blockierte Rechner in einer Liste. Der Punkt
vorne sagt den Zustand: grün verbunden, grau nicht verbunden, gelb neu, rot blockiert. Ein Klick
auf einen bekannten Rechner öffnet das Feld für den Namen, das beim Verlassen speichert; im Reiter
**Übersicht** einer Verbindung geht das über den Stift beim Client. Der Name steht neben der Adresse in den
Client-Listen und in den Ereignissen. Dieser Host heißt von selbst Home Assistant, Adressen aus dem
Supervisor-Netz App; ein eigener Name geht vor.

Ein Name kann auch nur auf einer Verbindung gelten, etwa wenn mehrere Integrationen von Home
Assistant von derselben Adresse kommen: Der Stift auf der Seite einer Verbindung bietet **Nur auf
dieser Verbindung**, und ein geöffneter Client unter **Einstellungen → Clients** listet solche
Namen zum Ändern oder Entfernen. Ein solcher Name geht dem für alle Verbindungen vor; leer gilt
wieder dieser.

Darunter steht der Verlauf des Rechners: eine Zeitleiste je Verbindung über 7 Tage oder 24 Stunden
und die letzten Verbindungen mit Dauer und Datenmenge. Kurze Besuche kurz hintereinander, etwa von
einem pollenden Client oder bei Abbrüchen, sind zu einer Zeile zusammengefasst und gelb markiert.
Abgewiesene Versuche (rot) gibt es bei Modbus, EnOcean und 1-Wire; bei seriellen Verbindungen ist die
Datenmenge so genau wie der letzte Statusabruf. Der Verlauf bleibt so lange wie die Historie und
verschwindet, wenn der Rechner entfernt wird.

Die Ports haben keine Anmeldung, also wird ein Rechner gemeldet, der sich zum ersten Mal verbindet:
ein Ereignis und, sofern dort nicht ausgeschaltet, eine Benachrichtigung in Home Assistant. Er steht
als **Neu** oben in der Liste, bis du ihn als **Bekannt** markierst oder ihm einen Namen gibst. Als
neu stehen höchstens 50 Rechner in der Liste, ab sechs kommt eine gemeinsame Benachrichtigung. Home
Assistant, seine Apps und dieser Host gelten immer als bekannt und stehen nur in der Liste, solange
sie verbunden sind; nach dem ersten Start (oder dem Update, das diese Funktion brachte) übernimmt
die App die Clients der ersten zehn Minuten stillschweigend als bekannt.

**Blockieren** hält einen Rechner von allen Verbindungen fern, bis du ihn mit **Freigeben** wieder
zulässt; das geht aus der Liste oder mit **IP-Adresse blockieren**. Er wird sofort getrennt. ser2net
kann keinen einzelnen Client trennen, an seriellen Verbindungen, die ihn zulassen würden, verbinden
sich deshalb beim Blockieren und Freigeben alle Clients einmal neu. Die Sperre gilt für die
IP-Adresse: bekommt das Gerät eine neue, ist es nicht mehr gesperrt. Home Assistant, seine Apps und
dieser Host lassen sich nicht blockieren. Für Ports aus einer eigenen `ser2net.yaml` gilt die Sperre
nicht. Bei Modbus, EnOcean und 1-Wire zeigt die Zeile, wie oft der Rechner seit dem Start abgewiesen wurde;
ser2net meldet das nicht.

**Entfernen** nimmt einen nicht verbundenen Rechner samt Namen aus der Liste; verbindet er sich
wieder, gilt er als neu. Die Diagnose lässt Namen und Adressen der Clients weg.

## Benachrichtigungen

Probleme erscheinen unter der Glocke von Home Assistant: eine Benachrichtigung je Verbindung und
Problem, aktualisiert statt wiederholt, und entfernt, wenn das Problem weg ist (abschaltbar).
Optional bekommt sie auch ein Notify-Dienst (z. B. die Companion-App auf einem Handy).

- Je Verbindung (im Formular der Verbindung): Gerät fehlt (bei Modbus auch: nicht erreichbar),
  kein Client verbunden (nach einigen Minuten), keine Daten vom Gerät für eine eingestellte Zeit
  (serielle Geräte, nur solange das Gerät offen ist). Ein Modbus-Port, der sich nicht öffnen
  lässt, wird immer gemeldet. Ein EnOcean-Gateway: nicht erreichbar, und Funkzeit bei 80 % des
  Limits; mit Ersatz-Gateway: läuft über den Ersatz (statt „nicht erreichbar“, mit Grund), und
  der Ersatz ist nicht bereit (ausgeschaltet, nicht verbunden, andere Base-ID, antwortet nicht).
  Ein 1-Wire-Bus: owserver nicht erreichbar, und Geräte fehlen am Bus (mit ihren Namen).
- Für alle (**Einstellungen → Benachrichtigungen**): ein Client hört auf zu lesen, Leitungsfehler
  steigen, ser2net startet immer wieder neu, die eigene `ser2net.yaml` ist nicht verwendbar.

Ein Problem wird erst gemeldet, wenn es die Schonfrist (Standard 30 s) angedauert hat, und nicht
in der ersten Minute nach dem Start der App.

## Entitäten in Home Assistant (MQTT)

Mit einem MQTT-Broker in Home Assistant (z. B. der App Mosquitto) legt die App über
MQTT-Discovery je Verbindung ein Gerät an. Meist ist nichts einzurichten: der Broker kommt vom
Supervisor. Ein anderer Broker (Host, Port, Benutzer, Passwort, TLS) lässt sich unter
**Einstellungen → MQTT-Entitäten** einstellen, wo sich die Entitäten auch abschalten lassen.

| Entität | Inhalt |
|---|---|
| Gerät verbunden | das Gerät ist angeschlossen |
| Clients | verbundene Clients |
| Datenrate | Bytes pro Sekunde vom Gerät |
| Daten vom Gerät | Bytes seit dem Start von ser2net |
| Letzte Daten | wann das Gerät zuletzt etwas gesendet hat |
| Leitungsfehler | seit dem Start vom Treiber gezählte Fehler |
| Aktiv (Schalter) | schaltet die Verbindung ein und aus |
| Clients trennen (Button) | schließt die Verbindungen aller Clients; sie dürfen sich neu verbinden |
| Verbindung neu starten (Button) | schließt das Gerät und öffnet es neu, die Clients verbinden sich wieder |
| USB-Reset (Button) | nur mit einem Gerät dieses Rechners: setzt den USB-Adapter zurück und startet neu |
| Stromzyklus (Button) | nur mit eingetragenem Schalter: trennt 5 Sekunden den Strom und startet neu |

Eine Modbus-Verbindung hat: ihre Register als Entitäten (siehe oben), Gerät erreichbar, Clients, Anfragen, unbeantwortete Anfragen,
Antwortzeit, den Schalter und die Buttons. Ein EnOcean-Gateway hat: Gateway erreichbar, Clients,
Telegramme vom Gateway, Funkzeit (Anteil am 1-%-Limit), den Schalter und die Buttons; mit
Ersatz-Gateway außerdem „Ersatz-Gateway aktiv“ (ein Problem, solange es einspringt), „Aktives
Gateway“ (der Name des genutzten), „Ersatz-Gateway bereit“ und die Buttons „Auf Ersatz-Gateway
umschalten“ und „Zurück zum eigenen Gateway“ (wie auf der Karte **Gateways**). „Gateway
erreichbar“ bleibt die eigene Hardware des Gateways. Ein 1-Wire-Bus hat: Gerät erreichbar (der
owserver), Clients, 1-Wire-Geräte, fehlende 1-Wire-Geräte, Anfragen, den Schalter und die Buttons,
bei einem USB-Adapter dieses Rechners auch **USB-Reset**. Die Werte der Sensoren kommen aus der
1-Wire-Integration von Home Assistant, nicht von der App.

Die Buttons sind für Automationen gedacht, z. B. um einen hängenden Stick neu zu starten. **Clients trennen** gibt es auch auf der Seite einer Verbindung, neben ihren Clients.

**Entity-IDs**: Neue Entitäten heißen `sensor.device_proxy_<verbindung>_<entität>`. Bestehende
behalten ihre ID, bis du sie unter **Einstellungen → MQTT-Entitäten → Entity-IDs** umstellst. Die Vorschau
nennt jede Änderung und wo Automationen, Skripte, Szenen oder Gruppen die ID benutzen. Dort und in
Dashboards und Vorlagen musst du die neuen IDs selbst eintragen.

**Ereignisse als Auslöser**: Jede Verbindung hat eine Entität „Ereignisse“. Ihr Attribut `event_type`
nennt, was passiert ist, etwa `modbus_down`, `device_missing`, `client_new`, `write_blocked`,
`onewire_device_missing`, `onewire_value_85`, `tls_cert_changed` oder `tls_client_rejected`, dazu
die Details wie `address` und `message`. Wiederholungen, die die App zusammenfasst, werden nicht
einzeln gesendet. Ein Auslöser ist ein Zustandswechsel dieser Entität mit der Bedingung
`trigger.to_state.attributes.event_type == 'modbus_down'`.

Dazu ein Gerät **Device Proxy** mit „ser2net läuft“. Ohne Broker ändert sich nichts, die Seite Verbindungen weist nur darauf hin, und der Hinweis lässt
sich ausblenden. Ein eigener Broker wie EMQX wird nicht von selbst gefunden und muss eingetragen
werden. Präfix
(`homeassistant`), Basis-Topic (`device_proxy`) und das Aktualisierungsintervall stehen unter
**Einstellungen → MQTT-Entitäten**; die Namen der Entitäten folgen der Sprache der
Benachrichtigungen. Zwei Installationen am selben Broker brauchen je ein eigenes Basis-Topic.

## Umstieg von ha-modbusproxy

Die Optionen von ha-modbusproxy kopieren (dessen Reiter **Konfiguration** → ⋮ → **Als YAML
bearbeiten**) und unter **Einstellungen → Sichern und Übertragen → Importieren** einfügen; jedes
Gerät wird eine Modbus-Verbindung mit denselben Ports, Timeout und `connection_time`. Eine
Konfigurationsdatei von modbus-proxy (YAML oder TOML, `devices` mit `modbus: url`,
`listen: bind` und `unit_id_remapping`) geht auch. Beim Start wird eine Datei
`import/modbus-proxy.yaml` im Konfigurationsordner der App wie eine ser2net-Datei übernommen.

**Zuerst ha-modbusproxy stoppen**: beide Apps lauschen im Netz des Hosts, also kann nur eine den
Port 502 haben. Die Clients (z. B. die Modbus-Integration) brauchen keine Änderung, wenn die Ports
bleiben.

## Eine vorhandene Konfiguration übernehmen

Eine ser2net-4-`ser2net.yaml` (Version 1 oder 2, mit Defines und Defaults) oder eine
ser2net-3-`ser2net.conf` lässt sich importieren:

- in der Weboberfläche: die Datei wählen oder einfügen, die Vorschau prüfen (was übernommen wird,
  was mit einer vorhandenen Verbindung kollidiert, was sich nicht übernehmen lässt) und je
  Kollision wählen: ersetzen, neuer Port oder überspringen;
- oder beim Start: die Datei als `import/ser2net.yaml` oder `import/ser2net.conf` in den
  Konfigurationsordner der App legen (`/addon_configs/<…>_device_proxy/import/`). Kollisionen
  werden übersprungen, das Protokoll der App listet alle Hinweise und die Datei wird in
  `….imported-<zeit>` umbenannt.

`/dev/ttyUSB3` und Ähnliches werden durch ihren stabilen by-id-Namen ersetzt (sonst by-path).
Nicht übernommen werden: andere Accepter als TCP (SSL, SCTP, UDP, mux, certauth), andere Geräte
als serielle Ports, unbekannte serielle Optionen, Rotatoren, LEDs und Admin-Abschnitte.
Unbekannte ser2net-Optionen werden zu weiteren Optionen.

Mit den alten Ports brauchen die Clients keine Änderung. Den alten ser2net zuerst stoppen – beide
können nicht auf demselben Port lauschen.

ser2net ignoriert die Modemleitungen nur mit `local`; die Formulare setzen es für neue
Verbindungen, ein Import übernimmt, was in der Datei steht.

**Als ser2net-YAML exportieren** schreibt die seriellen Verbindungen als ser2net-4-`ser2net.yaml`
für jeden ser2net; Modbus-, EnOcean- und 1-Wire-Verbindungen gehören nicht dazu, weil die App sie
selbst bedient.

## Sichern und Wiederherstellen

**Einstellungen → Sichern und Übertragen** speichert alles, womit die App eingerichtet wurde –
alle Verbindungen (seriell, Modbus, EnOcean, 1-Wire) und die Einstellungen, mit den Namen der
1-Wire-Geräte – als eine JSON-Datei. **Aus
Sicherung wiederherstellen** zeigt, was die Datei enthält, und ersetzt nach einer Bestätigung die
aktuelle Konfiguration; der alte Stand bleibt in der Konfig-Historie. Die Datei enthält die
MQTT-Anmeldung, also nicht weitergeben. Die Namen der Clients sind dabei, die Liste der bekannten
und blockierten Rechner nicht, ebenso wenig Zertifikate, Schlüssel und gemerkte
Fingerabdrücke. Die Daten der App sind auch Teil der eigenen Sicherungen
von Home Assistant, außer den Aufzeichnungen, auch denen von EnOcean (der Ordner
`trace/`), die groß werden können.

## Eigene ser2net.yaml verwenden

Für Aufbauten, die die Formulare nicht abbilden, verwendet **Einstellungen → ser2net.yaml →
Eigene Datei** deine Datei so, wie sie ist (`/addon_configs/<…>_device_proxy/ser2net.yaml`, in
der App mit Prüfung bearbeitbar). Sie darf keinen Admin-Abschnitt enthalten: die App fügt ihren
eigenen hinzu. Status, Ereignisse, Historie, Benachrichtigungen und MQTT funktionieren weiter,
mit den Verbindungsnamen von ser2net; die Formulare, „Gerät offen halten“ und die Zählerwerkzeuge
werden währenddessen nicht genutzt. Modbus-, EnOcean- und 1-Wire-Verbindungen gehören nicht zu
ser2net und laufen weiter; ihre Ports dürfen nicht in deiner Datei vorkommen.

Deine Datei wird ohne Einschränkung verwendet, sie kann also alles, was ser2net kann – auch
Optionen wie `connback`, die Programme starten können. Wer den Konfigurationsordner der App
beschreiben kann (z. B. über Samba), kann das ebenso; die Formulare und der Import übernehmen nur
harmlose weitere Optionen.

## Proxmox

Läuft Home Assistant als VM, die USB-Adapter an die VM durchreichen. Gleiche Adapter ohne
Seriennummer lassen sich nur unterscheiden, wenn sie nach USB-Port durchgereicht werden, nicht
nach Hersteller- und Produkt-ID. Trennt sich ein Stick immer wieder, die USB3-Option des
durchgereichten Geräts umschalten. Ein 1-Wire-USB-Adapter (DS9490R, DS1490F) wird genauso
durchgereicht (USB-ID 04fa:2490); er darf nicht zugleich an eine andere VM durchgereicht sein.

## Testfälle für Fehlermeldungen

**Als Testfall** in den Live-Daten einer Verbindung lädt ihre letzten paar hundert Frames als
Datei herunter, die sich an ein Issue hängen lässt; so lässt sich ein eigenwilliger
Wechselrichter oder ein Gateway ohne die Hardware ansehen. Client-Adressen werden weggelassen;
EnOcean-Sender-IDs und die Base-ID werden durch erfundene ersetzt (die Prüfsummen neu berechnet).
Modbus-Register bleiben, wie sie sind, und die Telegramme eines Zählers enthalten die
Zählernummer: vor dem Teilen hineinschauen. Der Entwicklungsserver spielt einen Testfall als
Gerät ab: `python tools/dev_server.py 8399 --replay datei.json`.

## Diagnose

**Einstellungen → Hilfe und Info → Diagnose-Paket herunterladen** liefert ein ZIP mit Versionen,
Konfiguration, Status, Geräten und den letzten Ereignissen. IP-Adressen, Hostnamen und die
MQTT-Anmeldung werden ersetzt, Fingerabdrücke von Zertifikaten und die Namen der Zertifikatsdateien
weggelassen und Clients nur gezählt. Bei einem 1-Wire-Bus enthält es die Geräte mit Werten und
Fehlern, die Zähler und letzten Meldungen des owserver und die Schreibzugriffe, mit den IDs der
Geräte, aber ohne die Namen, die du ihnen gegeben hast. Verbindungsnamen und Gerätepfade bleiben
drin (ein Pfad `/dev/serial/by-id/…` enthält die Seriennummer des Adapters): kurz hineinschauen,
bevor du es an ein öffentliches Issue hängst.

## Wenn etwas nicht geht

| Was du siehst | Was zu prüfen ist |
|---|---|
| Gerät fehlt | Ist der Adapter an die VM durchgereicht? Erscheint er in der Geräteliste? An einem anderen Port eingesteckt: die Seite bietet an, ihn zu übernehmen. |
| Wartet auf ser2net | Das Protokoll der App: ser2net meldet, warum es nicht startet (z. B. ein belegter Port). |
| Ein Client wird abgewiesen | **Wer darf sich verbinden** oder `remaddr`: ist die Adresse des Clients erlaubt? |
| Daten sehen nach Rauschen aus | Baudrate oder Format: **Baudrate erkennen** oder die Vorlage nutzen. |
| Leitungsfehler steigen | Wie bei Rauschen; außerdem das Kabel oder die USB3-Option in Proxmox. |
| Alle Clients langsam | Ein Client hat aufgehört zu lesen (an der Verbindung markiert). |
| „Änderung wartet“ | ser2net übernimmt eine Änderung, wenn sich die Clients neu verbinden; die App trennt sie. |
| Modbus „Port belegt“ | Eine andere App (z. B. ha-modbusproxy) lauscht noch auf dem Port: stoppen. |
| Modbus „nicht erreichbar“ | Adresse und Port des Geräts; lässt das Gerät nur eine Verbindung zu, die ein anderes Programm noch hält? |
| Modbus antwortet 0x0B, oder die Seite zeigt Timeouts | Das Gerät antwortet nicht rechtzeitig: **Details** am letzten Fehler (Reiter **Übersicht**) zeigt die Anfrage und was zu tun ist. Bei RTU auch Baudrate, Format und Verdrahtung (A/B) prüfen. |
| 1-Wire „nicht erreichbar“ | Quelle owserver: Adresse und Port, läuft der owserver? Quelle USB: ist der Adapter durchgereicht (das Formular sagt, ob es ihn findet)? Die owserver-Karte zeigt die letzten Meldungen des owserver. |
| 1-Wire-Sensor fehlt | Verkabelung und Pull-up; nach dem Beheben **Bus jetzt absuchen**. Absichtlich entfernt: **Vergessen**. |
| 1-Wire 85 °C oder Ausreißer | Parasitäre Versorgung (der Chip sagt es), ein langer oder sternförmiger Bus, zu viele Sensoren, die gleichzeitig wandeln; eine dritte Ader für VDD hilft. |

## Dateien

| Pfad | Inhalt |
|---|---|
| `/addon_configs/<…>_device_proxy/ser2net.yaml` | deine eigene Konfiguration (optional) |
| `/addon_configs/<…>_device_proxy/import/` | eine Datei zum Übernehmen beim Start (`ser2net.yaml`, `ser2net.conf`, `modbus-proxy.yaml`) |
| `/addon_configs/<…>_device_proxy/trace/` | Aufzeichnungen, auch die von EnOcean (`.jsonl`), nicht in den Sicherungen von Home Assistant |
| `/ssl/` | die Zertifikate von Home Assistant, nur lesend: für Verbindungen mit **Aus /ssl** |
| App-Daten (in der Sicherung) | Verbindungen, Einstellungen, Historie, Konfigurationsstände, bekannte und blockierte Clients, die je Verbindung gesehenen 1-Wire-Geräte, Zertifikat und Schlüssel der App, die gemerkten Zertifikate der Geräte |
