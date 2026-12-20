"""adventureimport – Dawarich-Zeitraum als Track nach AdventureLog (Aktivität oder Transport)."""

import asyncio
import hashlib
import hmac
import logging
import os
import secrets
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import track
from timezones import ADVENTURELOG_TIMEZONES

log = logging.getLogger("adventureimport")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

# ------------------------------- Konfiguration --------------------------------

def env(name, default=None, required=False):
    v = os.environ.get(name, default)
    if required and not v:
        raise SystemExit(f"FEHLER: Umgebungsvariable {name} fehlt")
    return v

APP_PASSWORD = env("APP_PASSWORD", required=True)
SESSION_SECRET = env("SESSION_SECRET", required=True).encode()
SESSION_DAYS = int(env("SESSION_DAYS", "30"))
TZ_NAME = env("TZ", "Europe/Berlin")          # Heimat-Zeitzone = Vorgabe in der Oberfläche

# Nur Zeitzonen, die AdventureLog annimmt und die hier geladen werden können
TIMEZONES = []
for _z in ADVENTURELOG_TIMEZONES:
    try:
        ZoneInfo(_z)
        TIMEZONES.append(_z)
    except Exception:
        pass
TIMEZONE_SET = set(TIMEZONES)
if TZ_NAME not in TIMEZONE_SET:
    raise SystemExit(f"FEHLER: TZ={TZ_NAME} kennt AdventureLog nicht – z. B. Europe/Berlin verwenden")

DAWARICH_URL = env("DAWARICH_URL", required=True).rstrip("/")
AL_PUBLIC = env("ADVENTURELOG_PUBLIC_URL", required=True).rstrip("/")      # Adresse im Browser
AL_URL = (env("ADVENTURELOG_URL") or AL_PUBLIC).rstrip("/")                # Adresse für die App, falls abweichend
AL_KEY = env("ADVENTURELOG_API_KEY", required=True)

MAX_POINTS = int(env("MAX_POINTS", "300000"))
COOKIE = "adventureimport_session"

if len(APP_PASSWORD) < 10 or len(SESSION_SECRET) < 32:
    raise SystemExit("FEHLER: APP_PASSWORD (>= 10 Zeichen) und SESSION_SECRET (>= 32 Zeichen) setzen")

TRANSPORT_TYPES = ["car", "walking", "bike", "train", "bus", "boat", "plane", "other"]
SPORT_TYPES = ["General", "Walk", "Hike", "Run", "TrailRun", "Ride", "MountainBikeRide", "GravelRide",
               "EBikeRide", "EMountainBikeRide", "Canoeing", "Kayaking", "StandUpPaddling", "Rowing",
               "Sailing", "Swim", "Surfing", "Windsurfing", "Kitesurfing", "AlpineSki", "BackcountrySki",
               "NordicSki", "Snowboard", "Snowshoe", "IceSkate", "InlineSkate", "RockClimbing", "Golf",
               "Skateboard", "Wheelchair", "Handcycle", "Workout"]


def load_accounts():
    accounts = []
    for i in range(1, 10):
        name, key = env(f"DAWARICH_ACCOUNT_{i}_NAME"), env(f"DAWARICH_ACCOUNT_{i}_KEY")
        if not name and not key:
            continue
        if not (name and key):
            raise SystemExit(f"FEHLER: DAWARICH_ACCOUNT_{i}_NAME und _KEY gehören zusammen")
        mode = env(f"DAWARICH_ACCOUNT_{i}_MODE", "activity")
        ttype = env(f"DAWARICH_ACCOUNT_{i}_TRANSPORT", "car")
        sport = env(f"DAWARICH_ACCOUNT_{i}_SPORT", "Walk")
        if mode not in ("activity", "transport") or ttype not in TRANSPORT_TYPES or sport not in SPORT_TYPES:
            raise SystemExit(f"FEHLER: DAWARICH_ACCOUNT_{i}_MODE/_TRANSPORT/_SPORT ungültig")
        accounts.append({"id": i, "name": name, "key": key, "mode": mode, "transport": ttype, "sport": sport})
    if not accounts:
        raise SystemExit("FEHLER: mindestens DAWARICH_ACCOUNT_1_NAME und DAWARICH_ACCOUNT_1_KEY setzen")
    return accounts

ACCOUNTS = load_accounts()
ACCOUNT_BY_ID = {a["id"]: a for a in ACCOUNTS}

# --------------------------------- Sitzung ------------------------------------

def _sign(payload: str) -> str:
    return hmac.new(SESSION_SECRET, payload.encode(), hashlib.sha256).hexdigest()

