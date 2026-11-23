// The switches that stop S²I noticing someone or telling anyone ask first, and while one is off every page says so
// (UI review, 11/21: one click turned fall alerts off, and nothing on Home showed it).
const $ = (id) => document.getElementById(id);

// path in the settings -> the value that turns the protection off, and what to ask
export const SAFETY = {
  'care.enabled': {off: false, title: 'Turn off fall alerts?', ok: 'Turn off',
    body: 'Nobody on the floor will be asked after, and nobody will be told, until fall alerts are turned back on.'},
  'rest.enabled': {off: false, title: 'Turn off the bed and sofa rules?', ok: 'Turn off',
    body: 'Long stays in bed and lying very still on the sofa will not be asked about. The floor alarm stays on.'},
  'privacy.paused': {off: true, title: 'Pause sensing?', ok: 'Pause',
    body: 'The radar is not read while sensing is paused: no fall is noticed and no alarm is raised.'},
  'lights.alarm': {off: false, title: 'Turn off the alarm light?', ok: 'Turn off',
    body: 'The light strip will not blink red when someone may need help.'},
  'voice.alarm_sound': {off: false, title: 'Turn off the alarm sound?', ok: 'Turn off',
    body: 'The speaker will not sound the alarm when someone may need help.'},
  'voice.enabled': {off: false, title: 'Turn off the voice assistant?', ok: 'Turn off',
    body: 'Nobody will be asked out loud if they are all right, no call for help will be heard, and the speaker will not sound the alarm.'},
};

// What the rooms' radars are doing while switched off or paused, as their gateways say (B-040): it said "the radar
// has stopped" while the radar went on measuring. Each gateway says "measuring", "stopping", "stopped" or "unknown".
// "stopped" only once the radar node's own frame count has stood still (Codex's review of 9067454).
const RADAR_CLAUSE = {
  stopped: 'the radar has stopped',
  stopping: 'the radar is being stopped',
  running: 'the radar is no longer read but is still running: its gateway or radar node did not stop it',
  unconfirmed: 'the radar is no longer read; its radar node cannot say whether the radar has stopped (it needs newer software)',
  unknown: 'the radar is no longer read; whether it has stopped is not known (its gateway needs software 0.3.21 to stop it)',
  none: 'the radar is not read',
};

export function radarSummary(states) {
  if (!states.length) return 'none';
  if (states.every((s) => s === 'stopped')) return 'stopped';
  if (states.some((s) => s === 'running')) return 'running';
  if (states.some((s) => s === 'unknown' || s === 'measuring')) return 'unknown';
  return states.some((s) => s === 'unconfirmed') ? 'unconfirmed' : 'stopping';
}

// What is off, from the Hub's state, in words for the banner, and the change that turns it all back on
const OFF_WORDS = {
  system: [(radar) => `S²I is switched off: ${RADAR_CLAUSE[radar]}, the light strip and the voice assistant have stopped, and nobody is being looked after`, {system: {on: true}}],
  care: ['Fall alerts are off', {care: {enabled: true}}],
  rest: ['The bed and sofa rules are off', {rest: {enabled: true}}],
  sensing: [(radar) => `Sensing is paused: ${RADAR_CLAUSE[radar]}`, {privacy: {paused: false}}],
  alarm_light: ['The alarm light is off', {lights: {alarm: true}}],
  siren: ['The alarm sound is off', {voice: {alarm_sound: true}}],
  voice: ['The voice assistant is off', {voice: {enabled: true}}],
};

// Resolves true to go ahead: at once for anything that does not turn a protection off
export function confirmSafety(path, value) {
  const question = SAFETY[path];
  if (!question || value !== question.off) return Promise.resolve(true);
  return ask(question);
}

// A request the Hub may answer with something only the person can say (409 with {words, confirm}: every other gateway
// switched off, or a new board on the cable): asked here, and sent again with it said. Resolves {ok, detail}, detail
// being why it did not start.
const CONFIRMS = {
  alone: {title: 'Only this gateway switched on?', ok: 'They are off, update it', field: 'alone'},
  new_board: {title: 'Set up a new board?', ok: 'Write it', field: 'new_board'},
};

export async function postConfirmed(url, body) {
  const send = (sent) => fetch(url, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(sent)});
  let response = await send(body);
  let answer = response.ok ? null : await response.json().catch(() => null);
  const question = CONFIRMS[answer?.detail?.confirm];
  if (question) {
    if (!await ask({title: question.title, body: answer.detail.words, ok: question.ok, keep: 'Not now'})) return {ok: false, detail: null};
    response = await send({...body, [question.field]: true});
    answer = response.ok ? null : await response.json().catch(() => null);
  }
  const detail = answer?.detail;
  return {ok: response.ok, detail: typeof detail === 'string' ? detail : detail?.words ?? null};
}

// The confirm dialog for any question: {title, body, ok, keep}. Resolves true to go ahead.
// A change of settings, true once the Hub kept it. One it could not keep (the disk full, the file held: nothing is
// changed, B-042) is said in the toast rather than the switch seeming to do nothing.
export async function saveSettings(change) {
  let reason = 'S²I Hub is not responding. Try again in a moment.';
  try {
    const reply = await fetch('/api/settings', {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(change)});
    if (reply.ok) return true;
    const detail = (await reply.json().catch(() => null))?.detail;
    reason = typeof detail === 'string' ? detail : 'That could not be saved.';
  } catch {
    // not answering: the reason above
  }
  document.dispatchEvent(new CustomEvent('s2i-toast', {detail: reason}));
  return false;
}

export function ask({title, body, ok, keep = 'Keep it on'}) {
  const dialog = $('confirm-dialog');
  $('confirm-title').textContent = title;
  $('confirm-body').textContent = body;
  $('confirm-ok').textContent = ok;
  $('confirm-keep').textContent = keep;
  dialog.returnValue = '';
  dialog.showModal();
  return new Promise((resolve) => dialog.addEventListener('close', () => resolve(dialog.returnValue === 'ok'), {once: true}));
}

export class SafetyBanner {
  constructor() {
    this.off = [];
    $('safety-on').addEventListener('click', () => this.turnOn());
  }

  // radar: radarSummary() of the real gateways
  show(safety, radar = 'none') {
    // Switched off, that says it all, and switching on brings back each part as it was set
    this.off = !safety ? [] : safety.system === false ? ['system'] : Object.keys(OFF_WORDS).filter((key) => safety[key] === false);
    $('safety-off').hidden = !this.off.length;
    if (!this.off.length) return;
    const words = (key) => (typeof OFF_WORDS[key][0] === 'function' ? OFF_WORDS[key][0](radar) : OFF_WORDS[key][0]);
    $('safety-words').textContent = `${this.off.map(words).join('. ')}.`;
    $('safety-on').textContent = this.off.length > 1 ? 'Turn them back on' : this.off[0] === 'sensing' ? 'Carry on sensing'
      : this.off[0] === 'system' ? 'Switch S²I on' : 'Turn back on';
  }

  async turnOn() {
    const change = {};
    for (const key of this.off) {
      for (const [section, values] of Object.entries(OFF_WORDS[key][1])) change[section] = {...change[section], ...values};
    }
    await saveSettings(change);
    document.dispatchEvent(new Event('s2i-settings'));   // the pages showing these switches read them again
  }
}
