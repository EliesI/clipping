// PROTOTYPE — éditeur de montage : aperçu en direct sur canvas (reproduit le moteur de rendu à l'approximation
// près), timeline à pistes, retouches enregistrées dans edits.json. Aucun rendu final ici.
"use strict";

const OUT_W = 1080, OUT_H = 1920;
const PAD = 10;            // secondes visibles autour du clip (bornes élargissables)
const GAP_S = 0.35;        // même règle de regroupement que le moteur
const clipId = location.pathname.split("/").filter(Boolean).pop();

const $ = (sel) => document.querySelector(sel);
const canvas = $("#preview");
const ctx = canvas.getContext("2d");
const video = document.createElement("video");
video.preload = "auto";
video.playsInline = true;

let D = null;              // données du serveur
let E = null;              // retouches (état éditable)
let selected = null;       // {type, id}
let pxPerSec = 90;
let playing = false;
let dirty = false;
const media = {};          // éléments <audio>/<video>/<img> des fichiers importés
const fontsReady = {};

// ---------------------------------------------------------------- chargement
async function load() {
  D = await (await fetch(`/editor/api/clips/${clipId}`)).json();
  $("#clipTitle").textContent = `#${D.clip.id} — ${D.clip.title}  ·  ${D.video.title || ""}`;
  video.src = `/editor/api/videos/${D.video.id}/source`;
  const tpl = D.templates[D.clip.template] || Object.values(D.templates)[0];
  E = D.edits || {
    version: 1,
    template: D.clip.template,
    trim: { start: D.clip.start, end: D.clip.end },
    shots: {},
    words: {},
    style: styleFromTemplate(tpl),
    title: { enabled: !!(tpl.title_bar && tpl.title_bar.enabled), text: D.clip.title },
    bands: [], broll: [], music: [],
    voiceVolume: 1,
  };
  for (const f of D.fonts) loadFont(f);
  for (const name of D.assets) ensureMedia(name);
  [...E.broll, ...E.music].forEach((it) => ensureMedia(it.asset));
  video.addEventListener("loadeddata", () => { seek(E.trim.start); });
  video.addEventListener("seeked", draw);
  buildStylePanel();
  renderAssets();
  renderTimeline();
  showInspector();
  requestAnimationFrame(loop);
}

function styleFromTemplate(t) {
  return {
    font: t.font, bold: !!t.bold, size: t.size, color: t.color, highlight: t.highlight,
    outline: t.outline, shadow: t.shadow, shadowBlur: t.shadow_blur || 0, spacing: t.spacing || 0,
    y: t.y, uppercase: t.uppercase, lowercase: !!t.lowercase,
    wordsPerGroup: t.words_per_group, maxChars: t.max_chars,
    titleFont: t.title_bar ? t.title_bar.font : "Montserrat ExtraBold",
    titleSize: t.title_bar ? t.title_bar.size : 72, titleY: t.title_bar ? t.title_bar.margin_v : 220,
  };
}

function fontInfo(ass, bold) {
  return D.fonts.find((f) => f.ass === ass && f.bold === !!bold) || D.fonts.find((f) => f.ass === ass) || D.fonts[0];
}

function cssFamily(f) { return `ed-${f.query.replace(/[^A-Za-z0-9]/g, "")}`; }

function loadFont(f) {
  const face = new FontFace(cssFamily(f), `url(/editor/api/font?name=${encodeURIComponent(f.query)})`);
  face.load().then((ff) => { document.fonts.add(ff); fontsReady[f.query] = true; draw(); }).catch(() => {});
}

// Le moteur (libass) donne à la taille ASS la hauteur « win ascent + descent » ; le canvas prend la taille comme
// em : on convertit avec l'échelle propre à chaque police.
function canvasFont(ass, bold, size) {
  const f = fontInfo(ass, bold);
  return { css: `${Math.round(size * f.scale)}px ${cssFamily(f)}`, info: f };
}

// ---------------------------------------------------------------- temps et plan
function srcTime() { return video.currentTime; }
function planFrame(t) {
  const p = D.plan;
  const i = Math.round((t - p.start) * p.fps);
  return Math.max(0, Math.min(p.frames - 1, i));
}
function locate(i) {
  const shots = D.plan.shots;
  for (let s = 0; s < shots.length; s++) if (i < shots[s].b) return [s, Math.max(0, i - shots[s].a)];
  const last = shots.length - 1;
  return [last, shots[last].b - shots[last].a - 1];
}
function shotTimes(s) {
  const p = D.plan, sh = p.shots[s];
  return [p.start + sh.a / p.fps, p.start + sh.b / p.fps];
}
function effectiveShot(s, k) {
  const sh = D.plan.shots[s], o = E.shots[s] || {};
  return {
    layout: o.layout || sh.layout[k],
    x: o.x != null ? o.x : sh.x[k],
    zoom: o.zoom != null ? o.zoom : sh.zoom[k],
    sx: sh.sx, sy: sh.sy, size: sh.size, box: sh.box, k,
  };
}

// ---------------------------------------------------------------- aperçu (canvas)
function clamp(v, lo, hi) { return Math.min(Math.max(v, lo), hi); }