def make_session() -> str:
    payload = f"{int(time.time()) + SESSION_DAYS * 86400}.{secrets.token_hex(8)}"
    return f"{payload}.{_sign(payload)}"

def valid_session(value: str | None) -> bool:
    if not value or value.count(".") != 2:
        return False
    exp, nonce, sig = value.split(".")
    if not hmac.compare_digest(sig, _sign(f"{exp}.{nonce}")):
        return False
    return exp.isdigit() and int(exp) > time.time()

FAILS: dict[str, list[float]] = {}          # IP -> Zeitpunkte fehlgeschlagener Logins

def client_ip(req: Request) -> str:
    # Hinter einem Proxy setzt Uvicorn hier die echte Adresse ein (FORWARDED_ALLOW_IPS).
    # Header nicht selbst lesen: ohne Proxy könnte sie jeder fälschen und die Sperre umgehen.
    return req.client.host if req.client else "?"

# ---------------------------------- App ---------------------------------------

STATIC = Path(__file__).parent / "static"
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=STATIC), name="static")

CSP = ("default-src 'self'; img-src 'self' data: https://tile.openstreetmap.org; "
       "style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; "
       "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")

PUBLIC_PATHS = ("/login", "/api/login", "/healthz", "/static/")


@app.middleware("http")
async def guard(req: Request, call_next):
    path = req.url.path
    if not path.startswith(PUBLIC_PATHS) and path != "/manifest.webmanifest":
        if not valid_session(req.cookies.get(COOKIE)):
            if path.startswith("/api/"):
                return JSONResponse({"error": "Nicht angemeldet"}, status_code=401)
            return RedirectResponse("/login", status_code=303)
    if req.method == "POST" and path.startswith("/api/"):
        # Schutz gegen Cross-Site-Requests: eigener Header erzwingt einen CORS-Preflight
        if req.headers.get("x-requested-with") != "adventureimport":
            return JSONResponse({"error": "Ungültige Anfrage"}, status_code=403)
    resp = await call_next(req)
    resp.headers["Content-Security-Policy"] = CSP
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    # Seiten nie zwischenspeichern; JS/CSS bei jedem Laden kurz prüfen (ETag -> meist 304),
    # damit nach einem Update nicht alte Dateien aus dem Browser-Cache verwendet werden
    resp.headers["Cache-Control"] = "no-cache" if path.startswith("/static/") else "no-store"
    return resp


@app.get("/healthz")
def healthz():
    return {"ok": True}


@app.get("/login")
def login_page(req: Request):
    if valid_session(req.cookies.get(COOKIE)):
        return RedirectResponse("/", status_code=303)
    return FileResponse(STATIC / "login.html")


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/manifest.webmanifest")
def manifest():
    return FileResponse(STATIC / "manifest.webmanifest", media_type="application/manifest+json")


class LoginIn(BaseModel):
    password: str = Field(max_length=200)


@app.post("/api/login")
async def login(body: LoginIn, req: Request):
    ip, now = client_ip(req), time.time()
    recent = [t for t in FAILS.get(ip, []) if now - t < 900]
    if len(recent) >= 5:
        return JSONResponse({"error": "Zu viele Fehlversuche – bitte 15 Minuten warten"}, status_code=429)
    if not hmac.compare_digest(body.password.encode(), APP_PASSWORD.encode()):
        recent.append(now)
        FAILS[ip] = recent
        log.warning("Login fehlgeschlagen von %s", ip)
        await asyncio.sleep(1)
        return JSONResponse({"error": "Passwort falsch"}, status_code=401)
    FAILS.pop(ip, None)
    resp = JSONResponse({"ok": True})
    # Secure nur über HTTPS – ein Browser verwirft ein Secure-Cookie, das über HTTP kommt
    resp.set_cookie(COOKIE, make_session(), max_age=SESSION_DAYS * 86400,
                    httponly=True, secure=req.url.scheme == "https", samesite="strict", path="/")
    return resp


@app.post("/api/logout")
def logout():
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(COOKIE, path="/")
    return resp

# ------------------------------ Dawarich --------------------------------------

