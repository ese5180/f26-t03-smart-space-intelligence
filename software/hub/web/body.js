// Body view: the nearest person's radar points as head, torso, arms and legs (s2i_hub/parts.py), how far they are and
// what the posture rules read, so that someone can say when it is wrong. A development page, not part of the product.

const KEEP_MS = 600;          // points are drawn from this long, the older fainter: one frame has too few to see a body
const H_MAX = 2.2;            // heights drawn, off the floor
const CAMERA = 'http://127.0.0.1:8792';
const css = getComputedStyle(document.documentElement);
const colour = (name) => css.getPropertyValue(name).trim();
const PART = ['--head', '--torso', '--arm', '--leg'];

const $ = (id) => document.getElementById(id);
let gateway = null;           // the one whose points came last, a real gateway before the simulator
let frame = null;             // its latest targets
const pool = [];              // {t, track, person}
let radarHeight = 1.46;

function choose(id) {
  if (gateway === id) return true;
  if (gateway && gateway !== 'sim' && id === 'sim') return false;
  gateway = id;
  return true;
}

function connect() {
  const socket = new WebSocket(`ws://${location.host}/ws/live`);
  socket.onopen = () => { $('status').textContent = 'live'; };
  socket.onclose = () => { $('status').textContent = 'reconnecting…'; setTimeout(connect, 1500); };
  socket.onmessage = (event) => {
    const m = JSON.parse(event.data);
    if (m.type === 'frame' && choose(m.gateway)) frame = m;
    if (m.type === 'points' && m.parts && choose(m.gateway)) {
      const now = performance.now();
      handsUp = new Set((m.hands || []).map((h) => String(h.track)));
      for (const [track, person] of Object.entries(m.parts)) pool.push({t: now, track, person});
    }
    if (m.type === 'state' && m.room && m.room.radar && m.room.radar.height) radarHeight = m.room.radar.height;
    if (m.type === 'coach') coach(m);
  };
}

// The person shown: the one picked, or else the one with the most points lately. The nearest track is not always the
// person: on 11/3, alone 2 m away, the Hub showed three, the nearest a reflection 0.2 m from the radar with no points.
let picked = null;
function chosen() {
  const targets = frame ? frame.targets || [] : [];
  if (!targets.length) return null;
  const counts = new Map();
  for (const row of pool) counts.set(row.track, (counts.get(row.track) || 0) + row.person.points.length);
  const list = $('people');
  list.replaceChildren(...targets.map((t) => {
    const button = document.createElement('button');
    const r = Math.hypot(t.x_mm, t.y_mm) / 1000;
    button.type = 'button';
    button.textContent = `#${t.id} · ${r.toFixed(1)} m · ${counts.get(String(t.id)) || 0} pts`;
    button.setAttribute('aria-pressed', String(picked === String(t.id)));
    button.onclick = () => { picked = picked === String(t.id) ? null : String(t.id); };
    return button;
  }));
  const pin = targets.find((t) => String(t.id) === picked);
  if (pin) return pin;
  picked = null;
  return targets.reduce((a, b) => ((counts.get(String(a.id)) || 0) >= (counts.get(String(b.id)) || 0) ? a : b));
}
let cameraNow = {};
let handsUp = new Set();   // tracks with a raised hand drawn, from the Hub's last cloud

// the camera against the radar, row by row: same, or not, or nothing to tell by
function versus(id, camera, radar, same) {
  $(`v-cam-${id}`).textContent = camera ?? '–';
  $(`v-radar-${id}`).textContent = radar ?? '–';
  const mark = $(`v-${id}`);
  mark.textContent = same == null ? '' : same ? '✓ same' : '✗ differ';
  mark.className = same == null ? '' : same ? 'ok' : 'bad';
}
const NAME = {sit: 'sitting', stand: 'standing', lie: 'lying', floor: 'on the floor'};
function compare(target, person) {
  const cam = cameraNow.seen ? cameraNow : {};
  const camPosture = cam.posture ? NAME[cam.posture] : (cameraNow.seen ? 'not sure' : 'no one');
  const radarPosture = target ? (NAME[target.posture] || 'not known') : 'no one';
  versus('posture', camPosture, radarPosture, cam.posture && target ? cam.posture === target.posture : null);
  const camHand = cam.hand_up ? (cam.hand_up.some(Boolean) ? 'yes' : 'no') : null;
  const radarHand = target ? (handsUp.has(String(target.id)) ? 'yes' : 'no') : null;
  versus('hand', camHand, radarHand, camHand && radarHand ? camHand === radarHand : null);
  const h = cam.heights || {};
  const metres = (v) => (v == null ? null : `${v.toFixed(2)} m`);
  const near = (a, b) => (a == null || b == null ? null : Math.abs(a - b) <= 0.15);
  versus('head', metres(h.head), metres(person && person.top_m), near(h.head, person && person.top_m));
  versus('hip', metres(h.hip), metres(person && person.hip_m), near(h.hip, person && person.hip_m));
}

