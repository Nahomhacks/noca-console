"use strict";
const $ = (id) => document.getElementById(id);
const TOKEN = document.querySelector('meta[name="noca-token"]').content;

/* ================= settings (from ~/.config/noca/config.json, via the server) ================= */
let CONF = JSON.parse($("nocaConfig").textContent), S = CONF.settings;
const PRONOUNCE = { NOCA: "Noka" };
const sayable = (t) => t.replace(/\b[A-Z]{3,}\b/g, (w) => PRONOUNCE[w] || w);
const reEsc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
let NAME, LEAD, WAKE;
// Wake words come from settings; "noca" also matches the ways speech recognition tends to mishear it.
function buildWakeWords() {
  const ws = new Set([...S.assistant.wake_words, S.assistant.name.toLowerCase()]);
  if (ws.has("noca")) ["noka", "nokka", "nocca", "nokia", "knocka", "noah ka"].forEach((w) => ws.add(w));
  const alt = [...ws].map(reEsc).join("|");
  NAME = new RegExp("\\b(" + alt + ")\\b", "i");
  LEAD = new RegExp("^\\s*(hey|hi|ok|okay|yo)?[\\s,]*(" + alt + ")\\b[\\s,.!?]*", "i");
  WAKE = new RegExp("\\b(hey |ok |okay )?(" + alt + ")\\b[,.]?\\s*", "i");
}
// Look and feel: theme, layout, captions. Classes only, so it can be re-applied after saving.
function applyAppearance() {
  const a = S.appearance, b = document.body;
  for (const c of [...b.classList]) if (c.startsWith("theme-")) b.classList.remove(c);
  b.classList.add("theme-" + a.theme);
  b.classList.toggle("orb", a.layout === "orb");
  b.classList.toggle("nocaptions", !a.captions);
  const n = S.assistant.name;
  document.title = n;
  document.querySelectorAll(".logo, .boot .word").forEach((e) => { e.textContent = n.toUpperCase(); e.dataset.t = n.toUpperCase(); });
  $("coreWrap").setAttribute("aria-label", "Talk to " + n);
  $("prompt").placeholder = "Tell " + n + " what to do on its computer";
}
for (const e of document.querySelectorAll("[data-d]")) { e.style.setProperty("--d", e.dataset.d); if (e.dataset.dx) e.style.setProperty("--dx", e.dataset.dx); }
buildWakeWords(); applyAppearance();
const el = (tag, attrs = {}, ...kids) => {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) { if (k === "class") n.className = v; else if (k.startsWith("on")) n.addEventListener(k.slice(2), v); else n.setAttribute(k, v); }
  for (const k of kids.flat()) if (k != null && k !== false) n.append(k instanceof Node ? k : String(k));
  return n;
};
const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
const pick = (a) => a[Math.floor(Math.random() * a.length)];
const store = { get: (k, d) => { const v = localStorage.getItem("noca." + k); return v == null ? d : v; }, set: (k, v) => localStorage.setItem("noca." + k, v) };
async function api(path, body) {
  const r = await fetch(path, { method: body ? "POST" : "GET", headers: { "X-Noca-Token": TOKEN, "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : undefined });
  if (r.status === 403 && !api.reloading) { api.reloading = true; setTimeout(() => location.reload(), 800); } // the service restarted: pick up its new key
  const j = await r.json().catch(() => ({}));
  if (!r.ok) { const e = new Error(j.error || ("Request failed (" + r.status + ")")); e.fields = j.fields; throw e; }
  return j;
}
function toast(m) { const t = $("toast"); t.textContent = m; t.classList.add("show"); clearTimeout(toast.h); toast.h = setTimeout(() => t.classList.remove("show"), 2800); }

/* ---------- NOCA JSON normalizing ---------- */
const parse = (v) => { if (typeof v === "string") { try { return JSON.parse(v); } catch { return v; } } return v; };
const listOf = (d, ...keys) => { d = parse(d); if (Array.isArray(d)) return d; if (d && typeof d === "object") for (const k of keys) if (Array.isArray(d[k])) return d[k]; return []; };
const words = (s) => String(s || "").replace(/[._]+/g, " ").replace(/\s+/g, " ").trim();
const cap = (s) => s ? s[0].toUpperCase() + s.slice(1) : s;
const textOf = (p) => { p = parse(p); if (!p) return ""; if (typeof p === "string") return p; return p.message || p.summary || p.text || p.reason || p.title || p.description || p.goal || p.output || ""; };
const STATUS = { planning: "PLANNING", running: "EXECUTING", awaiting_input: "AWAITING YOU", paused: "PAUSED", interrupted: "INTERRUPTED", stopped: "STOPPED", completed: "COMPLETE", succeeded: "COMPLETE", satisfied: "COMPLETE", failed: "FAILED" };
const ACTIVE = new Set(["planning", "running", "awaiting_input", "pending", "queued", "starting"]);
const statusWord = (s) => STATUS[s] || (s ? words(s).toUpperCase() : "STARTING");

/* ================= sound design (synthesized) ================= */
let sfxOn = S.appearance.sounds, AC = null;
function ac() { if (!AC) AC = new (window.AudioContext || window.webkitAudioContext)(); if (AC.state === "suspended") AC.resume(); return AC; }
function tone(f0, f1, dur, type = "sine", vol = .08, delay = 0) {
  if (!sfxOn) return; const c = ac(), t = c.currentTime + delay, o = c.createOscillator(), g = c.createGain();
  o.type = type; o.frequency.setValueAtTime(f0, t); o.frequency.exponentialRampToValueAtTime(f1, t + dur);
  g.gain.setValueAtTime(0, t); g.gain.linearRampToValueAtTime(vol, t + .015); g.gain.exponentialRampToValueAtTime(.0001, t + dur);
  o.connect(g).connect(c.destination); o.start(t); o.stop(t + dur + .02);
}
function noise(dur, vol = .05, delay = 0) {
  if (!sfxOn) return; const c = ac(), t = c.currentTime + delay, b = c.createBuffer(1, c.sampleRate * dur, c.sampleRate), d = b.getChannelData(0);
  for (let i = 0; i < d.length; i++) d[i] = (Math.random() * 2 - 1) * (1 - i / d.length);
  const s = c.createBufferSource(), f = c.createBiquadFilter(), g = c.createGain(); f.type = "bandpass"; f.frequency.setValueAtTime(600, t); f.frequency.exponentialRampToValueAtTime(5000, t + dur);
  g.gain.value = vol; s.buffer = b; s.connect(f).connect(g).connect(c.destination); s.start(t);
}
const SFX = {
  boot() { noise(1.1, .04, .2); tone(55, 220, 1.4, "sawtooth", .035, .2); tone(110, 880, 1.2, "sine", .05, .9); [523, 659, 784, 1046].forEach((f, i) => tone(f, f, .5, "sine", .045, 1.9 + i * .09)); },
  blip() { tone(1400, 1800, .06, "square", .025); },
  listen() { tone(600, 1200, .14, "sine", .06); },
  unlisten() { tone(1100, 550, .14, "sine", .05); },
  alert() { tone(880, 880, .12, "triangle", .07); tone(660, 660, .16, "triangle", .07, .16); },
  done() { [660, 880, 1320].forEach((f, i) => tone(f, f, .3, "sine", .05, i * .08)); },
  error() { tone(300, 160, .35, "sawtooth", .05); },
  tick() { tone(2400, 2400, .02, "square", .01); },
};

/* ================= personality ================= */
let addrMode = S.assistant.address_as, userName = S.assistant.user_name;
const title = () => addrMode === "name" ? (userName || "") : addrMode === "none" ? "" : addrMode;
const T = (s) => { const t = title(); return s.replace(/\{,t\}/g, t ? ", " + t : ""); };
const LINES = {
  greet: (part, ok) => ok ? pick([`Good ${part}{,t}. All systems are online. What are we working on?`, `Good ${part}{,t}. Everything's up and running. How can I help?`, `Welcome back{,t}. Systems nominal. Awaiting your instructions.`])
                          : `Good ${part}{,t}. I'm afraid some of my systems are still offline. Run setup and I'll be ready to work.`,
  ack: () => pick(["Right away{,t}.", "On it.", "Consider it in progress.", "Working on it now.", "Very well. Starting now."]),
  plan: (n, first) => `I've mapped out ${n} ${n === 1 ? "step" : "steps"}. First, ${first.charAt(0).toLowerCase() + first.slice(1).replace(/\.$/, "")}.`,
  askApprove: (what) => pick([`Before I go ahead{,t}: I'd like to ${what}. Shall I proceed?`, `I need your authorization to ${what}. May I?`, `One moment{,t}. I'm about to ${what}. Do I have your go-ahead?`]),
  approved: () => pick(["Authorized. Proceeding.", "Very good. Carrying on.", "Understood. Proceeding now."]),
  denied: () => pick(["Understood. I won't do that.", "Very well. Standing down on that action.", "Noted. I'll leave it alone."]),
  answered: () => pick(["Thank you. Continuing.", "Got it. Carrying on."]),
  done: (txt) => pick(["Done{,t}. ", "All finished. ", "Task complete. "]) + txt,
  failed: () => pick(["I'm afraid that didn't go to plan. The details are in the activity log.", "That one failed{,t}. I've logged what went wrong."]),
  offline: () => "I can't do that just yet{,t}. Some systems are offline. Run setup first.",
  thanks: () => pick(["You're welcome{,t}.", "Always a pleasure.", "Anytime{,t}."]),
  hello: () => pick(["At your service{,t}.", "I'm here{,t}.", "Yes{,t}?"]),
  help: () => "I operate a separate computer for you. I can use its browser, its desktop apps and its terminal. Tell me the goal, I'll plan the steps, ask before anything sensitive, and check my own work. You can also ask me the time, the date, or for a status report.",
};

/* ================= voice out ================= */
let voiceOn = store.get("voice", "on") !== "off", speaking = false, voice = null, unlocked = false, pendingSpeech = null;
let rate = S.voice.speed, pitch = S.voice.pitch;
function englishVoices() { return ("speechSynthesis" in window ? speechSynthesis.getVoices() : []).filter((v) => /^en/i.test(v.lang)); }
function pickVoice() {
  const vs = englishVoices(), want = S.voice.system_voice;
  voice = vs.find((v) => v.name === want) || vs.find((v) => /Daniel/.test(v.name) && /(Enhanced|Premium)/.test(v.name)) || vs.find((v) => /Jamie|Daniel/.test(v.name) && /GB/.test(v.lang))
       || vs.find((v) => /en-GB/.test(v.lang) && v.localService) || vs.find((v) => v.localService) || vs[0] || null;
}
if ("speechSynthesis" in window) { pickVoice(); speechSynthesis.onvoiceschanged = () => { pickVoice(); fillVoices(); }; }
let engine = S.voice.engine, nVoice = S.voice.voice, audioEl = null, sayGen = 0;
const NVOICES = [["cedar", "Voice one · Cedar, mellow butler"], ["fable", "Voice two · Fable, crisp British"], ["ash", "Voice three · Ash, dry and clipped"], ["onyx", "Onyx · low, authoritative"], ["marin", "Marin · warm, clear"], ["echo", "Echo · smooth"], ["sage", "Sage · gentle"], ["ballad", "Ballad · expressive"], ["verse", "Verse · lively"]];
let lastSpokeEnd = 0;
// What NOCA said lately, so it never mistakes its own voice, picked up by the mic, for yours.
const said = [];
const wordsOf = (t) => String(t).toLowerCase().replace(/[^a-z0-9' ]+/g, " ").split(/\s+/).filter(Boolean);
// Answers like "yes, go ahead, sir" reuse NOCA's own words, so they never count as evidence of an echo.
const ANSWER = new Set(["yes", "yeah", "yep", "no", "nope", "ok", "okay", "sure", "go", "ahead", "do", "it", "please", "proceed", "stop", "cancel", "sir", "ma'am", "thanks", "thank", "you"]);
function isEcho(t) {
  const heard = wordsOf(t).filter((w) => !ANSWER.has(w)); if (!heard.length) return false;
  const now = performance.now();
  return said.some((s) => now - s.at < 20000 && heard.filter((w) => s.words.includes(w)).length / heard.length >= 0.75);
}
function setSpeaking(on) {
  speaking = on; if (!on) lastSpokeEnd = performance.now();
  if (typeof NATIVE !== "undefined" && NATIVE) native("speaking", { on });
}
function stopSpeech() { sayGen++; if (audioEl) { audioEl.pause(); audioEl = null; } if ("speechSynthesis" in window) speechSynthesis.cancel(); if (speaking) setSpeaking(false); else if (NATIVE) native("speaking", { on: false }); }
async function naturalAudio(text) {
  const r = await fetch("/api/tts", { method: "POST", headers: { "X-Noca-Token": TOKEN, "Content-Type": "application/json" }, body: JSON.stringify({ text, voice: nVoice, speed: rate }) });
  if (!r.ok) throw new Error("tts " + r.status);
  return r.blob();
}
async function say(text, { show = true } = {}) {
  text = T(text);
  if (show) typeOut(text);
  lastSpokeEnd = performance.now();
  if (!voiceOn) return;
  const spoken = sayable(text), g = ++sayGen;
  said.push({ words: wordsOf(text), at: performance.now() }); if (said.length > 8) said.shift();
  if (audioEl) { audioEl.pause(); audioEl = null; }
  if ("speechSynthesis" in window) speechSynthesis.cancel();
  // Stop listening now, not when sound starts: a streamed reply can begin before "playing" fires.
  if (NATIVE) {
    native("speaking", { on: true });
    // If no sound ever starts (blocked or failed), give the microphone back.
    setTimeout(() => { if (g === sayGen && !speaking) native("speaking", { on: false }); }, 8000);
  }
  if (engine === "natural" && CONF.voice_ready) {
    // Stream: the server passes audio through as it is synthesized, so speech starts in under a second.
    const a = new Audio("/api/tts?" + new URLSearchParams({ k: TOKEN, v: nVoice, s: String(rate), t: spoken })); audioEl = a;
    let started = false;
    const current = () => g === sayGen; // events from audio that's been replaced are ignored
    a.onplaying = () => { if (!current()) return; started = true; setSpeaking(true); };
    a.onended = a.onpause = () => { if (audioEl === a) audioEl = null; if (current()) setSpeaking(false); };
    a.onerror = () => { if (audioEl === a) audioEl = null; if (!current()) return; if (!started) systemSay(spoken); else setSpeaking(false); }; // no key or offline: Mac voice
    try { await a.play(); unlocked = true; pendingSpeech = null; } catch (e) { if (e && e.name === "NotAllowedError") pendingSpeech = text; }
    return;
  }
  systemSay(spoken);
}
// Fetch every fixed phrase once in the background, so the voice answers instantly later.
async function warmVoice() {
  if (engine !== "natural" || !voiceOn || !CONF.voice_ready) return;
  const set = new Set();
  for (const f of Object.values(LINES)) { if (f.length > 0) continue; for (let i = 0; i < 12; i++) set.add(sayable(T(f()))); }
  for (const t of set) { try { await naturalAudio(t); } catch { return; } await new Promise((r) => setTimeout(r, 150)); }
}
function systemSay(spoken) {
  if (!("speechSynthesis" in window)) return;
  if (!voice) pickVoice();
  const u = new SpeechSynthesisUtterance(spoken);
  if (voice) u.voice = voice; u.rate = rate; u.pitch = pitch;
  u.onstart = () => { setSpeaking(true); unlocked = true; pendingSpeech = null; }; u.onend = u.onerror = () => { setSpeaking(false); };
  speechSynthesis.speak(u);
  if (!unlocked) pendingSpeech = spoken; // Chrome may block speech until the first click or key
}
function typeOut(text) {
  const n = $("said"); clearInterval(typeOut.h); n.replaceChildren();
  if (reduced) { n.textContent = text; return; }
  const span = document.createElement("span"), cur = el("span", { class: "cursor" }); n.append(span, cur); let i = 0;
  typeOut.h = setInterval(() => { span.textContent = text.slice(0, ++i); if (i % 3 === 0) SFX.tick(); if (i >= text.length) { clearInterval(typeOut.h); setTimeout(() => cur.remove(), 1600); } }, 18);
}
function unlock() { ac(); if (unlocked) return; unlocked = true; if (pendingSpeech && !speaking) { const t = pendingSpeech; pendingSpeech = null; say(t, { show: false }); } }
addEventListener("pointerdown", unlock); addEventListener("keydown", unlock);

/* ================= background data rain ================= */
const bg = $("bg"), bx = bg.getContext("2d"); let cols = [];
function sizeBg() { bg.width = innerWidth; bg.height = innerHeight; cols = Array.from({ length: Math.ceil(innerWidth / 26) }, () => Math.random() * innerHeight); }
function drawBg() {
  bx.fillStyle = "rgba(1,5,10,.18)"; bx.fillRect(0, 0, bg.width, bg.height);
  bx.font = "12px 'DIN Alternate', sans-serif";
  cols.forEach((y, i) => { const x = i * 26 + 6; if (Math.random() < .5) { bx.fillStyle = Math.random() < .04 ? "rgba(255,61,203,.35)" : "rgba(79,216,255,.14)"; bx.fillText("0123456789ABCDEF"[Math.random() * 16 | 0], x, y); }
    cols[i] = y > bg.height + Math.random() * 4000 ? 0 : y + 14; });
  setTimeout(() => requestAnimationFrame(drawBg), 70);
}
addEventListener("resize", sizeBg);

/* ================= core ================= */
const cv = $("core"), cx = cv.getContext("2d"); let level = 0, targetLevel = 0, mode = "standby", bootStart = 0;
function sizeCanvas() { const r = cv.getBoundingClientRect(), d = devicePixelRatio || 1; cv.width = Math.max(1, r.width * d); cv.height = Math.max(1, r.height * d); }
addEventListener("resize", sizeCanvas); new ResizeObserver(sizeCanvas).observe($("coreWrap"));
let mx = 0, my = 0; addEventListener("pointermove", (e) => { mx = e.clientX / innerWidth - .5; my = e.clientY / innerHeight - .5; });
function stateColor() { return getComputedStyle(document.body).getPropertyValue("--state").trim() || "#4FD8FF"; }
function drawCore(t) {
  const W = cv.width, c = W / 2, R = W / 2 * .94, col = stateColor();
  const bt = reduced ? 1 : Math.min(1, (t - bootStart) / 1800), e = 1 - Math.pow(1 - bt, 3);
  const speed = { standby: .25, listening: .9, thinking: 1.7, waiting: .5, offline: .12 }[mode] || .3;
  if (speaking) targetLevel = .45 + .35 * Math.abs(Math.sin(t / 90)) * Math.abs(Math.sin(t / 37));
  level += (targetLevel - level) * .18;
  const time = reduced ? 0 : t / 1000 * speed;
  const par = (k) => cx.setTransform(1, 0, 0, 1, c + mx * W * .03 * k, c + my * W * .03 * k);
  cx.setTransform(1, 0, 0, 1, 0, 0); cx.clearRect(0, 0, W, W);
  cx.strokeStyle = col; cx.fillStyle = col; cx.shadowColor = col; cx.shadowBlur = W * .015;
  // outer ticks + rotating bearings
  par(.4); cx.globalAlpha = .45 * e; cx.lineWidth = W * .002;
  for (let i = 0; i < 120 * e; i++) { const a = i / 120 * Math.PI * 2 + time * .15, l = i % 10 === 0 ? .05 : .025;
    cx.beginPath(); cx.moveTo(Math.cos(a) * R, Math.sin(a) * R); cx.lineTo(Math.cos(a) * R * (1 - l), Math.sin(a) * R * (1 - l)); cx.stroke(); }
  cx.globalAlpha = .6 * e; cx.font = `${W * .022}px 'DIN Alternate', sans-serif`; cx.textAlign = "center"; cx.shadowBlur = 0;
  for (let i = 0; i < 4; i++) { const a = i * Math.PI / 2 + time * .15 + .4; cx.fillText(String(Math.round(((a * 180 / Math.PI) % 360 + 360) % 360)).padStart(3, "0"), Math.cos(a) * R * .89, Math.sin(a) * R * .89 + W * .008); }
  cx.shadowBlur = W * .015;
  // radar sweep
  par(.6); const sa = time * 1.2; cx.globalAlpha = .18 * e;
  const grad = cx.createRadialGradient(0, 0, R * .3, 0, 0, R * .86); grad.addColorStop(0, "rgba(0,0,0,0)"); grad.addColorStop(1, col);
  cx.fillStyle = grad; cx.beginPath(); cx.moveTo(0, 0); cx.arc(0, 0, R * .86, sa, sa + .5); cx.closePath(); cx.fill(); cx.fillStyle = col;
  // segmented rings, assembling at boot
  [[.82, 6, .9, 1, .8], [.72, 3, -.6, 2.2, 1], [.62, 12, 1.4, 1.2, 1.2], [.5, 2, -1.1, 3, 1.4]].forEach(([rf, segs, spin, wf, depth], k) => {
    par(depth); const re = Math.max(0, Math.min(1, e * 1.6 - k * .15));
    cx.globalAlpha = .78 * re; cx.lineWidth = W * .006 * wf;
    for (let s = 0; s < segs; s++) { const a0 = s / segs * Math.PI * 2 + time * spin + (1 - re) * 2, gap = Math.PI / segs * .45;
      cx.beginPath(); cx.arc(0, 0, R * rf * (.6 + .4 * re), a0, a0 + (Math.PI * 2 / segs - gap) * re); cx.stroke(); }
  });
  // orbiting nodes
  par(1.1); cx.globalAlpha = .9 * e;
  for (let i = 0; i < 3; i++) { const a = time * (1.6 + i * .5) + i * 2.1, r = R * (.56 + i * .13); cx.beginPath(); cx.arc(Math.cos(a) * r, Math.sin(a) * r, W * .007, 0, Math.PI * 2); cx.fill(); }
  // voice waveform
  par(1.5); cx.globalAlpha = .9 * e; cx.lineWidth = W * .004; cx.beginPath();
  for (let i = 0; i <= 180; i++) { const a = i / 180 * Math.PI * 2, n = Math.sin(a * 6 + t / 120) * Math.sin(a * 11 - t / 210), r = R * (.38 + level * .09 * n);
    i ? cx.lineTo(Math.cos(a) * r, Math.sin(a) * r) : cx.moveTo(Math.cos(a) * r, Math.sin(a) * r); }
  cx.closePath(); cx.stroke();
  // inner reactor
  const g = cx.createRadialGradient(0, 0, 0, 0, 0, R * .3); g.addColorStop(0, "rgba(255,255,255,.95)"); g.addColorStop(.25, col); g.addColorStop(1, "rgba(0,0,0,0)");
  cx.globalAlpha = Math.min(1, (.55 + level * .45 + (mode === "thinking" && !reduced ? .15 * Math.sin(t / 160) : 0)) * e);
  cx.fillStyle = g; cx.beginPath(); cx.arc(0, 0, R * (.26 + level * .05), 0, Math.PI * 2); cx.fill();
  requestAnimationFrame(drawCore);
}
function setMode(m, label) { mode = m; $("coreState").textContent = label; document.body.classList.toggle("waiting", m === "waiting"); document.body.classList.toggle("thinking", m === "thinking"); }

/* ================= telemetry ================= */
const t0 = Date.now(), spark = [], tele = { actions: 0, approvals: 0 };
function teleTick() {
  const s = Math.floor((Date.now() - t0) / 1000); $("uptime").textContent = [s / 3600, s / 60 % 60, s % 60].map((x) => String(Math.floor(x)).padStart(2, "0")).join(":");
  spark.push(mode === "thinking" ? .5 + Math.random() * .5 : mode === "listening" ? .4 + level * .6 : .08 + Math.random() * .12); if (spark.length > 60) spark.shift();
  const c = $("spark"), x = c.getContext("2d"), w = c.width = c.clientWidth * 2, h = c.height = c.clientHeight * 2;
  x.strokeStyle = stateColor(); x.lineWidth = 2; x.beginPath(); spark.forEach((v, i) => { const px = i / 59 * w, py = h - v * h * .9; i ? x.lineTo(px, py) : x.moveTo(px, py); }); x.stroke();
}

/* ================= voice in ================= */
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
let rec = null, wakeOn = false, wakeRec = null, analyser = null;
async function meter() {
  if (analyser) return;
  try { const s = await navigator.mediaDevices.getUserMedia({ audio: true }); const c = ac(); analyser = c.createAnalyser(); analyser.fftSize = 512;
    c.createMediaStreamSource(s).connect(analyser); const buf = new Uint8Array(analyser.fftSize);
    (function tick() { analyser.getByteTimeDomainData(buf); let m = 0; for (const v of buf) m = Math.max(m, Math.abs(v - 128));
      if (rec && !speaking) targetLevel = Math.min(1, m / 50); else if (!speaking) targetLevel = 0; requestAnimationFrame(tick); })();
  } catch {}
}
// Inside the NOCA Mac app, listening is native: on-device recognition that stops when you stop.
const NATIVE = !!(window.NOCA_NATIVE && window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.noca);
const native = (cmd, extra) => window.webkit.messageHandlers.noca.postMessage({ cmd, ...(extra || {}) });
// Hands-free: the app listens all the time, on this Mac. A sentence counts as meant for NOCA when
// you click or press Option-Space first, say its name, or carry on within a few seconds of it
// speaking (a conversation). Anything else is checked by the quick model, which stays silent
// unless it was clearly addressed to NOCA.
let handsFree = NATIVE && S.listening.hands_free;
function inConversation() { return speaking || performance.now() - lastSpokeEnd < S.listening.conversation_window_s * 1000 || !!currentPending(); }
window.nocaNative = {
  partial(t, explicit) { if (!isEcho(t) && (explicit || rec || inConversation() || NAME.test(t))) $("heard").textContent = t; },
  level(x) { if (!speaking) targetLevel = rec || inConversation() ? x : x * 0.4; },
  async heard(t, explicit, wav) {
    const asked = explicit || !!rec;
    if (rec) { rec = null; SFX.unlisten(); }
    targetLevel = 0;
    if (!asked && isEcho(t)) { refreshMode(); return; } // our own voice, heard through the speakers
    const talking = inConversation();
    // The Mac's recognizer is quick but mishears. A sentence that looks meant for NOCA is re-heard
    // by the cloud transcriber from the app's recording (under a second); overheard chatter isn't.
    if (wav && (asked || talking || NAME.test(t)) && CONF.voice_ready && S.listening.cloud_transcription) {
      if (asked || NAME.test(t)) $("heard").textContent = t;
      setMode("thinking", "HEARING");
      const better = await transcribe(wav);
      if (better === "") { refreshMode(); return; } // the transcriber heard no words: noise
      if (better) t = better;
      if (!asked && isEcho(t)) { refreshMode(); return; }
    }
    const named = NAME.test(t), text = t.replace(LEAD, "").trim();
    const addressed = asked || named || talking;
    refreshMode();
    if (!text) { if (named) say(LINES.hello()); return; }
    if (addressed) $("heard").textContent = t;
    handleSpoken(text, { ambient: !addressed });
  },
  idle() { if (!rec) return; rec = null; SFX.unlisten(); targetLevel = 0; refreshMode(); },
  error(msg) { if (rec) { rec = null; SFX.unlisten(); } refreshMode(); say(msg); },
  hotkey() { if (!rec) listen(); },
};
// Accurate transcript of a recorded sentence: the text, "" if it held no words, null if unavailable.
async function transcribe(wav) {
  const ctl = new AbortController(), timer = setTimeout(() => ctl.abort(), 4000);
  let lastSaid = "";
  for (let i = convo.length - 1; i >= 0; i--) if (convo[i].role === "assistant") { lastSaid = convo[i].content; break; }
  try {
    const r = await fetch("/api/stt", { method: "POST", signal: ctl.signal, headers: { "X-Noca-Token": TOKEN, "Content-Type": "application/json" },
      body: JSON.stringify({ audio: wav, last_said: lastSaid }) });
    if (!r.ok) return null;
    const j = await r.json();
    return typeof j.text === "string" ? j.text.trim() : null;
  } catch (e) { return null; } finally { clearTimeout(timer); }
}
function setHandsFree(on) {
  handsFree = on; saveSettings({ listening: { hands_free: on } }); native("handsfree", { on });
  toast(on ? "HANDS-FREE: I'M LISTENING" : "HANDS-FREE OFF: CLICK THE ORB TO TALK");
}
function listen() {
  if (NATIVE) {
    if (rec) { native("stop"); return; }
    stopSpeech(); SFX.listen(); rec = { native: true };
    setMode("listening", "LISTENING"); $("heard").textContent = ""; native("listen"); return;
  }
  if (!SR) { toast("VOICE INPUT NEEDS CHROME"); $("prompt").focus(); return; }
  if (rec) { rec.stop(); return; }
  stopSpeech();
  stopWake(); meter(); SFX.listen();
  rec = new SR(); rec.lang = navigator.language || "en-US"; rec.interimResults = true; rec.continuous = false;
  let finalText = "", lastText = "";
  rec.onresult = (ev) => { const txt = Array.from(ev.results).map((r) => r[0].transcript).join(""); lastText = txt; $("heard").textContent = txt; if (ev.results[ev.results.length - 1].isFinal) finalText = txt; };
  rec.onerror = (ev) => { if (ev.error === "not-allowed" || ev.error === "service-not-allowed") say("I need microphone access to hear you{,t}. Allow it when Chrome asks."); else if (ev.error === "network") say("I can't reach the speech service just now{,t}. Check the internet connection."); };
  rec.onend = () => { rec = null; SFX.unlisten(); $("mic").setAttribute("aria-pressed", "false"); targetLevel = 0; refreshMode(); const said = (finalText || lastText).trim(); if (said) handleSpoken(said); if (wakeOn) startWake(); };
  $("mic").setAttribute("aria-pressed", "true"); setMode("listening", "LISTENING"); $("heard").textContent = ""; rec.start();
}
function startWake() {
  if (!SR || wakeRec || rec) return;
  wakeRec = new SR(); wakeRec.lang = navigator.language || "en-US"; wakeRec.continuous = true; wakeRec.interimResults = false;
  wakeRec.onresult = (ev) => { const txt = ev.results[ev.results.length - 1][0].transcript, m = txt.match(WAKE); if (!m) return;
    const rest = txt.slice(m.index + m[0].length).trim(); stopWake();
    if (rest.length > 3) { $("heard").textContent = rest; handleSpoken(rest); startWake(); } else { say(LINES.hello(), { show: false }); setTimeout(listen, 700); } };
  wakeRec.onend = () => { wakeRec = null; if (wakeOn && !rec) setTimeout(startWake, 400); };
  try { wakeRec.start(); } catch { wakeRec = null; }
}
function stopWake() { if (wakeRec) { const w = wakeRec; wakeRec = null; w.onend = null; try { w.stop(); } catch {} } }

const YES = /^(yes|yeah|yep|sure|proceed|go ahead|do it|approve[d]?|allow( it)?|confirm(ed)?|affirmative|ok(ay)?|you may)\b/i;
const NO = /^(no|nope|don'?t|deny|negative|cancel|stop|abort|hold on|wait)\b/i;
// Built-in commands match the whole sentence only. Anything longer ("hey, what's two plus two",
// "help me find a flight", "clear the browser cache") is a request for the model.
const COMMANDS = [
  ["stop", /^(stop|abort|cancel)( (the|this|that))? (task|mission|job)$|^(stop|cancel) (it|that)$/, true],
  ["status", /^(status|status report|report|sitrep|what's the status|how's it going|how is it going)$/, true],
  ["time", /^(what time is it|what's the time|what is the time|time)$/],
  ["date", /^(what's the date|what is the date|what day is it|what's today's date|today's date|date)$/],
  ["thanks", /^(thanks|thank you|cheers|nice work|good job|well done)( (very|so) much)?$/],
  ["hello", /^(hello|hi|hey|hey there|good (morning|afternoon|evening)|are you there|you there)$/],
  ["help", /^help$/],
  ["mute", /^(mute|be quiet|quiet|silence|shh+)$/],
  ["unmute", /^(unmute|talk to me)$/],
  ["fullscreen", /^(go )?full ?screen$/],
  ["setup", /^(run|finish|start) setup$/],
  ["new", /^(new (task|mission)|start over|clear)$/],
];
function localCommand(text, hasTask) {
  const q = String(text).toLowerCase().replace(/[’]/g, "'").replace(/[^a-z0-9' ]+/g, " ").replace(/\s+/g, " ").trim()
    .replace(/^(please|ok|okay|so) /, "").replace(/ (please|now|sir|ma'am)$/, "");
  for (const [name, re, needsTask] of COMMANDS) if ((!needsTask || hasTask) && re.test(q)) return name;
  return null;
}
async function handleSpoken(text, opts) {
  if (opts && opts.ambient) return converse(text, true);
  const pend = currentPending();
  const short = text.split(/\s+/).length <= 6;
  if (pend && pend.approval && short) { if (YES.test(text)) return respond(pend.task, pend.id, { decision: "approve" }); if (NO.test(text)) return respond(pend.task, pend.id, { decision: "deny" }); }
  if (pend && !pend.approval) return respond(pend.task, pend.id, { message: text });
  switch (localCommand(text, !!current)) {
    case "stop": return stopTask(current, true);
    case "status": return say(statusReport());
    case "time": return say("It's " + new Date().toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) + "{,t}.");
    case "date": return say("Today is " + new Date().toLocaleDateString([], { weekday: "long", month: "long", day: "numeric" }) + ".");
    case "thanks": return say(LINES.thanks());
    case "hello": return say(LINES.hello());
    case "help": return say(LINES.help());
    case "mute": return setVoice(false);
    case "unmute": return setVoice(true);
    case "fullscreen": return fullscreen();
    case "setup": return runSetup();
    case "new": newTask(); return say("Ready for a new task{,t}.");
  }
  converse(text);
}

/* ================= conversation ================= */
const convo = [];
function remember(role, content) { convo.push({ role, content }); if (convo.length > 16) convo.splice(0, convo.length - 16); }
function busyTask() { return lastTask && lastTask.id === current && ACTIVE.has(lastTask.status) ? lastTask : null; }
async function converse(text, ambient) {
  if (!ambient) { setMode("thinking", "THINKING"); SFX.blip(); }
  const busy = busyTask();
  const context = busy ? "you are currently working on: " + (busy.query || "a task") + " (" + busy.status + ")" : "nothing running";
  let r;
  try { r = await api("/api/chat", { text, history: convo, title: title(), context, ambient: !!ambient }); } catch (e) { r = { error: e.message }; }
  refreshMode();
  if (ambient && (!r || r.error || r.action === "ignore")) return; // not for NOCA: stay quiet
  if (r && r.action === "ignore") return;
  if (ambient) $("heard").textContent = text;
  if (!r || r.error) { remember("user", text); return submit(text); } // brain unreachable: hand it to the agent
  remember("user", text); if (r.say) remember("assistant", r.say);
  if (r.action !== "task") return say(r.say || "Of course{,t}.");
  if (busy) return say("I'm still on the previous job{,t}: " + (busy.query || "the current task") + ". Say “stop the task” and I'll take this on instead.");
  if (r.say) say(r.say);
  submit(r.task || text, !!r.say);
}

/* ================= state ================= */
let current = null, pollTimer = null, setup = null, lastTask = null, spoken = new Set(), lastStatus = {}, seenEvents = {};
function currentPending() { if (!lastTask || lastTask.id !== current) return null; const r = lastTask.reqs.find((r) => (r.status || "pending") === "pending");
  return r ? { task: current, id: r.id, approval: listOf(r.payload, "approvals").length > 0 } : null; }
function statusReport() {
  if (setup && !setup.ready) { const n = setup.checks.filter((c) => !c.ok).length; return n + (n === 1 ? " system is" : " systems are") + " still offline{,t}. Run setup and I can start working."; }
  if (!lastTask) return "All systems nominal{,t}. Nothing running at the moment.";
  const s = lastTask.status, n = lastTask.plan.length;
  return "Current task: " + (lastTask.query || "unnamed") + ". " + cap(statusWord(s).toLowerCase()) + (n ? ", " + lastTask.doneCount + " of " + n + " steps done." : ".");
}
function refreshMode() {
  if (rec) return;
  if (setup && !setup.ready) { document.body.classList.add("offline"); return setMode("offline", "SYSTEMS OFFLINE"); }
  document.body.classList.remove("offline");
  const st = lastTask && lastTask.id === current ? lastTask.status : "";
  if (currentPending()) return setMode("waiting", "AWAITING YOU");
  if (current && (ACTIVE.has(st) || !st)) return setMode("thinking", st === "planning" ? "PLANNING" : "EXECUTING");
  setMode("standby", "STANDBY");
}

async function refreshState(first) {
  const was = setup && setup.ready;
  try { setup = await api("/api/state"); } catch { setup = null; }
  const d = $("diag"); d.replaceChildren(); $("fix").replaceChildren();
  if (!setup) { $("pill").textContent = "CONSOLE ERROR"; return; }
  setup.checks.forEach((c) => d.append(el("li", { class: c.ok ? "ok" : "" }, el("span", {}, c.label), el("span", {}, c.ok ? "ONLINE" : "OFFLINE"))));
  $("sysCount").textContent = setup.checks.filter((c) => c.ok).length + "/" + setup.checks.length;
  $("pill").textContent = setup.ready ? (setup.demo ? "ONLINE · DEMO" : "ONLINE") : "SETUP NEEDED";
  if (!setup.ready) $("fix").append(el("button", { class: "btn amber", type: "button", onclick: runSetup }, "RUN SETUP"));
  $("send").disabled = !setup.ready;
  if (!first && was === false && setup.ready) { SFX.done(); say("All systems are now online{,t}. Ready when you are."); }
  refreshMode();
}
function greet() {
  const h = new Date().getHours(), part = h < 5 ? "evening" : h < 12 ? "morning" : h < 18 ? "afternoon" : "evening";
  if (!setup) return say("Good " + part + ". I can't reach my console server.");
  say(LINES.greet(part, setup.ready));
}
async function runSetup() { try { const r = await api("/api/setup", {}); toast(r.ok ? "SETUP OPENED IN TERMINAL" : r.detail); say("Setup is running in Terminal{,t}. I'll let you know when my systems come online."); } catch (e) { toast(e.message); } }

async function refreshMissions() {
  let items = []; try { items = listOf((await api("/api/tasks")).data, "tasks", "items"); } catch {}
  $("tMissions").textContent = items.length;
  const m = $("missions"); m.replaceChildren();
  if (!items.length) { m.append(el("li", { class: "none" }, "No missions yet")); return; }
  items.slice().reverse().forEach((t) => { const id = t.id || t.task_id; if (!id) return;
    m.append(el("li", {}, el("button", { type: "button", "aria-current": String(id === current), onclick: () => { SFX.blip(); openTask(id, false); } },
      el("span", { class: "q" }, t.query || id), el("span", { class: "s" }, statusWord(t.status))))); });
}

function openTask(id, fresh) { current = id; clearTimeout(pollTimer); if (!fresh) { spoken.add(id + ":old"); typeOut("Mission on screen."); } poll(); refreshMissions(); }
function newTask() { current = null; lastTask = null; clearTimeout(pollTimer); document.body.classList.remove("busy-card");
  $("steps").replaceChildren(el("li", { class: "none" }, "No active plan")); $("feed").replaceChildren(); $("action").replaceChildren(); $("action").dataset.key = ""; $("stepCount").textContent = ""; $("heard").textContent = ""; refreshMode(); refreshMissions(); }

async function poll() {
  if (!current) return; const id = current; let d;
  try { d = await api("/api/tasks/" + encodeURIComponent(id)); } catch (e) { pollTimer = setTimeout(poll, 4000); return; }
  if (id !== current) return;
  const s = render(id, d);
  if (s !== lastStatus[id]) { lastStatus[id] = s; refreshMissions(); }
  pollTimer = setTimeout(poll, ACTIVE.has(s) || !s ? 1500 : 10000);
}

function render(id, d) {
  const st = parse(d.status && d.status.data) || {}, status = String(st.status || st.state || "");
  const events = listOf(d.events && d.events.data, "events", "items").map((e) => ({ ...e, payload: parse(e.payload) }));
  const reqs = listOf(d.requests && d.requests.data, "requests", "feedback", "items").map((r) => ({ ...r, payload: parse(r.payload) }));
  const result = parse(d.result && d.result.data);
  let plan = listOf(st.plan, "steps"); for (const e of events) { const s = listOf(e.payload, "steps", "step_definitions"); if (s.length) plan = s; }
  const doneIds = new Set(events.filter((e) => /finished|settled|completed|succeeded/.test(e.kind)).map((e) => e.payload && e.payload.step_id).filter(Boolean));
  const started = events.filter((e) => /started/.test(e.kind)).map((e) => e.payload && e.payload.step_id).filter(Boolean), nowStep = started[started.length - 1];
  const finished = !ACTIVE.has(status) && status;
  const silent = spoken.has(id + ":old");
  const once = (key, text, sfx) => { const k = id + ":" + key; if (spoken.has(k)) return; spoken.add(k); if (!silent) { if (sfx) SFX[sfx](); say(text); } };

  const sl = $("steps"); sl.replaceChildren();
  if (!plan.length) sl.append(el("li", { class: "none" }, status === "planning" || !status ? "Calculating…" : "No plan recorded"));
  plan.forEach((s) => { const sid = s.id || s.step_id; sl.append(el("li", { class: doneIds.has(sid) || finished === "completed" ? "done" : sid === nowStep ? "now" : "" }, s.title || s.goal || s.description || textOf(s) || words(sid))); });
  $("stepCount").textContent = plan.length ? [...doneIds].filter((x) => plan.some((s) => (s.id || s.step_id) === x)).length + "/" + plan.length : "";

  const seen = seenEvents[id] || 0; seenEvents[id] = events.length;
  if (!silent && events.length > seen) { tele.actions += events.slice(seen).filter((e) => /tool_finished/.test(e.kind)).length; $("tActions").textContent = tele.actions; if (seen) SFX.blip(); }
  const fl = $("feed"); fl.replaceChildren();
  events.slice().reverse().forEach((e, i) => { if (listOf(e.payload, "steps", "step_definitions").length) return;
    const p = e.payload || {}, tool = p.tool || p.tool_name || p.name, msg = textOf(p), err = /error|failed|invalid|exhausted|timeout/.test(e.kind);
    fl.append(el("li", { class: (err ? "err " : "") + (i < events.length - seen ? "new" : "") }, el("span", { class: "t" }, (cap(words(e.kind)) || "").toUpperCase()), tool ? el("b", {}, words(tool) + " ") : null, msg)); });

  once("ack", LINES.ack());
  if (plan.length) once("plan", LINES.plan(plan.length, plan[0].title || plan[0].goal || textOf(plan[0]) || "get started"));

  const box = $("action"), keep = box.querySelector(".reply"), kept = keep && keep.value, focused = keep && document.activeElement === keep;
  const pend = reqs.find((r) => (r.status || "pending") === "pending");
  const final = result && (result.final || result.result || result.answer || result.summary || (typeof result === "string" ? result : ""));
  const key = [id, pend ? pend.id : "", status, final ? String(final).length : 0, events.length ? 1 : 0].join("|");
  if (box.dataset.key !== key) {
    box.dataset.key = key; box.replaceChildren();
    if (pend) {
      const p = pend.payload || {}, approvals = listOf(p, "approvals"), card = el("div", { class: "alert", role: "alertdialog", "aria-label": "NOCA needs your decision" });
      if (approvals.length) {
        const what = (textOf(p) || "use " + words(approvals[0].tool || approvals[0].name || "a tool")).replace(/\?$/, "");
        card.append(el("h3", {}, "AUTHORIZATION REQUIRED"), el("p", {}, what),
          el("code", {}, approvals.map((a) => words(a.tool || a.tool_name || a.name || "tool") + "  " + JSON.stringify(a.args || a.arguments || a.input || {})).join("\n")),
          el("div", { class: "row" }, el("button", { class: "btn amber", type: "button", onclick: () => respond(id, pend.id, { decision: "approve" }) }, "AUTHORIZE"),
            el("button", { class: "btn ghost", type: "button", onclick: () => respond(id, pend.id, { decision: "deny" }) }, "DENY")),
          el("p", { class: "hint" }, "Or just say “yes” or “no”."));
        once("req:" + pend.id, LINES.askApprove(what.charAt(0).toLowerCase() + what.slice(1)), "alert");
      } else {
        const ta = el("input", { class: "reply", "aria-label": "Your answer", placeholder: "Type or say your answer" });
        card.append(el("h3", {}, "INPUT REQUIRED"), el("p", {}, textOf(p) || "I need a little more information to continue."), ta,
          el("div", { class: "row" }, el("button", { class: "btn amber", type: "button", onclick: () => ta.value.trim() && respond(id, pend.id, { message: ta.value.trim() }) }, "SEND ANSWER")));
        if (kept) ta.value = kept; if (focused) setTimeout(() => ta.focus());
        once("req:" + pend.id, textOf(p) || "I need a little more information to continue.", "alert");
      }
      box.append(card);
    }
    if (final) box.append(el("div", { class: "final" + (status === "failed" ? " bad" : "") }, typeof final === "string" ? final : (final.conclusion || JSON.stringify(final))));
    if (!events.length && !final && d.launch_log && /error|fail|denied|not found/i.test(d.launch_log)) box.append(el("div", { class: "final bad" }, d.launch_log.trim().split("\n").slice(-3).join("\n")));
    if (ACTIVE.has(status) || !status) box.append(el("div", { class: "row", style: "justify-content:center;margin-top:12px" }, el("button", { class: "btn red", type: "button", onclick: () => stopTask(id) }, "ABORT TASK")));
  }
  if (final) { const txt = typeof final === "string" ? final : (final.conclusion || final.summary || final.answer || textOf(final) || "It's finished."); once("final", LINES.done(txt.length > 400 ? txt.slice(0, 400) + "…" : txt), "done"); if (!silent && !spoken.has(id + ":mem")) { spoken.add(id + ":mem"); remember("assistant", "Task result: " + txt); } }
  else if (status === "failed") once("failed", LINES.failed(), "error");
  else if (status === "stopped") once("stopped", "Task aborted.");
  // `noca task start` can print an error from its follow-up event stream while the task runs fine,
  // so only report a failed launch once the task itself is unknown.
  if (!events.length && !final && d.launch_log && /error|fail|denied|not found/i.test(d.launch_log) && d.status && /not found|unknown task|no such/i.test(String(d.status.error || ""))) once("launchfail", "I couldn't start that task{,t}. The error is on screen.", "error");

  document.body.classList.toggle("busy-card", box.children.length > 0);
  lastTask = { id, status, reqs, plan, query: st.query, doneCount: doneIds.size };
  refreshMode();
  return status;
}

async function respond(id, rid, body) {
  SFX.blip();
  try { const r = await api("/api/tasks/" + encodeURIComponent(id) + "/respond", { request_id: rid, ...body });
    if (!r.ok) return say("That didn't go through. " + (r.detail || ""));
    if (body.decision === "approve") { tele.approvals++; $("tApprovals").textContent = tele.approvals; }
    say(body.decision === "approve" ? LINES.approved() : body.decision === "deny" ? LINES.denied() : LINES.answered());
    clearTimeout(pollTimer); setTimeout(poll, 600);
  } catch (e) { toast(e.message); }
}
async function stopTask(id, viaVoice) {
  if (!viaVoice && !confirm("Abort this task? NOCA finishes its current action, then stops.")) return;
  try { const r = await api("/api/tasks/" + encodeURIComponent(id) + "/stop", {}); say(r.ok ? "Aborting the task{,t}." : "I couldn't stop it. " + r.detail); } catch (e) { toast(e.message); }
}
async function submit(q, acked) {
  if (setup && !setup.ready) { SFX.error(); return say(LINES.offline()); }
  SFX.blip(); $("send").disabled = true; $("heard").textContent = q;
  try { const r = await api("/api/tasks", { query: q }); $("prompt").value = ""; newTask(); $("heard").textContent = q; if (acked) spoken.add(r.task_id + ":ack"); openTask(r.task_id, true); }
  catch (e) { SFX.error(); say(/already has active task/.test(e.message) ? "I'm still finishing the previous task{,t}. Say “stop the task” if you'd like me to drop it." : "I couldn't start that{,t}. " + e.message); }
  finally { $("send").disabled = !(setup && setup.ready); }
}

/* ================= settings ================= */
const THEMES = [["arc", "ARC", "#4FD8FF"], ["ember", "EMBER", "#FFB547"], ["ion", "ION", "#A98BFF"], ["mono", "MONO", "#D8E2EA"]];
let pickedTheme = S.appearance.theme;
function fillVoices() {
  const s = $("sVoice"), vs = englishVoices(); s.replaceChildren();
  vs.sort((a, b) => (/GB/.test(b.lang) - /GB/.test(a.lang)) || a.name.localeCompare(b.name)).forEach((v) => s.append(el("option", { value: v.name }, v.name + " (" + v.lang + ")")));
  if (voice) s.value = voice.name;
}
function engineRows() { const n = $("sEngine").value === "natural"; $("nRow").hidden = !n; $("styleRow").hidden = !n; $("sRow").hidden = n; $("pRow").hidden = n; }
$("sEngine").addEventListener("change", engineRows);
function fillThemes() {
  $("sTheme").replaceChildren(...THEMES.map(([id, label, color]) => {
    const b = el("button", { type: "button", class: "swatch", role: "radio", "aria-checked": String(id === pickedTheme), "data-theme": id }, el("i"), label);
    b.firstChild.style.background = color; b.firstChild.style.color = color;
    b.addEventListener("click", () => { pickedTheme = id; fillThemes(); });
    return b;
  }));
}
function openSettings() {
  const a = S.assistant, v = S.voice, l = S.listening, ap = S.appearance;
  fillVoices(); $("sNVoice").replaceChildren(...NVOICES.map(([id, label]) => el("option", { value: id }, label)));
  $("sAsst").value = a.name; $("sAddr").value = a.address_as; $("sName").value = a.user_name; $("nameRow").hidden = a.address_as !== "name"; $("sPers").value = a.personality;
  $("sEngine").value = v.engine; $("sNVoice").value = v.voice; $("sRate").value = v.speed; $("sPitch").value = v.pitch; $("sStyle").value = v.style; engineRows();
  $("sHands").checked = l.hands_free; $("sHands").disabled = !NATIVE; $("sWake").value = a.wake_words.join(", ");
  $("sCity").value = a.home_city || ""; $("sCloud").checked = l.cloud_transcription; $("sCloud").disabled = !CONF.voice_ready;
  $("sEos").value = String([700, 1000, 1400, 1800].reduce((p, c) => Math.abs(c - l.end_of_speech_ms) < Math.abs(p - l.end_of_speech_ms) ? c : p));
  pickedTheme = ap.theme; fillThemes(); $("sLayout").value = ap.layout; $("sCaps").checked = ap.captions; $("sSfx").checked = ap.sounds; $("sBoot").checked = ap.startup_animation;
  $("sErr").textContent = ""; $("settings").showModal();
}
$("sAddr").addEventListener("change", () => { $("nameRow").hidden = $("sAddr").value !== "name"; });
$("sForm").addEventListener("submit", (e) => { if (e.submitter && e.submitter.value === "cancel") return; e.preventDefault(); $("sSave").click(); });
function readSettings() {
  const wake = $("sWake").value.split(",").map((w) => w.trim()).filter(Boolean);
  return {
    assistant: { name: $("sAsst").value.trim(), address_as: $("sAddr").value, user_name: $("sName").value.trim(), personality: $("sPers").value.trim(), wake_words: wake, home_city: $("sCity").value.trim() },
    voice: { engine: $("sEngine").value, voice: $("sNVoice").value || S.voice.voice, speed: parseFloat($("sRate").value), pitch: parseFloat($("sPitch").value),
             style: $("sStyle").value.trim(), system_voice: $("sVoice").value || "" },
    listening: { hands_free: $("sHands").checked, end_of_speech_ms: parseInt($("sEos").value, 10), cloud_transcription: $("sCloud").checked },
    appearance: { theme: pickedTheme, layout: $("sLayout").value, captions: $("sCaps").checked, sounds: $("sSfx").checked, startup_animation: $("sBoot").checked },
  };
}
// Make the running page match the saved settings.
function adopt(conf) {
  const before = S; CONF = conf; S = conf.settings;
  addrMode = S.assistant.address_as; userName = S.assistant.user_name; rate = S.voice.speed; pitch = S.voice.pitch;
  engine = S.voice.engine; nVoice = S.voice.voice; sfxOn = S.appearance.sounds; pickVoice();
  $("sfxTog").setAttribute("aria-pressed", String(sfxOn));
  buildWakeWords(); applyAppearance();
  if (NATIVE) { native("config", { endOfSpeechMs: S.listening.end_of_speech_ms }); if (before.listening.hands_free !== S.listening.hands_free) { handsFree = S.listening.hands_free; native("handsfree", { on: handsFree }); } }
}
async function saveSettings(patch) {
  try { adopt(await api("/api/config", { settings: patch })); return true; }
  catch (e) { const f = e.fields ? Object.entries(e.fields).map(([k, m]) => k.split(".").pop().replace(/_/g, " ") + " " + m).join("; ") : e.message; $("sErr").textContent = f; toast("SETTINGS NOT SAVED"); return false; }
}
$("sTest").addEventListener("click", () => {
  const p = readSettings().voice; const keep = [engine, nVoice, rate, pitch];
  engine = p.engine; nVoice = p.voice; rate = p.speed; pitch = p.pitch; unlocked = true;
  say("Good to meet you{,t}. This is how I'll sound.", { show: false });
  [engine, nVoice, rate, pitch] = keep;
});
$("sSave").addEventListener("click", async () => {
  store.set("setupDone", "1");
  if (await saveSettings(readSettings())) { $("settings").close("ok"); setTimeout(warmVoice, 3000); say("Settings saved{,t}."); }
});
$("sReset").addEventListener("click", async () => {
  if (!confirm("Put every setting back to its default?")) return;
  try { adopt(await api("/api/config", { reset: true })); $("settings").close("ok"); say("Back to factory settings{,t}."); } catch (e) { $("sErr").textContent = e.message; }
});
$("settings").addEventListener("close", () => store.set("setupDone", "1"));
$("setTog").addEventListener("click", openSettings);

/* ================= controls ================= */
$("prompt").addEventListener("blur", () => setTimeout(() => { if (document.activeElement !== $("prompt")) document.body.classList.remove("typing"); }, 150));
$("cmd").addEventListener("submit", (e) => { e.preventDefault(); const q = $("prompt").value.trim(); if (q) { $("prompt").value = ""; $("prompt").blur(); $("heard").textContent = q; handleSpoken(q); } });
$("mic").addEventListener("click", listen);
$("coreWrap").addEventListener("click", listen);
$("coreWrap").addEventListener("keydown", (e) => { if (e.key === "Enter") listen(); });
$("newTask").addEventListener("click", () => { SFX.blip(); newTask(); say("Ready for a new task{,t}."); });
function setVoice(on) { voiceOn = on; store.set("voice", on ? "on" : "off"); $("voiceTog").setAttribute("aria-pressed", String(on)); if (!on) stopSpeech(); toast(on ? "VOICE ON" : "VOICE OFF"); if (on) say("Voice restored{,t}.", { show: false }); }
function setSfx(on) { sfxOn = on; saveSettings({ appearance: { sounds: on } }); $("sfxTog").setAttribute("aria-pressed", String(on)); toast(on ? "SOUND ON" : "SOUND OFF"); if (on) SFX.blip(); }
function setWake(on) { if (NATIVE) return setHandsFree(!handsFree); if (on && !SR) return toast("WAKE WORD NEEDS CHROME"); wakeOn = on; $("wakeTog").setAttribute("aria-pressed", String(on)); on ? (meter(), startWake()) : stopWake(); toast(on ? "SAY “" + S.assistant.name.toUpperCase() + "” TO WAKE ME" : "WAKE WORD OFF"); }
function fullscreen() { if (NATIVE) return native("fullscreen"); document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen().catch(() => {}); }
$("voiceTog").setAttribute("aria-pressed", String(voiceOn)); $("sfxTog").setAttribute("aria-pressed", String(sfxOn));
$("voiceTog").addEventListener("click", () => setVoice(!voiceOn));
$("sfxTog").addEventListener("click", () => setSfx(!sfxOn));
$("wakeTog").addEventListener("click", () => setWake(!wakeOn));
let booted = false;
addEventListener("keydown", (e) => {
  if (!booted) return;
  const typing = /INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName) || $("settings").open;
  if (e.key === "Escape") { if (rec) NATIVE ? native("stop") : rec.stop(); document.activeElement.blur(); return; }
  if (typing || e.metaKey || e.ctrlKey || e.altKey) return;
  if (e.code === "Space") { e.preventDefault(); listen(); }
  else if (e.key === "/") { e.preventDefault(); document.body.classList.add("typing"); $("prompt").focus(); }
  else if (/^[vV]$/.test(e.key)) setVoice(!voiceOn);
  else if (/^[sS]$/.test(e.key)) setSfx(!sfxOn);
  else if (/^[wW]$/.test(e.key)) setWake(!wakeOn);
  else if (/^[fF]$/.test(e.key)) fullscreen();
  else if (e.key === ",") { e.preventDefault(); openSettings(); } // keep the comma out of the first field
});

/* ================= clock + boot ================= */
function clock() { const d = new Date(); $("time").textContent = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  $("date").textContent = d.toLocaleDateString([], { weekday: "long", month: "long", day: "numeric" }).toUpperCase(); }
clock(); setInterval(clock, 1000);

let skip = false;
const wait = (ms) => new Promise((r) => setTimeout(r, skip || reduced ? 0 : ms));
async function boot() {
  const pre = $("bootLog"), pct = $("bootPct"), b = $("boot");
  const doSkip = () => { skip = true; }; b.addEventListener("click", doSkip); addEventListener("keydown", doSkip, { once: true });
  // Reconnecting after a restart: no startup sound or animation, straight back to the orb.
  const quiet = CONF.quiet_start || !S.appearance.startup_animation || Date.now() - Number(store.get("lastGreet", "0")) < 30 * 60e3;
  if (NATIVE) native("config", { endOfSpeechMs: S.listening.end_of_speech_ms });
  if (quiet) { skip = true; b.style.transition = "none"; }
  else try { SFX.boot(); } catch {}
  const statePromise = refreshState(true);
  const lines = ["CORE KERNEL ................... LOADED", "HOLOGRAPHIC INTERFACE ......... ONLINE", "VOICE SYNTHESIS ............... " + (engine === "natural" ? "NATURAL" : "speechSynthesis" in window ? "ONLINE" : "UNAVAILABLE"),
    "SPEECH RECOGNITION ............ " + (NATIVE ? "ON-DEVICE" : SR ? "ONLINE" : "UNAVAILABLE"), "LOCAL CHANNEL ................. 127.0.0.1 · TOKEN LOCKED", "MODEL ROUTER .................. PROBING", "AGENT UPLINK .................. PROBING"];
  let p = 0; const pi = setInterval(() => { p = Math.min(97, p + .4 + Math.random() * 1.8); pct.textContent = Math.floor(p); if (p >= 100) clearInterval(pi); }, 32);
  await wait(900);
  if (document.body.classList.contains("orb")) await wait(quiet ? 0 : 1500);
  else for (const l of lines) { pre.textContent += "› " + l + "\n"; await wait(190); }
  await statePromise;
  const ok = (id) => { const c = setup && setup.checks.find((c) => c.id === id); return c && c.ok ? "ONLINE" : "OFFLINE"; };
  pre.textContent = pre.textContent.replace("ROUTER .................. PROBING", "ROUTER .................. " + ok("router")).replace("UPLINK .................. PROBING", "UPLINK .................. " + ok("sandbox"));
  await wait(quiet ? 0 : 700); clearInterval(pi); pct.textContent = "100";
  b.classList.add("gone"); document.body.classList.add("live"); booted = true;
  sizeCanvas(); bootStart = performance.now(); requestAnimationFrame(drawCore);
  setTimeout(() => {
    if (!CONF.quiet_start && Date.now() - Number(store.get("lastGreet", "0")) > 30 * 60e3) { greet(); store.set("lastGreet", String(Date.now())); }
    if (NATIVE && handsFree) setTimeout(() => native("handsfree", { on: true }), 1500);
    setTimeout(warmVoice, 9000); if (!store.get("setupDone", "")) setTimeout(() => { say("Before we begin: how would you like me to address you?"); openSettings(); }, 4500); }, skip || reduced ? 300 : 1300);
}
if (!document.body.classList.contains("orb")) { sizeBg(); if (!reduced) drawBg(); }
let lastTalk = performance.now(), lastCaption = "";
setInterval(() => {
  const cap = $("said").textContent + "|" + $("heard").textContent;
  if (speaking || rec || mode === "thinking" || mode === "waiting" || cap !== lastCaption) lastTalk = performance.now();
  lastCaption = cap;
  document.querySelector(".speech").classList.toggle("quiet", performance.now() - lastTalk > 5000);
}, 400);
newTask(); refreshMissions(); boot();
setInterval(() => refreshState(false), 10000); setInterval(refreshMissions, 9000); setInterval(teleTick, 1000);
