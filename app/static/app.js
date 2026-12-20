"use strict";

const $ = (id) => document.getElementById(id);
const TRANSPORT_DE = { car: "Auto / Wohnmobil", walking: "Zu Fuß", bike: "Fahrrad", train: "Zug", bus: "Bus",
  boat: "Boot / Fähre", plane: "Flugzeug", other: "Sonstiges" };
const SPORT_DE = { General: "Allgemein", Walk: "Spaziergang", Hike: "Wanderung", Run: "Laufen", TrailRun: "Trailrun",
  Ride: "Radfahren", MountainBikeRide: "Mountainbike", GravelRide: "Gravel", EBikeRide: "E-Bike",
  EMountainBikeRide: "E-Mountainbike", Canoeing: "Kanu", Kayaking: "Kajak", StandUpPaddling: "SUP", Rowing: "Rudern",
  Sailing: "Segeln", Swim: "Schwimmen", Surfing: "Surfen", Windsurfing: "Windsurfen", Kitesurfing: "Kitesurfen",
  AlpineSki: "Ski alpin", BackcountrySki: "Skitour", NordicSki: "Langlauf", Snowboard: "Snowboard",
  Snowshoe: "Schneeschuh", IceSkate: "Eislaufen", InlineSkate: "Inlineskaten", RockClimbing: "Klettern",
  Golf: "Golf", Skateboard: "Skateboard", Wheelchair: "Rollstuhl", Handcycle: "Handbike", Workout: "Training" };

let cfg, opts = { locations: [], collections: [] }, pv = null, mode = "activity", nameEdited = false;

// ------------------------------------------------------------------ Hilfen
async function api(path, body) {
  const init = body === undefined ? {} : {
    method: "POST", body: JSON.stringify(body),
    headers: { "Content-Type": "application/json", "X-Requested-With": "adventureimport" },
  };
  const r = await fetch(path, init);
  if (r.status === 401 && path !== "/api/login") { location.href = "/login"; throw new Error("Nicht angemeldet"); }
  let data = null;
  try { data = await r.json(); } catch { /* leer */ }
  if (!r.ok) {
    const err = new Error((data && (data.error || data.detail)) || `HTTP ${r.status}`);
    err.status = r.status; err.data = data;
    throw err;
  }
  return data;
}
function msg(el, text, kind = "err") {
  el.innerHTML = "";
  if (!text) return;
  const d = document.createElement("div");
  d.className = `msg ${kind}`;
  if (text instanceof Node) d.appendChild(text); else d.textContent = text;
  el.appendChild(d);
}
function busy(btn, on, label) {
  btn.disabled = on;
  if (on) { btn.dataset.label = btn.textContent; btn.innerHTML = `<span class="spinner"></span>${label}`; }
  else if (btn.dataset.label) btn.textContent = btn.dataset.label;
}
const pad = (n) => String(n).padStart(2, "0");
// Zeitzonen: Eingabe gilt in der gewählten Zeitzone (#tz), Anzeige in der Zeitzone der Vorschau
const curTz = () => $("tz").value || cfg.tz;
const viewTz = () => (pv && pv.tz) || curTz();
// Uhrzeit "an der Wand" in einer Zeitzone: "YYYY-MM-DDTHH:MM"
function wall(date, tz) {
  return new Intl.DateTimeFormat("sv-SE", { timeZone: tz, year: "numeric", month: "2-digit", day: "2-digit",
    hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(date).replace(" ", "T");
}
function dayShift(day, n) {            // "YYYY-MM-DD" ± n Tage
  const [y, m, d] = day.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d + n)).toISOString().slice(0, 10);
}
function tzOffset(tz) {                // "UTC+2", "UTC−3:30", "UTC±0"
  try {
    const p = new Intl.DateTimeFormat("en-US", { timeZone: tz, timeZoneName: "shortOffset" })
      .formatToParts(new Date()).find((x) => x.type === "timeZoneName").value;
    return p === "GMT" ? "UTC±0" : p.replace("GMT", "UTC").replace("-", "−");
  } catch { return ""; }
}
function fmtTs(ts) {
  const tz = viewTz();
  const o = { timeZone: tz, day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" };
  const t = new Intl.DateTimeFormat("de-DE", o).format(new Date(ts * 1000));
  return tz === cfg.tz ? t : `${t} (${tz.split("/").pop().replace(/_/g, " ")}, ${tzOffset(tz)})`;
}
function fmtDate(ts) {
  return new Intl.DateTimeFormat("de-DE", { timeZone: viewTz(), day: "2-digit", month: "2-digit", year: "numeric" }).format(new Date(ts * 1000));
}
function fmtDur(s) {
  const h = Math.floor(s / 3600), m = Math.round((s % 3600) / 60);
  if (h >= 48) return `${Math.floor(h / 24)} d ${h % 24} h`;
  return h ? `${h} h ${pad(m)} min` : `${m} min`;
}
const fmtKm = (m) => (m / 1000).toLocaleString("de-DE", { maximumFractionDigits: m < 10000 ? 2 : 1 }) + " km";
function dist(a, b) {
  const R = 6371008.8, r = Math.PI / 180;
  const dLat = (b.lat - a.lat) * r, dLon = (b.lon - a.lon) * r;
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(a.lat * r) * Math.cos(b.lat * r) * Math.sin(dLon / 2) ** 2;
  return 2 * R * Math.asin(Math.min(1, Math.sqrt(h)));
}
function option(value, text) { const o = document.createElement("option"); o.value = value; o.textContent = text; return o; }

// ------------------------------------------------------------------ Karte
const map = L.map("map", { zoomControl: true }).setView([51.1, 10.4], 5);
L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 19, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
}).addTo(map);
const trackLayer = L.layerGroup().addTo(map);
const css = getComputedStyle(document.documentElement);