function singleRect(w, h, cx, ch, outW, outH) {
  ch = Math.min(ch, h);
  let cw = Math.round(ch * outW / outH);
  if (cw > w) { cw = w; ch = Math.round(w * outH / outW); }
  return [clamp(cx * w - cw / 2, 0, w - cw), 0, cw, ch];
}

function stackRects(w, h, xs, ys, sizes, faceFrac, outW, outH) {
  const phOut = Math.floor(outH / 2);
  return xs.map((cx, j) => {
    let pw = Math.min(Math.max(sizes[j] * w / faceFrac, 0.28 * w), 0.625 * w);
    let ph = pw * phOut / outW;
    if (ph > h) { ph = h; pw = h * outW / phOut; }
    if (pw > w) { pw = w; ph = w * phOut / outW; }
    return [clamp(cx * w - pw / 2, 0, w - pw), clamp(ys[j] * h - 0.4 * ph, 0, h - ph), pw, ph];
  });
}

function drawCover(src, sw, sh, x, y, w, h, filter) {
  const scale = Math.max(w / sw, h / sh);
  const dw = sw * scale, dh = sh * scale;
  ctx.save();
  ctx.beginPath(); ctx.rect(x, y, w, h); ctx.clip();
  ctx.filter = filter || "none";
  ctx.drawImage(src, x + (w - dw) / 2, y + (h - dh) / 2, dw, dh);
  ctx.restore();
}

function drawFrame(t) {
  const w = D.video.width, h = D.video.height;
  ctx.fillStyle = "#000"; ctx.fillRect(0, 0, OUT_W, OUT_H);
  if (video.readyState < 2) return;
  const [s, k] = locate(planFrame(t));
  const sh = effectiveShot(s, k);
  if (sh.layout === "FIT") {
    drawCover(video, w, h, 0, 0, OUT_W, OUT_H, "blur(28px) brightness(0.85)");
    const [bx, by, bw, bh] = sh.box || [0, 0, 1, 1];
    const cw = bw * w, chh = bh * h;
    const fs = Math.min(OUT_W / cw, OUT_H * 0.6 / chh);
    const dw = cw * fs, dh = chh * fs;
    const top = Math.max(0, (OUT_H - dh) / 2 - 80);
    ctx.drawImage(video, bx * w, by * h, cw, chh, (OUT_W - dw) / 2, top, dw, dh);
  } else if (sh.layout === "STACK" && sh.sx) {
    const rects = stackRects(w, h, sh.sx.map((v) => v[k]), sh.sy.map((v) => v[k]), sh.size, 0.28, OUT_W, OUT_H);
    rects.forEach(([x, y, pw, ph], j) => ctx.drawImage(video, x, y, pw, ph, 0, j * OUT_H / 2, OUT_W, OUT_H / 2));
  } else {
    const [x, y, cw, ch] = singleRect(w, h, sh.x, sh.zoom, OUT_W, OUT_H);
    ctx.drawImage(video, x, y, cw, ch, 0, 0, OUT_W, OUT_H);
  }
}

function drawBroll(t) {
  for (const b of E.broll) {
    if (t < b.start || t >= b.end) continue;
    const m = media[b.asset];
    if (!m || !m.el) continue;
    const el = m.el;
    const sw = el.videoWidth || el.naturalWidth, shh = el.videoHeight || el.naturalHeight;
    if (!sw) continue;
    if (b.fit === "contain") {
      drawCover(el, sw, shh, 0, 0, OUT_W, OUT_H, "blur(28px) brightness(0.8)");
      const scale = Math.min(OUT_W / sw, OUT_H / shh);
      ctx.drawImage(el, (OUT_W - sw * scale) / 2, (OUT_H - shh * scale) / 2, sw * scale, shh * scale);
    } else {
      drawCover(el, sw, shh, 0, 0, OUT_W, OUT_H);
    }
  }
}

function wordList() {
  // mots du clip après retouches (texte, temps, suppression), dans les bornes
  return D.words.map((w, i) => ({ i, ...w, ...(E.words[i] || {}) }))
    .filter((w) => !w.deleted && w.s >= E.trim.start - 0.05 && w.e <= E.trim.end + 0.05);
}

