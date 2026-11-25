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
  ['set-wake-at', 'routines.wake_at', 'text'],
  ['set-morning-on', 'routines.morning_on', 'check'],
  ['set-morning-by', 'routines.morning_by', 'text'],
  ['set-away-on', 'routines.away_on', 'check'],
  ['set-away-wait', 'routines.away_s', 'minutes'],
  ['set-keeping-on', 'routines.housekeeping_on', 'check'],
  ['set-keeping-wait', 'routines.housekeeping_s', 'minutes'],
  ['set-dnd-on', 'routines.dnd_on', 'check'],
  ['set-dnd-wait', 'routines.dnd_s', 'hours'],
  ['set-demo', 'demo_timer', 'check'],
  ['set-cloud-updates', 'cloud_updates', 'check'],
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
  ['set-max-gb', 'privacy.max_gb', 'number'],
  ['set-ask-delete', 'privacy.ask_before_delete', 'check'],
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

// a size as the page says it: GB from 1 GB, MB below
const size = (bytes) => (bytes >= 1024 ** 3 ? `${(bytes / 1024 ** 3).toFixed(1)} GB`
  : `${Math.max(bytes / 1024 ** 2, bytes ? 0.1 : 0).toFixed(1)} MB`);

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

// Which change of the settings an answer shows: the Hub's count of them in this run, and the run's name. Two
// answers of one run are ordered by it exactly; otherwise (another run, or a Hub that does not say) by when the
// page asked.
function stampOf(response) {
  const said = response.headers?.get?.('X-Settings-Version');
  return {run: response.headers?.get?.('X-Hub-Run') ?? '',
          version: said === null || said === undefined || said === '' ? NaN : Number(said)};
}

// whether two stamps are of one run, with a count each: then they are ordered by it
const counted = (a, b) => a && b && a.run === b.run && Number.isFinite(a.version) && Number.isFinite(b.version);
// whether two stamps say different runs of the Hub: then neither tells which is newer
const otherRuns = (a, b) => Boolean(a?.run && b?.run && a.run !== b.run);
// saved, but by a Hub started again since what is shown was read, and the settings could not be read again after
const SAVED_UNSURE = 'Saved. S²I Hub started again meanwhile: reload the page to see the settings as it has them now.';

// values with the one at path set, the rest as they were
function withValue(values, path, value) {
  const [key, ...rest] = path.split('.');
  return {...values, [key]: rest.length ? withValue(values[key] ?? {}, rest.join('.'), value) : value};
}

export class SettingsPage {
  constructor(onChange) {
    this.onChange = onChange;
    // each save numbered: a field hears only of its own last save (review 23C)
    this.saves = 0;
    // Each read of the settings numbered: the last one asked for is what is shown, and the settings are read again
    // after every save. A read asked after a save has it, and is answered by the Hub running then. Ordering the
    // answers themselves (by the Hub's count of changes, then by its runs) took an older answer for the newer one
    // way or another: an older read over a save, a Hub started again, a run's number had twice (reviews 23C
    // to 31C).
    this.reads = 0;
    this.applied = 0;    // the read shown last
    this.stamp = null;   // and which change of the settings it showed
    // path: {value, sent} a save's answer for its own field, kept over the reads shown that may not have had it (asked
    // before it was sent); a read asked after it was sent has it, or something newer. Written into the settings read, a
    // late answer put back a value older than the one read since (review 32C).
    this.confirmed = {};
    this.opens = 0;      // each open() numbered: only the last one's reads are shown
    this.lastSave = {};
    // and one save at a time for each field, the next sent once the last is answered, with what the field says
    // then: two in the air could reach the Hub in the other order, and the older was what it kept (review 24C)
    this.queue = {};
    this.waiting = {};   // path: saves of it queued or in the air, whose field holds what is still to be saved
    for (const [id, path, type] of FIELDS) $(id).addEventListener('change', (event) => this.change(event.target, path, type));
    $('set-test').addEventListener('click', () => this.test());
    $('set-adopt-earlier').addEventListener('click', () => this.adoptEarlier());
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
    this.cloudStatus(hub);
    const status = hub?.homeassistant;
    if (!status) return;
    const line = $('set-ha-status');
    if (line.textContent !== status.words) line.textContent = status.words;
    line.dataset.tone = status.tone;
    $('set-ha-password').placeholder = status.password ? 'Saved' : '';
    $('set-ha-forget').hidden = !status.password;
  }