function drawTrack(lines, st) {
  trackLayer.clearLayers();
  if (!lines.length) return;
  const color = css.getPropertyValue("--track").trim() || "#d1495b";
  const all = [];
  for (const l of lines) { L.polyline(l, { color, weight: 4, opacity: .85 }).addTo(trackLayer); all.push(...l); }
  L.circleMarker([st.start.lat, st.start.lon], { radius: 8, color: "#fff", weight: 2, fillColor: "#2e9b5f", fillOpacity: 1 }).addTo(trackLayer);
  L.circleMarker([st.end.lat, st.end.lon], { radius: 8, color: "#fff", weight: 2, fillColor: "#d1495b", fillOpacity: 1 }).addTo(trackLayer);
  map.fitBounds(L.latLngBounds(all), { padding: [24, 24] });
}
window.addEventListener("resize", () => map.invalidateSize());

// --------------------------------------------------------------- Standortwahl
// Liste nach Entfernung zum Bezugspunkt sortiert, mit Suchfeld; optional Eintrag "Trackpunkt".
function picker(selectId, filterId, { ref, autoLabel, onChange }) {
  const sel = $(selectId), filter = $(filterId);
  const render = () => {
    const keep = sel.value, q = filter.value.trim().toLowerCase();
    sel.innerHTML = "";
    sel.appendChild(option("", autoLabel()));
    let list = opts.locations.map((l) => ({ ...l, d: ref() ? dist(ref(), l) : null }));
    if (q) list = list.filter((l) => (l.name + " " + l.category).toLowerCase().includes(q));
    list.sort((a, b) => (a.d ?? 0) - (b.d ?? 0) || a.name.localeCompare(b.name, "de"));
    for (const l of list.slice(0, 300)) {
      const d = l.d == null ? "" : ` · ${l.d < 1000 ? Math.round(l.d) + " m" : fmtKm(l.d)}`;
      sel.appendChild(option(l.id, `${l.icon ? l.icon + " " : ""}${l.name}${d}`));
    }
    if ([...sel.options].some((o) => o.value === keep)) sel.value = keep;
    onChange && onChange();
  };
  filter.addEventListener("input", render);
  sel.addEventListener("change", () => onChange && onChange());
  return {
    render,
    // nächstgelegenen Standort vorwählen, wenn er näher als maxM liegt
    // (onlyIds: nur unter diesen Standorten suchen; ohne Treffer bleibt die Auswahl dann wie sie ist)
    preselect(maxM, onlyIds = null) {
      filter.value = ""; render();
      const r = ref(); if (!r) return;
      let best = null;
      for (const l of opts.locations) {
        if (onlyIds && !onlyIds.has(l.id)) continue;
        const d = dist(r, l); if (d <= maxM && (!best || d < best.d)) best = { id: l.id, d };
      }
      if (best || !onlyIds) sel.value = best ? best.id : "";
      onChange && onChange();
    },
    label() {
      if (!sel.value) return null;
      const l = opts.locations.find((x) => x.id === sel.value);
      return l ? l.name : null;
    },
  };
}