function displayText(raw) {
  let t = raw.replace(/[«»"“”,.…;:]/g, "").trim();
  if (E.style.uppercase) t = t.toUpperCase();
  else if (E.style.lowercase) t = t.toLowerCase();
  return t;
}

function groups() {
  const st = E.style, out = [];
  let cur = [];
  for (const w of wordList()) {
    const t = displayText(w.w);
    if (!t) continue;
    const item = { ...w, t };
    if (cur.length && (cur.length === st.wordsPerGroup
        || cur.reduce((a, x) => a + x.t.length + 1, 0) + t.length > st.maxChars
        || w.s - cur[cur.length - 1].e > GAP_S
        || /[.?!,]$/.test(cur[cur.length - 1].w.trim()))) {
      out.push(cur); cur = [];
    }
    cur.push(item);
  }
  if (cur.length) out.push(cur);
  return out;
}

function drawSubtitles(t) {
  const st = E.style, gs = groups();
  for (let g = 0; g < gs.length; g++) {
    const grp = gs[g];
    let end = grp[grp.length - 1].e + 0.2;
    if (g + 1 < gs.length) end = Math.min(end + 0.3, gs[g + 1][0].s);
    if (t < grp[0].s || t >= end) continue;
    let active = grp.length - 1;
    for (let i = 0; i < grp.length; i++) if (t >= grp[i].s) active = i;
    const nChars = grp.reduce((a, x) => a + x.t.length + 1, 0) - 1;
    const size = nChars <= st.maxChars ? st.size : Math.floor(st.size * st.maxChars / nChars);
    const { css } = canvasFont(st.font, st.bold, size);
    ctx.save();
    ctx.font = css;
    ctx.letterSpacing = `${st.spacing}px`;
    ctx.textBaseline = "middle";
    const space = ctx.measureText(" ").width;
    const widths = grp.map((x, i) => ctx.measureText(x.t).width * (i === active && st.highlight ? 1.08 : 1));
    const total = widths.reduce((a, b) => a + b, 0) + space * (grp.length - 1);
    let x = OUT_W / 2 - total / 2;
    grp.forEach((wd, i) => {
      const isActive = i === active && st.highlight;
      ctx.save();
      ctx.translate(x + widths[i] / 2, st.y);
      if (isActive) ctx.scale(1.08, 1.08);
      ctx.textAlign = "center";
      if (st.shadowBlur) {
        ctx.shadowColor = "rgba(0,0,0,0.6)"; ctx.shadowBlur = st.shadowBlur * 2; ctx.shadowOffsetY = st.shadow;
      } else if (st.shadow) {
        ctx.fillStyle = "rgba(0,0,0,0.5)"; ctx.fillText(wd.t, st.shadow, st.shadow);
      }
      if (st.outline) {
        ctx.lineJoin = "round"; ctx.lineWidth = st.outline * 2; ctx.strokeStyle = "#000"; ctx.strokeText(wd.t, 0, 0);
      }
      ctx.fillStyle = isActive ? st.highlight : st.color;
      ctx.fillText(wd.t, 0, 0);
      ctx.restore();
      x += widths[i] + space;
    });
    ctx.restore();
  }
}

function wrapLines(text, maxW) {
  const words = text.split(/\s+/), lines = [];
  let line = "";
  for (const w of words) {
    const test = line ? line + " " + w : w;
    if (ctx.measureText(test).width > maxW && line) { lines.push(line); line = w; } else line = test;
  }
  if (line) lines.push(line);
  return lines;
}

function drawBox(text, fontAss, bold, size, y, bg, fg, pad, maxW, fullWidth) {
  const { css } = canvasFont(fontAss, bold, size);
  ctx.save();
  ctx.font = css; ctx.textAlign = "center"; ctx.textBaseline = "top";
  const lines = wrapLines(text, maxW);
  const lh = size;
  lines.forEach((ln, i) => {
    const wdt = ctx.measureText(ln).width;
    ctx.fillStyle = bg;
    if (fullWidth) ctx.fillRect(0, y + i * lh - pad, OUT_W, lh + 2 * pad);
    else ctx.fillRect(OUT_W / 2 - wdt / 2 - pad, y + i * lh - pad, wdt + 2 * pad, lh + 2 * pad);
  });
  ctx.fillStyle = fg;
  lines.forEach((ln, i) => ctx.fillText(ln, OUT_W / 2, y + i * lh + size * 0.08));
  ctx.restore();
}

function drawOverlays(t) {
  if (E.title.enabled && E.title.text) {
    const up = E.style.uppercase ? E.title.text.toUpperCase() : E.title.text;
    drawBox(up, E.style.titleFont, false, E.style.titleSize, E.style.titleY, "#fff", "#000", 16, OUT_W - 2 * 96, false);
  }
  for (const b of E.bands) {
    if (t < b.start || t >= b.end) continue;
    drawBox(b.text, b.font, b.bold, b.size, b.y, b.bg, b.color, b.pad, OUT_W - 120, b.full);
  }
}

function draw() {
  if (!D) return;
  const t = srcTime();
  drawFrame(t);
  drawBroll(t);
  drawSubtitles(t);
  drawOverlays(t);
  updateClock();
}

// ---------------------------------------------------------------- lecture
function seek(t) {
  t = clamp(t, E.trim.start, E.trim.end);
  video.currentTime = t;
  syncMedia(t, false);
  draw();
  movePlayhead();
}

function setPlaying(on) {
  playing = on;
  $("#btnPlay").textContent = on ? "❚❚" : "▶";
  if (on) {
    if (srcTime() >= E.trim.end - 0.05) video.currentTime = E.trim.start;
    video.volume = E.voiceVolume;
    video.play();
  } else video.pause();
  syncMedia(srcTime(), on);
}

function syncMedia(t, play) {
  for (const it of [...E.music, ...E.broll]) {
    const m = media[it.asset];
    if (!m || !m.el || m.kind === "image") continue;
    const inside = t >= it.start && t < it.end;
    if (it.offset == null) it.offset = 0;
    m.el.volume = it.volume != null ? it.volume : 1;
    m.el.muted = E.broll.includes(it) && !it.sound;
    if (inside) {
      const want = t - it.start + it.offset;
      if (Math.abs(m.el.currentTime - want) > 0.15) m.el.currentTime = want;
      if (play && m.el.paused) m.el.play().catch(() => {});
      if (!play && !m.el.paused) m.el.pause();
    } else if (!m.el.paused) m.el.pause();
  }
}

function loop() {
  if (playing) {
    if (srcTime() >= E.trim.end) { setPlaying(false); video.currentTime = E.trim.end; }
    syncMedia(srcTime(), playing);
    draw();
    movePlayhead(true);
  }
  requestAnimationFrame(loop);
}

function fmt(t) { return t.toFixed(2).replace(".", ","); }
function updateClock() {
  $("#timeLabel").textContent = `${fmt(Math.max(0, srcTime() - E.trim.start))} / ${fmt(E.trim.end - E.trim.start)} s`;
}

// ---------------------------------------------------------------- médias importés
function ensureMedia(name) {
  if (media[name]) return media[name];
  const url = `/editor/api/clips/${clipId}/assets/${encodeURIComponent(name)}`;
  const lower = name.toLowerCase();
  let kind = "audio", el;
  if (/\.(png|jpe?g|webp|gif)$/.test(lower)) { kind = "image"; el = new Image(); el.onload = draw; }
  else if (/\.(mp4|mov|webm|mkv)$/.test(lower)) { kind = "video"; el = document.createElement("video"); el.playsInline = true; el.onseeked = draw; }
  else { el = new Audio(); }
  el.src = url;
  if (kind !== "image") el.preload = "auto";
  media[name] = { kind, el };
  return media[name];
}

async function upload(file) {
  $("#saveState").textContent = `Import de ${file.name}…`;
  const r = await fetch(`/editor/api/clips/${clipId}/assets/${encodeURIComponent(file.name)}`, { method: "PUT", body: file });
  if (!r.ok) { $("#saveState").textContent = `Échec de l'import (${r.status})`; return null; }
  const { name } = await r.json();
  if (!D.assets.includes(name)) D.assets.push(name);
  ensureMedia(name);
  renderAssets();
  $("#saveState").textContent = "";
  return name;
}

function renderAssets() {
  $("#assetList").innerHTML = D.assets.length ? D.assets.map((a) => `<div>${esc(a)}</div>`).join("")
    : `<div>Aucun fichier importé.</div>`;
}

function esc(s) { return String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])); }