async def fetch_points(key: str, start_ts: int, end_ts: int) -> list[dict]:
    out, page = [], 1
    async with httpx.AsyncClient(timeout=120) as c:
        while True:
            r = await c.get(f"{DAWARICH_URL}/api/v1/points", params={
                "start_at": str(start_ts), "end_at": str(end_ts),
                "order": "asc", "per_page": "5000", "page": str(page),
            }, headers={"Authorization": f"Bearer {key}", "Accept": "application/json"})
            if r.status_code == 401:
                raise HTTPException(502, "Dawarich: API-Key ungültig")
            if r.status_code != 200:
                detail = r.text[:200].replace("\n", " ").strip()
                if r.status_code == 403 and not detail:
                    detail = "(leere Antwort: Integrations-Proxy lehnt Pfad ab oder Dawarich blockt den Host – Log von dawarich_app prüfen)"
                log.error("Dawarich -> HTTP %s: %s", r.status_code, detail)
                raise HTTPException(502, f"Dawarich: HTTP {r.status_code} {detail}")
            data = r.json()
            out.extend(data)
            if len(out) > MAX_POINTS:
                raise HTTPException(400, f"Mehr als {MAX_POINTS} Punkte – Zeitraum verkleinern")
            total = int(r.headers.get("x-total-pages") or 1)
            if not data or page >= total:
                return out
            page += 1

# ----------------------------- AdventureLog -----------------------------------

def al_client() -> httpx.AsyncClient:
    # Origin/Referer: Das SvelteKit-Frontend von AdventureLog lehnt Datei-Uploads ohne
    # passenden Origin ab. Pfade OHNE Schrägstrich am Ende (sonst HTTP 308).
    return httpx.AsyncClient(base_url=AL_URL, timeout=120, headers={
        "X-API-Key": AL_KEY, "Accept": "application/json",
        "Origin": AL_PUBLIC, "Referer": AL_PUBLIC + "/",
    })


def al_error(r: httpx.Response, what: str):
    detail = r.text[:300].replace("\n", " ")
    log.error("AdventureLog %s -> HTTP %s: %s", what, r.status_code, detail)
    raise HTTPException(502, f"AdventureLog ({what}): HTTP {r.status_code} {detail}")


async def fetch_all(c: httpx.AsyncClient, path: str, what: str, **params) -> list[dict]:
    """Alle Seiten einer Liste (AdventureLog ab 0.14: results/next, höchstens 1000 je Seite)."""
    out, page = [], 1
    while True:
        r = await c.get(path, params={**params, "page": page, "page_size": 1000})
        if r.status_code != 200:
            al_error(r, what)
        data = r.json()
        out.extend(data["results"])
        if not data["next"]:
            return out
        page += 1


async def reverse_geocode(c: httpx.AsyncClient, lat: float, lon: float) -> str | None:
    try:
        r = await c.get("/api/places/reverse", params={"lat": lat, "lon": lon})
        if r.status_code == 200:
            d = r.json()
            return d.get("city") or d.get("location_name") or d.get("display_name")
    except httpx.HTTPError:
        pass
    return None


@app.get("/api/config")
def config():
    return {
        "tz": TZ_NAME,
        "timezones": TIMEZONES,
        "accounts": [{k: a[k] for k in ("id", "name", "mode", "transport", "sport")} for a in ACCOUNTS],
        "transport_types": TRANSPORT_TYPES,
        "sport_types": SPORT_TYPES,
        "adventurelog_url": AL_PUBLIC,
    }


@app.get("/api/options")
async def options():
    async with al_client() as c:
        # Sammlungen: ohne archived=true liefert AdventureLog nur die nicht archivierten
        al_locs, al_active, al_archived = await asyncio.gather(
            fetch_all(c, "/api/locations", "Standorte laden"),
            fetch_all(c, "/api/collections", "Sammlungen laden", archived="false"),
            fetch_all(c, "/api/collections", "Archivierte Sammlungen laden", archived="true"),
        )
    locs = []
    for l in al_locs:
        lat, lon = track._num(l.get("latitude")), track._num(l.get("longitude"))
        if lat is None or lon is None:
            continue
        cat = l.get("category") or {}
        locs.append({"id": l["id"], "name": l.get("name") or "?", "lat": lat, "lon": lon,
                     "icon": cat.get("icon") or "", "category": cat.get("display_name") or ""})
    colls = [{"id": c["id"], "name": c.get("name") or "?",
              "start": c.get("start_date"), "end": c.get("end_date")} for c in al_active + al_archived]
    locs.sort(key=lambda l: l["name"].lower())
    colls.sort(key=lambda c: (c["start"] or ""), reverse=True)
    return {"locations": locs, "collections": colls}

# -------------------------------- Vorschau ------------------------------------

PREVIEWS: dict[str, dict] = {}              # id -> Track; 30 min gültig

def _cleanup_previews():
    now = time.time()
    for k in [k for k, v in PREVIEWS.items() if now - v["created"] > 1800]:
        PREVIEWS.pop(k, None)
    while len(PREVIEWS) > 20:
        PREVIEWS.pop(min(PREVIEWS, key=lambda k: PREVIEWS[k]["created"]))


