"use strict";
document.getElementById("form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const btn = document.getElementById("btn"), out = document.getElementById("msg");
  btn.disabled = true; out.innerHTML = "";
  try {
    const r = await fetch("/api/login", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Requested-With": "adventureimport" },
      body: JSON.stringify({ password: document.getElementById("pw").value }),
    });
    if (r.ok) { location.href = "/"; return; }
    let text = `HTTP ${r.status}`;
    try { text = (await r.json()).error || text; } catch { /* leer */ }
    const d = document.createElement("div"); d.className = "msg err"; d.textContent = text; out.appendChild(d);
  } finally {
    btn.disabled = false;
  }
});