// ---------------------------------------------------------------- timeline
const TRACKS = [
  ["trim", "Clip"], ["shot", "Cadrage"], ["word", "Sous-titres"],
  ["band", "Bandes"], ["broll", "B-roll"], ["music", "Musique"],
];
const RULER_H = 26, TRACK_H = 36;

function viewStart() { return Math.min(D.clip.start, E.trim.start) - PAD; }
function viewEnd() { return Math.max(D.clip.end, E.trim.end) + PAD; }
function tx(t) { return (t - viewStart()) * pxPerSec; }

function renderTimeline() {
  const labels = $("#tlLabels"), content = $("#tlContent");
  labels.innerHTML = `<div></div>` + TRACKS.map(([, l]) => `<div>${l}</div>`).join("");
  const width = (viewEnd() - viewStart()) * pxPerSec;
  content.style.width = `${width}px`;
  let html = `<div class="ruler" id="ruler" style="width:${width}px">`;
  const step = pxPerSec >= 120 ? 1 : pxPerSec >= 50 ? 2 : 5;
  // graduations en secondes entières du clip (0 = début du clip)
  const first = Math.ceil((viewStart() - E.trim.start) / step) * step;
  for (let c = first; E.trim.start + c < viewEnd(); c += step) {
    html += `<div class="tick" style="left:${tx(E.trim.start + c)}px">${c} s</div>`;
  }
  html += `</div>`;
  TRACKS.forEach(([type], r) => {
    html += `<div class="track" style="top:${RULER_H + r * TRACK_H}px;width:${width}px" data-track="${type}"></div>`;
  });
  // zones hors du clip assombries
  html += `<div class="outside" style="left:0;width:${tx(E.trim.start)}px"></div>`;
  html += `<div class="outside" style="left:${tx(E.trim.end)}px;width:${width - tx(E.trim.end)}px"></div>`;
  for (const it of timelineItems()) {
    const r = TRACKS.findIndex(([type]) => type === it.type);
    const sel = selected && selected.type === it.type && selected.id === it.id ? " selected" : "";
    html += `<div class="item ${it.type} ${it.cls || ""}${sel}" data-type="${it.type}" data-id="${it.id}"
      style="top:${RULER_H + r * TRACK_H + 5}px;left:${tx(it.start)}px;width:${Math.max(4, (it.end - it.start) * pxPerSec)}px"
      title="${esc(it.label)}">${it.resizable ? '<span class="h l"></span>' : ""}${esc(it.label)}${it.resizable ? '<span class="h r"></span>' : ""}</div>`;
  }
  html += `<div class="playhead" id="playhead"></div>`;
  content.innerHTML = html;
  movePlayhead();
}

