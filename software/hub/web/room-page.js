// The Room page: the side panel around the room editor, and how much of the room the radar can see.
import {ITEMS, SAMPLE_ROOM, SHAPES} from './catalog.js';
import {bounds, inside, radarView, signedArea} from './geometry.js';
import {ask} from './guard.js';
import {RoomEditor} from './room-editor.js';

const API = '/api/rooms/default/shape';
const SAMPLE_STEP_M = .1;
const PARTLY_SEEN = .95;

const $ = (id) => document.getElementById(id);
const element = (tag, props = {}) => Object.assign(document.createElement(tag), props);
const round = (value) => Number(value.toFixed(2));

export function seenShare(box, view) {
  let seen = 0;
  let all = 0;
  for (let x = box.x0 + SAMPLE_STEP_M / 2; x < box.x1; x += SAMPLE_STEP_M) {
    for (let y = box.y0 + SAMPLE_STEP_M / 2; y < box.y1; y += SAMPLE_STEP_M) {
      all += 1;
      if (inside([x, y], view)) seen += 1;
    }
  }
  return all ? seen / all : 0;
}

function floorShare(outline, view) {
  const box = bounds(outline);
  let seen = 0;
  let all = 0;
  for (let x = box.x0 + SAMPLE_STEP_M / 2; x < box.x1; x += SAMPLE_STEP_M) {
    for (let y = box.y0 + SAMPLE_STEP_M / 2; y < box.y1; y += SAMPLE_STEP_M) {
      if (!inside([x, y], outline)) continue;
      all += 1;
      if (inside([x, y], view)) seen += 1;
    }
  }
  return all ? seen / all : 0;
}

export class RoomPage {
  constructor(stage, canvas, areas, measureStrip) {
    this.stage = stage;
    this.areas = areas;            // the areas now in use, for the coverage list
    this.measureStrip = measureStrip;
    this.custom = null;
    this.editor = new RoomEditor(stage, canvas, () => this.render());
    this.build();
  }

  build() {
    $('room-shapes').replaceChildren(...Object.entries(SHAPES).map(([key, shape]) => {
      const button = element('button', {type: 'button', className: 'button', textContent: shape.name});
      button.addEventListener('click', () => this.useShape(key));
      return button;
    }));
    $('room-item').replaceChildren(...Object.entries(ITEMS).map(([type, item]) => new Option(item.name, type)));
    $('room-add-item').addEventListener('click', () => this.editor.addItem($('room-item').value));
    $('room-add-door').addEventListener('click', () => this.editor.addOpening('door'));
    $('room-add-window').addEventListener('click', () => this.editor.addOpening('window'));
    $('room-add-strip').addEventListener('click', () => this.editor.addLight());
    $('room-undo').addEventListener('click', () => this.editor.undo());
    $('room-redo').addEventListener('click', () => this.editor.redo());
    $('room-save').addEventListener('click', () => this.save());
    $('room-discard').addEventListener('click', () => this.discard());
    $('room-sample').addEventListener('click', () => this.useSample());
    $('room-previous').addEventListener('click', () => this.bringBack());
    for (const key of ['range', 'fov', 'height']) {
      $(`radar-${key}`).addEventListener('change', (event) => {
        const value = Number(event.target.value);
        if (value > 0) this.editor.setRadar({[key]: value});
      });
    }
    addEventListener('keydown', (event) => this.key(event));
  }

