# AdventureImport – Dawarich-Tracks nach AdventureLog

> **English summary:** Small self-hosted web app that takes a time range from [Dawarich](https://github.com/Freika/dawarich), shows it on a map and uploads it to [AdventureLog](https://github.com/seanmorley15/AdventureLog) as an activity (on a location) or as a transportation (in a collection), including the GPX track. Requires AdventureLog **v0.14.0 or newer**. The user interface is German only. Setup: copy `env.example` to `.env`, fill it in, run `docker compose up -d --build`, open `http://<host>:8000`. Not affiliated with either project.

Weboberfläche für Smartphone, Tablet und Desktop: Dawarich-Konto und Zeitraum wählen, Vorschau auf der Karte ansehen, nach AdventureLog hochladen – als

- **Aktivität** an einem Standort: legt einen Besuch und die Aktivität mit GPX-Track an, oder als
- **Transport** von A nach B in einer Sammlung, mit dem GPX-Track als Anhang.

Privates Projekt ohne Verbindung zu Dawarich oder AdventureLog.

## Voraussetzungen

- Docker mit Docker Compose
- **AdventureLog ab v0.14.0** (ältere Versionen haben eine andere API)
- Dawarich mit API-Key (Stand Ende 2026)
- Beim Bauen Internetzugang. Im Betrieb braucht die App nur Dawarich und AdventureLog; die Kartenkacheln lädt der Browser von OpenStreetMap

## Einrichtung

1. Vorlage kopieren und `.env` ausfüllen, die Kommentare erklären jede Zeile:
   ```bash
   cp env.example .env
   ```
   - **AdventureLog-Key:** AdventureLog → Einstellungen → API-Keys
   - **Dawarich-Key:** mit dem jeweiligen Benutzer anmelden → Konto → API-Key
2. Bauen und starten:
   ```bash
   docker compose up -d --build
   ```
3. `http://<dein-server>:8000` öffnen und mit `APP_PASSWORD` anmelden.

Startet der Container nicht, nennt `docker compose logs` die fehlende oder falsche Einstellung.

## Bedienung

1. **Konto**, Zeitzone und **Zeitraum** wählen (höchstens 62 Tage).
2. **Vorschau laden:** Track, Strecke, Dauer, Start- und Zielort. Unter *Filter* lassen sich ungenaue Punkte, GPS-Zittern im Stand und Lücken behandeln. Sprünge über 300 km/h fallen immer weg – Flüge erscheinen deshalb unvollständig.
3. **Aktivität:** Standort wählen (nach Entfernung sortiert), Sportart, Name.
   **Transport:** Verkehrsmittel, *Von*/*Nach* als Standort oder frei benannter Trackpunkt, dazu eine **Sammlung**. Sie ist Pflicht, weil AdventureLog Transporte ohne Sammlung nur über Kalender und Suche zeigt.
4. **Hochladen.** Schlägt ein Schritt fehl, löscht die App das bereits Angelegte wieder.

Eine Vorschau gilt 30 Minuten und geht bei einem Neustart verloren. Die App speichert sonst nichts, ein Backup ist nicht nötig (außer deiner `.env`).

## HTTPS und Sicherheit

Ausgeliefert wird die App über **HTTP** – gedacht für das eigene Netz oder VPN. Passwort und Daten gehen dabei unverschlüsselt durchs Netz. **Nicht ohne HTTPS ins Internet stellen.**

Hinter einem Reverse Proxy mit HTTPS (Caddy, Traefik, nginx …):

- Der Proxy muss `X-Forwarded-Proto` und `X-Forwarded-For` **selbst setzen** und Werte des Clients ersetzen.
- In der `.env` `FORWARDED_ALLOW_IPS` auf die IP oder das Netz des Proxys setzen. Dann gilt das Anmelde-Cookie nur über HTTPS, und die Sperre nach 5 Fehlversuchen trifft nur die jeweilige Adresse.
- Port 8000 nicht mehr nach außen freigeben, z. B. `"127.0.0.1:8000:8000"`, oder die Zeile `ports` entfernen und ein gemeinsames Docker-Netz nutzen.

Dawarich kennt keine Nur-Lese-Keys. Die App liest dort nur Punkte (`GET /api/v1/points`), der Key in der `.env` kann aber mehr. In AdventureLog liest und schreibt sie mit den Rechten des Key-Besitzers.

## Häufige Fehler

| Meldung | Ursache |
|---|---|
| `Dawarich: HTTP 403` mit leerer Antwort | Hostname aus `DAWARICH_URL` fehlt in Dawarich in `APPLICATION_HOSTS` |
| `Dawarich: API-Key ungültig` | `DAWARICH_ACCOUNT_n_KEY` prüfen |
| `AdventureLog …: HTTP 404` beim Laden | AdventureLog ist älter als v0.14.0 |
| `AdventureLog …: HTTP 403` beim Hochladen | `ADVENTURELOG_PUBLIC_URL` stimmt nicht genau mit der Adresse von AdventureLog überein |
| Verbindung schlägt fehl | Der Container erreicht die Adresse nicht; `localhost` meint im Container den Container selbst. Selbst signierte Zertifikate werden nicht akzeptiert |

## Lizenz

[MIT](LICENSE). Die Karte nutzt [Leaflet](https://leafletjs.com) (BSD-2-Clause, wird beim Bauen geladen), Kartendaten © [OpenStreetMap](https://www.openstreetmap.org/copyright)-Mitwirkende.