function timelineItems() {
  const items = [{ type: "trim", id: "trim", start: E.trim.start, end: E.trim.end, label: "Clip", resizable: true }];
  D.plan.shots.forEach((sh, s) => {
    const [a, b] = shotTimes(s);
    const o = E.shots[s] || {};
    const layouts = [...new Set(sh.layout)];
    const lay = o.layout || (layouts.length === 1 ? layouts[0] : "MIX");
    const names = { S0: "1 personne", S1: "1 personne", DUO: "2 personnes", STACK: "écran partagé", FIT: "image entière", MIX: "mixte" };
    items.push({ type: "shot", id: String(s), start: a, end: b, cls: `shot ${lay}`, label: `${names[lay]}${o.layout || o.x != null || o.zoom != null ? " ✎" : ""}` });
  });
  D.words.forEach((w0, i) => {
    const w = { ...w0, ...(E.words[i] || {}) };
    items.push({ type: "word", id: String(i), start: w.s, end: w.e, cls: w.deleted ? "deleted" : "", label: w.w.trim(), resizable: true });
  });
  E.bands.forEach((b, i) => items.push({ type: "band", id: String(i), start: b.start, end: b.end, label: b.text, resizable: true }));
  E.broll.forEach((b, i) => items.push({ type: "broll", id: String(i), start: b.start, end: b.end, label: b.asset, resizable: true }));
  E.music.forEach((m, i) => items.push({ type: "music", id: String(i), start: m.start, end: m.end, label: m.asset, resizable: true }));
  return items;
}

function movePlayhead(follow) {
  const ph = $("#playhead");
  if (!ph) return;
  const x = tx(srcTime());
  ph.style.left = `${x}px`;
  if (follow) {
    const sc = $("#tlScroll");
    if (x < sc.scrollLeft || x > sc.scrollLeft + sc.clientWidth - 40) sc.scrollLeft = x - 80;
  }
}

function getItem(type, id) {
  if (type === "trim") return E.trim;
  if (type === "band") return E.bands[+id];
  if (type === "broll") return E.broll[+id];
  if (type === "music") return E.music[+id];
  return null;
}

function setRange(type, id, start, end) {
  start = Math.max(viewStart(), start); end = Math.max(start + 0.05, end);
  if (type === "word") {
    E.words[id] = { ...(E.words[id] || {}), s: +start.toFixed(3), e: +end.toFixed(3) };
  } else {
    const it = getItem(type, id);
    if (type === "trim") { it.start = +start.toFixed(3); it.end = +end.toFixed(3); }
    else { it.start = +start.toFixed(3); it.end = +end.toFixed(3); }
  }
}

function itemRange(type, id) {
  if (type === "word") { const w = { ...D.words[+id], ...(E.words[id] || {}) }; return [w.s, w.e]; }
  if (type === "shot") return shotTimes(+id);
  const it = getItem(type, id);
  return [it.start, it.end];
}

let drag = null;
$("#tlContent").addEventListener("mousedown", (ev) => {
  const el = ev.target.closest(".item");
  if (ev.target.closest("#ruler")) {
    const rect = $("#tlContent").getBoundingClientRect();
    seek(viewStart() + (ev.clientX - rect.left) / pxPerSec);
    drag = { mode: "scrub" };
    return;
  }
  if (!el) return;
  const type = el.dataset.type, id = el.dataset.id;
  selected = { type, id };
  const [start, end] = itemRange(type, id);
  const mode = ev.target.classList.contains("l") ? "l" : ev.target.classList.contains("r") ? "r" : "move";
  drag = { mode: type === "shot" ? "none" : mode, type, id, x0: ev.clientX, start, end, moved: false };
  if (type !== "trim") seek(Math.max(start, E.trim.start));
  renderTimeline();
  showInspector();
  switchTab("inspect");
});
window.addEventListener("mousemove", (ev) => {
  if (!drag) return;
  if (drag.mode === "scrub") {
    const rect = $("#tlContent").getBoundingClientRect();
    seek(viewStart() + (ev.clientX - rect.left) / pxPerSec);
    return;
  }
  if (drag.mode === "none") return;
  const dt = (ev.clientX - drag.x0) / pxPerSec;
  if (Math.abs(ev.clientX - drag.x0) > 2) drag.moved = true;
  if (drag.mode === "move") setRange(drag.type, drag.id, drag.start + dt, drag.end + dt);
  else if (drag.mode === "l") setRange(drag.type, drag.id, Math.min(drag.start + dt, drag.end - 0.05), drag.end);
  else setRange(drag.type, drag.id, drag.start, Math.max(drag.end + dt, drag.start + 0.05));
  markDirty();
  renderTimeline();
  draw();
});
window.addEventListener("mouseup", () => {
  if (drag && drag.moved) showInspector();
  drag = null;
});

