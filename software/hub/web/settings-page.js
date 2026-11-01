// Settings save as soon as they change, so there is no Save button to forget.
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

export class SettingsPage {
  constructor(onChange) {
    this.onChange = onChange;
    for (const [id, path, type] of FIELDS) $(id).addEventListener('change', (event) => this.change(event.target, path, type));
    $('set-test').addEventListener('click', () => this.test());
    $('set-ha-password').addEventListener('change', (event) => { if (event.target.value) this.password(event.target.value); });
    $('set-ha-forget').addEventListener('click', () => this.password(''));
  }

  // The password only ever travels this way. The Hub says whether it has one, never what it is.
  report(hub) {
    const status = hub?.homeassistant;
    if (!status) return;
    const line = $('set-ha-status');
    if (line.textContent !== status.words) line.textContent = status.words;
    line.dataset.tone = status.tone;
    $('set-ha-password').placeholder = status.password ? 'Saved' : '';
    $('set-ha-forget').hidden = !status.password;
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

  async open() {
    this.values = await (await fetch(API)).json();
    this.fill();
    this.say('');
  }

  fill() {
    for (const [id, path, type] of FIELDS) show($(id), type, read(this.values, path));
    $('set-test').disabled = !(this.values.notify.ntfy_url || this.values.notify.webhook_url);
  }

  say(text, bad = false) {
    const status = $('set-status');
    status.textContent = text;
    status.dataset.tone = bad ? 'bad' : '';
  }

  async change(field, path, type) {
    try {
      const response = await fetch(API, {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(patch(path, take(field, type)))});
      const body = await response.json().catch(() => null);
      const ours = path.startsWith('homeassistant.');
      if (!response.ok) {
        this.fill();
        this.say(this.reason(body?.detail), true);
        if (ours) this.note(this.reason(body?.detail), true);
        return;
      }
      this.values = body;
      this.fill();
      this.say('Saved.');
      if (ours) this.note('');
      this.onChange(body);
    } catch {
      this.say('S²I Hub is not responding. Try again in a moment.', true);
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
