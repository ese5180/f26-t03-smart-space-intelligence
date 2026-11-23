// How the room was used, from daily totals: where, when, and how well the link held.
import {bounds} from './geometry.js';

const $ = (id) => document.getElementById(id);
const SVG_NS = 'http://www.w3.org/2000/svg';
const PADDING = 24;
const BAR_HEIGHT = 90;
const BAR_WIDTH = 20;
const ROW_HEIGHT = 20;
const LABEL_WIDTH = 44;
const element = (tag, props = {}) => Object.assign(document.createElement(tag), props);

const spoken = (seconds) => {
  if (seconds < 60) return `${Math.round(seconds)} s`;
  const minutes = Math.round(seconds / 60);
  return minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
};

function heatColor(share) {
  // Oat through mustard to clay: one warm ramp, with the amount also shown by opacity.
  const [from, to] = share < .5 ? [[250, 227, 172], [230, 173, 52]] : [[230, 173, 52], [178, 78, 42]];
  const t = share < .5 ? share * 2 : (share - .5) * 2;
  const mix = from.map((value, index) => Math.round(value + (to[index] - value) * t));
  return `rgba(${mix.join(',')},${.35 + share * .6})`;
}

function drawHeat(canvas, report, outline, zones) {
  const ratio = devicePixelRatio || 1;
  const width = canvas.clientWidth;
  const height = canvas.clientHeight;
  canvas.width = width * ratio;
  canvas.height = height * ratio;
  const ctx = canvas.getContext('2d');
  if (!ctx) return;   // no 2D graphics here: the report's words still show (Codex's review of fac9b7a)
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  const box = bounds(outline);
  const scale = Math.min((width - 2 * PADDING) / (box.x1 - box.x0), (height - 2 * PADDING) / (box.y1 - box.y0));
  const px = (x) => (width - (box.x1 - box.x0) * scale) / 2 + (x - box.x0) * scale;
  const py = (y) => (height + (box.y1 - box.y0) * scale) / 2 - (y - box.y0) * scale;
  ctx.beginPath();
  outline.forEach(([x, y], index) => ctx[index ? 'lineTo' : 'moveTo'](px(x), py(y)));
  ctx.closePath();
  ctx.fillStyle = '#fbeed8';
  ctx.fill();
  ctx.save();
  ctx.clip();
  const cells = Object.entries(report.cells);
  const most = Math.max(1, ...cells.map(([, seconds]) => seconds));
  for (const [key, seconds] of cells) {
    const [cx, cy] = key.split(',').map(Number);
    const size = report.cell_m * scale;
    ctx.fillStyle = heatColor(Math.sqrt(seconds / most));
    ctx.fillRect(px(cx * report.cell_m), py((cy + 1) * report.cell_m), size + .5, size + .5);
  }
  ctx.restore();
  ctx.strokeStyle = '#3f2a1d';
  ctx.lineWidth = 3;
  ctx.stroke();
  ctx.font = '15px Candara, "Trebuchet MS", "Segoe UI", sans-serif';
  ctx.lineWidth = 1.5;
  for (const zone of zones) {
    ctx.strokeStyle = 'rgba(63, 42, 29, .55)';
    ctx.strokeRect(px(zone.x0), py(zone.y1), (zone.x1 - zone.x0) * scale, (zone.y1 - zone.y0) * scale);
    ctx.fillStyle = '#3f2a1d';
    ctx.fillText(zone.name, px(zone.x0) + 5, py(zone.y1) + 16);
  }
}

function drawHours(host, hours) {
  const svg = document.createElementNS(SVG_NS, 'svg');
  svg.setAttribute('viewBox', `0 0 ${24 * BAR_WIDTH} ${BAR_HEIGHT}`);
  svg.setAttribute('role', 'img');
  svg.setAttribute('aria-label', 'Minutes the room was in use in each hour');
  hours.forEach((seconds, hour) => {
    const height = seconds ? Math.max(3, seconds / 3600 * BAR_HEIGHT) : 0;
    const bar = document.createElementNS(SVG_NS, 'rect');
    bar.setAttribute('x', hour * BAR_WIDTH + 2);
    bar.setAttribute('y', BAR_HEIGHT - height);
    bar.setAttribute('width', BAR_WIDTH - 4);
    bar.setAttribute('height', height);
    bar.setAttribute('rx', 3);
    const title = document.createElementNS(SVG_NS, 'title');
    title.textContent = `${String(hour).padStart(2, '0')}:00, ${spoken(seconds)}`;
    bar.append(title);
    svg.append(bar);
  });
  const caption = element('figcaption');
  caption.append(...['00:00', '06:00', '12:00', '18:00', '24:00'].map((text) => element('span', {textContent: text})));
  host.replaceChildren(svg, caption);
}