// glisser l'image pour déplacer le cadrage du plan sous la tête de lecture
let cropDrag = null;
canvas.addEventListener("mousedown", (ev) => {
  const [s, k] = locate(planFrame(srcTime()));
  const sh = effectiveShot(s, k);
  if (!["S0", "S1", "DUO"].includes(sh.layout)) return;
  cropDrag = { s, x0: ev.clientX, start: sh.x, zoom: sh.zoom };
  selected = { type: "shot", id: String(s) };
  showInspector(); switchTab("inspect");
});
window.addEventListener("mousemove", (ev) => {
  if (!cropDrag) return;
  const scale = canvas.getBoundingClientRect().width / OUT_W;
  const cropW = Math.min(cropDrag.zoom, D.video.height) * OUT_W / OUT_H;
  const dxSrc = -(ev.clientX - cropDrag.x0) / scale * (cropW / OUT_W);
  E.shots[cropDrag.s] = { ...(E.shots[cropDrag.s] || {}), x: clamp(cropDrag.start + dxSrc / D.video.width, 0, 1) };
  markDirty(); draw();
});
window.addEventListener("mouseup", () => { if (cropDrag) { cropDrag = null; renderTimeline(); showInspector(); } });

// ---------------------------------------------------------------- panneaux
function field(label, input) { return `<div class="field"><label>${label}</label>${input}</div>`; }
function num(id, v, step = 1, min = "", max = "") { return `<input type="number" id="${id}" value="${v}" step="${step}" min="${min}" max="${max}">`; }
function txt(id, v) { return `<input type="text" id="${id}" value="${esc(v ?? "")}">`; }
function color(id, v) { return `<input type="color" id="${id}" value="${v}">`; }
function check(id, v) { return `<input type="checkbox" id="${id}" ${v ? "checked" : ""}>`; }
function range(id, v, min, max, step) { return `<input type="range" id="${id}" value="${v}" min="${min}" max="${max}" step="${step}">`; }
function fontSelect(id, ass, bold) {
  return `<select id="${id}">${D.fonts.map((f, i) => `<option value="${i}" ${f.ass === ass && f.bold === !!bold ? "selected" : ""}>${esc(f.label)}</option>`).join("")}</select>`;
}
function bind(id, fn, ev = "input") { const el = document.getElementById(id); if (el) el.addEventListener(ev, () => { fn(el); markDirty(); draw(); }); }

