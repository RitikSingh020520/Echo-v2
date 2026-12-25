"use strict";
const $ = (s, r = document) => r.querySelector(s);
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
const S = { snap: null, status: "idle", level: 0, levels: new Array(48).fill(0), tel: null, heard: [], ws: null, ripple: 0 };

/* ---------- websocket ---------- */
function connect() {
  const ws = new WebSocket(`ws://${location.host}/ws`);
  S.ws = ws;
  ws.onopen = () => toast("Echo se connect ho gaya");
  ws.onclose = () => { S.status = "offline"; renderStatus(); setTimeout(connect, 1500); };
  ws.onmessage = (ev) => handle(JSON.parse(ev.data));
}
const send = (o) => S.ws && S.ws.readyState === 1 && S.ws.send(JSON.stringify(o));

function handle(m) {
  switch (m.type) {
    case "snapshot": { const first = !S.snap; S.snap = m; S.status = m.status; if (first) m.history.forEach(h => addMsg(h.role === "user" ? "u" : "e", h.text, h.channel, true)); renderAll(); break; }
    case "status": S.status = m.status; renderStatus(); break;
    case "level": S.level = m.v; break;
    case "telemetry": S.tel = m; renderMeters(); break;
    case "transcript": addMsg("u", m.text, m.channel, false, m.score); break;
    case "reply": addMsg("e", m.text, m.channel); $("#lastReply").textContent = "“" + m.text.slice(0, 400) + "”"; break;
    case "log": toast(m.text); break;
    case "tool": addSys(`⚙ ${m.name} ${m.args}`); break;
    case "notice": toast(m.text, m.level); break;
    case "pending": S.snap.pending = m.items; renderApprovals(); renderOverview(); break;
    case "task": upsertTask(m); break;
    case "memory": fetch("/api/snapshot").then(r => r.json()).then(s => { Object.assign(S.snap, s); renderMemory(); renderShortcuts(); renderOverview(); }); break;
    case "timing": addSys(`⏱ ${m.total} ms  (voice-check ${m.verify ?? "-"} · sunna ${m.stt ?? "-"} · AI ${m.llm ?? "-"})`); break;
    case "heard": S.heard.unshift(m); S.heard = S.heard.slice(0, 12); renderHeard(); break;
    case "ignored": addSys(`(wake word nahi mila, ignore: “${m.text}”)`); break;
    case "show": $("#showTitle").textContent = m.title; $("#showBody").textContent = m.content; $("#showDlg").showModal(); break;
    case "enroll": renderEnroll(m); break;
  }
  if (m.type === "snapshot") $("#feed").scrollTop = 1e9;
}

/* ---------- feed ---------- */
function addMsg(who, text, channel, quiet, score) {
  const d = el("div", "msg " + who, text);
  const meta = (channel === "voice" ? "🎙 voice" : "⌨ text") + (score != null ? ` · match ${score}` : "");
  d.appendChild(el("small", null, meta));
  const f = $("#feed"); f.appendChild(d);
  while (f.children.length > 40) f.firstChild.remove();
  if (!quiet) f.scrollTop = f.scrollHeight;
}
function addSys(t) { const d = el("div", "msg sys", t); const f = $("#feed"); f.appendChild(d); f.scrollTop = f.scrollHeight; }
function toast(text, level) {
  if (!text) return;
  const t = el("div", "toast " + (level || ""), text); $("#toasts").appendChild(t);
  setTimeout(() => t.remove(), level === "error" ? 9000 : 4500);
}

