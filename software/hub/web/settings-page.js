// Settings save as soon as they change, so there is no Save button to forget.
import {confirmSafety} from './guard.js';
const API = '/api/settings';
const $ = (id) => document.getElementById(id);

const FIELDS = [
  ['set-room-name', 'room_name', 'text'],
  ['set-path-on', 'night_path.enabled', 'check'],
  ['set-path-from', 'night_path.from', 'text'],
  ['set-path-to', 'night_path.to', 'text'],
  ['set-path-bright', 'night_path.brightness', 'number'],
  ['set-path-hold', 'night_path.hold_s', 'number'],
  ['set-wave-on', 'curtain_wave.enabled', 'check'],
  ['set-wave-anywhere', 'curtain_wave.anywhere', 'check'],
  ['set-care-on', 'care.enabled', 'check'],
  ['set-care-check', 'care.check_s', 'minutes'],
  ['set-care-alert', 'care.alert_s', 'minutes'],
  ['set-care-fast-check', 'care.abrupt_check_s', 'number'],
  ['set-care-fast-alert', 'care.abrupt_alert_s', 'number'],
  ['set-rest-on', 'rest.enabled', 'check'],
  ['set-rest-from', 'rest.night_from', 'text'],
  ['set-rest-to', 'rest.night_to', 'text'],
  ['set-rest-sleep', 'rest.sleep_s', 'hours'],
  ['set-rest-sleep-tell', 'rest.sleep_tell_s', 'minutes'],
  ['set-rest-night-tell', 'rest.night_tell_s', 'minutes'],
  ['set-rest-still', 'rest.still_s', 'minutes'],
  ['set-rest-still-tell', 'rest.still_tell_s', 'minutes'],
  ['set-rest-sudden', 'rest.sudden_check_s', 'number'],
  ['set-rest-sudden-tell', 'rest.sudden_tell_s', 'minutes'],
  ['set-rest-sofa', 'rest.sofa_s', 'minutes'],
  ['set-rest-sofa-again', 'rest.sofa_again_s', 'minutes'],
  ['set-rest-learn', 'rest.learn', 'check'],
  ['set-rest-learn-after', 'rest.learn_after', 'number'],
  ['set-rest-sleep-low', 'rest.sleep_low_s', 'hours'],
  ['set-rest-sleep-high', 'rest.sleep_high_s', 'hours'],
  ['set-rest-still-low', 'rest.still_low_s', 'minutes'],
  ['set-rest-still-high', 'rest.still_high_s', 'minutes'],
  ['set-rest-sofa-low', 'rest.sofa_low_s', 'minutes'],
  ['set-rest-sofa-high', 'rest.sofa_high_s', 'minutes'],
  ['set-bathroom-on', 'routines.bathroom_on', 'check'],
  ['set-bathroom-wait', 'routines.bathroom_s', 'minutes'],
  ['set-night-on', 'routines.night_on', 'check'],
  ['set-night-wait', 'routines.night_s', 'minutes'],
  ['set-morning-on', 'routines.morning_on', 'check'],
  ['set-morning-by', 'routines.morning_by', 'text'],
  ['set-away-on', 'routines.away_on', 'check'],
  ['set-away-wait', 'routines.away_s', 'minutes'],
  ['set-keeping-on', 'routines.housekeeping_on', 'check'],
  ['set-keeping-wait', 'routines.housekeeping_s', 'minutes'],
  ['set-dnd-on', 'routines.dnd_on', 'check'],
  ['set-dnd-wait', 'routines.dnd_s', 'hours'],
  ['set-demo', 'demo_timer', 'check'],
  ['set-mismatch-on', 'routines.mismatch_on', 'check'],
  ['set-silent-on', 'routines.silent_on', 'check'],
  ['set-silent-wait', 'routines.silent_s', 'minutes'],
  ['set-left-on', 'routines.left_on', 'check'],
  ['set-left-wait', 'routines.left_s', 'minutes'],
  ['set-ntfy', 'notify.ntfy_url', 'text'],
  ['set-webhook', 'notify.webhook_url', 'text'],
  ['set-practice', 'notify.practice', 'check'],
  ['set-ha-on', 'homeassistant.enabled', 'check'],
  ['set-ha-host', 'homeassistant.host', 'text'],
  ['set-ha-port', 'homeassistant.port', 'number'],
  ['set-ha-user', 'homeassistant.username', 'text'],
  ['set-ha-posture', 'homeassistant.posture', 'check'],
  ['set-paused', 'privacy.paused', 'check'],
  ['set-record', 'privacy.record', 'check'],
  ['set-keep', 'privacy.keep_days', 'number'],
];