function setup(canvas) {
  const scale = window.devicePixelRatio || 1;
  const w = canvas.clientWidth, h = Math.round(w * 0.75);
  if (canvas.width !== Math.round(w * scale)) {
    canvas.width = Math.round(w * scale); canvas.height = Math.round(h * scale);
  }
  const g = canvas.getContext('2d');
  g.setTransform(scale, 0, 0, scale, 0, 0);
  g.clearRect(0, 0, w, h);
  return {g, w, h};
}

function axes(view, x0, x1, label) {
  const {g, w, h} = view;
  const pad = {l: 40, r: 10, t: 10, b: 28};
  const X = (x) => pad.l + (x - x0) / (x1 - x0) * (w - pad.l - pad.r);
  const Y = (y) => h - pad.b - y / H_MAX * (h - pad.t - pad.b);
  g.strokeStyle = colour('--line'); g.fillStyle = colour('--walnut-soft'); g.lineWidth = 1;
  g.font = '12px ' + colour('--text');
  for (let y = 0; y <= H_MAX + 1e-6; y += 0.5) {
    g.beginPath(); g.moveTo(pad.l, Y(y)); g.lineTo(w - pad.r, Y(y)); g.stroke();
    g.fillText(y.toFixed(1), 6, Y(y) + 4);
  }
  const step = (x1 - x0) > 2.5 ? 1 : 0.5;
  for (let x = Math.ceil(x0 / step) * step; x <= x1; x += step) {
    g.fillText(label(x), X(x) - 10, h - 8);
  }
  g.strokeStyle = colour('--walnut-soft'); g.lineWidth = 1.5;
  g.beginPath(); g.moveTo(pad.l, Y(0)); g.lineTo(w - pad.r, Y(0)); g.stroke();   // the floor
  return {X, Y};
}

function dashed(view, x0, y0, x1, y1, style, text) {
  const {g} = view;
  g.save(); g.setLineDash([5, 5]); g.strokeStyle = style; g.lineWidth = 1.5;
  g.beginPath(); g.moveTo(x0, y0); g.lineTo(x1, y1); g.stroke(); g.restore();
  if (text) { g.fillStyle = style; g.fillText(text, x1 - g.measureText(text).width - 4, y1 - 4); }
}

function dots(view, rows, at) {
  const {g} = view;
  for (const {age, points} of rows) {
    g.globalAlpha = Math.max(0.15, 1 - age / KEEP_MS);
    for (const p of points) {
      const [x, y] = at(p);
      const c = colour(PART[p[3]]);
      g.beginPath(); g.arc(x, y, 5, 0, Math.PI * 2);
      if (p[4]) { g.strokeStyle = c; g.lineWidth = 2; g.stroke(); } else { g.fillStyle = c; g.fill(); }
    }
  }
  g.globalAlpha = 1;
}

function draw() {
  const now = performance.now();
  while (pool.length && now - pool[0].t > KEEP_MS) pool.shift();
  const target = chosen();
  const track = target ? String(target.id) : null;
  const mine = pool.filter((row) => row.track === track);
  const person = mine.length ? mine[mine.length - 1].person : null;
  const targets = frame ? frame.targets || [] : [];
  $('r-people').textContent = String(targets.length);
  compare(target, person);
  if (!target || !person) {
    $('where').textContent = '–'; $('posture').textContent = target ? 'no points yet' : 'no one';
    setup($('side')); setup($('front'));
    requestAnimationFrame(draw);
    return;
  }
  const side = person.bearing_deg >= 0 ? 'right' : 'left';
  $('where').innerHTML = `${person.range_m.toFixed(2)} m <small>${Math.abs(person.bearing_deg)}° ${person.bearing_deg ? side : 'ahead'}</small>`;
  $('posture').textContent = {sit: 'sitting', stand: 'standing', lie: 'lying', floor: 'on the floor'}[target.posture] || 'not known';
  const reads = person.reads || {};
  const m = (v) => (v == null ? '–' : `${v.toFixed(2)} m`);
  $('r-body').textContent = m(reads.body_m); $('r-track').textContent = m(reads.track_m);
  $('r-top').textContent = m(reads.highest_m); $('r-head').textContent = m(person.top_m);
  const c = person.counts || {};
  $('r-count').textContent = `${c.head ?? 0} · ${c.torso ?? 0} · ${c.arm ?? 0} · ${c.leg ?? 0}`;
  const rows = mine.map((row) => ({age: now - row.t, points: row.person.points}));

  // from the side: distance from the radar across, height up; the radar is off to the left
  const r = person.range_m;
  const s = setup($('side'));
  const sa = axes(s, Math.max(0, r - 1.3), r + 0.9, (x) => `${x.toFixed(1)} m`);
  dashed(s, sa.X(Math.max(0, r - 1.3)), sa.Y(radarHeight), sa.X(r + 0.9), sa.Y(radarHeight), colour('--muted'), 'radar height');
  if (person.top_m) dashed(s, sa.X(r - 0.6), sa.Y(person.top_m), sa.X(r + 0.6), sa.Y(person.top_m), colour('--head'), 'head');
  dashed(s, sa.X(r - 0.6), sa.Y(person.hip_m), sa.X(r + 0.6), sa.Y(person.hip_m), colour('--leg'), 'hip');
  dashed(s, sa.X(r), sa.Y(0), sa.X(r), sa.Y(H_MAX), colour('--line'));
  truth(s, (y) => [sa.X(r - 0.75), sa.Y(y), sa.X(r + 0.75)]);
  dots(s, rows, (p) => [sa.X(r - p[0]), sa.Y(p[2])]);

  // as the radar sees it: across the beam, height up
  const f = setup($('front'));
  const fa = axes(f, -1.1, 1.1, (x) => `${x > 0 ? '+' : ''}${x.toFixed(1)}`);
  dashed(f, fa.X(person.middle_m), fa.Y(0), fa.X(person.middle_m), fa.Y(H_MAX), colour('--torso'), 'middle');
  if (person.top_m) dashed(f, fa.X(-1.1), fa.Y(person.top_m), fa.X(1.1), fa.Y(person.top_m), colour('--head'));
  dashed(f, fa.X(-1.1), fa.Y(person.hip_m), fa.X(1.1), fa.Y(person.hip_m), colour('--leg'));
  truth(f, (y) => [fa.X(-1.1), fa.Y(y), fa.X(1.1)]);
  dots(f, rows, (p) => [fa.X(p[1]), fa.Y(p[2])]);
  requestAnimationFrame(draw);
}