/* ---------- render ---------- */
const LABEL = { idle: "Mic off", listening: "Listening…", thinking: "Thinking…", speaking: "Speaking…", sleeping: "Sleeping — “Echo jago”", enrolling: "Registering your voice…", offline: "Offline" };
function renderStatus() {
  let txt = LABEL[S.status] || S.status;
  const lk = S.snap && S.snap.lock;
  if (S.status === "listening" && lk && lk.enabled && !lk.enrolled) txt = "Voice not registered — Settings";
  $("#pill").textContent = txt;
  $("#stateText").textContent = S.status === "offline" ? "Offline" : (S.status === "idle" ? "Online · mic off" : "Online");
  const dot = $("#dot"); dot.className = S.status === "offline" ? "" : (["thinking", "speaking"].includes(S.status) ? "busy" : "on");
  $("#micBtn").classList.toggle("off", S.status === "idle" || S.status === "offline");
  renderChips();
}
function chip(label, cls) { const c = el("span", "chip " + cls); c.append(el("i"), document.createTextNode(label)); return c; }
function renderChips() {
  const s = S.snap; const box = $("#chips"); box.replaceChildren(); if (!s) return;
  box.append(chip("Grok", s.providers.grok ? "ok" : "warn"), chip("Voice", s.providers.voice ? "ok" : "warn"),
    chip(!s.lock.enabled ? "Lock off" : s.lock.enrolled ? "My voice only" : "Voice not registered", !s.lock.enabled ? "warn" : s.lock.enrolled ? "ok" : "bad"));
  if (s.dry) box.append(chip("Dry-run", "warn"));
}
const ICON = {
  yt: '<path d="M3 8a3 3 0 0 1 3-3h12a3 3 0 0 1 3 3v8a3 3 0 0 1-3 3H6a3 3 0 0 1-3-3zM10 9v6l5-3z"/>',
  play: '<path d="M8 5v14l11-7zM3 5v14"/>', cam: '<path d="M4 8h3l2-3h6l2 3h3v11H4zM12 17a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7z"/>',
  code: '<path d="M8 8l-5 4 5 4M16 8l5 4-5 4M14 5l-4 14"/>', lock: '<rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
  cpu: '<rect x="6" y="6" width="12" height="12" rx="2"/><path d="M9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4"/>'
};
const ACTIONS = [
  ["YouTube", "yt", "open_url", { url: "https://www.youtube.com" }], ["Play / Pause", "play", "media_key", { action: "play_pause" }],
  ["Screenshot", "cam", "screenshot", {}], ["VS Code", "code", "open_app", { name: "vs code" }],
  ["Lock screen", "lock", "lock_screen", {}], ["System info", "cpu", "system_info", {}]
];
function renderActions() {
  const box = $("#actions"); box.replaceChildren();
  ACTIONS.forEach(([label, ic, tool, args]) => {
    const b = el("button"); b.innerHTML = `<svg viewBox="0 0 24 24">${ICON[ic]}</svg>`; b.append(label);
    b.onclick = () => send({ type: "action", tool, args }); box.append(b);
  });
}
function renderShortcuts() {
  const box = $("#shortcuts"); box.replaceChildren(); const r = Object.keys((S.snap && S.snap.routines) || {});
  if (!r.length) { box.append(el("span", "empty", "Abhi koi nahi. Bolo: “yaad rakho kaam shuru matlab chrome kholo aur vs code kholo”")); return; }
  r.forEach(n => { const b = el("button", "chipbtn", n); b.onclick = () => send({ type: "text", text: n }); box.append(b); });
}
function meter(label, val, extra) {
  const m = el("div", "meter"); m.append(el("span", null, extra || ""), el("span", null, label));
  const bar = el("div", "bar"); const i = el("i"); i.style.width = (val == null ? 0 : val) + "%"; bar.append(i);
  m.append(bar, el("b", null, val == null ? "N/A" : Math.round(val) + "%")); return m;
}
function renderMeters() {
  const t = S.tel; const box = $("#meters"); if (!t) return; box.replaceChildren();
  box.append(meter("CPU Usage", t.cpu), meter("RAM Usage", t.ram), meter("Disk Usage", t.disk));
  if (t.battery) box.append(meter("Battery" + (t.battery.plugged ? " ⚡" : ""), t.battery.percent));
  const n = el("div", "net"); n.append(el("span", null, "Network"), el("span", null, `↑ ${t.up} KB/s   ↓ ${t.down} KB/s`)); box.append(n);
}
function renderOverview() {
  const s = S.snap; if (!s) return; const ul = $("#overview"); ul.replaceChildren();
  const running = s.tasks.filter(t => t.status === "running").length;
  const rows = [[`${running} task${running === 1 ? "" : "s"} running`, "var(--cyan)"], [`${s.pending.length} waiting for approval`, "var(--amber)"],
    [`${s.facts.length} things remembered`, "var(--blue)"], [`${Object.keys(s.routines).length} routines`, "#a96bff"]];
  rows.forEach(([t, c]) => { const li = el("li", null, t); li.style.setProperty("--c", c); ul.append(li); });
  $("#tasksBadge").hidden = !running; $("#tasksBadge").textContent = running;
}
function renderVoiceInfo() {
  const s = S.snap; if (!s) return; const ul = $("#voiceInfo"); ul.replaceChildren();
  const rows = [[`Wake word: “${s.wake}” (${s.mode === "wake" ? "wake mode" : "always listening"})`, "var(--cyan)"],
    [s.lock.enabled ? (s.lock.enrolled ? "Sirf registered awaaz suni jati hai" : "Voice lock on — awaaz register karo") : "Voice lock band", s.lock.enrolled || !s.lock.enabled ? "var(--green)" : "var(--red)"],
    [`Brain: ${s.model}`, "var(--blue)"]];
  rows.forEach(([t, c]) => { const li = el("li", null, t); li.style.setProperty("--c", c); ul.append(li); });
}
function renderApprovals() {
  const box = $("#approvals"); box.replaceChildren();
  (S.snap.pending || []).forEach(p => {
    const d = el("div", "appr"); d.append(el("b", null, "PERMISSION CHAHIYE"), el("p", null, p.summary));
    const r = el("div", "row"); const y = el("button", "yes", "Haan, karo"); const n = el("button", "no", "Nahi");
    y.onclick = () => send({ type: "approve", id: p.id, ok: true }); n.onclick = () => send({ type: "approve", id: p.id, ok: false });
    r.append(y, n); d.append(r); box.append(d);
  });
}
function taskItem(t) {
  const d = el("div", "item"); const l = el("div");
  const head = el("div", "t"); head.append(el("span", "tag " + t.status, t.status), document.createTextNode(t.goal)); l.append(head);
  if (t.result) l.append(el("pre", null, t.result));
  d.append(l);
  if (t.status === "running") { const x = el("button", "x", "Cancel"); x.onclick = () => send({ type: "cancel_task", id: t.id }); d.append(x); }
  return d;
}
function renderTasks() { const b = $("#taskList"); b.replaceChildren(); const ts = S.snap.tasks; if (!ts.length) b.append(el("span", "empty", "Abhi koi task nahi")); ts.forEach(t => b.append(taskItem(t))); }
function upsertTask(t) { const ts = S.snap.tasks; const i = ts.findIndex(x => x.id === t.id); if (i >= 0) ts[i] = t; else ts.unshift(t); renderTasks(); renderOverview(); }
function listRow(title, sub, onDel, tag) {
  const d = el("div", "item"); const l = el("div"); const t = el("div", "t");
  if (tag) t.append(el("span", "tag " + tag, tag)); t.append(document.createTextNode(title)); l.append(t); if (sub) l.append(el("div", "m", sub));
  d.append(l); const x = el("button", "x", "✕"); x.title = "Hata do"; x.onclick = onDel; d.append(x); return d;
}
function renderMemory() {
  const s = S.snap; const f = $("#facts"); f.replaceChildren();
  if (!s.facts.length) f.append(el("span", "empty", "Abhi kuch nahi — baat karte raho, ya bolo “yaad rakho ...”"));
  s.facts.forEach(x => f.append(listRow(`${x.key}: ${x.value}`, null, () => send({ type: "forget", key: x.key }), x.source === "auto" ? "auto" : "you")));
  const r = $("#routines"); r.replaceChildren(); const rn = Object.entries(s.routines);
  if (!rn.length) r.append(el("span", "empty", "Koi routine nahi"));
  rn.forEach(([n, st]) => r.append(listRow(n, st.join("  →  "), () => send({ type: "del_routine", name: n }))));
  const a = $("#aliases"); a.replaceChildren(); const an = Object.entries(s.aliases);
  if (!an.length) a.append(el("span", "empty", "Koi alias nahi"));
  an.forEach(([n, t]) => a.append(listRow(n, t, () => send({ type: "del_alias", name: n }))));
}
function renderConn() {
  const s = S.snap; const ul = $("#conn"); ul.replaceChildren();
  const row = (k, ok, label) => { const li = el("li"); li.append(el("span", null, k)); li.append(el("b", ok ? "good" : "warnc", label)); ul.append(li); };
  row("Grok (brain)", s.providers.grok, s.providers.grok ? "connected · " + s.model : "XAI_API_KEY chahiye");
  row("ElevenLabs (voice)", s.providers.voice, s.providers.voice ? "connected" : "key + voice id chahiye");
  row("ChatGPT (optional)", s.providers.chatgpt, s.providers.chatgpt ? "connected" : "not set");
  row("Claude (optional)", s.providers.claude, s.providers.claude ? "connected" : "not set");
  $("#lockText").textContent = !s.lock.enabled ? "Voice lock .env me band hai (SPEAKER_LOCK=0)." :
    s.lock.enrolled ? "Registered ✓ — Echo sirf tumhari awaaz par kaam karega. Recording ya nakal bilkul-bilkul pakki security nahi hai, isliye delete/shutdown jaise kaam par phir bhi 'pakka?' puchta hai." :
    "Abhi registered nahi. 5 chhote vaakya bolne hain (~30 sec), shaant jagah par.";
  $("#thr").value = s.lock.threshold; $("#thrOut").textContent = (+s.lock.threshold).toFixed(2) + (s.lock.auto ? "  (auto)" : "  (manual)");
  document.querySelectorAll("#modeSeg button").forEach(b => b.classList.toggle("on", b.dataset.mode === s.mode));
  $("#speakToggle").checked = s.speak;
}
function renderHeard() {
  const ul = $("#heard"); ul.replaceChildren();
  if (!S.heard.length) ul.append(el("li", null, "Jab koi awaaz sunayi degi yahan match-score dikhega"));
  S.heard.forEach(h => {
    const li = el("li"); li.append(el("span", h.ok ? "ok" : "no", h.ok ? "✓ accepted" : "✗ rejected"), el("span", null, `score ${h.score} / need ${h.thr} · ${h.seconds}s`));
    if (!h.ok) { const b = el("button", "chipbtn", "Ye meri thi"); b.onclick = () => { send({ type: "mine", id: h.id }); b.disabled = true; b.textContent = "seekh liya"; }; li.append(b); }
    ul.append(li);
  });
}
function renderEnroll(m) {
  const box = $("#enrollBox"); box.hidden = false; box.replaceChildren();
  if (m.state === "speak") { box.append(el("small", "hint", `Step ${m.step}/${m.total} — ab ye bolo (5 sec):`), el("div", "p", "“" + m.prompt + "”")); }
  else if (m.state === "retry") box.append(el("div", "p", m.text));
  else if (m.state === "processing") box.append(el("div", "p", "Voiceprint ban raha hai…"));
  else if (m.state === "done") { box.append(el("div", "p", `Ho gaya ✓  (consistency ${m.mean_similarity})`)); setTimeout(() => box.hidden = true, 6000); }
  else if (m.state === "error") box.append(el("div", "p badc", m.text));
}
function renderAll() { renderStatus(); renderActions(); renderShortcuts(); renderOverview(); renderVoiceInfo(); renderApprovals(); renderTasks(); renderMemory(); renderConn(); renderHeard(); }