// Radar height: kept in metres, shown in the unit it was entered in
const UNITS = {m: {per: 1, digits: 2, step: .01, name: 'm'}, cm: {per: .01, digits: 1, step: .5, name: 'cm'},
  in: {per: .0254, digits: 1, step: .5, name: 'in'}, ft: {per: .3048, digits: 2, step: .05, name: 'ft'}};
const HEIGHT_M = [.3, 4];
const HEIGHT_API = '/api/rooms/default/radar-height';

export function inUnit(metres, unit, round = Math.round) {
  const {per, digits} = UNITS[unit];
  return round(metres / per * 10 ** digits) / 10 ** digits;
}

export function toMetres(value, unit) {
  return value * UNITS[unit].per;
}

const read = (values, path) => path.split('.').reduce((value, key) => value[key], values);

function patch(path, value) {
  const keys = path.split('.');
  return keys.reverse().reduce((inner, key) => ({[key]: inner}), value);
}

function show(field, type, value) {
  if (type === 'check') field.checked = value;
  else field.value = type === 'minutes' ? value / 60 : type === 'hours' ? value / 3600 : value;
}

function take(field, type) {
  if (type === 'check') return field.checked;
  if (type === 'minutes') return Math.round(Number(field.value) * 60);
  if (type === 'hours') return Math.round(Number(field.value) * 3600);
  return type === 'number' ? Number(field.value) : field.value.trim();
}

// which change of the settings an answer shows, as the Hub numbers them; NaN when it does not say
function numbered(response) {
  const said = response.headers?.get?.('X-Settings-Version');
  return said === null || said === undefined || said === '' ? NaN : Number(said);
}

// which run of the Hub answered: its number, in order on this computer (0 when it does not say), and its own name.
// The settings' numbers start again in each.
function runOf(response) {
  const [number, ...name] = String(response.headers?.get?.('X-Hub-Run') ?? '').split('-');
  return {run: Number(number) || 0, token: name.join('-')};
}

export class SettingsPage {
  constructor(onChange) {
    this.onChange = onChange;
    // each save numbered: only the newest answer's settings are shown, and a field hears only of its own last save
    // (Codex's review 23C: an older answer, come late, put back 22:00 over the 23:00 saved after it)
    this.saves = 0;
    this.shown = 0;
    this.version = -1;   // which change of the settings the page shows, as the Hub numbers them
    this.run = -1;       // in which run of the Hub
    this.token = null;   // and that run's own name
    this.asks = 0;       // each read and save numbered as asked
    this.runAsked = 0;   // the last asked of those this run has answered
    this.opens = 0;      // each open() numbered: only the last one's reads are shown
    this.lastSave = {};
    // and one save at a time for each field, the next sent once the last is answered, with what the field says
    // then: two in the air could reach the Hub in the other order, and the older was what it kept (Codex's review 24C)
    this.queue = {};
    this.waiting = {};   // path: saves of it queued or in the air, whose field holds what is still to be saved
    for (const [id, path, type] of FIELDS) $(id).addEventListener('change', (event) => this.change(event.target, path, type));
    $('set-test').addEventListener('click', () => this.test());
    $('set-ha-password').addEventListener('change', (event) => { if (event.target.value) this.password(event.target.value); });
    $('set-ha-forget').addEventListener('click', () => this.password(''));
    $('set-radar-height').addEventListener('change', () => this.radarHeight());
    $('set-radar-unit').addEventListener('change', () => this.radarHeight());
  }

  // The unit alone changing keeps the height and shows it the new way.
  showRadar() {
    const {height, unit, entered} = this.radar;
    const field = $('set-radar-height');
    const {step, name} = UNITS[unit];
    Object.assign(field, {value: inUnit(height, unit), step, min: inUnit(HEIGHT_M[0], unit, Math.ceil), max: inUnit(HEIGHT_M[1], unit, Math.floor)});
    $('set-radar-unit').value = unit;
    const other = unit === 'in' || unit === 'ft' ? `${inUnit(height, 'm')} m` : `${inUnit(height, 'in')} in`;
    $('set-radar-note').textContent = entered
      ? `The radar is ${inUnit(height, unit)} ${name} (${other}) above the floor. Measure from the floor to the middle of the radar; standing, sitting and being on the floor are told from it.`
      : `Not entered yet, so it is taken as ${inUnit(height, unit)} ${name} (${other}). Measure from the floor to the middle of the radar and enter it: standing, sitting and being on the floor are told from it.`;
  }