  key(event) {
    if (!this.editor.open || event.target.matches('input, select')) return;
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'z') {
      event.preventDefault();
      if (event.shiftKey) this.editor.redo();
      else this.editor.undo();
    } else if (event.key === 'Delete' || event.key === 'Backspace') {
      this.editor.removeSelected();
    } else if (event.key.toLowerCase() === 'r') {
      this.editor.turnSelected(45);
    }
  }

  useShape(key) {
    const outline = SHAPES[key].outline;
    const [a, b] = [outline[0], outline[1]];
    this.editor.useShape(outline, {x: (a[0] + b[0]) / 2, y: (a[1] + b[1]) / 2, heading: 0});
  }

  // The sample room, with the radar at the height entered in Settings
  sample() {
    return this.height == null ? SAMPLE_ROOM : {...SAMPLE_ROOM, radar: {...SAMPLE_ROOM.radar, height: this.height}};
  }

  // The saved room on the live view, the radar at the height entered in Settings, the sample room's too
  showSaved() {
    this.stage.setShape(this.custom);
    if (this.height != null && this.stage.radar.height !== this.height) this.stage.setRadar({...this.stage.radar, height: this.height});
  }

  // Whether the room could be read: true, false (the room shown stays, drafts and all, it says so, and app.js opens
  // the page again once the Hub answers), or null for a read made stale by a later one or by leaving the page, which
  // says nothing either way (Codex's review P2C: a stale failure had the page taken for not read). Only the last read
  // asked for is taken.
  async open() {
    const asked = this.reads = (this.reads ?? 0) + 1;
    const numbered = this.numberRead?.();   // numbered with the app's own reads of the room, to tell the newest by
    // asked before a save here was sent, the room saved is the newer: this read, answered or failed, changes nothing
    // (Codex's review P2I: an older read failing after a save put 'not read' over 'Saved.')
    const older = () => numbered != null && this.savedAs != null && numbered < this.savedAs;
    let answer;
    try {
      const response = await fetch(API);
      // a refusal's error is no room: taken for none, the sample room stood in for the one saved (Codex's review
      // P2B, B-082)
      if (!response.ok) throw new Error('not read');
      answer = await response.json();
    } catch {
      if (asked !== this.reads) return null;
      if (older()) return this.holding();
      this.note = 'The room could not be read from S²I Hub. Try again in a moment.';
      this.render();
      return false;   // opened again once the Hub answers (review C5-13, B-082)
    }
    // read again since (the room saved twice, or the page opened again), or the page left: that read is the newer,
    // and this older answer, come after it, put the old room back (Codex's review P2B, B-132)
    if (asked !== this.reads) return null;
    const {shape, radar} = answer;
    // a read asked before a save here, come after it, put the room from before back in the editor, its draft taken
    // for saved (Codex's review P2H, B-132)
    if (older()) return this.holding();
    // the room as saved, told to the app, which shows it on leaving. Refused there, the app's own read, asked after
    // this one, was answered first: the page takes the room that read confirmed, not this older one, nor nothing
    // (Codex's review P2I: Room opened first thing, its editor was left empty)
    if (this.confirmed?.(shape, radar, numbered) === false) {
      const latest = this.latest?.();
      if (latest) this.take(latest.shape, latest.radar, latest.previous ?? answer.previous);
      return this.holding();
    }
    this.take(shape, radar, answer.previous);
    return true;
  }

  // The page as it is, shown: what it holds is the newer
  holding() {
    this.editor.show();
    this.render();
    return true;
  }

  // A room as saved, taken: in the editor unless a draft is there, which stays over it
  take(shape, radar, previous) {
    this.custom = shape;
    this.previous = Boolean(previous);
    this.height = radar?.height ?? null;
    const room = shape ?? this.sample();
    if (this.editor.shape && this.editor.matches(room)) {
      // the room in the editor already: taken as saved, its undo and redo kept. Loaded again, the read the save's own
      // notice brought cleared the redo the save had kept (Codex's review P2N, B-132)
      this.editor.markSaved(room);
      this.showSaved();
    } else if (!this.editor.shape || !this.editor.dirty) {
      this.editor.load(room);
      // and under the editor, the room taken: the app's read, refused for this one, sets nothing, and the room
      // under it stayed the sample room (Codex's review P2J, B-132)
      this.showSaved();
    } else {
      if (this.height != null && this.editor.shape.radar.height === this.draftHeight && this.height !== this.draftHeight) {
        // A draft kept from before takes the height entered in Settings since, unless its own height was changed here
        this.editor.setRadar({height: this.height});
      }
      this.editor.markSaved(room);   // its changes are from the room taken, as saved now
      this.stage.setShape(this.editor.shape);
    }
    this.draftHeight = this.height;
    this.editor.show();
    this.note = shape ? 'Saved.' : 'This is the sample room. Change anything to make it yours.';
    this.render();
  }

  // Leaving with unsaved changes shows the saved room, and the draft waits here.
  close() {
    // what is still being read is for the page left: come after, it showed the draft and its editor on Home (Codex's
    // review P2C, B-132)
    this.reads = (this.reads ?? 0) + 1;
    this.editor.hide();
    // The stage is the app's to set again: the room saved as it last knew it, of either's reads (Codex's reviews P2D
    // to P2F: by this page's own, the room from an earlier visit was put over a newer one Home had read)
  }

  // The room as the Hub says it saved it, told to the app, numbered as it was sent: a read asked before cannot undo
  // it, and a room read since, newer, is not undone by it. Numbered when it was answered, a save answered late put
  // its room over a newer one saved elsewhere and read since (Codex's review P2K, B-132); kept to this page, Home was
  // shown the room from before when left at once (Codex's review P2G). A drawn room's radar is the one in use from
  // now, its height the one entered; the sample room keeps the height entered, the one confirmed (Codex's P2H).
  // Refused, which is the Hub's room now is read again; taken, it is under the editor if the page is open, and the
  // app shows it if not.
  // Asked before anything here changes: refused, the page, its draft and its undo stay as they are (Codex's review P2L:
  // the editor took the late answer first, and the changes made since were gone).
  savedNow(shape, numbered, previous) {
    if (this.confirmed?.(shape, shape ? shape.radar : undefined, numbered, previous) === false) {
      this.reread?.();
      return false;
    }
    if (numbered != null) this.savedAs = Math.max(this.savedAs ?? 0, numbered);
    if (shape) this.height = this.draftHeight = shape.radar.height;
    return true;
  }

  // The room saved, taken here: in the editor, over what it held when the request was sent; changed since, the changes
  // stay over it, still to save, their undo with them (Codex's review P2L, B-132). Under the editor, if the page is
  // open, what it shows (Codex's review P2J); off the page, the app shows the room on Home.
  tookSaved(shape, previous, sent, edits) {
    this.custom = shape;
    this.previous = previous;
    const saved = shape ?? this.sample();
    // nothing done since it was sent, history included: changed and undone while it was out, the redo was lost
    // (Codex's review P2M)
    if (this.editor.edits === edits && JSON.stringify(this.editor.shape) === sent) this.editor.load(saved);
    else this.editor.markSaved(saved);
    if (!this.editor.open) return;
    if (this.editor.dirty) this.stage.setShape(this.editor.shape);
    else this.showSaved();
  }

  async save() {
    const numbered = this.numberRead?.();   // as it is sent
    const sent = JSON.stringify(this.editor.shape);
    const edits = this.editor.edits;
    try {
      const response = await fetch(API, {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: sent});
      const body = await response.json().catch(() => null);
      if (!response.ok) {
        const detail = body?.detail;
        $('room-status').textContent = Array.isArray(detail) ? detail[0].msg.replace(/^Value error, /, '') : 'That room could not be saved.';
        return;
      }
      if (!this.savedNow(body.shape, numbered, this.previous)) return;
      this.tookSaved(body.shape, this.previous, sent, edits);
      this.note = 'Saved.';
      this.render();
    } catch {
      $('room-status').textContent = 'S²I Hub is not responding. Try again in a moment.';
    }
  }

  discard() {
    this.editor.load(this.custom ?? this.sample());
    this.showSaved();
    this.note = 'Changes undone.';
    this.render();
  }

  // Asks first, and sets the drawn room aside rather than deleting it (sixth review, 11/21: gone at one click)
  async useSample() {
    if (!(await ask({title: 'Go back to the sample room?', ok: 'Use the sample room', keep: 'Keep my room',
      body: 'The room you drew is set aside, and Bring back the room I drew puts it back.'}))) return;
    const numbered = this.numberRead?.();
    const sent = JSON.stringify(this.editor.shape);
    const edits = this.editor.edits;
    const response = await fetch(API, {method: 'DELETE'});
    if (!response.ok) {
      this.note = 'That did not work. Your room is still in use.';
      this.render();
      return;
    }
    if (!this.savedNow(null, numbered, true)) return;
    this.tookSaved(null, true, sent, edits);
    this.note = 'Back to the sample room.';
    this.render();
  }

  async bringBack() {
    const numbered = this.numberRead?.();
    const sent = JSON.stringify(this.editor.shape);
    const edits = this.editor.edits;
    const response = await fetch(`${API}/previous`, {method: 'POST'});
    if (!response.ok) {
      this.note = 'There is no room set aside.';
      this.render();
      return;
    }
    const back = (await response.json()).shape;
    if (!this.savedNow(back, numbered, false)) return;
    this.tookSaved(back, false, sent, edits);
    this.note = 'Your room is back.';
    this.render();
  }

  selectedPanel() {
    const editor = this.editor;
    const picked = editor.selected;
    const box = $('room-selected');
    const button = (text, run, quiet) => {
      const item = element('button', {type: 'button', className: quiet ? 'button quiet' : 'button', textContent: text});
      item.addEventListener('click', run);
      return item;
    };
    const number = (label, value, change) => {
      const field = element('label', {className: 'field', textContent: label});
      const input = element('input', {type: 'number', step: '0.05', min: '0.3', value: round(value)});
      input.addEventListener('change', () => {
        const next = Number(input.value);
        if (next >= .3) change(next);
      });
      field.append(input);
      return field;
    };
    const field = (label, value, {step = .05, min = 0, whole = false}, change) => {
      const box = element('label', {className: 'field', textContent: label});
      const input = element('input', {type: 'number', step: String(step), min: String(min), value: whole ? value : round(value)});
      input.addEventListener('change', () => {
        const next = Number(input.value);
        if (input.value !== '' && next >= min && (!whole || Number.isInteger(next))) change(next);
      });
      box.append(input);
      return box;
    };
    const parts = [element('h2', {textContent: this.title(picked)})];
    if (!picked) parts.push(element('p', {className: 'hint', textContent: 'Click a wall, a corner or a piece of furniture to change it.'}));
    if (picked?.kind === 'wall') {
      const [a, b] = editor.walls[picked.index];
      parts.push(number('Length, m', Math.hypot(b[0] - a[0], b[1] - a[1]), (value) => editor.setWallLength(picked.index, value)),
        element('p', {className: 'hint', textContent: 'Drag it to move it. Double click to add a corner here.'}));
    }
    if (picked?.kind === 'corner') parts.push(button('Remove this corner', () => editor.removeSelected(), true));
    if (picked?.kind === 'item') parts.push(button('Turn', () => editor.turnSelected(45)), button('Remove', () => editor.removeSelected(), true));
    if (picked?.kind === 'opening') {
      parts.push(number('Width, m', editor.shape.openings[picked.index].width, (value) => editor.setOpeningWidth(picked.index, value)),
        button('Remove', () => editor.removeSelected(), true));
    }
    if (picked?.kind === 'light') {
      const strip = editor.shape.lights[picked.index];
      const set = (key) => (value) => editor.setLight(picked.index, {[key]: value});
      parts.push(element('div', {className: 'edges'}),
        element('p', {className: 'hint', textContent: `Its wall is ${editor.wallLength(strip.wall).toFixed(2)} m long. Drag the strip along it, or type where it is.`}),
        button('Find it with the radar', () => this.measureStrip()),
        element('p', {className: 'hint', textContent: editor.dirty ? 'Save the room first, then walk beside the strip.' : 'Walk beside the strip, stopping on the way, and the radar puts it here.'}),
        button('Remove', () => editor.removeSelected(), true));
      parts[1].append(field('Length, m', strip.length, {min: .1}, set('length')), field('From the corner, m', strip.at, {}, set('at')),
        field('Height, m', strip.height, {}, set('height')), field('LEDs', strip.leds, {step: 1, min: 1, whole: true}, set('leds')));
    }
    if (picked?.kind === 'radar') {
      parts.push(element('p', {className: 'hint', textContent: 'Drag it to where it stands. Drag the small dot to turn it.'}));
    }
    box.replaceChildren(...parts);
  }

  title(picked) {
    if (!picked) return 'Selected';
    if (picked.kind === 'item') return ITEMS[this.editor.shape.items[picked.index].type].name;
    if (picked.kind === 'opening') return this.editor.shape.openings[picked.index].type === 'door' ? 'Door' : 'Window';
    if (picked.kind === 'light') return 'Light strip';
    return {wall: 'Wall', corner: 'Corner', radar: 'Radar'}[picked.kind];
  }

  coverage() {
    const {outline, radar} = this.editor.shape;
    const view = radarView(outline, radar);
    $('room-size').textContent = `${Math.abs(signedArea(outline)).toFixed(1)} m² of floor`;
    $('room-coverage').textContent = `The radar can see about ${Math.round(floorShare(outline, view) * 100)}% of the floor.`;
    const missing = this.areas().map((zone) => [zone, seenShare(zone, view)]).filter(([, share]) => share < PARTLY_SEEN);
    $('room-areas').replaceChildren(...missing.map(([zone, share]) => element('li', {textContent: `${zone.name}: only ${Math.round(share * 100)}% in view`})));
  }

  render() {
    const editor = this.editor;
    if (!editor.shape) return;
    this.selectedPanel();
    this.coverage();
    const {range, fov, height} = editor.shape.radar;
    for (const [key, value] of Object.entries({range, fov, height})) {
      const field = $(`radar-${key}`);
      if (document.activeElement !== field) field.value = round(value);
    }
    const dirty = editor.dirty;
    $('room-save').disabled = !dirty || Boolean(editor.problem);
    $('room-discard').hidden = !dirty;
    $('room-undo').disabled = !editor.past.length;
    $('room-redo').disabled = !editor.future.length;
    $('room-sample').hidden = !this.custom;
    $('room-previous').hidden = Boolean(this.custom) || !this.previous;
    $('room-status').textContent = editor.problem || (dirty ? 'You have changes to save.' : this.note ?? '');
    $('room-status').dataset.tone = editor.problem ? 'bad' : '';
  }
}