/* ---------- orb ---------- */
const cv = $("#orb"), cx = cv.getContext("2d");
function draw(t) {
  const W = cv.width, H = cv.height, mx = W / 2, my = H / 2 - 6;
  cx.clearRect(0, 0, W, H);
  const active = ["listening", "speaking", "enrolling"].includes(S.status);
  S.levels.push(active ? Math.min(1, S.level * 14) : 0); S.levels.shift();
  const busy = S.status === "thinking";
  const base = busy ? "255,170,56" : S.status === "speaking" ? "0,230,160" : "0,207,255";
  for (let i = 0; i < 4; i++) {
    const r = 92 + i * 22 + (active ? S.levels[S.levels.length - 1] * 14 : 0);
    cx.beginPath(); cx.lineWidth = i === 0 ? 3 : 1.4; cx.strokeStyle = `rgba(${base},${0.75 - i * 0.16})`;
    const a0 = (t / (1800 + i * 700)) * (i % 2 ? -1 : 1), gap = 0.5 + i * 0.12;
    for (let k = 0; k < 3; k++) { const s = a0 + k * (Math.PI * 2 / 3); cx.moveTo(mx + r * Math.cos(s), my + r * Math.sin(s)); cx.arc(mx, my, r, s, s + Math.PI * 2 / 3 - gap); }
    cx.stroke();
  }
  const g = cx.createRadialGradient(mx, my, 20, mx, my, 150); g.addColorStop(0, `rgba(${base},.18)`); g.addColorStop(1, "rgba(0,0,0,0)");
  cx.fillStyle = g; cx.beginPath(); cx.arc(mx, my, 150, 0, 7); cx.fill();
  const n = S.levels.length;   // asli level history = bars (idle me seedhi lakeer)
  for (let i = 0; i < n; i++) {
    const h = 3 + S.levels[i] * 110, off = 150 + (n - 1 - i) * 7.4;
    cx.fillStyle = `rgba(${base},${0.35 + 0.6 * (i / n)})`;
    cx.fillRect(mx - off - 3, my - h / 2, 3.4, h); cx.fillRect(mx + off, my - h / 2, 3.4, h);
  }
  requestAnimationFrame(draw);
}

