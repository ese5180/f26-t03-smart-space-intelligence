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

// What is off, from the Hub's state, in words for the banner, and the change that turns it all back on
const OFF_WORDS = {
  system: ['S²I is switched off: the radar, the light strip and the voice assistant have stopped, and nobody is being looked after', {system: {on: true}}],
  care: ['Fall alerts are off', {care: {enabled: true}}],
  rest: ['The bed and sofa rules are off', {rest: {enabled: true}}],
  sensing: ['Sensing is paused', {privacy: {paused: false}}],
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

// The confirm dialog for any question: {title, body, ok, keep}. Resolves true to go ahead.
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

  show(safety) {
    // Switched off, that says it all, and switching on brings back each part as it was set
    this.off = !safety ? [] : safety.system === false ? ['system'] : Object.keys(OFF_WORDS).filter((key) => safety[key] === false);
    $('safety-off').hidden = !this.off.length;
    if (!this.off.length) return;
    $('safety-words').textContent = `${this.off.map((key) => OFF_WORDS[key][0]).join('. ')}.`;
    $('safety-on').textContent = this.off.length > 1 ? 'Turn them back on' : this.off[0] === 'sensing' ? 'Carry on sensing'
      : this.off[0] === 'system' ? 'Switch S²I on' : 'Turn back on';
  }

  async turnOn() {
    const change = {};
    for (const key of this.off) {
      for (const [section, values] of Object.entries(OFF_WORDS[key][1])) change[section] = {...change[section], ...values};
    }
    await fetch('/api/settings', {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(change)});
    document.dispatchEvent(new Event('s2i-settings'));   // the pages showing these switches read them again
  }
}