  // What each gateway says of Memfault installing releases by itself (gateway 0.3.22 on; B-058).
  cloudStatus(hub) {
    const lines = (hub?.gateways ?? []).filter((g) => g.kind === 'gateway').map((g) => {
      const name = g.board?.name ?? g.id;
      const said = g.cloud_updates;
      const state = !said ? (g.connected ? 'has not said (software before 0.3.22 installs from Memfault)' : 'not connected')
        : !said.kept ? 'switched, not yet kept in its memory; told again'
        : said.allowed ? 'installs from Memfault' : 'waits for this Hub';
      return `${name}: ${state}.`;
    });
    const line = $('set-cloud-status');
    const words = lines.join(' ');
    if (line.textContent !== words) line.textContent = words;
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

  // What the page shows: the last read shown, and for each field a save's answer it may not have had.
  shownValues() {
    let values = this.values;
    if (values === undefined) return undefined;
    for (const [path, {value}] of Object.entries(this.confirmed)) values = withValue(values, path, value);
    return values;
  }

  // A read shown: the saves' answers it may not have had stay over it, the rest go. Of one run, by the Hub's
  // count: a read asked after a save was sent could be answered before the Hub had it (review 33C).
  // Otherwise by when it was asked: after the save was sent, it has it, or something newer.
  adopt(values, asked, stamp = null) {
    this.values = values;
    this.applied = asked;
    this.stamp = stamp;
    if (this.unsure) this.say('');   // read and shown: what the page shows is the Hub's now
    for (const [path, kept] of Object.entries(this.confirmed)) {
      const had = counted(kept.stamp, stamp) ? stamp.version >= kept.stamp.version : kept.sent < asked;
      if (had) delete this.confirmed[path];
    }
  }

  // The settings as the Hub has them now, shown unless another read was asked for since.
  // Whether it was read: true, false, or null for a read made stale by a later one.
  async refresh() {
    const asked = ++this.reads;
    try {
      const response = await fetch(API);
      const values = await response.json();
      if (asked !== this.reads) return null;
      if (!response.ok) return false;
      this.adopt(values, asked, stampOf(response));
      this.fill();
      this.onChange(this.shownValues());
      return true;
    } catch {   // what was read last stays, with what was saved since; the next read brings the rest
      return asked === this.reads ? false : null;
    }
  }

  // Whether it could be read: not, and it says so, and the page is opened again once the Hub answers (app.js).
  async open() {
    const opened = ++this.opens;
    const asked = ++this.reads;
    let settings, values, height;
    try {
      let radar;
      [settings, radar] = await Promise.all([fetch(API), fetch(HEIGHT_API)]);
      if (!settings.ok || !radar.ok) throw new Error('not read');
      [values, height] = await Promise.all([settings.json(), radar.json()]);
    } catch {
      // the Hub not answering: said, and nothing filled from nothing; a save after it threw in fill() (review C5-13,
      // B-082)
      if (opened === this.opens) this.say('S²I Hub is not responding. Try again in a moment.', true);
      return false;
    }
    // opened again meanwhile (the page shown again, or the settings changed elsewhere): that one's reads are newer,
    // the radar's height with them (review 29C)
    if (opened !== this.opens) return true;
    this.radar = height;
    // the settings as read, unless read again since: a save meanwhile reads them again, and that read has it (an older
    // read here put back what was saved, review 27C)
    if (asked === this.reads || this.values === undefined) this.adopt(values, asked, stampOf(settings));
    this.fill();
    this.showRadar();
    this.showRecordings();
    // not over a save the Hub started again for, with nothing read since: an older opening answered late, its settings
    // not taken, took the warning away and left the old value under nothing (review P2O, B-160)
    if (!this.unsure) this.say('');
    return true;
  }

  // Every field from what the Hub has, but the one being typed in: saving another rewrote it under the cursor (review of
  // 11/23, B-081).
  fill() {
    const values = this.shownValues();
    if (values === undefined) return;
    const typing = document.activeElement;
    for (const [id, path, type] of FIELDS) {
      const field = $(id);
      if (field === typing && type !== 'check') continue;
      if (this.waiting?.[path] > 0) continue;   // what it holds is still to be saved: filled, the next save sent the old
      show(field, type, read(values, path));
    }
    $('set-test').disabled = !(values.notify.ntfy_url || values.notify.webhook_url);
  }

  // A value the Hub refused, or a switch kept on, put back in its own field alone: filling every field put back what
  // was being typed in another, when the refusal came after the cursor had moved on (review 19B).
  putBack(field, path, type) {
    const values = this.shownValues();
    if (values !== undefined) show(field, type, read(values, path));
  }

  say(text, bad = false) {
    const status = $('set-status');
    status.textContent = text;
    status.dataset.tone = bad ? 'bad' : '';
    this.unsure = text === SAVED_UNSURE;   // said until a read taken shows the settings as the Hub has them now
  }

  change(field, path, type) {
    // what it says now, when it changed: read when its turn came, a value still being typed was sent and not the one
    // given (review 25C)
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
    const readsBefore = this.reads;   // the reads asked before this was sent, which may not have it
    this.lastSave[path] = save;
    try {
      const response = await fetch(API, {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(patch(path, sent))});
      const body = await response.json().catch(() => null);
      const ours = path.startsWith('homeassistant.');
      const latest = this.lastSave[path] === save;   // this field's last save: else a later one speaks for it
      if (!response.ok) {
        if (!latest) return;   // refused, but saved since: no error under what was saved (review 23C)
        // put back only what was sent: typed in again while it was being refused, the new words stay (review
        // 22C), and they are sent when that field changes
        if (take(field, type) === sent) this.putBack(field, path, type);
        this.say(this.reason(body?.detail), true);
        if (ours) this.note(this.reason(body?.detail), true);
        else this.fieldError(field, this.reason(body?.detail));
        return;
      }
      // this field as the Hub kept it, and then the settings read again: the whole answer, taken for the newest by the
      // order the saves were sent, put back the Hub's later change of another field (review 26C); a read
      // asked now has this save, and every one before it the Hub has answered. Kept for this field only while no read
      // asked after it was sent is shown; with one shown, that read is newer, and the field shows it (review
      // 32C). Before the first read was in, it was written into nothing, and the save was said to have failed.
      // answered by another run of the Hub than the read shown: which is newer cannot be told, and with the read
      // after failing too the field may show the value from before under 'Saved.' (review 34C, B-160)
      let unsure = false;
      if (latest && body && typeof body === 'object') {
        const stamp = stampOf(response);
        unsure = otherRuns(stamp, this.stamp);
        // newer than the read shown: of one run, by the Hub's count; else when no read asked after it was sent is shown
        const newer = counted(stamp, this.stamp) ? stamp.version > this.stamp.version : readsBefore >= this.applied;
        if (newer) {
          this.confirmed[path] = {value: read(body, path), sent: readsBefore, stamp};
          const values = this.shownValues();
          if (values !== undefined) this.onChange(values);
        } else if (take(field, type) === sent) {
          this.putBack(field, path, type);
        }
      }
      const reread = this.refresh();
      if (!latest) return;
      this.fieldError(field, '');
      this.say('Saved.');
      if (ours) this.note('');
      // not waited for here: the next save of this field waits for this one (change())
      if (unsure) reread.then((read) => { if (read === false && this.saves === save) this.say(SAVED_UNSURE); });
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

  // What the recordings take: the Hub's own against their room, those found from before (kept till the user lets the
  // Hub tidy them) and anything else in the folder, which stays (review P2X, B-111).
  async showRecordings() {
    const line = $('set-recordings-room');
    const button = $('set-adopt-earlier');
    let room;
    try {
      const response = await fetch('/api/recordings/room');
      if (!response.ok) throw new Error('not read');
      room = await response.json();
    } catch {
      line.textContent = '';
      button.hidden = true;
      return;
    }
    this.room = room;
    const parts = [`The Hub's recordings take ${size(room.own_bytes)} of ${size(room.room_bytes)}.`];
    if (room.earlier_files) {
      const one = room.earlier_files === 1;
      parts.push(`${room.earlier_files} ${one ? 'recording' : 'recordings'} from before (${size(room.earlier_bytes)}) `
        + `${one ? 'is' : 'are'} kept, and not counted against the limits, until you apply them to ${one ? 'it' : 'them'}.`);
    }
    if (room.others_bytes) parts.push(`Other files in the folder take ${size(room.others_bytes)}, and stay.`);
    if (room.busy_files) {
      // open in another program, or not to be read this time (review P3B): tried again at the next tidy
      parts.push(`${room.busy_files} of the Hub's recordings could not be `
        + 'deleted at the last tidy (open in another program, or not to be read); the next tidy tries again.');
    }
    if (room.problem) parts.push(room.problem);
    line.textContent = parts.join(' ');
    button.textContent = `Apply retention limits to earlier recordings (${room.earlier_files})`;
    button.hidden = !room.earlier_files;
  }

  // What applying the limits does, said before it is done (review P2Y): from the next tidy, within the hour, the
  // earlier recordings go like the Hub's own, those older than the days kept first.
  async adoptEarlier() {
    const room = this.room;
    if (!room?.earlier_files) return;
    const one = room.earlier_files === 1;
    // older than the days kept: asked about first while that is on (the user, 11/25), else deleted (review of P3AR)
    const ask = this.values?.privacy?.ask_before_delete ?? true;
    const older = room.keep_days && room.earlier_older
      ? ` ${room.earlier_older} of them ${room.earlier_older === 1 ? 'is' : 'are'} older than ${room.keep_days} days and `
        + `${ask ? 'you will be asked whether to delete them' : 'will be deleted then'}.`
      : '';
    const asked = `Apply the retention limits to ${room.earlier_files} earlier ${one ? 'recording' : 'recordings'} `
      + `(${size(room.earlier_bytes)})?\n\nFrom the next tidy, within the hour, ${one ? 'it' : 'they'} can be deleted like the Hub's `
      + `own: when older than the days kept, or the oldest first when the recordings take more than their limit.${older}`
      + `\n\nThis cannot be undone.`;
    if (!window.confirm(asked)) return;
    const button = $('set-adopt-earlier');
    button.disabled = true;
    try {
      // only those shown: the Hub refuses if the list changed since (review P2Z)
      const response = await fetch('/api/recordings/earlier/adopt', {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({token: room.earlier_token})});
      if (response.status === 409) {
        this.say('The recordings from before have changed since they were shown. Look at them again, then apply.', true);
        return;
      }
      if (!response.ok) throw new Error('not taken');
      const {taken} = await response.json();
      this.say(`The retention limits now apply to ${taken} earlier ${taken === 1 ? 'recording' : 'recordings'}, from the next tidy.`);
    } catch {
      this.say('S²I Hub is not responding. Try again in a moment.', true);
    } finally {
      button.disabled = false;
      this.showRecordings();
    }
  }
}
