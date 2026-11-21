// The speaker's volume at the top of every page (11/21, "音量调节放到hub里"): the same setting as the Voice page's slider
// and "大声点". Check-ins and alarms keep their own floor, so this never makes them too quiet to hear.
const $ = (id) => document.getElementById(id);
const SAVE_AFTER_MS = 350;
const HOLD_MS = 1500;   // after a change, the Hub's value is not painted over the slider until it has caught up

export class Volume {
  constructor() {
    this.shown = null;
    this.touched = 0;
    this.timer = null;
    $('volume-button').addEventListener('click', () => this.open($('volume-pop').hidden));
    $('volume-range').addEventListener('input', () => this.slide());
    $('volume-try').addEventListener('click', () => this.tryIt());
    document.addEventListener('pointerdown', (event) => {
      if (!$('volume-pop').hidden && !$('volume').contains(event.target)) this.open(false);
    });
    $('volume').addEventListener('keydown', (event) => {
      if (event.key === 'Escape' && !$('volume-pop').hidden) {
        this.open(false);
        $('volume-button').focus();
      }
    });
  }

  open(yes) {
    $('volume-pop').hidden = !yes;
    $('volume-button').setAttribute('aria-expanded', String(yes));
    if (yes) {
      this.said('');
      $('volume-range').focus();
    }
  }

  slide() {
    this.touched = Date.now();
    this.paint(Number($('volume-range').value));
    clearTimeout(this.timer);
    this.timer = setTimeout(() => this.save(), SAVE_AFTER_MS);
  }

  async save() {
    this.timer = null;
    const volume = Number($('volume-range').value);
    try {
      const reply = await fetch('/api/settings', {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({voice: {volume}})});
      if (!reply.ok) throw new Error();
      this.said('');
    } catch {
      this.said('That was not saved.', true);
    }
    this.touched = Date.now();
  }

  async tryIt() {
    try {
      const reply = await fetch('/api/voice/say', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({key: 'test', lang: 'zh'})});
      if (!reply.ok) throw new Error((await reply.json().catch(() => ({}))).detail ?? 'It could not say it.');
      this.said('Saying hello on the speaker.');
    } catch (error) {
      this.said(error.message, true);
    }
  }

  said(words, bad = false) {
    $('volume-said').textContent = words;
    $('volume-said').dataset.tone = bad ? 'bad' : '';
  }

  paint(volume) {
    $('volume-label').textContent = `${volume}%`;
    $('volume-value').textContent = `${volume}%`;
    $('volume-button').setAttribute('aria-label', `Speaker volume, ${volume}%`);
    $('volume').dataset.quiet = String(volume === 0);
  }

  // Each state from the Hub: hidden while the assistant is off, like the microphone beside it
  show(voice) {
    const running = Boolean(voice?.running) && voice.volume != null;
    $('volume').hidden = !running;
    if (!running) {
      this.open(false);
      return;
    }
    $('volume-floor').textContent = voice.alert_volume ?? 60;
    $('volume-try').disabled = voice.state === 'asking' || voice.state === 'alarm';
    if (this.timer !== null || Date.now() - this.touched < HOLD_MS || voice.volume === this.shown) return;
    this.shown = voice.volume;
    $('volume-range').value = voice.volume;
    this.paint(voice.volume);
  }
}