function showInspector() {
  const p = $("#tab-inspect");
  if (!selected) { p.innerHTML = `<p class="muted">Clique sur un élément de la timeline pour le modifier.</p>`; return; }
  const { type, id } = selected;
  if (type === "trim") {
    p.innerHTML = `<h3>Bornes du clip</h3>` + field("Début (s)", num("trS", E.trim.start.toFixed(2), 0.01))
      + field("Fin (s)", num("trE", E.trim.end.toFixed(2), 0.01))
      + `<p class="muted">Durée : ${fmt(E.trim.end - E.trim.start)} s. Tu peux aussi tirer les bords du bloc « Clip ».</p>`;
    bind("trS", (el) => { E.trim.start = +el.value; renderTimeline(); });
    bind("trE", (el) => { E.trim.end = +el.value; renderTimeline(); });
  } else if (type === "shot") {
    const s = +id, sh = D.plan.shots[s], o = E.shots[s] || {};
    const k = 0, base = effectiveShot(s, k);
    const opts = [["", "automatique"], ["S0", "1 personne (gauche)"], ["S1", "1 personne (droite)"], ["DUO", "2 personnes"], ["FIT", "image entière"]]
      .concat(sh.sx ? [["STACK", "écran partagé"]] : []);
    p.innerHTML = `<h3>Cadrage du plan ${s + 1}</h3>`
      + field("Cadrage", `<select id="shL">${opts.map(([v, l]) => `<option value="${v}" ${(o.layout || "") === v ? "selected" : ""}>${l}</option>`).join("")}</select>`)
      + field("Position", range("shX", (o.x ?? base.x).toFixed(3), 0, 1, 0.001))
      + field("Zoom", range("shZ", o.zoom ?? base.zoom, Math.round(D.video.height * 0.35), D.video.height, 2))
      + `<p class="muted">Astuce : glisse directement l'image de l'aperçu pour recadrer.</p>`
      + `<button id="shReset" class="wide">Revenir au cadrage automatique</button>`;
    bind("shL", (el) => { E.shots[s] = { ...(E.shots[s] || {}), layout: el.value || undefined }; renderTimeline(); }, "change");
    bind("shX", (el) => { E.shots[s] = { ...(E.shots[s] || {}), x: +el.value }; });
    bind("shZ", (el) => { E.shots[s] = { ...(E.shots[s] || {}), zoom: +el.value }; });
    $("#shReset").onclick = () => { delete E.shots[s]; markDirty(); renderTimeline(); showInspector(); draw(); };
  } else if (type === "word") {
    const w = { ...D.words[+id], ...(E.words[id] || {}) };
    p.innerHTML = `<h3>Mot</h3>` + field("Texte", txt("wT", w.w.trim()))
      + field("Début (s)", num("wS", w.s.toFixed(2), 0.01)) + field("Fin (s)", num("wE", w.e.toFixed(2), 0.01))
      + field("Masquer", check("wD", w.deleted))
      + `<p class="muted">Le texte corrigé remplace ce que Whisper a entendu.</p>`;
    const upd = (patch) => { E.words[id] = { ...(E.words[id] || {}), ...patch }; renderTimeline(); };
    bind("wT", (el) => upd({ w: " " + el.value }));
    bind("wS", (el) => upd({ s: +el.value }));
    bind("wE", (el) => upd({ e: +el.value }));
    bind("wD", (el) => upd({ deleted: el.checked }), "change");
  } else if (type === "band") {
    const b = E.bands[+id];
    p.innerHTML = `<h3>Bande de texte</h3>` + field("Texte", `<textarea id="bT" rows="2">${esc(b.text)}</textarea>`)
      + field("Police", fontSelect("bF", b.font, b.bold)) + field("Taille", num("bZ", b.size))
      + field("Hauteur (px)", range("bY", b.y, 0, OUT_H - 100, 2))
      + field("Fond", color("bB", b.bg)) + field("Texte", color("bC", b.color))
      + field("Toute la largeur", check("bW", b.full))
      + `<button id="bDel" class="wide danger">Supprimer la bande</button>`;
    bind("bT", (el) => { b.text = el.value; renderTimeline(); });
    bind("bF", (el) => { const f = D.fonts[+el.value]; b.font = f.ass; b.bold = f.bold; }, "change");
    bind("bZ", (el) => { b.size = +el.value; });
    bind("bY", (el) => { b.y = +el.value; });
    bind("bB", (el) => { b.bg = el.value; });
    bind("bC", (el) => { b.color = el.value; });
    bind("bW", (el) => { b.full = el.checked; }, "change");
    $("#bDel").onclick = () => removeItem(E.bands, +id);
  } else if (type === "broll") {
    const b = E.broll[+id];
    p.innerHTML = `<h3>B-roll</h3><p class="muted">${esc(b.asset)}</p>`
      + field("Affichage", `<select id="rF"><option value="cover" ${b.fit !== "contain" ? "selected" : ""}>plein écran (recadré)</option><option value="contain" ${b.fit === "contain" ? "selected" : ""}>image entière (fond flou)</option></select>`)
      + field("Son du B-roll", check("rS", b.sound))
      + `<button id="rDel" class="wide danger">Supprimer le B-roll</button>`;
    bind("rF", (el) => { b.fit = el.value; }, "change");
    bind("rS", (el) => { b.sound = el.checked; }, "change");
    $("#rDel").onclick = () => removeItem(E.broll, +id);
  } else if (type === "music") {
    const m = E.music[+id];
    p.innerHTML = `<h3>Musique / son</h3><p class="muted">${esc(m.asset)}</p>`
      + field("Volume", range("mV", m.volume, 0, 1, 0.01))
      + field("Départ dans le fichier (s)", num("mO", m.offset || 0, 0.1, 0))
      + field("Volume de la voix", range("mVo", E.voiceVolume, 0, 1, 0.01))
      + `<button id="mDel" class="wide danger">Supprimer la musique</button>`;
    bind("mV", (el) => { m.volume = +el.value; });
    bind("mO", (el) => { m.offset = +el.value; });
    bind("mVo", (el) => { E.voiceVolume = +el.value; video.volume = E.voiceVolume; });
    $("#mDel").onclick = () => removeItem(E.music, +id);
  }
}

function removeItem(list, i) {
  list.splice(i, 1);
  selected = null;
  markDirty(); renderTimeline(); showInspector(); draw();
}