const actPicker = picker("act-loc", "act-loc-filter", {
  ref: () => pv && pv.stats.start, autoLabel: () => "— Standort wählen —", onChange: autoName,
});
const fromPicker = picker("from", "from-filter", {
  ref: () => pv && pv.stats.start,
  autoLabel: () => `📍 Erster Trackpunkt${pv && pv.stats.start.name ? " (" + pv.stats.start.name + ")" : ""}`,
  onChange: () => { $("from-name").classList.toggle("hidden", !!$("from").value); autoName(); },
});
const toPicker = picker("to", "to-filter", {
  ref: () => pv && pv.stats.end,
  autoLabel: () => `📍 Letzter Trackpunkt${pv && pv.stats.end.name ? " (" + pv.stats.end.name + ")" : ""}`,
  onChange: () => { $("to-name").classList.toggle("hidden", !!$("to").value); autoName(); },
});
$("from-name").addEventListener("input", autoName);
$("to-name").addEventListener("input", autoName);

function autoName() {
  if (nameEdited || !pv) return;
  if (mode === "transport") {
    const a = fromPicker.label() || $("from-name").value.trim() || "Start";
    const b = toPicker.label() || $("to-name").value.trim() || "Ziel";
    $("name").value = a === b ? `${a} (${fmtDate(pv.stats.start.ts)})` : `${a} → ${b}`;
  } else {
    const loc = actPicker.label();
    $("name").value = `${SPORT_DE[$("sport").value] || $("sport").value} ${fmtDate(pv.stats.start.ts)}${loc ? " · " + loc : ""}`;
  }
}
$("name").addEventListener("input", () => { nameEdited = $("name").value.trim() !== ""; });
$("sport").addEventListener("change", autoName);