  async radarHeight() {
    const unit = $('set-radar-unit').value;
    const typed = Number($('set-radar-height').value);
    const changingUnit = unit !== this.radar.unit;
    if (changingUnit && !this.radar.entered) {
      this.radar = {...this.radar, unit};   // only shown another way: nobody has measured it yet
      this.showRadar();
      return;
    }
    const height = changingUnit ? this.radar.height : toMetres(typed, unit);
    if (!(height >= HEIGHT_M[0] && height <= HEIGHT_M[1])) {
      this.showRadar();
      this.say(`A radar height is between ${inUnit(HEIGHT_M[0], unit, Math.ceil)} and ${inUnit(HEIGHT_M[1], unit, Math.floor)} ${UNITS[unit].name}.`, true);
      return;
    }
    try {
      const response = await fetch(HEIGHT_API, {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({height, unit})});
      const body = await response.json().catch(() => null);
      if (!response.ok) {
        this.showRadar();
        this.say(this.reason(body?.detail), true);
        return;
      }
      this.radar = body;
      this.showRadar();
      this.say(changingUnit ? 'Shown in the new unit.' : 'Saved. Postures use the new height from now.');
    } catch {
      this.say('S²I Hub is not responding. Try again in a moment.', true);
    }
  }

  // The password only ever travels this way. The Hub says whether it has one, never what it is.
  report(hub) {
    this.restStatus(hub);
    const status = hub?.homeassistant;
    if (!status) return;
    const line = $('set-ha-status');
    if (line.textContent !== status.words) line.textContent = status.words;
    line.dataset.tone = status.tone;
    $('set-ha-password').placeholder = status.password ? 'Saved' : '';
    $('set-ha-forget').hidden = !status.password;
  }

  // The waits beds and sofas use now, and whether each is still the setting or learned (rest.py).
  restStatus(hub) {
    const gateway = (hub?.gateways ?? []).find((g) => g.kind === 'gateway') ?? hub?.gateways?.[0];
    const waits = gateway?.rest?.waits;
    if (!waits) return;
    const time = (s) => (s >= 3600 ? `${Math.floor(s / 3600)} h${Math.round(s % 3600 / 60) ? ` ${Math.round(s % 3600 / 60)} min` : ''}` : `${Math.round(s / 60)} min`);
    const one = (name, wait) => `${name} ${time(wait.value_s)} (${wait.learned ? `learned from ${wait.samples}` : `the setting, ${wait.samples} of ${wait.needed} to learn from`})`;
    const text = `Now: ${one('a night in bed', waits.sleep)}; ${one('keeping still', waits.still)}; ${one('the sofa', waits.sofa)}.`;
    if ($('set-rest-status').textContent !== text) $('set-rest-status').textContent = text;
  }

  // Why a value was not kept, under the field itself: the page's status line is out of sight once the page has
  // scrolled, and the field just went back to what it was (UI review, 11/21)
  fieldError(field, text) {
    const anchor = field.closest('label') ?? field;
    let line = anchor.nextElementSibling?.classList.contains('field-error') ? anchor.nextElementSibling : null;
    if (!text) {
      line?.remove();
      return;
    }
    if (!line) {
      line = Object.assign(document.createElement('p'), {className: 'hint field-error', role: 'alert'});
      line.dataset.tone = 'bad';
      anchor.after(line);
    }
    line.textContent = `Not saved: ${text}`;
  }

  // This card is far down a long page, so what it has to say stays beside it.
  note(text, bad = false) {
    const note = $('set-ha-note');
    note.textContent = text;
    note.dataset.tone = bad ? 'bad' : '';
  }

  async password(value) {
    const field = $('set-ha-password');
    field.value = '';
    try {
      const response = await fetch('/api/homeassistant/password', {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({password: value})});
      if (response.ok) this.note(value ? 'Password saved on this computer.' : 'Password forgotten.');
      else this.note((await response.json().catch(() => null))?.detail || 'That could not be saved.', true);
    } catch {
      this.note('S²I Hub is not responding. Try again in a moment.', true);
    }
  }

  // Whether an answer's settings are newer than the ones shown: by the Hub's run, then its number of the change; null
  // when it does not say. A later run is newer whatever its numbers (the Hub started again), an earlier one older: a
  // late answer of the run before, taken for a new run, kept every save of the running Hub off the page (Codex's
  // review 29C).
  // Two runs under one number (it could not be kept): the one answering what was asked later is the Hub running,
  // and a save on it was kept off the page under the last run's larger count (Codex's review 30C).
  newer(response, orSame, asked) {
    const version = numbered(response);
    if (!Number.isFinite(version)) return null;
    const {run, token} = runOf(response);
    if (run !== this.run) return run > this.run;
    if (token !== this.token) return asked > this.runAsked;
    return orSame ? version >= this.version : version > this.version;
  }

  numberFrom(response, asked) {
    const version = numbered(response);
    if (!Number.isFinite(version)) return;
    const {run, token} = runOf(response);
    const same = run === this.run && token === this.token;
    this.version = same ? Math.max(this.version, version) : version;
    this.runAsked = same ? Math.max(this.runAsked, asked) : asked;
    this.run = run;
    this.token = token;
  }