function buildStylePanel() {
  const st = E.style, p = $("#tab-style");
  p.innerHTML = `<h3>Modèle de départ</h3>`
    + field("Modèle", `<select id="sTpl">${Object.keys(D.templates).map((n) => `<option ${n === E.template ? "selected" : ""}>${esc(n)}</option>`).join("")}</select>`)
    + `<h3>Sous-titres</h3>`
    + field("Police", fontSelect("sF", st.font, st.bold)) + field("Taille", num("sZ", st.size))
    + field("Couleur", color("sC", st.color))
    + field("Mot prononcé", `${check("sHon", !!st.highlight)} ${color("sH", st.highlight || "#FFD400")}`)
    + field("Contour", range("sO", st.outline, 0, 14, 1)) + field("Ombre", range("sSh", st.shadow, 0, 12, 1))
    + field("Ombre douce", range("sSb", st.shadowBlur, 0, 20, 1))
    + field("Espacement", range("sSp", st.spacing, -10, 10, 1))
    + field("Position verticale", range("sY", st.y, 200, 1800, 2))
    + field("Mots à la fois", num("sW", st.wordsPerGroup, 1, 1, 6)) + field("Caractères max", num("sM", st.maxChars, 1, 4, 40))
    + field("Casse", `<select id="sCase"><option value="up" ${st.uppercase ? "selected" : ""}>MAJUSCULES</option><option value="low" ${!st.uppercase && st.lowercase ? "selected" : ""}>minuscules</option><option value="keep" ${!st.uppercase && !st.lowercase ? "selected" : ""}>telle quelle</option></select>`)
    + `<h3>Titre en haut</h3>`
    + field("Afficher", check("tOn", E.title.enabled)) + field("Texte", txt("tT", E.title.text))
    + field("Taille", num("tZ", st.titleSize)) + field("Position", range("tY", st.titleY, 0, 900, 2));
  bind("sTpl", (el) => {
    E.template = el.value;
    const t = D.templates[el.value];
    E.style = styleFromTemplate(t);
    E.title.enabled = !!(t.title_bar && t.title_bar.enabled);
    buildStylePanel();
  }, "change");
  bind("sF", (el) => { const f = D.fonts[+el.value]; st.font = f.ass; st.bold = f.bold; }, "change");
  bind("sZ", (el) => { st.size = +el.value; });
  bind("sC", (el) => { st.color = el.value; });
  bind("sHon", (el) => { st.highlight = el.checked ? $("#sH").value : null; }, "change");
  bind("sH", (el) => { if ($("#sHon").checked) st.highlight = el.value; });
  bind("sO", (el) => { st.outline = +el.value; });
  bind("sSh", (el) => { st.shadow = +el.value; });
  bind("sSb", (el) => { st.shadowBlur = +el.value; });
  bind("sSp", (el) => { st.spacing = +el.value; });
  bind("sY", (el) => { st.y = +el.value; });
  bind("sW", (el) => { st.wordsPerGroup = Math.max(1, +el.value); });
  bind("sM", (el) => { st.maxChars = Math.max(4, +el.value); });
  bind("sCase", (el) => { st.uppercase = el.value === "up"; st.lowercase = el.value === "low"; }, "change");
  bind("tOn", (el) => { E.title.enabled = el.checked; }, "change");
  bind("tT", (el) => { E.title.text = el.value; });
  bind("tZ", (el) => { st.titleSize = +el.value; });
  bind("tY", (el) => { st.titleY = +el.value; });
}

function switchTab(name) {
  document.querySelectorAll(".tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  document.querySelectorAll(".panel").forEach((p) => p.classList.toggle("hidden", p.id !== `tab-${name}`));
}
document.querySelectorAll(".tabs button").forEach((b) => b.addEventListener("click", () => switchTab(b.dataset.tab)));

// ---------------------------------------------------------------- ajouts
function playheadClipTime() { return clamp(srcTime(), E.trim.start, E.trim.end - 0.5); }

$("#addBand").onclick = () => {
  const t = playheadClipTime();
  E.bands.push({ text: "Ton texte ici", start: t, end: Math.min(E.trim.end, t + 3), font: "Montserrat ExtraBold", bold: false,
                 size: 64, y: 1560, bg: "#000000", color: "#ffffff", pad: 18, full: true });
  selected = { type: "band", id: String(E.bands.length - 1) };
  markDirty(); renderTimeline(); showInspector(); switchTab("inspect"); draw();
};
$("#addBroll").onchange = async (ev) => {
  const file = ev.target.files[0]; ev.target.value = "";
  if (!file) return;
  const name = await upload(file);
  if (!name) return;
  const t = playheadClipTime();
  E.broll.push({ asset: name, start: t, end: Math.min(E.trim.end, t + 3), fit: "cover", sound: false, offset: 0 });
  selected = { type: "broll", id: String(E.broll.length - 1) };
  markDirty(); renderTimeline(); showInspector(); switchTab("inspect"); draw();
};
$("#addMusic").onchange = async (ev) => {
  const file = ev.target.files[0]; ev.target.value = "";
  if (!file) return;
  const name = await upload(file);
  if (!name) return;
  E.music.push({ asset: name, start: E.trim.start, end: E.trim.end, volume: 0.25, offset: 0 });
  selected = { type: "music", id: String(E.music.length - 1) };
  markDirty(); renderTimeline(); showInspector(); switchTab("inspect"); draw();
};

// ---------------------------------------------------------------- enregistrement et commandes
function markDirty() { dirty = true; $("#saveState").textContent = "Modifications non enregistrées"; }

$("#btnSave").onclick = async () => {
  const r = await fetch(`/editor/api/clips/${clipId}/edits`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(E) });
  $("#saveState").textContent = r.ok ? "Enregistré ✓" : `Échec (${r.status})`;
  if (r.ok) dirty = false;
};
$("#btnPlay").onclick = () => setPlaying(!playing);
$("#btnStart").onclick = () => { setPlaying(false); seek(E.trim.start); };
$("#zoom").oninput = (ev) => { pxPerSec = +ev.target.value; renderTimeline(); };
window.addEventListener("keydown", (ev) => {
  if (ev.code === "Space" && !["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName)) {
    ev.preventDefault(); setPlaying(!playing);
  }
});
window.addEventListener("beforeunload", (ev) => { if (dirty) { ev.preventDefault(); ev.returnValue = ""; } });

load().catch((err) => { $("#clipTitle").textContent = `Erreur de chargement : ${err}`; console.error(err); });