function setMode(m) {
  mode = m;
  document.querySelectorAll(".seg button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.mode === m)));
  $("f-activity").classList.toggle("hidden", m !== "activity");
  $("f-transport").classList.toggle("hidden", m !== "transport");
  autoName();
}
document.querySelectorAll(".seg button").forEach((b) => b.addEventListener("click", () => setMode(b.dataset.mode)));

// ------------------------------------------------------------------ Zeitraum
// Standard: ein ganzer Tag (00:00–23:59). Ändert man den Start, springt das Ende auf
// denselben Tag 23:59 – außer das Ende wurde von Hand auf einen späteren Zeitpunkt gestellt.
let endEdited = false;
function setRange(q) {                 // "heute" usw. gelten in der gewählten Zeitzone
  const tz = curTz(), nowW = wall(new Date(), tz), today = nowW.slice(0, 10);
  let s, e;
  if (q === "today") { s = today + "T00:00"; e = today + "T23:59"; }
  else if (q === "yesterday") { const y = dayShift(today, -1); s = y + "T00:00"; e = y + "T23:59"; }
  else if (q === "24h") { s = wall(new Date(Date.now() - 86400000), tz); e = nowW; }
  else if (q === "7d") { s = dayShift(today, -6) + "T00:00"; e = today + "T23:59"; }
  $("start").value = s; $("end").value = e;
  endEdited = false;
}

// ------------------------------------------------------------------ Zeitzone
const TZ_REGIONS = { Africa: "Afrika", America: "Amerika", Antarctica: "Antarktis", Arctic: "Arktis", Asia: "Asien",
  Atlantic: "Atlantik", Australia: "Australien", Europe: "Europa", Indian: "Indischer Ozean", Pacific: "Pazifik" };
const RECENT_KEY = "adventureimport.recentTz";
function recentTz() {
  try { return JSON.parse(localStorage.getItem(RECENT_KEY) || "[]").filter((z) => cfg.timezones.includes(z)); }
  catch { return []; }
}
function rememberTz(tz) {
  if (tz === cfg.tz) return;
  try { localStorage.setItem(RECENT_KEY, JSON.stringify([tz, ...recentTz().filter((z) => z !== tz)].slice(0, 5))); }
  catch { /* privates Fenster o. ä. */ }
}
function fillTimezones() {
  const sel = $("tz"), keep = sel.value || cfg.tz;
  const label = (z) => `${z.split("/").slice(1).join(" / ").replace(/_/g, " ") || z} (${tzOffset(z)})`;
  const group = (name, zones) => {
    if (!zones.length) return;
    const g = document.createElement("optgroup"); g.label = name;
    for (const z of zones) g.appendChild(option(z, label(z)));
    sel.appendChild(g);
  };
  sel.innerHTML = "";
  group("Heimat", [cfg.tz]);
  group("Zuletzt verwendet", recentTz());
  const byRegion = {};
  // "Etc/GMT+5" usw. auslassen: das Vorzeichen ist dort umgekehrt (= UTC−5) und verwirrt nur
  for (const z of cfg.timezones) if (!z.startsWith("Etc/")) (byRegion[z.split("/")[0]] ||= []).push(z);
  for (const r of Object.keys(byRegion).sort((a, b) => (TZ_REGIONS[a] || a).localeCompare(TZ_REGIONS[b] || b, "de")))
    group(TZ_REGIONS[r] || r, byRegion[r]);
  sel.value = keep;
  tzHint();
}
function tzHint() {
  const tz = curTz();
  $("tz-hint").textContent = tz === cfg.tz ? ""
    : `Start und Ende gelten als Ortszeit in ${tz.split("/").pop().replace(/_/g, " ")} (${tzOffset(tz)}).`;
}
$("tz").addEventListener("change", tzHint);
document.querySelectorAll("#quick button").forEach((b) => b.addEventListener("click", () => setRange(b.dataset.q)));
$("start").addEventListener("change", () => {
  const s = $("start").value;                       // "YYYY-MM-DDTHH:MM"
  if (!s) return;
  if (!endEdited || !$("end").value || $("end").value <= s) $("end").value = s.slice(0, 10) + "T23:59";
});
$("end").addEventListener("change", () => { endEdited = true; });

function applyAccountDefaults() {
  const a = cfg.accounts.find((x) => String(x.id) === $("account").value);
  if (!a) return;
  $("ttype").value = a.transport; $("sport").value = a.sport;
  setMode(a.mode);
}
$("account").addEventListener("change", applyAccountDefaults);

// ------------------------------------------------------------------ Vorschau
$("btn-preview").addEventListener("click", async () => {
  const btn = $("btn-preview");
  msg($("msg-preview"), ""); msg($("msg-upload"), "");
  busy(btn, true, "Lade Punkte …");
  try {
    const r = await api("/api/preview", {
      account: Number($("account").value), start: $("start").value, end: $("end").value,
      max_accuracy: Number($("max_accuracy").value || 0), min_distance: Number($("min_distance").value || 0),
      gap_minutes: Number($("gap_minutes").value || 0), tz: curTz(),
    });
    rememberTz(r.tz);
    const st = r.stats;
    if (!r.preview_id) {
      pv = null; trackLayer.clearLayers();
      $("preview-info").classList.add("hidden"); $("card-upload").classList.add("hidden");
      $("preview-empty").classList.remove("hidden");
      $("preview-empty").textContent = r.raw_points
        ? `${r.raw_points} Punkte gefunden, nach den Filtern bleibt kein Track übrig.`
        : "Keine Punkte in diesem Zeitraum.";
      return;
    }
    pv = r; nameEdited = false;
    $("preview-empty").classList.add("hidden"); $("preview-info").classList.remove("hidden");
    $("card-upload").classList.remove("hidden");
    $("s-dist").textContent = fmtKm(st.distance_m);
    $("s-dur").textContent = fmtDur(st.elapsed_s);
    $("s-move").textContent = fmtDur(st.moving_s);
    $("s-pts").textContent = st.points.toLocaleString("de-DE");
    $("s-start").textContent = `${fmtTs(st.start.ts)}${st.start.name ? " · " + st.start.name : ""}`;
    $("s-end").textContent = `${fmtTs(st.end.ts)}${st.end.name ? " · " + st.end.name : ""}`;
    const dr = r.dropped, n = dr.accuracy + dr.speed + dr.stationary;
    $("s-dropped").textContent = `${r.raw_points.toLocaleString("de-DE")} Rohpunkte, ${n.toLocaleString("de-DE")} gefiltert`
      + ` (Genauigkeit ${dr.accuracy}, Sprünge ${dr.speed}, Stillstand ${dr.stationary})`
      + (st.segments > 1 ? ` · ${st.segments} Abschnitte` : "");
    drawTrack(r.lines, st);

    $("from-name").value = st.start.name || ""; $("to-name").value = st.end.name || "";
    actPicker.preselect(1000);
    fromPicker.preselect(300);
    toPicker.preselect(300);
    preselectCollection();
    autoName();
    if (window.matchMedia("(max-width: 899px)").matches) $("card-preview").scrollIntoView({ behavior: "smooth" });
  } catch (e) {
    msg($("msg-preview"), e.message);
  } finally {
    busy(btn, false);
    setTimeout(() => map.invalidateSize(), 50);
  }
});

// ------------------------------------------------------------------ Upload
$("btn-upload").addEventListener("click", () => doUpload(false));

async function doUpload(force) {
  if (!pv) return;
  const btn = $("btn-upload");
  msg($("msg-upload"), "");
  const body = {
    preview_id: pv.preview_id, mode, force,
    name: $("name").value.trim(), description: $("desc").value.trim(),
  };
  if (!body.name) return msg($("msg-upload"), "Bitte einen Namen eingeben.");
  if (mode === "activity") {
    body.location_id = $("act-loc").value;
    body.sport_type = $("sport").value;
    if (!body.location_id) return msg($("msg-upload"), "Bitte einen Standort wählen.");
  } else {
    body.transport_type = $("ttype").value;
    body.origin = $("from").value ? { location_id: $("from").value } : { name: $("from-name").value.trim() };
    body.destination = $("to").value ? { location_id: $("to").value } : { name: $("to-name").value.trim() };
    body.collection_id = $("collection").value;
    if (!body.collection_id) return msg($("msg-upload"), "Bitte eine Sammlung wählen. Fehlt sie, in AdventureLog anlegen und oben neu laden.");
  }
  busy(btn, true, "Lade hoch …");
  try {
    const r = await api("/api/upload", body);
    const frag = document.createDocumentFragment();
    frag.append("Hochgeladen. ");
    const a = document.createElement("a"); a.href = r.url; a.target = "_blank"; a.rel = "noopener";
    a.textContent = "In AdventureLog öffnen"; frag.append(a);
    msg($("msg-upload"), frag, "ok");
  } catch (e) {
    if (e.status === 409 && e.data && e.data.duplicate) {
      if (confirm("Dieser Track wurde schon hochgeladen. Trotzdem noch einmal hochladen?")) { busy(btn, false); return doUpload(true); }
      msg($("msg-upload"), "Nicht erneut hochgeladen.");
    } else {
      msg($("msg-upload"), e.message);
    }
  } finally {
    busy(btn, false);
  }
}

// ------------------------------------------------- Standorte/Sammlungen laden
function fillCollections() {
  const sel = $("collection"), keep = sel.value;
  sel.innerHTML = "";
  sel.appendChild(option("", "— Sammlung wählen —"));
  for (const c of opts.collections) sel.appendChild(option(c.id, c.name));
  if ([...sel.options].some((o) => o.value === keep)) sel.value = keep;
}

// Sammlung vorwählen, deren Zeitraum den Trackstart (Ortszeit) enthält
function preselectCollection() {
  if (!pv) return;
  const day = wall(new Date(pv.stats.start.ts * 1000), pv.tz).slice(0, 10);
  const c = opts.collections.find((x) => x.start && x.end && x.start <= day && day <= x.end);
  $("collection").value = c ? c.id : "";
}

// Nach dem Neuladen: Auswahlen bleiben erhalten. Steht ein Feld noch auf
// "Trackpunkt"/"wählen", wird ein NEU hinzugekommener naher Standort vorgewählt.
function refreshPickers(newIds) {
  for (const [p, id, maxM] of [[actPicker, "act-loc", 1000], [fromPicker, "from", 300], [toPicker, "to", 300]]) {
    if (pv && !$(id).value && newIds.size) p.preselect(maxM, newIds); else p.render();
  }
}

$("btn-reload").addEventListener("click", async () => {
  const btn = $("btn-reload"), before = new Set(opts.locations.map((l) => l.id));
  msg($("msg-reload"), "");
  busy(btn, true, "Lade …");
  try {
    opts = await api("/api/options");
    fillCollections();
    if (!$("collection").value) preselectCollection();
    const newIds = new Set(opts.locations.filter((l) => !before.has(l.id)).map((l) => l.id));
    refreshPickers(newIds);
    const added = newIds.size;
    msg($("msg-reload"), `${opts.locations.length} Standorte geladen` + (added ? `, ${added} neu` : ", keine neuen"), "ok");
    setTimeout(() => msg($("msg-reload"), ""), 5000);
  } catch (e) {
    msg($("msg-reload"), "AdventureLog nicht erreichbar: " + e.message);
  } finally {
    busy(btn, false);
  }
});

// ------------------------------------------------------------------ Start
$("logout").addEventListener("click", async () => { await api("/api/logout", {}); location.href = "/login"; });

(async function init() {
  try {
    cfg = await api("/api/config");
  } catch (e) { msg($("msg-preview"), e.message); return; }
  for (const a of cfg.accounts) $("account").appendChild(option(a.id, a.name));
  for (const t of cfg.transport_types) $("ttype").appendChild(option(t, TRANSPORT_DE[t] || t));
  for (const s of cfg.sport_types) $("sport").appendChild(option(s, SPORT_DE[s] || s));
  applyAccountDefaults();
  fillTimezones();
  setRange("today");
  try {
    opts = await api("/api/options");
  } catch (e) {
    msg($("msg-preview"), "AdventureLog nicht erreichbar: " + e.message);
  }
  fillCollections();
  actPicker.render(); fromPicker.render(); toPicker.render();
})();
