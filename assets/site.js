/* FallSentry Final Report — everything that moves, and why.
   - Hero: real radar points of a person standing (Nov 4, 2026) replayed; the rings that sweep out of the
     radar node and light the points as they pass are drawn for illustration. Pointing reads a height.
   - Highlights and devices: galleries you can swipe, drag, step through, or let play.
   - Story: the staged fall from the same recording, played by scrolling, with the Hub's real ask/alert times.
   - Numbers: the hours of radar drawn in points; charts drawn from data/stats.json and data/activity.json.
   - Hard problems: the page holds still and the panels move across as you scroll.
   - The page colour itself follows the section in the middle of the screen (html[data-tone]).
   With reduced motion nothing plays by itself: figures are drawn still and numbers are shown as counted. */
(function () {
  "use strict";
  const root = document.documentElement;
  root.classList.add("js");
  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  // Bending the backdrop through an SVG filter works in Chromium browsers; elsewhere the glass stays flat.
  const refract = !!(navigator.userAgentData && navigator.userAgentData.brands &&
    navigator.userAgentData.brands.some((b) => /Chromium|Google Chrome|Microsoft Edge/.test(b.brand)));
  if (refract) root.classList.add("refract");
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  const lerp = (a, b, k) => a + (b - a) * k;
  const easeOut = (x) => 1 - Math.pow(1 - x, 4);
  const NS = "http://www.w3.org/2000/svg";
  const cache = {};
  const json = (u) => (cache[u] = cache[u] || fetch(u).then((r) => { if (!r.ok) throw new Error(u); return r.json(); }));
  const node = (tag, attrs, parent, text) => {
    const e = document.createElementNS(NS, tag);
    for (const k in attrs) e.setAttribute(k, attrs[k]);
    if (text != null) e.textContent = text;
    if (parent) parent.appendChild(e);
    return e;
  };
  const html = (tag, cls, parent, text) => {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    if (parent) parent.appendChild(e);
    return e;
  };
  const once = (el, cb, threshold = 0.3) => {
    const io = new IntersectionObserver((es) => { if (es.some((e) => e.isIntersecting)) { io.disconnect(); cb(); } }, { threshold });
    io.observe(el);
  };
  const fmt = (v, dec = 0) => v.toLocaleString("en-US", { minimumFractionDigits: dec, maximumFractionDigits: dec });
  const MONTH = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const dayLabel = (iso) => `${MONTH[+iso.slice(5, 7) - 1]} ${+iso.slice(8, 10)}`;
  const css = (el, name) => getComputedStyle(el).getPropertyValue(name).trim();
  const rgb = (hex) => {
    const h = hex.replace("#", "");
    const n = parseInt(h.length === 3 ? h.split("").map((c) => c + c).join("") : h.slice(0, 6), 16);
    return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
  };
  const mix3 = (a, b, k) => [0, 1, 2].map((i) => Math.round(lerp(a[i], b[i], k)));
  let resizers = [];
  const onSize = (el, fn) => {
    let w = -1, h = -1, raf = 0;
    new ResizeObserver((es) => {
      const r = es[es.length - 1].contentRect;
      if (Math.abs(r.width - w) < 0.5 && Math.abs(r.height - h) < 0.5) return;
      w = r.width; h = r.height;
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(fn);
    }).observe(el);
  };
  // A pointer that was over a drawing when the page scrolled away is no longer over it.
  const pointerResets = [];
  window.addEventListener("scroll", () => pointerResets.forEach((f) => f()), { passive: true });
  let rt = 0;
  window.addEventListener("resize", () => { clearTimeout(rt); rt = setTimeout(() => resizers.forEach((f) => f()), 140); });

  /* One animation loop for the whole page; each drawing runs only while it is on screen. */
  const animator = (() => {
    const items = new Set();
    let raf = 0, last = 0;
    const tick = (ts) => {
      const dt = last ? Math.min((ts - last) / 1000, 0.05) : 0;
      last = ts;
      let any = false;
      for (const it of items) {
        if (!it.on) continue;
        any = true;
        try { it.fn(ts, dt); } catch (err) { if (!it.failed) { it.failed = true; console.error(err); } }
      }
      if (any) raf = requestAnimationFrame(tick); else { raf = 0; last = 0; }
    };
    const kick = () => { if (!raf) raf = requestAnimationFrame(tick); };
    return {
      add(el, fn, margin = "0px") {
        const it = { on: false, fn };
        items.add(it);
        new IntersectionObserver((es) => { it.on = es[es.length - 1].isIntersecting; if (it.on) kick(); }, { rootMargin: margin }).observe(el);
        return it;
      },
      kick,
    };
  })();

  /* ---------- tooltip ---------- */
  const tip = html("div", "tip", document.body);
  tip.setAttribute("aria-hidden", "true");
  const showTip = (text, x, y) => {
    tip.textContent = text;
    tip.style.left = clamp(x, 140, window.innerWidth - 140) + "px";
    tip.style.top = Math.max(y, 60) + "px";
    tip.classList.add("is-on");
  };
  const hideTip = () => tip.classList.remove("is-on");
  const hover = (el, text, onEnter, onLeave) => {
    el.addEventListener("pointerenter", (e) => { showTip(typeof text === "function" ? text() : text, e.clientX, e.clientY); onEnter && onEnter(); });
    el.addEventListener("pointermove", (e) => showTip(typeof text === "function" ? text() : text, e.clientX, e.clientY));
    el.addEventListener("pointerleave", () => { hideTip(); onLeave && onLeave(); });
  };

  /* ---------- clear glass: the light on each piece of glass follows the pointer ---------- */
  const GLASS = ".nav__inner, .page-index__inner, .hero__cue, .gallery__dots, .gallery__play, .gallery__arrows button, .hero__probe, .story__state, .tip";
  document.addEventListener("pointermove", (e) => {
    const g = e.target.closest && e.target.closest(GLASS);
    if (!g) return;
    const b = g.getBoundingClientRect();
    g.style.setProperty("--gx", `${((e.clientX - b.left) / b.width * 100).toFixed(1)}%`);
    g.style.setProperty("--gy", `${((e.clientY - b.top) / b.height * 100).toFixed(1)}%`);
  }, { passive: true });

  /* ---------- the page colour and the bar follow the sections ---------- */
  const nav = $(".nav");
  /* On a narrow screen the links scroll sideways: open with this page's link in the middle of the strip. */
  const here = nav && nav.querySelector(".nav__links [aria-current]");
  if (here) {
    const strip = here.closest(".nav__links");
    if (strip.scrollWidth > strip.clientWidth) {
      const s = strip.getBoundingClientRect(), h = here.getBoundingClientRect();
      strip.scrollLeft += h.left - s.left - (strip.clientWidth - h.width) / 2;
    }
  }
  if (root.dataset.tone) {
    $$("main > section:not([data-tone])").forEach((sec) => {
      sec.dataset.tone = sec.classList.contains("section--night") ? "night" : sec.classList.contains("section--mist") ? "mist" : "day";
    });
  }
  const toned = $$("main [data-tone]");
  if (toned.length) {
    root.classList.add("morph");
    let queued = false;
    const at = (y) => { for (const s of toned) { const r = s.getBoundingClientRect(); if (r.top <= y && r.bottom > y) return s.dataset.tone; } return null; };
    const tone = () => {
      queued = false;
      const mid = at(window.innerHeight * 0.58);
      if (mid) root.dataset.tone = mid;
      else if (toned[toned.length - 1].getBoundingClientRect().bottom <= window.innerHeight * 0.58) root.dataset.tone = toned[toned.length - 1].dataset.tone;
      if (nav) nav.dataset.tone = at(nav.offsetHeight) === "night" ? "night" : "";
      const idx = $(".page-index");
      if (idx && nav) idx.dataset.tone = at(nav.offsetHeight + 24) === "night" ? "night" : "";
    };
    window.addEventListener("scroll", () => { if (!queued) { queued = true; requestAnimationFrame(tone); } }, { passive: true });
    tone();
  } else if (nav) {
    const nights = $$(".section--night");
    let queued = false;
    const tone = () => {
      queued = false;
      const h = nav.offsetHeight;
      nav.dataset.tone = nights.some((s) => { const r = s.getBoundingClientRect(); return r.top <= h && r.bottom > h; }) ? "night" : "";
    };
    if (nights.length) { window.addEventListener("scroll", () => { if (!queued) { queued = true; requestAnimationFrame(tone); } }, { passive: true }); tone(); }
  }

  /* ---------- arrivals ---------- */
  if (!reduce) {
    const io = new IntersectionObserver((es) => es.forEach((e) => { if (e.isIntersecting) { e.target.classList.add("is-in"); io.unobserve(e.target); } }),
      { threshold: 0.12, rootMargin: "0px 0px -6% 0px" });
    const skip = ".hero, .story__stage, .gallery__track, .problems__track, .tile";
    const tag = (sel, cls) => $$(sel).forEach((el) => { if (el.closest(skip) || el.classList.contains("rv")) return; el.classList.add(cls); io.observe(el); });
    tag("main .headline, main .title, main .display", "rv-wipe");
    tag("main .media, main .system, main .shot, main .particles", "rv-grow");
    tag("main .gallery", "rv-slide");
    tag("main .lede, main .body, main .source, main .more, main .figure, main .table, main .figure-row, main .step, main .solved__item, main .device, main .person", "rv");
    $$(".bento .tile").forEach((t, i) => { t.classList.add("rv"); t.style.setProperty("--rd", `${(i % 3) * 0.09}s`); io.observe(t); });
    $$(".team .person").forEach((p, i) => p.style.setProperty("--rd", `${i * 0.1}s`));
  }

  /* ---------- the radar room: shared drawing ---------- */
  const Y0 = -0.05, Y1 = 2.05, RADAR_H = 1.63, TRAIL = 1.4;
  const STAND = [228, 238, 255], CYAN = [100, 210, 255], ORANGE = [255, 122, 26];

  function fit(canvas, ctx) {
    const r = canvas.getBoundingClientRect();
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.max(1, Math.round(r.width * dpr));
    canvas.height = Math.max(1, Math.round(r.height * dpr));
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    return { width: r.width, height: r.height };
  }

  // Metres to pixels with one scale for both axes, so the person keeps their real proportions.
  // dir = -1 draws the room mirrored: the radar on the right-hand wall, looking left.
  function projection(r, pad, cx, dir = 1) {
    const s = Math.max(20, (r.height - pad.t - pad.b) / (Y1 - Y0));
    const mid = pad.l + (r.width - pad.l - pad.r) / 2;
    return {
      s, dir,
      x: (x) => mid + dir * (x - cx) * s,
      y: (y) => pad.t + (Y1 - y) * s,
      toY: (py) => Y1 - (py - pad.t) / s,
      xMin: dir > 0 ? cx - mid / s : cx - (r.width - mid) / s,
      xMax: dir > 0 ? cx + (r.width - mid) / s : cx + mid / s,
    };
  }

  // Range rings and bearing lines around the radar node, faint; and the wavefronts, if any.
  function rings(ctx, r, P, waves, alpha = 1) {
    const ox = P.x(0), oy = P.y(RADAR_H), fy = P.y(0), c = P.dir > 0 ? 0 : Math.PI;
    ctx.save();
    ctx.beginPath(); ctx.rect(0, 0, r.width, fy); ctx.clip();
    ctx.lineWidth = 1;
    for (let m = 1; m <= 14; m++) {
      const rad = m * P.s;
      if (P.dir > 0 ? ox + rad < 0 : ox - rad > r.width) continue;
      ctx.strokeStyle = `rgba(255,255,255,${(m % 2 ? 0.035 : 0.06) * alpha})`;
      ctx.beginPath(); ctx.arc(ox, oy, rad, c - 1.25, c + 1.25); ctx.stroke();
    }
    for (const a of [-1.0, -0.5, 0, 0.5, 1.0]) {
      ctx.strokeStyle = `rgba(255,255,255,${0.03 * alpha})`;
      ctx.beginPath(); ctx.moveTo(ox, oy); ctx.lineTo(ox + Math.cos(c + a) * 16 * P.s, oy + Math.sin(c + a) * 16 * P.s); ctx.stroke();
    }
    if (waves) {
      for (const w of waves) {
        const k = 1 - w.d / w.reach;
        if (k <= 0) continue;
        const a = Math.pow(k, 1.6) * alpha;
        const rad = Math.max(0, w.d * P.s);
        const g = ctx.createRadialGradient(ox, oy, Math.max(0, rad - 18), ox, oy, rad + 2);
        g.addColorStop(0, "rgba(100,210,255,0)");
        g.addColorStop(1, `rgba(100,210,255,${0.16 * a})`);
        ctx.fillStyle = g;
        ctx.beginPath(); ctx.moveTo(ox, oy); ctx.arc(ox, oy, rad + 2, c - 1.25, c + 1.25); ctx.closePath(); ctx.fill();
        ctx.strokeStyle = `rgba(140,220,255,${0.6 * a})`;
        ctx.lineWidth = 1.5;
        ctx.beginPath(); ctx.arc(ox, oy, rad, c - 1.25, c + 1.25); ctx.stroke();
      }
    }
    ctx.restore();
  }

  function ground(ctx, r, P, opt = {}) {
    const fy = P.y(0);
    if (opt.band) {                          // "near the floor": where the Hub reads someone as down
      const cx = opt.cx != null ? P.x(opt.cx) : P.x(2.3), R = Math.max(r.width * 0.42, 160);
      ctx.save(); ctx.translate(cx, fy); ctx.scale(1, 0.32);
      const g = ctx.createRadialGradient(0, 0, 0, 0, 0, R);
      g.addColorStop(0, `rgba(255,122,26,${0.26 * opt.band})`);
      g.addColorStop(0.5, `rgba(255,122,26,${0.09 * opt.band})`);
      g.addColorStop(1, "rgba(255,122,26,0)");
      ctx.fillStyle = g; ctx.fillRect(-R, -R, 2 * R, R);
      ctx.restore();
    }
    const fl = ctx.createLinearGradient(0, 0, r.width, 0);        // the floor, fading out at both ends
    fl.addColorStop(0, "rgba(255,255,255,0)"); fl.addColorStop(0.12, "rgba(255,255,255,.24)");
    fl.addColorStop(0.88, "rgba(255,255,255,.24)"); fl.addColorStop(1, "rgba(255,255,255,0)");
    ctx.strokeStyle = fl;
    ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(0, fy + 0.5); ctx.lineTo(r.width, fy + 0.5); ctx.stroke();
    ctx.font = `12px "Geist Mono", ui-monospace, monospace`;
    ctx.fillStyle = "rgba(255,255,255,.4)";
    for (let m = Math.max(1, Math.ceil(P.xMin)); m <= Math.min(4, Math.floor(P.xMax)); m++) {   // the recorded people stay within 4 m
      const mx = P.x(m);
      ctx.fillRect(mx - 0.5, fy - 4, 1, 8);
      ctx.fillText(`${m} m`, mx - 12, fy + 22);
    }
    const ry = P.y(RADAR_H), rx = P.x(0), right = P.dir < 0;
    ctx.font = `600 12px ${css(document.body, "font-family")}`;
    if (rx >= 0 && rx <= r.width) {          // the radar node itself, on the wall at 1.63 m
      const g = ctx.createRadialGradient(rx, ry, 0, rx, ry, 26);
      g.addColorStop(0, "rgba(100,210,255,.45)"); g.addColorStop(1, "rgba(100,210,255,0)");
      ctx.fillStyle = g; ctx.fillRect(rx - 26, ry - 26, 52, 52);
      ctx.fillStyle = "rgba(255,255,255,.9)";
      if (ctx.roundRect) { ctx.beginPath(); ctx.roundRect(rx - 6, ry - 11, 12, 22, 3); ctx.fill(); } else ctx.fillRect(rx - 6, ry - 11, 12, 22);
      ctx.fillStyle = "rgba(255,255,255,.55)";
      ctx.textAlign = right ? "right" : "left";
      ctx.fillText(r.width < 560 ? "Radar" : "Radar node, 1.63 m up", rx + (right ? -16 : 16), ry - 14);
      ctx.textAlign = "left";
      ctx.strokeStyle = "rgba(255,255,255,.12)";
      ctx.beginPath(); ctx.moveTo(rx, ry + 11); ctx.lineTo(rx, fy); ctx.stroke();
    } else {
      const ex = right ? r.width - 4 : 4, k = right ? -1 : 1;
      ctx.fillStyle = "rgba(255,255,255,.55)";
      ctx.beginPath(); ctx.moveTo(ex, ry); ctx.lineTo(ex + 8 * k, ry - 5); ctx.lineTo(ex + 8 * k, ry + 5); ctx.closePath(); ctx.fill();
      ctx.fillStyle = "rgba(255,255,255,.45)";
      ctx.textAlign = right ? "right" : "left";
      ctx.fillText(r.width < 560 ? "Radar" : "Radar this way, 1.63 m up", ex + 14 * k, ry + 4);
      ctx.textAlign = "left";
    }
  }

  function firstAfter(frames, t) {          // index of the first frame at or after t
    let lo = 0, hi = frames.length;
    while (lo < hi) { const m = (lo + hi) >> 1; if (frames[m].t < t) lo = m + 1; else hi = m; }
    return lo;
  }

  // The radar's own points over the last TRAIL seconds; newer points are brighter.
  function points(ctx, P, frames, now, color, opt = {}) {
    const waves = opt.waves || [];
    for (let i = firstAfter(frames, now - TRAIL); i < frames.length && frames[i].t <= now; i++) {
      const f = frames[i];
      const a = 1 - (now - f.t) / TRAIL;
      const base = color(f.t);
      for (const [x, y] of f.p) {
        if (y < Y0 || y > Y1 || x < P.xMin || x > P.xMax) continue;
        let echo = 0;
        if (waves.length) {
          const dist = Math.hypot(x, y - RADAR_H);
          for (const w of waves) { const k = (dist - w.d) / 0.2; echo = Math.max(echo, Math.exp(-k * k)); }
        }
        const near = opt.probe != null && Math.abs(y - opt.probe) < 0.07;
        const c = near ? [255, 255, 255] : echo > 0.02 ? mix3(base, CYAN, echo) : base;
        const px = P.x(x), py = P.y(y), rad = (near ? 3.4 : 2.2) + 1.8 * a + 2 * echo;
        ctx.fillStyle = `rgba(${c[0]},${c[1]},${c[2]},${(0.10 + 0.22 * echo) * a})`;
        ctx.beginPath(); ctx.arc(px, py, rad * 2.6, 0, Math.PI * 2); ctx.fill();
        ctx.fillStyle = `rgba(${c[0]},${c[1]},${c[2]},${Math.min(1, 0.14 + 0.86 * a * a + 0.5 * echo)})`;
        ctx.beginPath(); ctx.arc(px, py, rad, 0, Math.PI * 2); ctx.fill();
      }
    }
  }

  function centre(frames, t) {             // where the person is at time t (mean of the latest frame)
    const f = frames[Math.max(0, firstAfter(frames, t) - 1)];
    if (!f || !f.p.length) return null;
    let sx = 0, sy = 0;
    for (const [x, y] of f.p) { sx += x; sy += y; }
    return [sx / f.p.length, sy / f.p.length];
  }

  function stamp(sec) {
    const total = 17 * 3600 + 59 * 60 + 24 + Math.floor(sec);
    const h = Math.floor(total / 3600) % 24, m = Math.floor(total / 60) % 60, s = total % 60;
    return `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  }

  /* ---------- a water drop that magnifies what is under it ----------
     An SVG displacement map, made here, pulls each pixel of the drop toward its centre (about 1.7 times
     magnified) and bends hard at the rim, the way a drop of water on glass does. Browsers that cannot
     filter the backdrop still show the drop's glass skin. */
  const DROP = 112;
  function dropFilter() {
    if (document.getElementById("drop-lens")) return;
    const c = document.createElement("canvas");
    c.width = c.height = DROP;
    const g = c.getContext("2d"), img = g.createImageData(DROP, DROP), h = DROP / 2, M = 1.5;
    for (let y = 0; y < DROP; y++) {
      for (let x = 0; x < DROP; x++) {
        const nx = (x + 0.5 - h) / h, ny = (y + 0.5 - h) / h, rr = Math.hypot(nx, ny), i = (y * DROP + x) * 4;
        let ox = 0, oy = 0;
        if (rr < 1) {
          const rim = Math.pow(rr, 6), k = (1 - 1 / M) * (1 - rim) + 0.62 * rim;
          ox = -nx * k / 2; oy = -ny * k / 2;
        }
        img.data[i] = Math.round((0.5 + ox) * 255); img.data[i + 1] = Math.round((0.5 + oy) * 255);
        img.data[i + 2] = 128; img.data[i + 3] = 255;
      }
    }
    g.putImageData(img, 0, 0);
    const svg = node("svg", { width: 0, height: 0, "aria-hidden": "true", style: "position:absolute;width:0;height:0;overflow:hidden" }, document.body);
    const f = node("filter", { id: "drop-lens", x: 0, y: 0, width: DROP, height: DROP, filterUnits: "userSpaceOnUse", "color-interpolation-filters": "sRGB" }, svg);
    // sRGB on every step: in linear colour the map's middle grey would no longer mean "no shift".
    node("feImage", { href: c.toDataURL(), x: 0, y: 0, width: DROP, height: DROP, preserveAspectRatio: "none", result: "map", "color-interpolation-filters": "sRGB" }, f);
    node("feDisplacementMap", { in: "SourceGraphic", in2: "map", scale: DROP, xChannelSelector: "R", yChannelSelector: "G", "color-interpolation-filters": "sRGB" }, f);
  }

  /* ---------- liquid glass: each control bends what is behind it near its own edges ---------- */
  let glassDefs = null, glassN = 0;
  function glassMap(w, h, rad, band) {
    const cv = document.createElement("canvas");
    cv.width = w; cv.height = h;
    const g = cv.getContext("2d"), img = g.createImageData(w, h);
    const hx = w / 2, hy = h / 2, rr = Math.min(rad, hx, hy), S = band * 2;
    const sdf = (px, py) => {                    // signed distance to the rounded outline (negative inside)
      const qx = Math.abs(px) - (hx - rr), qy = Math.abs(py) - (hy - rr);
      return Math.hypot(Math.max(qx, 0), Math.max(qy, 0)) + Math.min(Math.max(qx, qy), 0) - rr;
    };
    for (let y = 0; y < h; y++) {
      for (let x = 0; x < w; x++) {
        const px = x + 0.5 - hx, py = y + 0.5 - hy, d = -sdf(px, py), i = (y * w + x) * 4;
        let ox = 0, oy = 0;
        if (d > 0 && d < band) {                 // near the rim: look a little further in, more so at the very edge
          const gx = sdf(px + 0.5, py) - sdf(px - 0.5, py), gy = sdf(px, py + 0.5) - sdf(px, py - 0.5), gl = Math.hypot(gx, gy) || 1;
          const m = band * Math.pow(1 - d / band, 1.6);
          ox = -gx / gl * m; oy = -gy / gl * m;
        }
        img.data[i] = Math.round((0.5 + ox / S) * 255); img.data[i + 1] = Math.round((0.5 + oy / S) * 255);
        img.data[i + 2] = 128; img.data[i + 3] = 255;
      }
    }
    g.putImageData(img, 0, 0);
    return { url: cv.toDataURL(), S };
  }
  function liquidGlass(el) {
    if (el.classList.contains("lg")) return;
    el.classList.add("lg");
    const rim = html("span", "lg__rim"), lens = html("span", "lg__lens");
    rim.setAttribute("aria-hidden", "true"); lens.setAttribute("aria-hidden", "true");
    el.prepend(rim); el.prepend(lens);
    if (!refract) return;
    if (!glassDefs) glassDefs = node("svg", { width: 0, height: 0, "aria-hidden": "true", style: "position:absolute;width:0;height:0;overflow:hidden" }, document.body);
    const id = `lg-${++glassN}`;
    const f = node("filter", { id, x: 0, y: 0, filterUnits: "userSpaceOnUse", "color-interpolation-filters": "sRGB" }, glassDefs);
    const im = node("feImage", { x: 0, y: 0, preserveAspectRatio: "none", result: "map", "color-interpolation-filters": "sRGB" }, f);
    const dm = node("feDisplacementMap", { in: "SourceGraphic", in2: "map", xChannelSelector: "R", yChannelSelector: "G", "color-interpolation-filters": "sRGB" }, f);
    let bw = 0, bh = 0;
    const build = () => {
      const w = Math.round(el.offsetWidth), h = Math.round(el.offsetHeight);
      if (!w || !h || (Math.abs(w - bw) < 2 && Math.abs(h - bh) < 2)) return;   // ignore the small changes while a dot grows
      bw = w; bh = h;
      const rad = parseFloat(getComputedStyle(el).borderTopLeftRadius) || 0;
      const m = glassMap(w, h, rad, Math.max(8, Math.min(16, h * 0.3)));
      f.setAttribute("width", w); f.setAttribute("height", h);
      im.setAttribute("href", m.url); im.setAttribute("width", w); im.setAttribute("height", h);
      dm.setAttribute("scale", m.S);
      lens.style.filter = `url(#${id})`;
    };
    onSize(el, build);
  }

  /* ---------- hero: the room, a person standing, and the radar's sweep ---------- */
  const scene = $("[data-scene]");
  if (scene) json(scene.dataset.scene).then((d) => heroScene(scene, d)).catch(() => {});

  function heroScene(canvas, d) {
    const ctx = canvas.getContext("2d");
    const hero = canvas.closest(".hero");
    const text = $(".hero__text", hero), foot = $(".hero__foot", hero), tag = $(".hero__probe", hero);
    const floorT = d.events.find((e) => e.kind === "floor").t;
    const LOOP = floorT - 1.2;                       // only the part before the fall
    const frames = d.frames.filter((f) => f.t < LOOP);
    const SPEED = 3.2, EVERY = 1.35, REACH = 11;
    let r, P, probe = null, pointer = null, waves = [], nextWave = 0, lastSec = 0, lastTs = 0;
    // The loupe: follows the pointer on a quick spring and leans a little along its path.
    dropFilter();
    hero.classList.add("has-drop");
    const drop = html("div", "drop", hero);
    drop.setAttribute("aria-hidden", "true");
    html("div", "drop__lens", drop);
    html("div", "drop__skin", drop);
    let dx = 0, dy = 0, dvx = 0, dvy = 0, dropOn = false;
    const placeDrop = (dt, sec) => {
      if (!pointer) return;
      if (!dropOn) { dx = pointer.x; dy = pointer.y; dvx = dvy = 0; dropOn = true; drop.classList.add("is-on"); }
      if (reduce) { dx = pointer.x; dy = pointer.y; }
      else {
        dvx = (dvx + (pointer.x - dx) * 700 * dt) * Math.exp(-dt * 40);   // a quick spring: close behind the pointer, a little overshoot
        dvy = (dvy + (pointer.y - dy) * 700 * dt) * Math.exp(-dt * 40);
        dx += dvx * dt; dy += dvy * dt;
      }
      const sp = Math.hypot(dvx, dvy), st = Math.min(0.12, sp / 6000), ang = Math.atan2(dvy, dvx);
      drop.style.transform = `translate3d(${dx.toFixed(1)}px,${dy.toFixed(1)}px,0) rotate(${ang.toFixed(3)}rad) scale(${(1 + st).toFixed(3)},${(1 - st * 0.6).toFixed(3)}) rotate(${(-ang).toFixed(3)}rad)`;
      if (probe != null) { tag.style.left = `${clamp(dx, 110, r.width - 110)}px`; tag.style.top = `${dy + DROP / 2 + 22}px`; }
    };
    const t0 = performance.now();
    // Where the words end, so the room can start to the right of them.
    const textRight = () => {
      const left = canvas.getBoundingClientRect().left;
      let m = 0;
      $$(".hero__title .line > span, .hero__name", hero).forEach((e) => { m = Math.max(m, e.getBoundingClientRect().right); });
      const rg = document.createRange();
      rg.selectNodeContents($(".hero__lede", hero));
      for (const rc of rg.getClientRects()) m = Math.max(m, rc.right);
      return m - left;
    };
    const resize = () => {
      r = fit(canvas, ctx);
      const hb = hero.getBoundingClientRect(), wide = window.matchMedia("(min-width: 1100px)").matches;
      // The metre labels hang 22 px below the floor; on narrow screens the caption sits right under them, so leave more air.
      const bottom = hb.bottom - foot.getBoundingClientRect().top + (wide ? 30 : 42);
      if (wide) {
        // Wide: words on the left; the room on the right, seen from the other side, radar on the right-hand wall.
        // The person walks between about 1.5 and 3 m from the radar, so 3 m must stay clear of the words.
        const byHeight = (r.height * 0.88 - bottom) / (Y1 - Y0);
        const byWidth = (r.width - 40 - (textRight() + 40)) / 3.0;
        const sc = clamp(byWidth, byHeight * 0.55, byHeight);   // never let a stray measurement shrink the room to nothing
        P = projection(r, { l: r.width - 80, r: 0, t: r.height - bottom - sc * (Y1 - Y0), b: bottom }, 0, -1);
      } else {
        const top = text.getBoundingClientRect().bottom - hb.top + 28;
        // Centre the room on 2.2 m, but on a phone slide it so the radar node stays 34 px in from the edge,
        // as long as the person's side (to about 3.4 m) still fits.
        const s = Math.max(20, (r.height - top - bottom) / (Y1 - Y0)), half = r.width / 2 / s;
        P = projection(r, { l: 0, r: 0, t: top, b: bottom }, Math.max(Math.min(2.2, half - 34 / s), 3.4 - half));
      }
    };
    const paint = (ts) => {
      const sec = Math.max(lastSec, (ts - t0) / 1000);
      const dt = lastTs ? Math.min(Math.max((ts - lastTs) / 1000, 0), 0.05) : 0;
      lastSec = sec; lastTs = ts;
      placeDrop(dt, sec);
      ctx.clearRect(0, 0, r.width, r.height);
      if (pointer) {
        const g = ctx.createRadialGradient(pointer.x, pointer.y, 0, pointer.x, pointer.y, 260);
        g.addColorStop(0, "rgba(125,122,255,.13)"); g.addColorStop(1, "rgba(125,122,255,0)");
        ctx.fillStyle = g; ctx.fillRect(0, 0, r.width, r.height);
      }
      if (!reduce) {
        while (nextWave <= sec) { waves.push({ born: nextWave, d: 0, reach: REACH }); nextWave += EVERY; }
        waves = waves.filter((w) => (w.d = Math.max(0, (sec - w.born) * SPEED)) < w.reach);
      }
      rings(ctx, r, P, waves);
      ground(ctx, r, P);
      if (probe != null) {
        const py = P.y(probe);
        ctx.setLineDash([3, 6]); ctx.strokeStyle = "rgba(100,210,255,.5)"; ctx.lineWidth = 1;
        ctx.beginPath(); ctx.moveTo(0, py); ctx.lineTo(r.width, py); ctx.stroke(); ctx.setLineDash([]);
      }
      points(ctx, P, frames, reduce ? 5.5 : sec % LOOP, () => STAND, { probe, waves });
    };
    resize();
    paint(performance.now());
    onSize(canvas, () => { resize(); paint(performance.now()); });
    document.fonts && document.fonts.ready.then(() => { resize(); paint(performance.now()); });
    if (!reduce) animator.add(hero, paint);
    const local = (e) => { const b = canvas.getBoundingClientRect(); return { x: e.clientX - b.left, y: e.clientY - b.top }; };
    const point = (e) => {
      pointer = local(e);
      const y = P.toY(pointer.y);
      if (y < 0 || y > 2.05) { probe = null; tag.classList.remove("is-on"); }
      else {
        probe = y;
        tag.textContent = `${y.toFixed(2)} m above the floor`;
        tag.classList.add("is-on");
      }
      if (reduce) paint(performance.now());
    };
    const leave = () => {
      probe = null; pointer = null; dropOn = false;
      tag.classList.remove("is-on"); drop.classList.remove("is-on");
      if (reduce) paint(performance.now());
    };
    pointerResets.push(() => { if (pointer) leave(); });
    hero.addEventListener("pointermove", point);
    hero.addEventListener("pointerleave", leave);
    hero.addEventListener("pointerup", (e) => { if (e.pointerType !== "mouse") setTimeout(leave, 900); });
    hero.addEventListener("pointercancel", leave);
    hero.addEventListener("pointerdown", (e) => {     // a tap sends one more sweep
      if (e.target.closest("a, button")) return;
      point(e);
      if (!reduce && waves.length < 12) waves.push({ born: lastSec, d: 0, reach: REACH });   // a burst of taps adds a few rings, not hundreds
    });
  }

  /* ---------- galleries: swipe, drag, arrows, dots, keys, and an optional autoplay ----------
     Clicking, dragging or swiping moves the cards and the autoplay carries on from the new card; only the
     pause button stops it (or keyboard focus inside, so a keyboard user is not pulled along). */
  function gallery(el, onChange) {
    const track = $(".gallery__track", el);
    const items = $$(":scope > li", track);
    const dotsBox = $(".gallery__dots", el), play = $(".gallery__play", el);
    const prev = $(".gallery__prev", el), next = $(".gallery__next", el);
    const every = +el.dataset.autoplay || 0;
    el.classList.add("is-live");
    track.style.position = "relative";
    track.tabIndex = 0;
    track.setAttribute("aria-label", (el.getAttribute("aria-label") || "Gallery") + ", use the arrow keys to move");
    let index = -1, paused = !every || reduce, t0 = performance.now(), keyHold = false;
    let aim = -1, aimTimer = 0;                // while the gallery itself is scrolling to a card
    const name = (it) => (($("h3", it) || {}).textContent || "").trim();
    const restart = () => { t0 = performance.now(); };
    const dots = items.map((it, i) => {
      const b = html("button", "", dotsBox);
      b.type = "button";
      b.setAttribute("aria-label", `${i + 1} of ${items.length}: ${name(it)}`);
      html("i", "", b);
      b.addEventListener("click", () => { go(i); restart(); });
      it.setAttribute("aria-label", `${i + 1} of ${items.length}`);
      return b;
    });
    const padL = () => parseFloat(getComputedStyle(track).paddingLeft) || 0;
    const settle = () => { aim = -1; clearTimeout(aimTimer); track.style.scrollSnapType = ""; };
    const go = (i, instant) => {
      i = (i + items.length) % items.length;
      aim = i;
      clearTimeout(aimTimer);
      aimTimer = setTimeout(settle, 1200);     // in case the browser never reports the end of the scroll
      track.style.scrollSnapType = "none";     // let the smooth scroll land without the snap pulling at it
      track.scrollTo({ left: items[i].offsetLeft - padL(), behavior: reduce || instant ? "auto" : "smooth" });
      set(i);
    };
    const set = (i) => {
      if (i === index) return;
      index = i;
      items.forEach((it, k) => { it.classList.toggle("is-on", k === i); it.setAttribute("aria-hidden", k === i ? "false" : "true"); });
      dots.forEach((b, k) => { b.classList.toggle("is-on", k === i); b.setAttribute("aria-current", k === i ? "true" : "false"); b.querySelector("i").style.setProperty("--p", paused ? 1 : 0); });
      if (prev) prev.disabled = i === 0;
      if (next) next.disabled = i === items.length - 1;
      restart();
      onChange && onChange(i, items[i]);
    };
    const nearest = () => {
      const x = track.scrollLeft + padL();
      if (track.scrollLeft >= track.scrollWidth - track.clientWidth - 2) return items.length - 1;
      let best = 0, bd = Infinity;
      items.forEach((it, k) => { const dd = Math.abs(it.offsetLeft - x); if (dd < bd) { bd = dd; best = k; } });
      return best;
    };
    let queued = false;
    track.addEventListener("scroll", () => {
      if (queued || dragging) return;
      queued = true;
      requestAnimationFrame(() => {
        queued = false;
        if (aim >= 0) return;                  // our own scroll: the target card is already chosen
        set(nearest());                        // the reader is swiping: follow them, and restart the wait
        restart();
      });
    }, { passive: true });
    track.addEventListener("scrollend", () => { if (aim >= 0 && !dragging) settle(); });
    prev && prev.addEventListener("click", () => { go(index - 1); restart(); });
    next && next.addEventListener("click", () => { go(index + 1); restart(); });
    track.addEventListener("keydown", (e) => {
      const k = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
      if (k) { e.preventDefault(); go(clamp(index + k, 0, items.length - 1)); }
      if (e.key === "Home") { e.preventDefault(); go(0); }
      if (e.key === "End") { e.preventDefault(); go(items.length - 1); }
    });
    // Drag with a mouse; touch uses the browser's own swipe. One gesture moves one card.
    let dragging = false, sx = 0, sl = 0, lx = 0, vx = 0, moved = 0, from = 0, downItem = -1;
    track.addEventListener("pointerdown", (e) => {
      if (e.pointerType !== "mouse" || e.button !== 0) return;
      e.preventDefault();                      // no text selection, no focus ring from a mouse press
      dragging = true; moved = 0; sx = lx = e.clientX; sl = track.scrollLeft; vx = 0; from = index;
      downItem = items.indexOf(e.target.closest(".gallery__track > li"));
      clearTimeout(aimTimer); aim = -1;
      track.style.scrollSnapType = "none";
      el.classList.add("is-dragging");
      track.setPointerCapture(e.pointerId);
    });
    track.addEventListener("pointermove", (e) => {
      if (!dragging) return;
      vx = e.clientX - lx; lx = e.clientX;
      moved = Math.max(moved, Math.abs(e.clientX - sx));
      track.scrollLeft = sl - (e.clientX - sx);
    });
    const release = (e) => {
      if (!dragging) return;
      dragging = false;
      el.classList.remove("is-dragging");
      try { track.releasePointerCapture(e.pointerId); } catch (err) { /* already released */ }
      const dx = lx - sx;
      let i = from;
      if (moved > 40 || Math.abs(vx) > 6) i = clamp(from + (dx < 0 ? 1 : -1), 0, items.length - 1);
      else if (moved <= 6 && downItem >= 0) i = downItem;       // a click on the next card brings it forward
      index = -1;                              // make set() run even if we land on the same card
      go(i);
      restart();
    };
    track.addEventListener("pointerup", release);
    track.addEventListener("pointercancel", release);
    track.addEventListener("lostpointercapture", release);
    track.addEventListener("click", (e) => { if (moved > 6) { e.preventDefault(); e.stopPropagation(); moved = 0; } }, true);
    // Autoplay: the pill in the dots fills while a card waits.
    if (play) {
      if (paused) play.hidden = true;
      play.addEventListener("click", () => {
        paused = !paused;
        play.classList.toggle("is-paused", paused);
        play.setAttribute("aria-label", paused ? "Play the highlights" : "Pause the highlights");
        dots[index] && dots[index].querySelector("i").style.setProperty("--p", paused ? 1 : 0);
        restart();
        if (!paused) animator.kick();
      });
    }
    // Hold only while a keyboard user is inside (a mouse click also focuses, but should not stop the show).
    el.addEventListener("focusin", (e) => { keyHold = e.target.matches(":focus-visible"); });
    el.addEventListener("focusout", (e) => { if (!el.contains(e.relatedTarget)) { keyHold = false; restart(); } });
    if (every && !reduce) {
      let last = 0;
      animator.add(el, (ts) => {
        if (last && ts - last > 250) t0 += ts - last;      // was off screen or in a background tab: keep the progress
        last = ts;
        if (paused || dragging || keyHold) { t0 = ts - (parseFloat((dots[index] && dots[index].querySelector("i").style.getPropertyValue("--p")) || 0) * every); return; }
        const p = clamp((ts - t0) / every, 0, 1);
        const dot = dots[index] && dots[index].querySelector("i");
        if (dot) dot.style.setProperty("--p", p.toFixed(4));
        if (p >= 1) go(index + 1);
      });
    }
    set(0);
    resizers.push(() => { const i = index; index = -1; go(i, true); });
    return { go: (i) => go(i), items };
  }

  /* ---------- the highlight cards: each draws its own thing ---------- */
  const highlights = $(".highlights [data-gallery]");
  if (highlights) gallery(highlights);
  const ART = { points: artPoints, voice: artVoice, lamp: artLamp, models: artModels, ota: artOta, pulse: artPulse };
  $$("[data-art]").forEach((card) => { const f = ART[card.dataset.art]; if (f) f(card, $(".card__art", card)); });

  function canvasArt(box, draw, still) {
    const canvas = $("canvas", box), ctx = canvas.getContext("2d");
    let r = fit(canvas, ctx);
    onSize(canvas, () => { r = fit(canvas, ctx); if (reduce) still(ctx, r); });
    if (reduce) { still(ctx, r); return; }
    animator.add(box, (ts, dt) => draw(ctx, r, ts / 1000, dt));
  }

  function artPoints(card, box) {
    json("data/fall_points.json").then((d) => {
      const floorT = d.events.find((e) => e.kind === "floor").t;
      const from = floorT - 6, to = floorT + 6;
      const frames = d.frames.filter((f) => f.t >= from - TRAIL && f.t <= to);
      let sx = 0, n = 0;
      frames.forEach((f) => f.p.forEach(([x]) => { sx += x; n++; }));
      const cx = n ? sx / n : 1.8;
      const color = (t) => (t < floorT ? STAND : ORANGE);
      const draw = (ctx, r, sec) => {
        const P = projection(r, { l: 0, r: 0, t: 8, b: 40 }, cx);
        const now = from + (sec % (to - from));
        ctx.clearRect(0, 0, r.width, r.height);
        rings(ctx, r, P, null, 0.9);
        ground(ctx, r, P, { band: now >= floorT ? 1 : 0, cx });
        points(ctx, P, frames, now, color);
        ctx.font = `12px "Geist Mono", ui-monospace, monospace`;
        ctx.fillStyle = "rgba(255,255,255,.5)";
        ctx.fillText(`Nov 4, ${stamp(now)}`, 20, r.height - 12);
        ctx.textAlign = "right";
        ctx.fillStyle = now >= floorT ? "rgba(255,160,90,.95)" : "rgba(255,255,255,.7)";
        ctx.fillText(now >= floorT ? "On the floor" : "Standing", r.width - 20, r.height - 12);
        ctx.textAlign = "left";
      };
      canvasArt(box, draw, (ctx, r) => draw(ctx, r, floorT + 1 - from));
    }).catch(() => {});
  }

  function artVoice(card, box) {
    const ask = $(".bubble--ask", box), reply = $(".bubble--reply", box);
    const A = rgb(css(card, "--voice-a") || "#d58cff"), B = rgb(css(card, "--voice-b") || "#ff6ad5");
    let amp = 0, white = 0;
    const CYCLE = 7.5;
    const draw = (ctx, r, sec, dt) => {
      const u = sec % CYCLE;
      const phase = u < 2.4 ? "ask" : u < 3.2 ? "wait" : u < 5.4 ? "reply" : "rest";
      ask.classList.toggle("is-on", u > 0.2 && u < 6.4);
      reply.classList.toggle("is-on", u > 3.3 && u < 6.4);
      const target = { ask: 1, wait: 0.1, reply: 0.7, rest: 0.04 }[phase];
      amp = lerp(amp, target, 1 - Math.exp(-dt * 6));
      white = lerp(white, phase === "reply" ? 1 : 0, 1 - Math.exp(-dt * 5));
      ctx.clearRect(0, 0, r.width, r.height);
      const mid = r.height * 0.74, H = r.height * 0.16 * amp;
      for (let s = 0; s < 5; s++) {
        const g = ctx.createLinearGradient(0, 0, r.width, 0);
        const c1 = mix3(A, [255, 255, 255], white * 0.8), c2 = mix3(B, [255, 255, 255], white * 0.6);
        const alpha = 0.9 - s * 0.16;
        g.addColorStop(0, `rgba(${c1},0)`); g.addColorStop(0.2, `rgba(${c1},${alpha})`);
        g.addColorStop(0.8, `rgba(${c2},${alpha})`); g.addColorStop(1, `rgba(${c2},0)`);
        ctx.strokeStyle = g;
        ctx.lineWidth = 2.6 - s * 0.35;
        ctx.beginPath();
        for (let x = 0; x <= r.width; x += 4) {
          const k = x / r.width, env = Math.pow(Math.sin(Math.PI * k), 2);
          const y = mid + env * H * (Math.sin(k * 9 + sec * (3.1 + s * 0.4) + s * 0.9) * 0.6 + Math.sin(k * 23 - sec * (5.3 - s * 0.3) + s) * 0.3 + Math.sin(k * 41 + sec * 7.7) * 0.1);
          x ? ctx.lineTo(x, y) : ctx.moveTo(x, y);
        }
        ctx.stroke();
      }
    };
    canvasArt(box, draw, (ctx, r) => { amp = 0.8; ask.classList.add("is-on"); reply.classList.add("is-on"); draw(ctx, r, 1, 0); });
  }

  function artLamp(card, box) {
    const label = $(".lamp__mode", box);
    const MODES = [
      { name: "Checking in: breathing amber", c: [255, 159, 10], f: (u) => 0.25 + 0.75 * (0.5 - 0.5 * Math.cos((u / 2.4) * Math.PI * 2)), lit: () => 1 },
      { name: "Calling staff: blinking red", c: [255, 59, 48], f: (u) => ((u % 1.2) < 0.6 ? 1 : 0.08), lit: () => 1 },
      { name: "At night: a warm path", c: [255, 196, 120], f: () => 0.6, lit: (u, i, n) => clamp((u * 14 - i) / 3, 0, 1) },
    ];
    const SPAN = 4.8, N = 30;
    let shown = -1;
    const draw = (ctx, r, sec) => {
      const m = Math.floor(sec / SPAN) % MODES.length, u = sec % SPAN, mode = MODES[m];
      if (m !== shown) { shown = m; label.textContent = mode.name; }
      ctx.clearRect(0, 0, r.width, r.height);
      const gap = Math.min((r.width * 0.84) / (N - 1), 26), x0 = r.width / 2 - (gap * (N - 1)) / 2, y = r.height * 0.42, rad = Math.max(3, gap * 0.26);
      const b = mode.f(u);
      const glow = ctx.createRadialGradient(r.width / 2, y + r.height * 0.25, 0, r.width / 2, y + r.height * 0.25, r.width * 0.5);
      glow.addColorStop(0, `rgba(${mode.c},${0.26 * b})`); glow.addColorStop(1, `rgba(${mode.c},0)`);
      ctx.fillStyle = glow; ctx.fillRect(0, 0, r.width, r.height);
      ctx.fillStyle = "rgba(255,255,255,.06)";
      if (ctx.roundRect) { ctx.beginPath(); ctx.roundRect(x0 - gap * 0.7, y - gap * 0.55, gap * (N - 1) + gap * 1.4, gap * 1.1, gap * 0.55); ctx.fill(); }
      for (let i = 0; i < N; i++) {
        const x = x0 + i * gap, k = b * mode.lit(u, i, N);
        const g = ctx.createRadialGradient(x, y, 0, x, y, rad * 5);
        g.addColorStop(0, `rgba(${mode.c},${0.55 * k})`); g.addColorStop(1, `rgba(${mode.c},0)`);
        ctx.fillStyle = g; ctx.fillRect(x - rad * 5, y - rad * 5, rad * 10, rad * 10);
        const c = mix3([40, 40, 46], mix3(mode.c, [255, 255, 255], 0.35), k);
        ctx.fillStyle = `rgb(${c})`;
        ctx.beginPath(); ctx.arc(x, y, rad, 0, Math.PI * 2); ctx.fill();
      }
    };
    canvasArt(box, draw, (ctx, r) => draw(ctx, r, 0.6));
  }

  function artModels(card, box) {
    const chips = $$(".orbit li", box);
    let w = 0, h = 0, sizes = [];
    const measure = () => { const b = box.getBoundingClientRect(); w = b.width; h = b.height; sizes = chips.map((c) => [c.offsetWidth, c.offsetHeight]); };
    let angle = 0;
    const place = () => {
      const maxW = Math.max(...sizes.map((s) => s[0]));
      const rx = Math.max(60, w / 2 - maxW / 2 - 12), ry = Math.max(40, h / 2 - 34);
      chips.forEach((c, i) => {
        const a = angle + (i / chips.length) * Math.PI * 2;
        const depth = (Math.sin(a) + 1) / 2;
        const x = w / 2 + Math.cos(a) * rx - sizes[i][0] / 2, y = h / 2 + Math.sin(a) * ry * 0.82 - sizes[i][1] / 2;
        c.style.transform = `translate3d(${x.toFixed(1)}px,${y.toFixed(1)}px,0) scale(${(0.8 + 0.2 * depth).toFixed(3)})`;
        c.style.opacity = (0.4 + 0.6 * depth).toFixed(2);
        c.style.zIndex = Math.round(depth * 10);
      });
    };
    measure(); place();
    onSize(box, () => { measure(); place(); });
    if (!reduce) animator.add(box, (ts, dt) => { angle += dt * 0.22; place(); });
  }

  function artOta(card, box) {
    json("data/activity.json").then((a) => {
      const ota = a.ota, total = ota.stages.reduce((s, st) => s + st.s, 0);
      const svg = $("svg", box), oldFill = $(".ring__fill", svg);
      const COLORS = ["rgba(255,255,255,.55)", "var(--link-a)", "var(--link-b)", "#fff"];
      let acc = 0;
      const arcs = ota.stages.map((st, i) => {
        const c = node("circle", { cx: 100, cy: 100, r: 86, pathLength: 1, class: "ring__fill" }, svg);
        c.style.stroke = COLORS[i];
        c.style.strokeDashoffset = (-acc / total).toFixed(4);
        const seg = { el: c, from: acc / total, len: st.s / total, name: st.name };
        acc += st.s;
        return seg;
      });
      oldFill.remove();
      const label = $(".ring__text b", box), stage = html("em", "", $(".ring__text", box));
      const mmss = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
      const show = (k) => {
        const s = k * total;
        arcs.forEach((g) => { const p = clamp((k - g.from) / g.len, 0, 1); g.el.style.strokeDasharray = `${(p * g.len).toFixed(4)} 1`; });
        label.textContent = k >= 1 ? mmss(Math.round(total)) : mmss(s);
        const cur = arcs.find((g) => k >= g.from && k < g.from + g.len);
        stage.textContent = k >= 1 ? "Confirmed on the new firmware" : cur ? cur.name : "";
      };
      if (reduce) { show(1); return; }
      const PLAY = 8, HOLD = 3;
      let t0 = null;
      animator.add(box, (ts) => {
        if (t0 == null) t0 = ts;
        const u = ((ts - t0) / 1000) % (PLAY + HOLD);
        show(clamp(u / PLAY, 0, 1));          // in proportion to the real stage times
      });
    }).catch(() => {});
  }

  function artPulse(card, box) {
    const A = rgb(css(card, "--link-a") || "#30d158"), B = rgb(css(card, "--link-b") || "#64d2ff");
    const beat = (u) => {                       // one heartbeat-like trace, for illustration
      const bump = (c, w, h) => h * Math.exp(-Math.pow((u - c) / w, 2));
      return bump(0.12, 0.03, 0.12) - bump(0.28, 0.012, 0.18) + bump(0.31, 0.014, 1) - bump(0.345, 0.016, 0.32) + bump(0.56, 0.05, 0.22);
    };
    const draw = (ctx, r, sec) => {
      ctx.clearRect(0, 0, r.width, r.height);
      const mid = r.height * 0.36, amp = r.height * 0.24, head = r.width * 0.86, period = Math.max(220, r.width * 0.42), speed = period / 1.6;
      const g = ctx.createLinearGradient(0, 0, head, 0);
      g.addColorStop(0, `rgba(${A},0)`); g.addColorStop(0.5, `rgba(${A},.8)`); g.addColorStop(1, `rgba(${B},1)`);
      ctx.strokeStyle = g; ctx.lineWidth = 2.4; ctx.lineJoin = "round";
      ctx.beginPath();
      let hy = mid;
      for (let x = 0; x <= head; x += 2) {
        const world = x - head + sec * speed;
        const u = ((world / period) % 1 + 1) % 1;
        const y = mid - beat(u) * amp;
        x ? ctx.lineTo(x, y) : ctx.moveTo(x, y);
        hy = y;
      }
      ctx.stroke();
      const hg = ctx.createRadialGradient(head, hy, 0, head, hy, 22);
      hg.addColorStop(0, `rgba(${B},.9)`); hg.addColorStop(1, `rgba(${B},0)`);
      ctx.fillStyle = hg; ctx.fillRect(head - 22, hy - 22, 44, 44);
      ctx.fillStyle = "#fff"; ctx.beginPath(); ctx.arc(head, hy, 3.5, 0, Math.PI * 2); ctx.fill();
    };
    canvasArt(box, draw, (ctx, r) => draw(ctx, r, 0.9));
  }

  /* ---------- the glass goes on once the controls exist ---------- */
  const glassUp = () => $$(GLASS).forEach(liquidGlass);

  /* ---------- story: the fall, played by scrolling ---------- */
  const story = $("[data-story]");
  if (story) json(story.dataset.story).then((d) => storyInit(story, d)).catch(() => {});

  function storyInit(sec, d) {
    const stage = $(".story__stage", sec), track = $(".story__track", sec);
    const canvas = $(".story__canvas", sec), ctx = canvas.getContext("2d");
    const clock = $(".story__clock", sec), stateB = $(".story__state b", sec), fill = $(".story__fill", sec);
    const timer = html("span", "story__timer", $(".story__state", sec));
    const caps = $$(".story__cap", sec), marks = $$("[data-jump]", sec);
    const ev = Object.fromEntries(d.events.map((e) => [e.kind, e.t]));
    const DUR = d.frames[d.frames.length - 1].t + 0.6;
    const pad = { l: 16, r: 16, t: 16, b: 38 };
    const color = (t) => (t < ev.floor ? STAND : ORANGE);
    let r, P;
    const resize = () => { r = fit(canvas, ctx); P = projection(r, pad, 2.1); };

    if (reduce) {                                    // still: standing, then on the floor
      const still = () => {
        resize();
        ctx.clearRect(0, 0, r.width, r.height);
        rings(ctx, r, P, null);
        ground(ctx, r, P, { band: 1 });
        points(ctx, P, d.frames, 5.5, () => STAND);
        points(ctx, P, d.frames, 20, () => ORANGE);
      };
      still();
      onSize(canvas, still);
      clock.textContent = "Nov 4, 17:59–18:00";
      stateB.textContent = "Standing, then on the floor";
      return;
    }

    sec.classList.add("is-live");
    resize();
    const frac = (t) => t / DUR;
    fill.style.setProperty("--split-floor", `${frac(ev.floor) * 100}%`);
    fill.style.setProperty("--split-ask", `${frac(ev.ask) * 100}%`);
    fill.style.setProperty("--split-alert", `${frac(ev.alert) * 100}%`);
    const jumpT = { 0: 0, floor: ev.floor + 0.4, ask: ev.ask + 0.4, alert: ev.alert + 0.6 };
    marks.forEach((m) => { m.style.left = `${frac(jumpT[m.dataset.jump] - (m.dataset.jump === "0" ? 0 : 0.4)) * 100}%`; });
    const NAMES = { up: "Watching", floor: "On the floor", ask: "Asking", alert: "Staff alerted" };
    const ORDER = ["up", "floor", "ask", "alert"];
    const span = () => track.offsetHeight - stage.offsetHeight;
    const topOffset = () => parseFloat(getComputedStyle(stage).top) || 0;
    let shownPhase = "", shownSec = -1;
    const draw = (ts) => {
      const p = clamp((topOffset() - track.getBoundingClientRect().top) / span(), 0, 1);
      const t = p * DUR;
      const phase = t < ev.floor ? "up" : t < ev.ask ? "floor" : t < ev.alert ? "ask" : "alert";
      ctx.clearRect(0, 0, r.width, r.height);
      rings(ctx, r, P, null);
      const c = centre(d.frames, t);
      ground(ctx, r, P, { band: phase === "up" ? 0 : 1, cx: c ? c[0] : null });
      if (c && (phase === "ask" || phase === "alert")) {      // the room reaching the person, drawn for illustration
        const period = phase === "ask" ? 2.4 : 1.2, col = phase === "ask" ? "255,179,64" : "255,69,58";
        const px = P.x(c[0]), py = P.y(Math.max(0.15, c[1]));
        ctx.save(); ctx.beginPath(); ctx.rect(0, 0, r.width, P.y(0)); ctx.clip();
        for (let k = 0; k < 3; k++) {
          const f = ((ts / 1000) / period + k / 3) % 1;
          ctx.strokeStyle = `rgba(${col},${0.55 * (1 - f)})`;
          ctx.lineWidth = 2 - f;
          ctx.beginPath(); ctx.arc(px, py, (0.2 + f * 1.5) * P.s, 0, Math.PI * 2); ctx.stroke();
        }
        ctx.restore();
      }
      points(ctx, P, d.frames, t, color);
      fill.style.transform = `scaleX(${p})`;
      const s = Math.floor(t);
      if (s !== shownSec) {
        shownSec = s;
        clock.textContent = `Nov 4, ${stamp(t)}`;
        timer.textContent = t >= ev.floor ? `${Math.floor(t - ev.floor)} s on the floor` : "";
      }
      if (phase !== shownPhase) {
        shownPhase = phase;
        stage.dataset.phase = phase;
        stateB.textContent = NAMES[phase];
        const at = ORDER.indexOf(phase);
        caps.forEach((cap) => { const k = ORDER.indexOf(cap.dataset.phase); cap.classList.toggle("is-on", k === at); cap.classList.toggle("is-gone", k < at); });
        marks.forEach((m, i) => m.classList.toggle("is-on", ORDER[i] === phase));
      }
    };
    animator.add(stage, draw);
    onSize(canvas, () => { resize(); draw(performance.now()); });
    marks.forEach((m) => m.addEventListener("click", () => {
      const p = frac(jumpT[m.dataset.jump]);
      const y = window.scrollY + track.getBoundingClientRect().top - topOffset() + p * span();
      window.scrollTo({ top: y, behavior: "smooth" });
    }));
    draw(performance.now());
  }

  /* ---------- the seven falls: draw in, point to read ---------- */
  const falls = $(".figure--falls");
  if (falls) {
    const svg = $("svg", falls);
    const defs = node("defs", {}, null);
    svg.insertBefore(defs, svg.firstChild);
    const g = node("linearGradient", { id: "fallInk", gradientUnits: "userSpaceOnUse", x1: 56, y1: 0, x2: 330, y2: 0 }, defs);
    [[0, "#eaf6ff"], [0.3, "#64d2ff"], [0.62, "#ffb340"], [1, "#ff7a1a"]].forEach(([o, c]) => node("stop", { offset: o, "stop-color": c }, g));
    const curves = $$(".curve", svg);
    curves.forEach((c) => {
      const hit = c.cloneNode(false);
      hit.setAttribute("class", "curve-hit");
      c.after(hit);
      const label = (c.querySelector("title") || {}).textContent || "";
      hover(hit, label, () => { falls.classList.add("is-pointing"); c.classList.add("is-on"); },
        () => { falls.classList.remove("is-pointing"); c.classList.remove("is-on"); });
    });
    if (!reduce) {
      const solid = curves.filter((c) => !c.classList.contains("curve--missed"));
      const missed = curves.filter((c) => c.classList.contains("curve--missed"));
      solid.forEach((c) => { c.setAttribute("pathLength", "1"); c.style.strokeDasharray = "1 1"; c.style.strokeDashoffset = "1"; });
      missed.forEach((c) => { c.style.transition = "opacity 1s"; c.style.opacity = "0"; });
      once(falls, () => {
        solid.forEach((c, i) => c.animate([{ strokeDashoffset: 1 }, { strokeDashoffset: 0 }],
          { duration: 1800, delay: 200 + i * 120, easing: "cubic-bezier(.16,1,.3,1)", fill: "forwards" }));
        setTimeout(() => missed.forEach((c) => { c.style.opacity = ""; }), 1100);
      });
    }
  }

  /* ---------- the system map, and the device cards that go with it ---------- */
  const sys = $("[data-system]");
  const map = sys ? systemInit(sys) : null;
  const devGallery = $("[data-gallery][data-system-sync]");
  if (devGallery) {
    const g = gallery(devGallery, (i, it) => map && map.select(it.dataset.dev));
    if (map) map.onPick((dev) => { const i = g.items.findIndex((it) => it.dataset.dev === dev); if (i >= 0) g.go(i); });
  }

  function systemInit(sys) {
    const nodes = $$(".node", sys), links = $$(".system__links path", sys);
    const LINKS = { radar: ["ln-radar"], speaker: ["ln-speaker"], light: ["ln-light"], gateway: ["ln-radar", "ln-speaker", "ln-light", "ln-hub", "ln-cloud"] };
    const NEAR = { radar: ["gateway"], speaker: ["gateway"], light: ["gateway"], gateway: ["radar", "speaker", "light", "hub", "cloud"] };
    const COLOUR = { "ln-radar": "var(--radar-a)", "ln-speaker": "var(--voice-a)", "ln-light": "var(--lamp-b)", "ln-hub": "var(--ink)", "ln-cloud": "var(--link-a)" };
    links.forEach((l) => l.style.setProperty("--lc", COLOUR[l.id]));
    let pick = null;
    const select = (dev) => {
      if (!LINKS[dev]) return;
      sys.dataset.active = dev;
      nodes.forEach((n) => { n.classList.toggle("is-on", n.dataset.node === dev); n.classList.toggle("is-linked", NEAR[dev].includes(n.dataset.node)); });
      links.forEach((l) => l.classList.toggle("is-on", LINKS[dev].includes(l.id)));
    };
    nodes.forEach((n) => {
      if (!LINKS[n.dataset.node]) { n.style.cursor = "default"; return; }
      n.setAttribute("tabindex", "0");
      n.setAttribute("role", "button");
      n.setAttribute("aria-label", `Show the ${n.textContent.trim().toLowerCase()}`);
      const go = () => { select(n.dataset.node); pick && pick(n.dataset.node); };
      n.addEventListener("click", go);
      n.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go(); } });
    });
    select("radar");
    if (!reduce) {
      // Dots: data from the room travels up; commands from the Hub travel down; health reports go to the cloud.
      const layer = $(".system__packets", sys);
      const path = (id) => sys.querySelector("#" + id);
      const ROUTES = [
        { legs: [["ln-radar", 1], ["ln-hub", 1]], every: 0.42, cls: "" },
        { legs: [["ln-speaker", 1], ["ln-hub", 1]], every: 1.6, cls: "voice" },
        { legs: [["ln-hub", -1], ["ln-light", -1]], every: 2.3, cls: "down" },
        { legs: [["ln-hub", -1], ["ln-speaker", -1]], every: 3.1, cls: "voice" },
        { legs: [["ln-cloud", 1]], every: 3.7, cls: "cloud" },
      ].map((rt) => {
        const legs = rt.legs.map(([id, dir]) => ({ el: path(id), dir, len: path(id).getTotalLength() }));
        return { ...rt, legs, total: legs.reduce((s, l) => s + l.len, 0), next: Math.random() * rt.every };
      });
      const SPEED = 240;                                 // viewBox units per second
      let live = [], clockS = 0;
      animator.add(sys, (ts, dt) => {
        clockS += dt;
        for (const rt of ROUTES) {
          if (clockS >= rt.next) { rt.next = clockS + rt.every; live.push({ rt, d: 0, el: node("circle", { r: 4.4, class: rt.cls }, layer) }); }
        }
        live = live.filter((pk) => {
          pk.d += SPEED * dt;
          if (pk.d >= pk.rt.total) { pk.el.remove(); return false; }
          let dd = pk.d;
          for (const leg of pk.rt.legs) {
            if (dd <= leg.len) {
              const pt = leg.el.getPointAtLength(leg.dir > 0 ? dd : leg.len - dd);
              pk.el.setAttribute("cx", pt.x.toFixed(1)); pk.el.setAttribute("cy", pt.y.toFixed(1));
              pk.el.setAttribute("opacity", Math.min(1, pk.d / 30, (pk.rt.total - pk.d) / 30).toFixed(2));
              break;
            }
            dd -= leg.len;
          }
          return true;
        });
      });
    }
    return { select, onPick: (f) => { pick = f; } };
  }

  /* ---------- the other pages: a moving light in the page's colour behind each opening ---------- */
  $$(".page-hero__field").forEach((cv) => {
    const sec = cv.closest("section"), ctx = cv.getContext("2d");
    const cols = ["--hue-a", "--hue-b", "--hue-c"].map((v) => rgb(css(sec, v) || "#ff7a1a"));
    let r = fit(cv, ctx), mx = 0.5, my = 0.5, tx = 0.5, ty = 0.5;
    const BLOBS = [
      { c: 0, x: 0.8, y: 0.25, r: 0.62, f: 0.31, p: 0 }, { c: 1, x: 0.62, y: 0.9, r: 0.55, f: 0.23, p: 2.1 },
      { c: 2, x: 0.98, y: 0.72, r: 0.42, f: 0.37, p: 4.2 }, { c: 0, x: 0.12, y: 1.08, r: 0.5, f: 0.19, p: 1.3 },
    ];
    const draw = (ts) => {
      const t = ts / 1000;
      mx += (tx - mx) * 0.05; my += (ty - my) * 0.05;
      ctx.clearRect(0, 0, r.width, r.height);
      ctx.globalCompositeOperation = "lighter";
      const big = Math.max(r.width, r.height);
      for (const b of BLOBS) {
        const x = (b.x + Math.sin(t * b.f + b.p) * 0.07 + (mx - 0.5) * 0.08) * r.width;
        const y = (b.y + Math.cos(t * b.f * 0.8 + b.p) * 0.07 + (my - 0.5) * 0.08) * r.height;
        const rad = b.r * big * 0.62, c = cols[b.c];
        const g = ctx.createRadialGradient(x, y, 0, x, y, rad);
        g.addColorStop(0, `rgba(${c},.30)`); g.addColorStop(0.45, `rgba(${c},.10)`); g.addColorStop(1, `rgba(${c},0)`);
        ctx.fillStyle = g; ctx.fillRect(0, 0, r.width, r.height);
      }
      ctx.globalCompositeOperation = "source-over";
      const ox = r.width * 0.88, oy = r.height * 0.95;      // slow rings, like the radar's sweep seen from far away
      for (let k = 0; k < 5; k++) {
        const f = (t / 9 + k / 5) % 1;
        ctx.strokeStyle = `rgba(255,255,255,${(0.08 * (1 - f)).toFixed(3)})`;
        ctx.lineWidth = 1;
        ctx.beginPath(); ctx.arc(ox, oy, 40 + f * big, Math.PI * 0.98, Math.PI * 1.62); ctx.stroke();
      }
    };
    onSize(cv, () => { r = fit(cv, ctx); draw(performance.now()); });
    if (reduce) { draw(0); return; }
    animator.add(sec, draw);
    sec.addEventListener("pointermove", (e) => { const b = sec.getBoundingClientRect(); tx = (e.clientX - b.left) / b.width; ty = (e.clientY - b.top) / b.height; });
  });

  /* ---------- "on this page": a glass switch that follows the section you are reading ---------- */
  const heads = $$("main h2[data-index]");
  if (heads.length >= 2) {
    const bar = html("nav", "page-index");
    bar.setAttribute("aria-label", "On this page");
    const inner = html("div", "page-index__inner", bar);
    const pill = html("i", "page-index__pill", inner);
    pill.setAttribute("aria-hidden", "true");
    const links = heads.map((h) => {
      const a = html("a", "", inner, h.dataset.index);
      a.href = `#${h.id}`;
      a.addEventListener("click", (e) => {
        e.preventDefault();
        h.closest("section").scrollIntoView({ behavior: reduce ? "auto" : "smooth" });
        history.replaceState(null, "", `#${h.id}`);
      });
      return { a, sec: h.closest("section") };
    });
    heads[0].closest("section").before(bar);
    $$("[data-legacy-index]").forEach((n) => { n.hidden = true; });
    let cur = -2, queued = false;
    const place = () => {
      const l = links[cur];
      pill.style.opacity = l ? "1" : "0";
      if (!l) return;
      pill.style.width = `${l.a.offsetWidth}px`;
      pill.style.transform = `translateX(${l.a.offsetLeft}px)`;
    };
    const spy = () => {
      queued = false;
      const y = window.innerHeight * 0.38;
      let k = -1;
      links.forEach((l, i) => { if (l.sec.getBoundingClientRect().top <= y) k = i; });
      if (k === cur) return;
      cur = k;
      links.forEach((l, i) => { l.a.classList.toggle("is-on", i === k); if (i === k) l.a.setAttribute("aria-current", "location"); else l.a.removeAttribute("aria-current"); });
      place();
      if (k >= 0) inner.scrollTo({ left: links[k].a.offsetLeft - inner.clientWidth / 2 + links[k].a.offsetWidth / 2, behavior: reduce ? "auto" : "smooth" });
    };
    window.addEventListener("scroll", () => { if (!queued) { queued = true; requestAnimationFrame(spy); } }, { passive: true });
    resizers.push(place);
    document.fonts && document.fonts.ready.then(place);
    spy();
  }

  // Any other gallery on the page (Retrospective's notes, Firmware's nodes, Demo's photos).
  $$("[data-gallery]").forEach((g) => { if (!g.classList.contains("is-live")) gallery(g); });

  glassUp();                                     // the galleries' controls and the page switch are made by now

  /* ---------- the hours of radar, drawn in points ---------- */
  const pbox = $("[data-particles]");
  if (pbox && !reduce) particlesInit(pbox);

  function particlesInit(box) {
    const canvas = $("canvas", box), ctx = canvas.getContext("2d");
    const num = $(".particles__num", box).textContent.trim(), unit = $(".particles__unit", box).textContent.trim();
    box.classList.add("is-live");
    let r, parts = [], pointer = null, started = false, startAt = 0, still = 0, buckets = [];
    const build = () => {
      r = fit(canvas, ctx);
      const W = Math.max(1, Math.round(r.width)), H = Math.max(1, Math.round(r.height));
      const off = document.createElement("canvas"); off.width = W; off.height = H;
      const o = off.getContext("2d");
      const family = `"Instrument Sans", ${css(document.body, "font-family")}`;
      let size = H * 0.95;
      const measure = () => {
        o.font = `700 ${size}px ${family}`; if ("letterSpacing" in o) o.letterSpacing = `${(-0.06 * size).toFixed(1)}px`;
        const a = o.measureText(num).width;
        o.font = `700 ${size * 0.3}px ${family}`; if ("letterSpacing" in o) o.letterSpacing = `${(-0.03 * size * 0.3).toFixed(1)}px`;
        return [a, o.measureText(unit).width];
      };
      let [wa, wb] = measure();
      const gap = () => size * 0.06;
      if (wa + gap() + wb > W * 0.96) { size *= (W * 0.96) / (wa + gap() + wb); [wa, wb] = measure(); }
      const x0 = (W - (wa + gap() + wb)) / 2, base = H / 2 + size * 0.36;
      o.fillStyle = "#000";
      o.font = `700 ${size}px ${family}`; if ("letterSpacing" in o) o.letterSpacing = `${(-0.06 * size).toFixed(1)}px`;
      o.fillText(num, x0, base);
      o.font = `700 ${size * 0.3}px ${family}`; if ("letterSpacing" in o) o.letterSpacing = `${(-0.03 * size * 0.3).toFixed(1)}px`;
      o.fillText(unit, x0 + wa + gap(), base);
      const data = o.getImageData(0, 0, W, H).data;
      let step = Math.max(3, Math.round(W / 300));
      let targets = [];
      const sample = () => { targets = []; for (let y = 0; y < H; y += step) for (let x = 0; x < W; x += step) if (data[(y * W + x) * 4 + 3] > 140) targets.push([x + (Math.random() - 0.5) * step * 0.25, y + (Math.random() - 0.5) * step * 0.25]); };
      sample();
      while (targets.length > 4200) { step += 1; sample(); }
      const stops = ["--radar-a", "--radar-b", "--voice-a"].map((v) => rgb(css(box, v) || "#0a7cff"));
      const NB = 16;
      const colour = (k) => (k < 0.5 ? mix3(stops[0], stops[1], k * 2) : mix3(stops[1], stops[2], (k - 0.5) * 2));
      buckets = Array.from({ length: NB }, (_, i) => ({ c: `rgb(${colour(i / (NB - 1))})`, list: [] }));
      const old = parts;
      parts = targets.map(([tx, ty], i) => {
        const p = old[i] || { x: W / 2 + (Math.random() - 0.5) * W * 1.1, y: H / 2 + (Math.random() - 0.5) * H * 1.4, vx: 0, vy: 0 };
        p.tx = tx; p.ty = ty; p.delay = (tx / W) * 0.7 + Math.random() * 0.25; p.rad = step * (0.36 + Math.random() * 0.08);
        buckets[Math.min(NB - 1, Math.floor((tx / W) * NB))].list.push(p);
        return p;
      });
      still = 0;
    };
    const paint = () => {
      ctx.clearRect(0, 0, r.width, r.height);
      for (const b of buckets) {
        ctx.fillStyle = b.c;
        ctx.beginPath();
        for (const p of b.list) { ctx.moveTo(p.x + p.rad, p.y); ctx.arc(p.x, p.y, p.rad, 0, Math.PI * 2); }
        ctx.fill();
      }
    };
    const R = 90;
    const stepFn = (ts) => {
      if (!started) { paint(); return; }
      const sec = (ts - startAt) / 1000;
      if (!pointer && still > 90) return;            // settled: leave the last frame on screen
      let energy = 0;
      for (const p of parts) {
        let ax = 0, ay = 0;
        if (sec > p.delay) { ax = (p.tx - p.x) * 0.075; ay = (p.ty - p.y) * 0.075; }
        if (pointer) {
          const dx = p.x - pointer.x, dy = p.y - pointer.y, d2 = dx * dx + dy * dy;
          if (d2 < R * R) { const dd = Math.sqrt(d2) || 1, f = (1 - dd / R) * 7; ax += (dx / dd) * f; ay += (dy / dd) * f; }
        }
        p.vx = (p.vx + ax) * 0.8; p.vy = (p.vy + ay) * 0.8;
        p.x += p.vx; p.y += p.vy;
        energy += Math.abs(p.vx) + Math.abs(p.vy);
      }
      still = energy / Math.max(1, parts.length) < 0.02 && sec > 2 ? still + 1 : 0;
      paint();
    };
    const start = () => document.fonts.load(`700 100px "Instrument Sans"`).catch(() => {}).then(() => {
      build(); built = true;
      animator.add(box, stepFn, "200px 0px");
      once(box, () => { started = true; startAt = performance.now(); still = 0; animator.kick(); }, 0.45);
    });
    start();
    let built = false;
    onSize(canvas, () => { if (built) { build(); paint(); } });
    pointerResets.push(() => { if (pointer) { pointer = null; still = 0; } });
    const local = (e) => { const b = canvas.getBoundingClientRect(); return { x: e.clientX - b.left, y: e.clientY - b.top }; };
    canvas.addEventListener("pointermove", (e) => { pointer = local(e); still = 0; animator.kick(); });
    canvas.addEventListener("pointerleave", () => { pointer = null; still = 0; });
  }

  /* ---------- long explanations fold away; a glass "+" opens them where they are ---------- */
  let foldN = 0;
  const fold = (box, body, label, head) => {
    const id = `fold-${++foldN}`;
    body.id = id;
    body.classList.add("fold__body");
    box.classList.add("fold");
    const btn = html("button", "fold__btn");
    btn.type = "button";
    btn.setAttribute("aria-expanded", "false");
    btn.setAttribute("aria-controls", id);
    btn.setAttribute("aria-label", `More about ${label}`);
    if (head) head.appendChild(btn); else box.insertBefore(btn, body);
    const toggle = () => {
      const open = !box.classList.contains("is-open");
      box.classList.toggle("is-open", open);
      btn.setAttribute("aria-expanded", open ? "true" : "false");
    };
    btn.addEventListener("click", (e) => { e.stopPropagation(); toggle(); });
    return toggle;
  };
  // A number's own explanation: the label stays, the rest opens with the "+" (or a click on the row).
  $$(".figure-row__text").forEach((tx) => {
    const det = $(":scope > span", tx);
    if (!det) return;
    const label = (tx.firstChild && tx.firstChild.textContent || "this").trim();
    const toggle = fold(tx, det, label);
    const row = tx.closest(".figure-row");
    row.classList.add("fold__head");
    row.addEventListener("click", (e) => { if (!e.target.closest("a, button") && !getSelection().toString()) toggle(); });
  });
  // Paragraphs that start with a bold lead, in a block marked data-fold: the lead stays, the rest opens.
  $$(".body[data-fold] > p").forEach((para) => {
    const lead = $(":scope > strong:first-child", para);
    if (!lead) return;
    const rest = document.createElement("span");
    while (lead.nextSibling) rest.appendChild(lead.nextSibling);
    para.appendChild(rest);
    const toggle = fold(para, rest, lead.textContent.replace(/\.$/, ""));
    para.classList.add("fold__head");
    para.addEventListener("click", (e) => { if (!e.target.closest("a, button") && !getSelection().toString()) toggle(); });
  });

  // Cards, steps and panels: the heading stays, its text opens with the "+" on the heading (or a click on the card).
  $$(".step > p, .solved__item > p, .tile > p, .panel__text > p, .tuck").forEach((para) => {
    const box = para.parentElement;
    const head = $(":scope > h3", box);
    if (!head || box.classList.contains("fold")) return;
    const rest = $$(":scope > p, :scope > .tuck", box).filter((x) => x !== head);
    const body = document.createElement("div");
    para.before(body);
    rest.forEach((x) => body.appendChild(x));
    const toggle = fold(box, body, head.textContent.replace(/\.$/, "").trim(), head);
    box.classList.add("fold__head");
    box.addEventListener("click", (e) => { if (!e.target.closest("a, button, canvas") && !getSelection().toString()) toggle(); });
  });

  /* ---------- details tuck behind "Read more": the headline, one line and the pictures stay ---------- */
  let deepN = 0;
  const deeps = $$(".deep");
  const openDeep = (d) => {
    const btn = d.previousElementSibling;
    if (!btn || !btn.classList.contains("deep__toggle") || d.classList.contains("is-open")) return;
    btn.click();
  };
  deeps.forEach((d) => {
    const inner = document.createElement("div");
    inner.className = "deep__in";
    while (d.firstChild) inner.appendChild(d.firstChild);
    d.appendChild(inner);
    if (!d.id) d.id = `deep-${++deepN}`;
    const sec = d.closest("section");
    const h = sec && $("h1, h2", sec);
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "deep__toggle";
    btn.setAttribute("aria-expanded", "false");
    btn.setAttribute("aria-controls", d.id);
    btn.innerHTML = `<span>Read more</span><i aria-hidden="true"></i>`;
    if (h) btn.setAttribute("aria-label", `Read more: ${h.textContent.trim().replace(/\.$/, "")}`);
    d.before(btn);
    btn.addEventListener("click", () => {
      const open = !d.classList.contains("is-open");
      d.classList.toggle("is-open", open);
      btn.setAttribute("aria-expanded", open ? "true" : "false");
      btn.firstElementChild.textContent = open ? "Show less" : "Read more";
      if (h) btn.setAttribute("aria-label", `${open ? "Show less" : "Read more"}: ${h.textContent.trim().replace(/\.$/, "")}`);
    });
  });
  // A link to something inside a closed block opens the block first.
  const openForHash = () => {
    const id = decodeURIComponent(location.hash.slice(1));
    const el = id && document.getElementById(id);
    const d = el && el.closest(".deep");
    if (d && !d.classList.contains("is-open")) { openDeep(d); setTimeout(() => el.scrollIntoView({ block: "start" }), 750); }
  };
  if (deeps.length) { openForHash(); addEventListener("hashchange", openForHash); }

  /* ---------- a real capture opens large, with its caption, on frosted glass ---------- */
  const shots = $$(".shot img, .shot-card__img img");
  if (shots.length && window.HTMLDialogElement) {
    const box = html("dialog", "lightbox", document.body);
    box.setAttribute("aria-label", "Picture, large");
    const big = html("img", "", box), cap = html("p", "", box);
    box.addEventListener("click", () => box.close());
    box.addEventListener("close", () => { big.removeAttribute("src"); });
    shots.forEach((im) => {
      im.tabIndex = 0;
      const open = () => {
        if (im.closest(".gallery.is-dragging")) return;
        big.src = im.currentSrc || im.src;
        big.alt = im.alt;
        const fc = im.closest("figure") && $("figcaption", im.closest("figure"));
        cap.textContent = fc ? fc.textContent : "";
        box.showModal();
      };
      im.addEventListener("click", open);
      im.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); open(); } });
    });
  }

  /* ---------- numbers count up once, the first time they are seen ---------- */
  $$(".figure-row__value, .solved__value").forEach((v) => {
    const n = v.firstChild;
    if (!n || n.nodeType !== 3 || !/^\s*[\d,]+(\.\d+)?\s*$/.test(n.textContent)) return;
    const sp = document.createElement("span");
    sp.dataset.count = "";
    sp.textContent = n.textContent.trim();
    v.replaceChild(sp, n);
  });
  if (!reduce) {
    $$("[data-count]").forEach((el) => {
      const text = el.textContent.trim();
      const dec = (text.split(".")[1] || "").length;
      const target = parseFloat(text.replace(/,/g, ""));
      if (!isFinite(target)) return;
      const b = el.getBoundingClientRect();
      if (b.top < window.innerHeight && b.bottom > 0) return;   // already on screen: leave it
      // The counting figure is drawn on its own; the real value stays in the page for screen readers and
      // for printing (which never scrolls a number into view), and comes back when the count ends.
      const run = html("span", "count__run"), real = html("span", "count__real");
      run.setAttribute("aria-hidden", "true");
      run.textContent = fmt(0, dec);
      real.textContent = text;
      el.textContent = "";
      el.append(run, real);
      once(el, () => {
        const t0 = performance.now(), D = 1600;
        const step = (ts) => {
          const k = clamp((ts - t0) / D, 0, 1);
          run.textContent = fmt(target * easeOut(k), dec);
          if (k < 1) requestAnimationFrame(step); else el.textContent = text;
        };
        requestAnimationFrame(step);
      }, 0.6);
    });
  }

  // A glow that follows the pointer across each number tile.
  $$(".tile, .step").forEach((t) => t.addEventListener("pointermove", (e) => {
    const b = t.getBoundingClientRect();
    t.style.setProperty("--mx", `${e.clientX - b.left}px`);
    t.style.setProperty("--my", `${e.clientY - b.top}px`);
  }));

  const reveal = (el) => { if (reduce) return; el.classList.add("is-waiting"); once(el, () => el.classList.remove("is-waiting"), 0.35); };

  /* ---------- numbers: the data behind them ---------- */
  const bento = $("[data-bento]");
  if (bento) {
    Promise.all([json(bento.dataset.bento), json("data/stats.json")]).then(([a, s]) => {
      const c = (k) => $(`[data-chart="${k}"]`, bento);
      if (c("recordings")) recordingsChart(c("recordings"), a);
      if (c("code")) codeChart(c("code"), s.code.parts);
      if (c("commits")) commitsChart(c("commits"), a.commits_by_day, s.git);
      if (c("issues")) issuesChart(c("issues"), s.issues.by_severity);
    }).catch(() => {});
  }

  function recordingsChart(el, a) {
    const gws = [...new Set(a.recordings.map((r) => r.gw))].sort();
    const W = 680, L = gws.length > 1 ? 78 : 0, lane = gws.length > 1 ? 28 : 44, gap = 12, top = 4, H = top + gws.length * (lane + gap) - gap + 28;
    const t0 = Date.parse("2026-10-30T00:00:00-04:00");
    const t1 = Math.max(Date.parse(a.until || "2026-11-29T00:00:00-05:00"), ...a.recordings.map((r) => Date.parse(r.end)));
    const X = (t) => L + (t - t0) / (t1 - t0) * (W - L);
    const svg = node("svg", { viewBox: `0 0 ${W} ${H}` }, el);
    const lanes = Object.fromEntries(gws.map((gw, i) => [gw, top + i * (lane + gap)]));
    for (const [gw, y] of Object.entries(lanes)) {
      node("rect", { class: "lane", x: L, y, width: W - L, height: lane, rx: 4 }, svg);
      if (gws.length > 1) node("text", { x: 0, y: y + lane / 2 + 4 }, svg, gw === "gw-1" ? "Gateway 1" : "Gateway 2");
    }
    const weeks = [];   // a label every Sunday from November 1, none in the last two days so it stays inside the chart
    for (let d = Date.UTC(2026, 10, 1); d < t1 - 2 * 864e5; d += 7 * 864e5) weeks.push(new Date(d).toISOString().slice(0, 10));
    for (const iso of weeks) {
      const x = X(Date.parse(iso + "T00:00:00-05:00"));
      node("text", { x, y: H - 6, "text-anchor": "middle" }, svg, dayLabel(iso));
    }
    a.recordings.forEach((rec) => {
      const x0 = X(Date.parse(rec.start)), x1 = X(Date.parse(rec.end));
      const y = lanes[rec.gw];
      const rr = node("rect", {
        class: "rec grow", x: x0.toFixed(2), y, width: Math.max(1.6, x1 - x0).toFixed(2), height: lane, rx: 1.5,
        opacity: (0.35 + 0.65 * Math.min(1, rec.hours / 4)).toFixed(2),
      }, svg);
      rr.style.setProperty("--d", `${((x0 - L) / (W - L) * 0.9).toFixed(3)}s`);
      const label = `${dayLabel(rec.start)}, ${rec.start.slice(11, 16)}–${rec.end.slice(11, 16)}: ${fmt(rec.hours, 1)} h of radar, ${rec.gw === "gw-1" ? "Gateway 1" : "Gateway 2"}`;
      hover(rr, label, () => rr.classList.add("is-on"), () => rr.classList.remove("is-on"));
    });
    reveal(el);
  }

  function codeChart(el, parts) {
    const ORDER = ["hub_backend", "hub_web", "hub_tests", "fw_gateway", "fw_radar", "fw_speaker", "fw_light", "fw_common"];
    const TONE = {
      hub_backend: "var(--radar-a)", hub_web: "color-mix(in srgb, var(--radar-a) 50%, var(--radar-b))", hub_tests: "var(--radar-b)",
      fw_gateway: "var(--warm-a)", fw_radar: "var(--warm-b)", fw_speaker: "var(--voice-a)", fw_light: "var(--lamp-a)",
      fw_common: "color-mix(in srgb, var(--warm-a) 45%, transparent)",
    };
    const tone = (key) => TONE[key] || "color-mix(in srgb, var(--graphite) 45%, transparent)";
    const rank = (k) => (ORDER.includes(k) ? ORDER.indexOf(k) : 99);
    const sorted = parts.slice().sort((x, y) => rank(x.key) - rank(y.key) || y.lines - x.lines);
    const bar = html("div", "bar", el);
    const legend = html("ul", "legend", el);
    const total = parts.reduce((s, p) => s + p.lines, 0);
    sorted.forEach((p) => {
      const bg = tone(p.key);
      const seg = html("i", "seg", bar);
      seg.style.flexGrow = p.lines;
      seg.style.background = bg;
      const li = html("li", "", legend);
      const dot = html("i", "", li); dot.style.background = bg;
      html("span", "", li, p.label);
      html("b", "", li, fmt(p.lines));
      const on = () => { el.classList.add("is-pointing"); seg.classList.add("is-on"); li.classList.add("is-on"); };
      const off = () => { el.classList.remove("is-pointing"); seg.classList.remove("is-on"); li.classList.remove("is-on"); };
      const label = `${p.label}: ${fmt(p.lines)} lines, ${fmt(p.lines / total * 100, 1)}%`;
      hover(seg, label, on, off);
      li.addEventListener("pointerenter", on);
      li.addEventListener("pointerleave", off);
    });
    reveal(el);
  }

  function commitsChart(el, byDay, git) {
    const days = [];
    for (let t = Date.parse(git.first_day + "T12:00:00Z"); t <= Date.parse(git.last_day + "T12:00:00Z"); t += 864e5) {
      days.push(new Date(t).toISOString().slice(0, 10));
    }
    const W = 680, H = 132, B = 22, gap = 2;
    const bw = (W - gap * (days.length - 1)) / days.length;
    const max = Math.max(...Object.values(byDay));
    const svg = node("svg", { viewBox: `0 0 ${W} ${H}` }, el);
    const defs = node("defs", {}, svg);
    const g = node("linearGradient", { id: "commitInk", x1: 0, y1: 1, x2: 0, y2: 0 }, defs);
    [[0, "--warm-a"], [0.6, "--warm-b"], [1, "--warm-c"]].forEach(([o, v]) => { const st = node("stop", { offset: o }, g); st.style.stopColor = `var(${v})`; });
    node("line", { x1: 0, x2: W, y1: H - B + 0.5, y2: H - B + 0.5, stroke: "var(--hairline)" }, svg);
    days.forEach((iso, i) => {
      const n = byDay[iso] || 0;
      const x = i * (bw + gap);
      if (iso.endsWith("-01") || i === 0) node("text", { x, y: H - 6 }, svg, dayLabel(iso));
      if (!n) return;
      const h = Math.max(2, n / max * (H - B - 6));
      const rr = node("rect", { class: "day grow", x: x.toFixed(2), y: (H - B - h).toFixed(2), width: bw.toFixed(2), height: h.toFixed(2), rx: Math.min(2, bw / 2) }, svg);
      rr.style.setProperty("--d", `${(i / days.length * 0.8).toFixed(3)}s`);
      hover(rr, `${dayLabel(iso)}: ${n} commit${n === 1 ? "" : "s"}`, () => rr.classList.add("is-on"), () => rr.classList.remove("is-on"));
    });
    reveal(el);
  }

  function issuesChart(el, sev) {
    const max = Math.max(...Object.values(sev).map((v) => v.found));
    const C = { fixed: "var(--link-a)", open: "var(--lamp-b)", design: "var(--graphite)" };
    Object.entries(sev).forEach(([k, v], i) => {
      const row = html("div", "row", el);
      html("span", "", row, k);
      const track = html("div", "track", row);
      track.style.width = `${v.found / max * 100}%`;
      track.style.setProperty("--d", `${i * 0.08}s`);
      [["fixed", v.fixed_reviewed, "fixed and reviewed again"], ["open", v.open, "open"], ["design", v.by_design, "kept as designed"]].forEach(([key, n, words]) => {
        if (!n) return;
        const seg = html("i", "", track);
        seg.style.flexGrow = n;
        seg.style.background = C[key];
        hover(seg, `${k}: ${n} ${words}`);
      });
      const end = html("span", "", row);
      html("b", "", end, `${v.fixed_reviewed}`);
      end.append(` of ${v.found}`);
    });
    const key = html("div", "key", el);
    [["fixed", "Fixed and reviewed again"], ["open", "Open"], ["design", "Kept as designed"]].forEach(([k, words]) => {
      const s = html("span", "", key, words); s.style.setProperty("--c", C[k]);
    });
    html("div", "key", el, "P0 is the highest priority: could affect an alert, stop the Hub or harm a device.");
    reveal(el);
  }

  /* ---------- tables marked data-bars: a thin bar under each number, against the others in its column ---------- */
  $$("table[data-bars]").forEach((tb) => {
    const rows = $$("tbody tr", tb).filter((tr) => !tr.querySelector("strong"));   // a total row would dwarf the rest
    tb.dataset.bars.split(",").map(Number).forEach((ci) => {
      const cells = rows.map((tr) => tr.children[ci]).filter(Boolean);
      const vals = cells.map((td) => (td.textContent.match(/\d[\d,]*(\.\d+)?/g) || []).map((x) => parseFloat(x.replace(/,/g, ""))).reduce((a, b) => a + b, 0));
      const max = Math.max(...vals);
      if (!max) return;
      cells.forEach((td, i) => {
        const b = html("i", "tbar", td);
        b.setAttribute("aria-hidden", "true");
        b.style.setProperty("--w", (vals[i] / max).toFixed(4));
        b.style.setProperty("--d", `${(i * 0.05).toFixed(2)}s`);
      });
    });
    reveal(tb);
  });

  /* ---------- hard problems: scroll down, the panels move across ---------- */
  const hs = $("[data-hscroll]");
  if (hs) hscroll(hs);

  function hscroll(sec) {
    const pin = $(".problems__pin", sec), track = $(".problems__track", sec), bar = $(".problems__progress", sec);
    const wide = window.matchMedia("(min-width: 821px)");
    let live = false, dist = 0, queued = false;
    const update = () => {
      queued = false;
      if (!live) return;
      const top = sec.getBoundingClientRect().top - (parseFloat(getComputedStyle(pin).top) || 0);
      const p = dist ? clamp(-top / dist, 0, 1) : 0;
      track.style.transform = `translate3d(${(-p * dist).toFixed(1)}px,0,0)`;
      bar.style.setProperty("--p", p.toFixed(4));
    };
    const setup = () => {
      live = wide.matches && !reduce;
      sec.classList.toggle("is-live", live);
      if (!live) { sec.style.height = ""; track.style.transform = ""; return; }
      dist = Math.max(0, track.scrollWidth - pin.clientWidth);
      sec.style.height = `${pin.offsetHeight + dist}px`;
      update();
    };
    setup();
    resizers.push(setup);
    wide.addEventListener && wide.addEventListener("change", setup);
    window.addEventListener("scroll", () => { if (!queued) { queued = true; requestAnimationFrame(update); } }, { passive: true });
  }

  /* ---------- hard problems: the evidence ---------- */
  const proof = $("[data-proof]");
  if (proof) {
    json(proof.dataset.proof).then((a) => {
      const v = (k) => $(`[data-viz="${k}"]`, proof);
      if (v("disconnects")) disconnectsViz(v("disconnects"), a.disconnects);
      if (v("ota")) otaViz(v("ota"), a.ota);
    }).catch(() => {});
    const gaps = $('[data-viz="gaps"]', proof);
    if (gaps) gapsViz(gaps);
    const intent = $('[data-viz="intent"]', proof);
    if (intent) intentViz(intent);
  }

  function disconnectsViz(el, dc) {
    const W = 600, H = 132, L = 0, R = 0, base = 92;
    const min = (hhmm) => { const [h, m, s = 0] = hhmm.split(":").map(Number); return h * 60 + m + s / 60; };
    const X = (m) => L + (m - 13 * 60) / (9 * 60) * (W - L - R);
    const svg = node("svg", { viewBox: `0 0 ${W} ${H}` }, el);
    node("rect", { class: "window", x: X(13 * 60), y: 24, width: X(20 * 60 + 55) - X(13 * 60), height: base - 24, rx: 8 }, svg);
    node("rect", { class: "window window--after", x: X(21 * 60), y: 24, width: X(22 * 60) - X(21 * 60), height: base - 24, rx: 8 }, svg);
    node("text", { x: X(13 * 60), y: 13, class: "label-strong" }, svg, `Firmware 0.3.18: ${dc.times.length} dropped links`);
    node("text", { x: X(22 * 60), y: 13, class: "label-good", "text-anchor": "end" }, svg, "0.3.20: none");
    node("line", { class: "base", x1: 0, x2: W, y1: base + 0.5, y2: base + 0.5 }, svg);
    for (const h of (el.clientWidth < 480 ? [13, 16, 19, 22] : [13, 15, 17, 19, 21, 22])) {
      node("text", { x: X(h * 60), y: H - 12, "text-anchor": h === 13 ? "start" : h === 22 ? "end" : "middle" }, svg, `${h}:00`);
    }
    dc.times.forEach((t, i) => {
      const x = X(min(t));
      const ln = node("line", { class: "tickmark", x1: x, x2: x, y1: 34, y2: base - 8 }, svg);
      ln.style.setProperty("--d", `${(i * 0.04).toFixed(2)}s`);
      const hit = node("rect", { x: x - 4, y: 24, width: 8, height: base - 24, fill: "transparent" }, svg);
      hover(hit, `Link dropped at ${t}`, () => ln.classList.add("is-on"), () => ln.classList.remove("is-on"));
    });
    reveal(el);
  }

  function gapsViz(el) {
    const steps = el.dataset.steps.split(",").map(Number);
    const NAMES = ["At first", "Wi-Fi power saving off", "Buffering speaker build"];
    const max = Math.max(...steps, 1);
    const box = html("div", "gaps", el);
    steps.forEach((n, i) => {
      const row = html("div", "gaps__row" + (n === 0 ? " gaps__row--zero" : ""), box);
      html("span", "", row, NAMES[i] || "");
      const bar = html("div", "gaps__bar", row);
      const f = html("i", "", bar);
      f.style.setProperty("--w", `${Math.max(n / max * 100, n ? 1 : 0)}%`);
      f.style.setProperty("--d", `${i * 0.25}s`);
      html("b", "", row, fmt(n));
    });
    reveal(el);
  }

  function otaViz(el, ota) {
    const mmss = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
    const total = ota.stages.reduce((s, st) => s + st.s, 0);
    const head = html("div", "ota__clock", el);
    html("span", "", head, `Gateway update ${ota.from} to ${ota.to}, November 27`);
    const clockB = html("b", "", head, mmss(Math.round(total)));
    const bar = html("div", "ota__bar", el);
    const legend = html("div", "ota__legend", el);
    const COLORS = ["rgba(255,255,255,.45)", "var(--link-a)", "var(--link-b)", "#fff"];
    const segs = ota.stages.map((st, i) => {
      const seg = html("div", "ota__seg", bar);
      seg.style.flexGrow = st.s;
      const fillEl = html("i", "", seg);
      fillEl.style.setProperty("--c", COLORS[i]);
      fillEl.style.setProperty("--p", "1");
      const lab = html("span", "", legend);
      html("b", "", lab, st.s < 2 ? "1 s" : `${Math.round(st.s)} s`);
      lab.append(st.name + (i === 1 ? ", Wi-Fi up" : ""));
      hover(seg, `${st.name}: ${st.s.toFixed(1)} s`);
      return { seg, fillEl, lab, s: st.s };
    });
    const replay = html("button", "ota__replay", el, "Play again");
    replay.type = "button";
    replay.style.marginTop = "14px";
    if (reduce) { replay.hidden = true; return; }
    let run = 0;
    const play = () => {
      const D = 9000, t0 = performance.now(), id = ++run;      // pressing again restarts; never two at once
      const step = (ts) => {
        if (id !== run) return;
        const k = clamp((ts - t0) / D, 0, 1);
        const sec = k * total;
        let acc = 0;
        segs.forEach((g) => {
          const p = clamp((sec - acc) / g.s, 0, 1);
          g.fillEl.style.setProperty("--p", p.toFixed(4));
          g.lab.classList.toggle("is-on", sec >= acc && sec < acc + g.s);
          acc += g.s;
        });
        clockB.textContent = mmss(k < 1 ? sec : Math.round(total));
        if (k < 1) requestAnimationFrame(step);
        else segs.forEach((g) => g.lab.classList.remove("is-on"));
      };
      requestAnimationFrame(step);
    };
    segs.forEach((g) => g.fillEl.style.setProperty("--p", "0"));
    clockB.textContent = "0:00";
    once(el, play, 0.5);
    replay.addEventListener("click", play);
  }

  function intentViz(el) {
    const n = +el.dataset.phrases, ok = +el.dataset.correct, danger = +el.dataset.danger;
    const grid = html("div", "dots", el);
    for (let i = 0; i < n; i++) {
      const d = html("i", i < ok ? "" : "other", grid);
      d.style.setProperty("--d", `${(i / n * 0.7).toFixed(3)}s`);
    }
    const key = html("div", "dots__key", el);
    const item = (cls, text) => { const s = html("span", "", key); html("i", cls, s); s.append(text); };
    item("", `Read as labelled: ${ok}`);
    item("other", `Read another way: ${n - ok}`);
    item("danger", `Calls for help read as “I’m fine”: ${danger}`);
    reveal(el);
  }
})();