// A week at a glance. A day nobody was watching is left blank and says so, because it is not an empty day.
function drawWeek(host, week) {
  const svg = document.createElementNS(SVG_NS, 'svg');
  svg.setAttribute('viewBox', `0 0 ${LABEL_WIDTH + 24 * BAR_WIDTH} ${7 * ROW_HEIGHT}`);
  svg.setAttribute('role', 'img');
  svg.setAttribute('aria-label', 'How much of each hour the room was in use, for the last seven days');
  week.forEach(({day, hours, watched}, row) => {
    const name = new Date(`${day}T12:00`).toLocaleDateString('en-GB', {weekday: 'short'});
    const label = document.createElementNS(SVG_NS, 'text');
    label.setAttribute('x', 0);
    label.setAttribute('y', row * ROW_HEIGHT + 14);
    label.textContent = name;
    if (!watched) label.setAttribute('class', 'unseen');
    svg.append(label);
    if (!watched) return;
    hours.forEach((seconds, hour) => {
      const cell = document.createElementNS(SVG_NS, 'rect');
      cell.setAttribute('x', LABEL_WIDTH + hour * BAR_WIDTH + 1);
      cell.setAttribute('y', row * ROW_HEIGHT + 1);
      cell.setAttribute('width', BAR_WIDTH - 2);
      cell.setAttribute('height', ROW_HEIGHT - 2);
      cell.setAttribute('rx', 3);
      cell.setAttribute('class', seconds ? 'used' : 'idle');
      if (seconds) cell.setAttribute('fill-opacity', (.25 + .75 * Math.min(1, seconds / 3600)).toFixed(2));
      const title = document.createElementNS(SVG_NS, 'title');
      title.textContent = `${name} ${String(hour).padStart(2, '0')}:00, ${seconds ? spoken(seconds) : 'nobody seen'}`;
      cell.append(title);
      svg.append(cell);
    });
  });
  const caption = element('figcaption', {textContent: 'Darker means someone was in for more of that hour. A blank row is a day nothing was watching.'});
  host.replaceChildren(svg, caption);
}

const times = (count, one) => (count === 1 ? `${one} once` : `${one} ${count} times`);

// What a family member or a carer would ask about. Only what happened is listed, so a quiet day reads as one.
function dayLines(report) {
  if (!report.frames) return ['Nothing recorded this day.'];
  const lines = [];
  if (report.floor) lines.push(times(report.floor, 'On the floor'));
  if (report.concerns) lines.push(report.concerns === 1 ? '1 thing was worth a look' : `${report.concerns} things were worth a look`);
  if (report.night_trips) lines.push(times(report.night_trips, 'Up in the night'));
  if (report.bathroom_visits) lines.push(report.bathroom_visits === 1 ? '1 bathroom visit' : `${report.bathroom_visits} bathroom visits`);
  if (report.waves) lines.push(report.waves === 1 ? '1 wave' : `${report.waves} waves`);
  const longer = report.empty_long_s ? `, or ${spoken(report.empty_long_s)} waiting half an hour to be sure` : '';
  if (report.empty_s) lines.push(`Looked empty for ${spoken(report.empty_s)}${longer}. Estimate. Air conditioning isn't connected`);
  else if (report.away_s) lines.push(`Looked empty for ${spoken(report.away_s)}. Estimate. Air conditioning isn't connected`);
  if (report.still_s) lines.push(`Someone was in but barely moved for ${spoken(report.still_s)}. A sensor that needs movement could call that empty`);
  return lines.length ? lines : ['A quiet day. Nothing to report.'];
}

export class Activity {
  constructor(getRoom) {
    this.getRoom = getRoom;
    $('activity-day').addEventListener('change', () => this.load($('activity-day').value));
  }

  async load(day) {
    let report;
    try {
      const response = await fetch(`/api/insights${day ? `?day=${day}` : ''}`);
      if (!response.ok) throw new Error('not read');
      report = await response.json();
    } catch {
      return;   // the day shown stays as it was (review C5-13, B-082)
    }
    const picker = $('activity-day');
    picker.replaceChildren(...[...new Set([...report.days, report.day])].sort().reverse().map((value) => new Option(value, value)));
    picker.value = report.day;
    this.render(report);
  }

  render(report) {
    const {outline, zones} = this.getRoom();
    drawHeat($('heat'), report, outline, zones);
    drawHours($('hours'), report.hours);
    const week = report.week ?? [];
    $('week-title').hidden = $('week').hidden = !week.length;
    if (week.length) drawWeek($('week'), week);
    const areas = Object.entries(report.areas).sort((a, b) => b[1] - a[1]);
    $('area-times').replaceChildren(...(areas.length ? areas.map(([name, seconds]) => {
      const row = element('li');
      row.append(element('span', {textContent: name}), element('b', {textContent: spoken(seconds)}));
      return row;
    }) : [element('li', {className: 'empty', textContent: 'Nothing yet.'})]));
    // what each gateway's radar should have sent, summed (B-109); days written before it, as they were
    const expected = report.due_frames || report.watched_s * report.expected_fps;
    const held = expected ? Math.min(100, report.frames / expected * 100) : 0;
    $('link-health').textContent = report.frames
      ? `${spoken(report.watched_s)} watched, ${report.frames.toLocaleString('en-GB')} radar updates, ${held.toFixed(1)}% of what was due. ${report.reconnects} lost connections, ${report.restarts} restarts.`
      : 'Nothing recorded this day.';
    $('activity-used').textContent = report.occupied_s ? `In use for ${spoken(report.occupied_s)}` : '';
    const lines = dayLines(report);
    $('day-lines').replaceChildren(...lines.map((line) => element('li', {textContent: line})));
  }
}
