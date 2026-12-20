"""Dawarich-Punkte -> gefilterter Track (Segmente), Kennzahlen und GPX."""

import math
from dataclasses import dataclass
from datetime import datetime, timezone
from xml.sax.saxutils import escape


@dataclass
class Pt:
    lat: float
    lon: float
    ts: int                     # Unix-Sekunden (UTC)
    ele: float | None = None
    acc: float | None = None


def haversine(a: Pt, b: Pt) -> float:
    """Abstand in Metern."""
    r = 6371008.8
    p1, p2 = math.radians(a.lat), math.radians(b.lat)
    dp, dl = p2 - p1, math.radians(b.lon - a.lon)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(h)))


def _num(v):
    try:
        f = float(v)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def parse_points(raw: list[dict]) -> list[Pt]:
    """Dawarich-JSON -> Pt, ungültige Punkte verwerfen, nach Zeit sortieren, doppelte Zeitstempel entfernen."""
    pts = []
    for p in raw:
        lat, lon, ts = _num(p.get("latitude")), _num(p.get("longitude")), _num(p.get("timestamp"))
        if lat is None or lon is None or ts is None:
            continue
        if not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
            continue
        pts.append(Pt(lat, lon, int(ts), _num(p.get("altitude")), _num(p.get("accuracy"))))
    pts.sort(key=lambda p: p.ts)
    out, last_ts = [], None
    for p in pts:
        if p.ts != last_ts:
            out.append(p)
            last_ts = p.ts
    return out


def build_segments(pts: list[Pt], max_accuracy: float, min_distance: float,
                   gap_minutes: float, max_speed_kmh: float = 300.0) -> tuple[list[list[Pt]], dict]:
    """Filtert Ausreißer/Stillstand und teilt bei Zeitlücken in Segmente.

    max_accuracy  0 = aus; Punkte mit schlechterer Genauigkeit (m) fallen weg
    min_distance  0 = aus; Punkte näher als X m am letzten behaltenen fallen weg (Stillstand-Zittern)
    gap_minutes   0 = nie trennen; größere Zeitlücken beginnen ein neues Segment
    """
    dropped = {"accuracy": 0, "speed": 0, "stationary": 0}
    segs: list[list[Pt]] = []
    cur: list[Pt] = []
    last: Pt | None = None
    vmax = max_speed_kmh / 3.6
    speed_run = 0                              # aufeinanderfolgende Sprünge
    for p in pts:
        if max_accuracy and p.acc is not None and p.acc > max_accuracy:
            dropped["accuracy"] += 1
            continue
        if last is not None:
            dt = p.ts - last.ts
            d = haversine(last, p)
            if gap_minutes and dt > gap_minutes * 60:
                if len(cur) >= 2:
                    segs.append(cur)
                cur, last = [p], p
                continue
            if dt > 0 and d / dt > vmax and speed_run < 5:
                dropped["speed"] += 1          # Sprung (GPS-Fehler)
                speed_run += 1
                continue
            # 5 "Sprünge" in Folge: dann war eher der letzte behaltene Punkt falsch -> weiter ab hier
            speed_run = 0
            if min_distance and d < min_distance:
                dropped["stationary"] += 1
                continue
        cur.append(p)
        last = p
    if len(cur) >= 2:
        segs.append(cur)
    return segs, dropped


def stats(segs: list[list[Pt]]) -> dict:
    dist = moving = 0.0
    speeds = []
    for s in segs:
        for a, b in zip(s, s[1:]):
            d, dt = haversine(a, b), b.ts - a.ts
            dist += d
            if dt > 0:
                v = d / dt
                if v >= 0.5:                   # >= 1,8 km/h gilt als Bewegung
                    moving += dt
                if dt >= 5:                    # sehr kurze Intervalle sind zu verrauscht
                    speeds.append(v)
    # Höchstgeschwindigkeit = 99. Perzentil, damit einzelne GPS-Ausreißer nicht zählen
    speeds.sort()
    vmax = speeds[min(len(speeds) - 1, int(len(speeds) * 0.99))] if speeds else 0.0
    if not segs:
        return {"points": 0, "segments": 0, "distance_m": 0, "elapsed_s": 0, "moving_s": 0,
                "avg_speed_ms": None, "max_speed_ms": None}
    first, last = segs[0][0], segs[-1][-1]
    return {
        "points": sum(len(s) for s in segs),
        "segments": len(segs),
        "distance_m": round(dist, 1),
        "elapsed_s": last.ts - first.ts,
        "moving_s": int(moving),
        "avg_speed_ms": round(dist / moving, 3) if moving else None,
        "max_speed_ms": round(vmax, 3) if vmax else None,
        "start": {"lat": first.lat, "lon": first.lon, "ts": first.ts},
        "end": {"lat": last.lat, "lon": last.lon, "ts": last.ts},
    }


def preview_lines(segs: list[list[Pt]], max_points: int = 4000) -> list[list[list[float]]]:
    """Ausgedünnte Koordinaten für die Kartenvorschau (Anfang/Ende je Segment bleiben)."""
    total = sum(len(s) for s in segs) or 1
    step = max(1, math.ceil(total / max_points))
    lines = []
    for s in segs:
        line = [[round(p.lat, 6), round(p.lon, 6)] for p in s[::step]]
        if (len(s) - 1) % step:
            line.append([round(s[-1].lat, 6), round(s[-1].lon, 6)])
        lines.append(line)
    return lines


def _iso(ts: int) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def to_gpx(segs: list[list[Pt]], name: str) -> bytes:
    out = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<gpx version="1.1" creator="adventureimport" xmlns="http://www.topografix.com/GPX/1/1">',
        f"<metadata><name>{escape(name)}</name><time>{_iso(segs[0][0].ts)}</time></metadata>",
        f"<trk><name>{escape(name)}</name>",
    ]
    for s in segs:
        out.append("<trkseg>")
        for p in s:
            ele = f"<ele>{p.ele:.1f}</ele>" if p.ele is not None else ""
            out.append(f'<trkpt lat="{p.lat:.7f}" lon="{p.lon:.7f}">{ele}<time>{_iso(p.ts)}</time></trkpt>')
        out.append("</trkseg>")
    out.append("</trk></gpx>")
    return "\n".join(out).encode()