def local_to_ts(s: str, tz: ZoneInfo) -> int:
    """'2026-11-12T08:30' (Ortszeit der gewählten Zeitzone) -> Unix-Sekunden."""
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        raise HTTPException(400, f"Ungültiges Datum: {s}")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=tz)
    return int(dt.timestamp())


class PreviewIn(BaseModel):
    account: int
    start: str
    end: str
    max_accuracy: float = Field(100, ge=0, le=10000)
    min_distance: float = Field(10, ge=0, le=1000)
    gap_minutes: float = Field(30, ge=0, le=10000)
    tz: str | None = None                       # Zeitzone der Eingabe (Standard: Heimat)


@app.post("/api/preview")
async def preview(body: PreviewIn):
    acc = ACCOUNT_BY_ID.get(body.account)
    if not acc:
        raise HTTPException(400, "Unbekanntes Konto")
    tz_name = body.tz or TZ_NAME
    if tz_name not in TIMEZONE_SET:
        raise HTTPException(400, f"Unbekannte Zeitzone: {tz_name}")
    tz = ZoneInfo(tz_name)
    start_ts, end_ts = local_to_ts(body.start, tz), local_to_ts(body.end, tz)
    if len(body.end) == 16:                    # "…T23:59" ohne Sekunden: ganze Minute einschließen
        end_ts += 59
    if end_ts <= start_ts:
        raise HTTPException(400, "Ende muss nach dem Start liegen")
    if end_ts - start_ts > 62 * 86400:
        raise HTTPException(400, "Zeitraum höchstens 62 Tage")

    raw = await fetch_points(acc["key"], start_ts, end_ts)
    pts = track.parse_points(raw)
    segs, dropped = track.build_segments(pts, body.max_accuracy, body.min_distance, body.gap_minutes)
    st = track.stats(segs)
    result = {"raw_points": len(raw), "dropped": dropped, "stats": st, "lines": track.preview_lines(segs),
              "tz": tz_name}
    if not segs:
        result["preview_id"] = None
        return result

    async with al_client() as c:
        start_name, end_name = await asyncio.gather(
            reverse_geocode(c, st["start"]["lat"], st["start"]["lon"]),
            reverse_geocode(c, st["end"]["lat"], st["end"]["lon"]),
        )
    st["start"]["name"], st["end"]["name"] = start_name, end_name

    _cleanup_previews()
    pid = uuid.uuid4().hex
    PREVIEWS[pid] = {"created": time.time(), "segs": segs, "stats": st, "account": acc,
                     "tz": tz_name, "uploaded": None}
    result["preview_id"] = pid
    return result

# --------------------------------- Upload -------------------------------------

def iso_utc(ts: int) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Endpoint(BaseModel):
    location_id: str | None = None             # bestehender Standort ...
    name: str | None = Field(None, max_length=200)   # ... oder Trackpunkt + Name


class UploadIn(BaseModel):
    preview_id: str
    mode: str                                   # activity | transport
    name: str = Field(min_length=1, max_length=200)
    description: str = Field("", max_length=5000)
    force: bool = False
    # Aktivität
    location_id: str | None = None
    sport_type: str = "General"
    # Transport
    transport_type: str = "car"
    origin: Endpoint | None = None
    destination: Endpoint | None = None
    collection_id: str | None = None


async def get_location(c: httpx.AsyncClient, loc_id: str) -> dict:
    r = await c.get(f"/api/locations/{loc_id}")
    if r.status_code != 200:
        al_error(r, "Standort lesen")
    return r.json()


@app.post("/api/upload")
async def upload(body: UploadIn):
    pv = PREVIEWS.get(body.preview_id)
    if not pv:
        raise HTTPException(410, "Vorschau abgelaufen – bitte neu laden")
    if pv["uploaded"] and not body.force:
        return JSONResponse({"error": "Dieser Track wurde bereits hochgeladen", "url": pv["uploaded"],
                             "duplicate": True}, status_code=409)
    segs, st, acc, tz_name = pv["segs"], pv["stats"], pv["account"], pv["tz"]
    gpx = track.to_gpx(segs, body.name)
    fname = f"{datetime.fromtimestamp(st['start']['ts'], ZoneInfo(tz_name)):%Y-%m-%d_%H%M}_{acc['name']}.gpx"
    fname = "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in fname)

    async with al_client() as c:
        if body.mode == "activity":
            url = await upload_activity(c, body, st, gpx, fname, acc, tz_name)
        elif body.mode == "transport":
            url = await upload_transport(c, body, st, gpx, fname, acc, tz_name)
        else:
            raise HTTPException(400, "Unbekannter Typ")
    pv["uploaded"] = url
    log.info("Hochgeladen (%s, %s): %s", body.mode, acc["name"], url)
    return {"ok": True, "url": url}


