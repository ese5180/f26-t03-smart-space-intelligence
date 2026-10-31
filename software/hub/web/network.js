// The whole system as a line map. Planned stations stay dashed until there is hardware behind them.
const INK = {data: '#3f7bff', light: '#ffc20e', curtain: '#22b14c', sense: '#e5282f', health: '#cdd4ea'};

const STATIONS = {
  radar: {x: 100, y: 320, name: 'Radar', sub: 'IWRL6432BOOST', below: true},
  xiao: {x: 340, y: 320, name: 'XIAO', sub: 'Radar node', below: true},
  gateway: {x: 620, y: 320, name: 'Gateway', sub: 'nRF7002 DK', big: true, below: true, drop: 44},
  hub: {x: 880, y: 320, name: 'Hub', sub: 'This computer', big: true, below: true},
  memfault: {x: 880, y: 130, name: 'Memfault', sub: 'Device health'},
  bed: {x: 100, y: 130, name: 'Bed node', sub: 'Planned'},
  bathroom: {x: 260, y: 130, name: 'Bathroom node', sub: 'Planned'},
  entry: {x: 420, y: 130, name: 'Entry node', sub: 'Planned'},
  light: {x: 340, y: 540, name: 'Light node', sub: 'Four LED sections', below: true},
  curtain: {x: 880, y: 540, name: 'Curtain node', sub: 'Planned', below: true},
};

const LINES = [
  {id: 'sense', ink: INK.sense, d: 'M100 130 H430 L620 320'},
  {id: 'health', ink: INK.health, d: 'M620 320 L810 130 H880'},
  {id: 'light', ink: INK.light, d: 'M620 320 L400 540 H340'},
  {id: 'curtain', ink: INK.curtain, d: 'M620 320 L840 540 H880'},
  {id: 'data', ink: INK.data, d: 'M100 320 H880'},
];

const SVG = 'http://www.w3.org/2000/svg';

function node(tag, attributes = {}, parent = null) {
  const element = document.createElementNS(SVG, tag);
  for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, value);
  parent?.append(element);
  return element;
}

export class NetworkMap {
  constructor(host, onSelect) {
    this.svg = node('svg', {viewBox: '0 0 980 640', role: 'img', 'aria-label': 'Network line map'}, host);
    this.lines = LINES.map((line) => ({...line, path: node('path', {d: line.d, stroke: line.ink, class: 'line'}, this.svg)}));
    this.rings = {};
    for (const [id, station] of Object.entries(STATIONS)) {
      const group = node('g', {class: 'station', tabindex: 0, role: 'button', 'aria-label': `${station.name}, ${station.sub}`}, this.svg);
      group.addEventListener('click', () => onSelect(id));
      group.addEventListener('keydown', (event) => {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          onSelect(id);
        }
      });
      this.rings[id] = node('circle', {cx: station.x, cy: station.y, r: station.big ? 17 : 12, fill: '#f6f3ea', stroke: '#0b1434', 'stroke-width': 6}, group);
      const [dy, line] = station.below ? [40 + (station.drop ?? 0), 22] : [-32, -22];
      const name = node('text', {x: station.x, y: station.y + dy + (station.below ? 0 : line), 'text-anchor': 'middle', class: 'name'}, group);
      name.textContent = station.name;
      const sub = node('text', {x: station.x, y: station.y + dy + (station.below ? line : 0), 'text-anchor': 'middle', class: 'sub'}, group);
      sub.textContent = station.sub;
    }
  }

  update(states, selected) {
    for (const line of this.lines) line.path.setAttribute('class', `line ${states[line.id] ?? 'planned'}`);
    for (const [id, ring] of Object.entries(this.rings)) ring.setAttribute('stroke', id === selected ? '#ffc20e' : '#0b1434');
  }
}