/* ---------- wiring ---------- */
function tick() { const d = new Date(); $("#time").textContent = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false });
  $("#date").textContent = d.toLocaleDateString([], { weekday: "short", month: "short", day: "numeric", year: "numeric" });
  $("#dayNum").textContent = d.getDate(); $("#dayName").textContent = d.toLocaleDateString([], { weekday: "short", month: "short" }); }
document.querySelectorAll("#rail button").forEach(b => b.onclick = () => {
  document.querySelectorAll("#rail button").forEach(x => x.classList.toggle("on", x === b));
  document.querySelectorAll(".page").forEach(p => p.classList.toggle("on", p.id === "page-" + b.dataset.page));
});
$("#cmd").onsubmit = (e) => { e.preventDefault(); const v = $("#cmdInput").value.trim(); if (v) { send({ type: "text", text: v }); $("#cmdInput").value = ""; } };
$("#taskForm").onsubmit = (e) => { e.preventDefault(); const v = $("#taskInput").value.trim(); if (v) { send({ type: "text", text: "Background task shuru karo: " + v }); $("#taskInput").value = ""; } };
$("#stopBtn").onclick = () => send({ type: "stop" });
$("#micBtn").onclick = () => send({ type: "mic", on: S.status === "idle" });
$("#enrollBtn").onclick = () => send({ type: "enroll" });
$("#resetVoice").onclick = () => confirm("Registered awaaz hata dein?") && send({ type: "reset_voice" });
$("#thr").oninput = (e) => { $("#thrOut").textContent = (+e.target.value).toFixed(2) + "  (manual)"; };
$("#thrAuto").onclick = () => send({ type: "threshold", value: 0 });
$("#thr").onchange = (e) => send({ type: "threshold", value: +e.target.value });
$("#speakToggle").onchange = (e) => send({ type: "speak", on: e.target.checked });
document.querySelectorAll("#modeSeg button").forEach(b => b.onclick = () => send({ type: "mode", value: b.dataset.mode }));
setInterval(tick, 1000); tick(); setInterval(() => send({ type: "ping" }), 20000);
requestAnimationFrame(draw); connect();