  async open() {
    const shownBefore = this.shown;   // the last save shown when this read went
    const opened = ++this.opens;
    const asked = ++this.asks;
    const [settings, radar] = await Promise.all([fetch(API), fetch(HEIGHT_API)]);
    const [values, height] = await Promise.all([settings.json(), radar.json()]);
    // opened again meanwhile (the page shown again, or the settings changed elsewhere): that one's reads are newer,
    // the radar's height with them (Codex's review 29C)
    if (opened !== this.opens) return;
    this.radar = height;
    // the settings as read, unless a newer change is shown already: answered while the radar's height was still to
    // come, a save shown meanwhile was put back by this older read, and the page's number with it (Codex's review
    // 27C). With no number, unless a save was shown while it was read (Codex's review 28C)
    const newer = this.newer(settings, true, asked) ?? this.shown === shownBefore;
    if (newer || this.values === undefined) {
      this.numberFrom(settings, asked);
      this.values = values;
    }
    this.fill();
    this.showRadar();
    this.say('');
  }

  // Every field from what the Hub has, but the one being typed in: saving another rewrote it under the cursor (review of
  // 11/23, B-081).
  fill() {
    const typing = document.activeElement;
    for (const [id, path, type] of FIELDS) {
      const field = $(id);
      if (field === typing && type !== 'check') continue;
      if (this.waiting?.[path] > 0) continue;   // what it holds is still to be saved: filled, the next save sent the old
      show(field, type, read(this.values, path));
    }
    $('set-test').disabled = !(this.values.notify.ntfy_url || this.values.notify.webhook_url);
  }

  // A value the Hub refused, or a switch kept on, put back in its own field alone: filling every field put back what
  // was being typed in another, when the refusal came after the cursor had moved on (Codex's review 19B).
  putBack(field, path, type) {
    show(field, type, read(this.values, path));
  }

  say(text, bad = false) {
    const status = $('set-status');
    status.textContent = text;
    status.dataset.tone = bad ? 'bad' : '';
  }

  change(field, path, type) {
    // what it says now, when it changed: read when its turn came, a value still being typed was sent and not the one
    // given (Codex's review 25C)
    const value = take(field, type);
    this.waiting[path] = (this.waiting[path] ?? 0) + 1;
    const turn = (this.queue[path] ?? Promise.resolve()).then(() => this.save(field, path, type, value))
      .finally(() => { this.waiting[path] -= 1; });
    this.queue[path] = turn.catch(() => {});
    return turn;
  }

  async save(field, path, type, value = take(field, type)) {
    if (!(await confirmSafety(path, value))) {
      if (take(field, type) === value) this.putBack(field, path, type);   // kept on: the switch goes back
      return;
    }
    const sent = value;
    const save = ++this.saves;
    const asked = ++this.asks;
    this.lastSave[path] = save;
    try {
      const response = await fetch(API, {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(patch(path, sent))});
      const body = await response.json().catch(() => null);
      const ours = path.startsWith('homeassistant.');
      const latest = this.lastSave[path] === save;   // this field's last save: else a later one speaks for it
      if (!response.ok) {
        if (!latest) return;   // refused, but saved since: no error under what was saved (Codex's review 23C)
        // put back only what was sent: typed in again while it was being refused, the new words stay (Codex's
        // review 22C), and they are sent when that field changes
        if (take(field, type) === sent) this.putBack(field, path, type);
        this.say(this.reason(body?.detail), true);
        if (ours) this.note(this.reason(body?.detail), true);
        else this.fieldError(field, this.reason(body?.detail));
        return;
      }
      // the settings as the newest change has them, by the Hub's own number: by the order the page sent them, the
      // Hub's later change of another field, answered first, was taken for the older (Codex's review 26C)
      const newer = this.newer(response, false, asked) ?? save > this.shown;
      if (newer) {
        this.numberFrom(response, asked);
        this.shown = Math.max(this.shown, save);
        this.values = body;
        this.fill();
        this.onChange(body);
      }
      if (!latest) return;
      this.fieldError(field, '');
      this.say('Saved.');
      if (ours) this.note('');
    } catch {
      if (this.lastSave[path] === save) this.say('S²I Hub is not responding. Try again in a moment.', true);
    }
  }

  reason(detail) {
    const message = Array.isArray(detail) ? detail[0].msg.replace(/^Value error, /, '') : '';
    if (message.includes('pattern')) return 'That does not look right. Times are like 22:00, and addresses start with https://.';
    return message || 'That could not be saved.';
  }

  async test() {
    await fetch('/api/notify/test', {method: 'POST'});
    this.say('Test message sent. Check History for the result.');
  }
}