// what the camera measures of the body, off the floor from the person's own feet: where the parts really are
function truth(view, at) {
  const heights = cameraNow.heights;
  if (!heights) return;
  const {g} = view;
  g.save();
  g.setLineDash([2, 4]); g.lineWidth = 1.5; g.strokeStyle = colour('--walnut'); g.fillStyle = colour('--walnut');
  for (const [name, y] of Object.entries(heights)) {
    if (y == null || y > H_MAX) continue;
    const [x0, yy, x1] = at(y);
    g.beginPath(); g.moveTo(x0, yy); g.lineTo(x1, yy); g.stroke();
    g.fillText(`camera ${name}`, x0 + 4, yy - 4);
  }
  g.restore();
}

document.querySelectorAll('[data-what]').forEach((button) => button.addEventListener('click', async () => {
  if (!gateway) { $('flag-said').textContent = 'Not connected to a gateway yet.'; return; }
  const what = button.dataset.what;
  try {
    const reply = await fetch('/api/flags', {method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({gateway, what})});
    if (!reply.ok) throw new Error(String(reply.status));
    $('flag-said').textContent = `Marked “${button.textContent}” at ${new Date().toLocaleTimeString()}.`;
  } catch (error) {
    $('flag-said').textContent = `Could not mark it (${error.message}).`;
  }
}));

// the camera, when its development service runs (radar-camera-lab truth_cam.py)
function camera() {
  const img = $('camera-img');
  img.onload = () => { $('camera').hidden = false; };
  img.onerror = () => { $('camera').hidden = true; setTimeout(camera, 5000); };
  img.src = `${CAMERA}/stream?${Date.now()}`;
  fetch(`${CAMERA}/now`).then((r) => r.json()).then(function says(now) {
    cameraNow = now;
    const hand = (now.hand_up || []).some(Boolean) ? ', hand up' : '';
    $('camera-says').textContent = now.seen ? `camera: ${now.posture || 'not sure'}${hand}` : 'camera: no one';
    setTimeout(() => fetch(`${CAMERA}/now`).then((r) => r.json()).then(says).catch(() => {}), 500);
  }).catch(() => {});
}

// what to do next, sent while tuning the rules with someone in the room (POST /api/coach), with a countdown
let coachTimer = null;
let coachShown = null;   // t_ms of the instruction on show
function coach(m) {
  if (m.t_ms === coachShown) return;
  coachShown = m.t_ms;
  clearInterval(coachTimer);
  const box = $('coach');
  box.hidden = !m.text;
  box.classList.remove('done');
  $('coach-text').textContent = m.text || '';
  const end = (m.t_ms || Date.now()) + (m.seconds || 0) * 1000;   // the same PC's clock
  const tick = () => {
    const left = Math.ceil((end - Date.now()) / 1000);
    $('coach-count').textContent = m.seconds ? String(Math.max(0, left)) : '';
    if (m.seconds && left <= 0) { box.classList.add('done'); clearInterval(coachTimer); }
  };
  tick();
  if (m.seconds) coachTimer = setInterval(tick, 250);
}
// pushed on the socket, and asked for every second as well: a message missed while reconnecting is not lost
setInterval(() => fetch('/api/coach').then((r) => r.json()).then((m) => { if (m.t_ms) coach(m); }).catch(() => {}), 1000);

connect();
camera();
requestAnimationFrame(draw);
