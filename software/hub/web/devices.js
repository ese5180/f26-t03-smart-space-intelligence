// The system as wooden beads on a string, from the radar to this computer. A small bead runs along it as updates arrive.
const BEADS = [['radar', 'Radar', 'radar'], ['radio', 'Radio board', 'radio'], ['gateway', 'Gateway', 'gateway'], ['hub', 'This computer', 'computer']];
// What hangs off the string: the light node and, from 11/21, the speaker node, both from the gateway by Bluetooth (the
// computer is not connected to the speaker). The fourth item is the column it sits under, the fifth the column of what
// it hangs from when that is another.
export const BRANCH = [['light', 'Light node', 'light', 3], ['speaker', 'Speaker', 'voice', 4, 3]];
const RUN_MS = 1500;
const RUN_LIMIT = 8;

export function icon(name) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('class', 'icon');
  svg.setAttribute('aria-hidden', 'true');
  const use = document.createElementNS('http://www.w3.org/2000/svg', 'use');
  use.setAttribute('href', `#i-${name}`);
  svg.append(use);
  return svg;
}

export class DeviceString {
  constructor(host, onSelect, beads = BEADS) {
    this.host = host;
    this.items = new Map();
    this.runs = document.createElement('li');
    this.runs.className = 'runs';
    this.runs.setAttribute('aria-hidden', 'true');
    host.append(this.runs);
    for (const [id, name, glyph, column, from] of beads) {
      const item = document.createElement('li');
      if (column) item.dataset.col = column;
      if (from) item.dataset.from = from;
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'bead';
      const token = document.createElement('i');
      token.className = 'token';
      token.append(icon(glyph));
      const word = document.createElement('span');
      const title = Object.assign(document.createElement('b'), {textContent: name});
      button.append(token, title, word);
      button.addEventListener('click', () => onSelect(id));
      item.append(button);
      host.append(item);
      this.items.set(id, {button, word, title, name});
    }
  }

  run() {
    if (matchMedia('(prefers-reduced-motion: reduce)').matches || this.runs.childElementCount >= RUN_LIMIT) return;
    const runner = document.createElement('i');
    this.runs.append(runner);
    runner.animate([{left: '12.5%'}, {left: '87.5%'}], {duration: RUN_MS}).onfinish = () => runner.remove();
  }

  update(states, selected) {
    for (const [id, {button, word, title, name}] of this.items) {
      const state = states[id] ?? {tone: 'down', word: 'Not sure'};
      button.dataset.state = state.tone;
      button.setAttribute('aria-pressed', String(id === selected));
      word.textContent = state.word;
      title.textContent = state.name ?? name;   // the board's own name, once it has said which it is
    }
  }
}