async def upload_activity(c, body: UploadIn, st, gpx, fname, acc, tz_name: str) -> str:
    if not body.location_id:
        raise HTTPException(400, "Bitte einen Standort wählen")
    if body.sport_type not in SPORT_TYPES:
        raise HTTPException(400, "Unbekannte Sportart")
    await get_location(c, body.location_id)     # existiert + Zugriff

    notes = f"Import aus Dawarich ({acc['name']})"
    if body.description:
        notes = f"{body.description}\n\n{notes}"
    r = await c.post("/api/visits", json={
        "location": body.location_id,
        "start_date": iso_utc(st["start"]["ts"]), "end_date": iso_utc(st["end"]["ts"]),
        "timezone": tz_name, "notes": notes,
    })
    if r.status_code not in (200, 201):
        al_error(r, "Besuch anlegen")
    visit_id = r.json()["id"]

    data = {
        "visit": visit_id, "name": body.name, "sport_type": body.sport_type,
        "start_date": iso_utc(st["start"]["ts"]), "timezone": tz_name,
        "distance": str(st["distance_m"]), "elapsed_time": str(st["elapsed_s"]),
        "moving_time": str(st["moving_s"]),
    }
    if st["avg_speed_ms"]:
        data["average_speed"] = str(st["avg_speed_ms"])
    if st["max_speed_ms"]:
        data["max_speed"] = str(st["max_speed_ms"])
    r = await c.post("/api/activities", data=data,
                     files={"gpx_file": (fname, gpx, "application/gpx+xml")})
    if r.status_code not in (200, 201):
        await c.delete(f"/api/visits/{visit_id}")   # nichts Halbes zurücklassen
        al_error(r, "Aktivität anlegen")
    return f"{AL_PUBLIC}/locations/{body.location_id}"


async def resolve_endpoint(c, ep: Endpoint | None, point: dict, label: str) -> tuple[str, float, float]:
    if ep and ep.location_id:
        loc = await get_location(c, ep.location_id)
        lat, lon = track._num(loc.get("latitude")), track._num(loc.get("longitude"))
        if lat is None or lon is None:
            raise HTTPException(400, f"{label}: Standort hat keine Koordinaten")
        return loc.get("name") or label, lat, lon
    name = (ep.name if ep else None) or point.get("name") or label
    return name, point["lat"], point["lon"]


async def upload_transport(c, body: UploadIn, st, gpx, fname, acc, tz_name: str) -> str:
    if body.transport_type not in TRANSPORT_TYPES:
        raise HTTPException(400, "Unbekanntes Verkehrsmittel")
    if not body.collection_id:                  # ohne Sammlung in AdventureLog kaum auffindbar (readme.md)
        raise HTTPException(400, "Bitte eine Sammlung wählen")
    o_name, o_lat, o_lon = await resolve_endpoint(c, body.origin, st["start"], "Start")
    d_name, d_lat, d_lon = await resolve_endpoint(c, body.destination, st["end"], "Ziel")
    desc = f"Import aus Dawarich ({acc['name']})"
    if body.description:
        desc = f"{body.description}\n\n{desc}"
    payload = {
        "type": body.transport_type, "name": body.name, "description": desc,
        "date": iso_utc(st["start"]["ts"]), "end_date": iso_utc(st["end"]["ts"]),
        "start_timezone": tz_name, "end_timezone": tz_name,
        "from_location": o_name[:200], "to_location": d_name[:200],
        "origin_latitude": round(o_lat, 6), "origin_longitude": round(o_lon, 6),
        "destination_latitude": round(d_lat, 6), "destination_longitude": round(d_lon, 6),
        "is_public": False, "collection": body.collection_id,
    }
    r = await c.post("/api/transportations", json=payload)
    if r.status_code not in (200, 201):
        al_error(r, "Transport anlegen")
    tid = r.json()["id"]

    r = await c.post("/api/attachments",
                     data={"content_type": "transportation", "object_id": tid, "name": body.name[:200]},
                     files={"file": (fname, gpx, "application/gpx+xml")})
    if r.status_code not in (200, 201):
        await c.delete(f"/api/transportations/{tid}")
        al_error(r, "GPX anhängen")
    return f"{AL_PUBLIC}/transportations/{tid}"
