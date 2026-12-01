// The Voice page: what the assistant on the speaker node is doing, what it last heard, and every setting it has.
// Settings save as they change, as on the Settings page.
import {confirmSafety} from './guard.js';
const $ = (id) => document.getElementById(id);
const API = '/api/voice';
const POLL_MS = 1000;
const SAVE_AFTER_MS = 350;

const STATES = {
  off: ['Off', 'Turn it on below.'],
  problem: ['Not running', ''],
  loading: ['Starting', 'Loading the speech models, about ten seconds.'],
  idle: ['Listening for its name', 'Say "hi S2I" or "你好小i", or press Wake it. While it talks, its name or "别说了" stops it.'],
  awake: ['Awake', 'Say what you want. "退下" or "that’s all" sends it away.'],
  asking: ['Asking if they are all right', 'Whatever they answer goes to the Hub. No name needed.'],
  // the alarm on is not staff told: the room's card says what is known of the message (review of P3AM)
  alarm: ['Alarm on', 'The alarm sounds on the speaker until someone looks or they get up. The room card says if staff were told.'],
};
const MEANINGS = {
  wake: 'its name', fine: 'they are fine', help: 'asks for help', light: 'a light command', stop: 'stop',
  unclear: 'not clear', none: 'not for the assistant', room: 'room service', chat: 'a question or a chat',
  dismiss: 'sent it away', others: 'said to someone else', other_voice: 'another voice, not answered',
  volume: 'its volume', abilities: 'what it can do', time: 'the time', date: 'the date', yes: 'yes', no: 'no',
};
const LANGS = {zh: 'Mandarin', yue: 'Cantonese', en: 'English', ja: 'Japanese', ko: 'Korean'};

async function post(path, body) {
  const reply = await fetch(`${API}/${path}`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body ?? {})});
  if (!reply.ok) throw new Error((await reply.json().catch(() => ({}))).detail ?? reply.statusText);
}

export class VoicePage {
  constructor() {
    this.values = null;
    this.timer = null;
    this.saveTimer = null;
    this.pending = {};
    this.lastHeard = null;
    this.bind();
  }

  bind() {
    const check = (id, key) => $(id).addEventListener('change', () => this.change({[key]: $(id).checked}));
    $('voice-on').addEventListener('change', async () => {
      const on = $('voice-on').checked;
      if (await confirmSafety('voice.enabled', on)) this.change({enabled: on});
      else $('voice-on').checked = true;
    });
    check('voice-ask', 'ask_on_check');
    $('voice-alarm-on').addEventListener('change', async () => {
      const on = $('voice-alarm-on').checked;
      if (await confirmSafety('voice.alarm_sound', on)) this.change({alarm_sound: on});
      else $('voice-alarm-on').checked = true;
    });
    check('voice-help', 'help_anytime');
    check('voice-lights', 'light_control');
    check('voice-llm', 'understand_with_llm');
    check('voice-only-waker', 'only_waker');
    check('voice-keep-text', 'keep_text');
    $('voice-save-gpu').addEventListener('change', () => this.change({gpu: !$('voice-save-gpu').checked}));
    // performance on, or energy saving (the user, 11/25: a switch to choose)
    $('voice-performance').addEventListener('change', () => this.change({keep_loaded: $('voice-performance').checked}));
    $('voice-lang').addEventListener('change', () => this.change({language: $('voice-lang').value}));
    $('voice-tts').addEventListener('change', () => this.change({tts: $('voice-tts').value}));
    $('voice-speaker').addEventListener('change', () => this.change({speaker: $('voice-speaker').value}));
    $('voice-style').addEventListener('change', () => this.change({style: $('voice-style').value.trim()}));
    const slide = (id, key, scale = 1) => $(id).addEventListener('input', () => {
      this.touched = Date.now();
      this.showRanges();
      this.change({[key]: Number($(id).value) / scale}, true);
    });
    slide('voice-awake', 'awake_s');
    slide('voice-volume', 'volume');
    slide('voice-speed', 'speed', 100);
    const text = (id, key, blank) => $(id).addEventListener('change', () => this.change({[key]: $(id).value.trim() || blank}));
    text('voice-llm-url', 'llm_url', 'http://127.0.0.1:1234/v1');
    text('voice-llm-model', 'llm_model', 'qwen3.5-4b');
    text('voice-gateway', 'gateway', 'auto');
    $('voice-asks').addEventListener('change', () => this.change({max_asks: Number($('voice-asks').value)}));
    $('voice-word-add').addEventListener('click', () => this.addWord());
    $('voice-word').addEventListener('keydown', (event) => { if (event.key === 'Enter') this.addWord(); });
    const action = (id, path, body, words) => $(id).addEventListener('click', async () => {
      try {
        await post(path, body);
        this.said(words);
      } catch (error) {
        this.said(error.message, true);
      }
    });
    action('voice-wake', 'wake', null, 'Woken. Say what you want.');
    action('voice-test', 'say', {key: 'test', lang: 'zh'}, 'Saying hello on the speaker.');
    action('voice-chime', 'sound', {sound: 'chime'}, 'Chime.');
    action('voice-alarm', 'sound', {sound: 'alarm'}, 'Alarm, once. Stop ends it.');
    action('voice-stop', 'stop', null, 'Stopped.');
  }

  said(words, bad = false) {
    const line = $('voice-said');
    line.textContent = words;
    line.dataset.tone = bad ? 'bad' : '';
  }

  async open() {
    // Left before the answers came, the poll started all the same and asked every second from then on; opened twice,
    // two of them (review C5-18, B-128)
    this.opened = true;
    const opening = this.opening = (this.opening ?? 0) + 1;
    clearInterval(this.timer);
    this.timer = null;
    let settings;
    try {
      const response = await fetch('/api/settings');
      if (!response.ok) throw new Error('not read');
      settings = await response.json();
    } catch {
      // said, and no poll started on nothing (review C5-13, B-082)
      if (this.opened && opening === this.opening) this.said('FallSentry Hub is not responding. Try again in a moment.', true);
      return false;
    }
    if (!this.opened || opening !== this.opening) return true;
    this.values = settings.voice;
    this.fill();
    await this.poll();
    if (!this.opened || opening !== this.opening) return true;
    this.timer = setInterval(() => this.poll(), POLL_MS);
    return true;
  }

  close() {
    this.opened = false;
    clearInterval(this.timer);
    this.timer = null;
  }

  fill() {
    const v = this.values;
    $('voice-on').checked = v.enabled;
    $('voice-ask').checked = v.ask_on_check;
    $('voice-alarm-on').checked = v.alarm_sound;
    $('voice-help').checked = v.help_anytime;
    $('voice-lights').checked = v.light_control;
    $('voice-llm').checked = v.understand_with_llm;
    $('voice-only-waker').checked = v.only_waker ?? true;
    $('voice-keep-text').checked = v.keep_text;
    $('voice-save-gpu').checked = !v.gpu;
    $('voice-performance').checked = Boolean(v.keep_loaded);
    $('voice-performance').disabled = !v.gpu;   // nothing on the graphics card to keep
    $('voice-lang').value = v.language;
    $('voice-tts').value = v.tts;
    $('voice-speaker').value = v.speaker ?? 'serena';
    $('voice-style').value = v.style;
    $('voice-style').disabled = v.tts !== '1.7B';
    $('voice-awake').value = v.awake_s;
    $('voice-volume').value = v.volume;
    $('voice-speed').value = Math.round(v.speed * 100);
    $('voice-asks').value = v.max_asks;
    $('voice-llm-url').value = v.llm_url;
    $('voice-llm-model').value = v.llm_model;
    $('voice-gateway').value = v.gateway;
    this.showRanges();
    this.showWords();
  }

  showRanges() {
    $('voice-awake-value').textContent = `${$('voice-awake').value} s`;
    $('voice-volume-value').textContent = `${$('voice-volume').value}%`;
    $('voice-speed-value').textContent = `${(Number($('voice-speed').value) / 100).toFixed(2)}×`;
  }

  showWords() {
    $('voice-words').replaceChildren(...this.values.wake_words.map((word) => {
      const chip = document.createElement('button');
      chip.type = 'button';
      chip.className = 'button';
      chip.textContent = this.values.wake_words.length > 1 ? `${word}  ×` : word;
      chip.title = this.values.wake_words.length > 1 ? `Remove "${word}"` : 'It needs at least one name';
      chip.disabled = this.values.wake_words.length <= 1;
      chip.addEventListener('click', () => this.change({wake_words: this.values.wake_words.filter((w) => w !== word)}));
      return chip;
    }));
  }

  addWord() {
    const word = $('voice-word').value.trim();
    if (word.length < 2 || this.values.wake_words.includes(word)) return;
    $('voice-word').value = '';
    this.change({wake_words: [...this.values.wake_words, word]});
  }

  change(part, later = false) {
    Object.assign(this.values, part);
    Object.assign(this.pending, part);
    this.fill();
    clearTimeout(this.saveTimer);
    this.saveTimer = setTimeout(() => this.save(), later ? SAVE_AFTER_MS : 0);
  }

  async save() {
    const change = this.pending;
    this.pending = {};
    const reply = await fetch('/api/settings', {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({voice: change})});
    if (reply.ok) {
      this.values = (await reply.json()).voice;
      this.said('Saved.');
    } else {
      const detail = (await reply.json().catch(() => ({}))).detail;
      this.said(Array.isArray(detail) ? detail.map((d) => d.msg).join(' ') : 'That was not saved.', true);
      this.values = (await (await fetch('/api/settings')).json()).voice;
    }
    this.fill();
  }

  async poll() {
    try {
      this.show(await (await fetch(API)).json());
    } catch {
      this.show({running: false, problem: 'The Hub is not answering.'});
    }
  }

  heard(message) {
    this.lastHeard = message;
    this.showHeard(message);
  }

  showHeard(heard) {
    if (!heard) return;
    const meaning = MEANINGS[heard.meaning] ?? heard.meaning;
    const lang = LANGS[heard.lang] ? `, ${LANGS[heard.lang]}` : '';
    $('voice-heard').textContent = heard.text ? `“${heard.text}” (${meaning}${lang})` : `(${meaning}${lang})`;
  }

  showRecent(recent) {
    const key = JSON.stringify(recent.map((r) => [r.t, r.reply]));
    if (key === this.recentKey) return;
    this.recentKey = key;
    $('voice-log').replaceChildren(...[...recent].reverse().map((r) => {
      const item = document.createElement('li');
      const when = new Date(r.t * 1000).toLocaleTimeString([], {hour: '2-digit', minute: '2-digit', second: '2-digit'});
      const head = document.createElement('div');
      head.className = 'voice-log-head';
      head.append(Object.assign(document.createElement('time'), {textContent: when}),
                  Object.assign(document.createElement('span'), {className: 'voice-chip', textContent: MEANINGS[r.meaning] ?? r.meaning}));
      if (r.by === 'brain' || r.by === 'llm') head.append(Object.assign(document.createElement('span'), {className: 'voice-by', textContent: 'language model'}));
      item.append(head, Object.assign(document.createElement('p'), {className: 'voice-said-text', textContent: `“${r.text}”`}));
      if (r.reply) item.append(Object.assign(document.createElement('p'), {className: 'voice-reply', textContent: r.reply}));
      return item;
    }));
  }

  show(s) {
    let state = 'off';
    let hint = '';
    if (s.running && s.problem) {
      state = 'problem';
      hint = s.problem;
    } else if (s.running && s.loading) {
      state = 'loading';
    } else if (s.running) {
      state = s.state ?? 'idle';
    } else if (s.problem) {
      state = 'problem';
      hint = s.problem;
    }
    const [title, words] = STATES[state] ?? STATES.idle;
    $('voice-orb').dataset.state = state;
    $('voice-state').textContent = state === 'awake' && s.awake_s != null ? `${title}, ${s.awake_s} s` : title;
    $('voice-state-hint').textContent = hint || words;
    const node = s.node;
    $('voice-node').textContent = !node ? '-' : node.connected
      ? `On ${node.port}. Speaker ${node.status?.speaker_ok ? 'ready' : 'not ready'}, microphone ${node.status?.mic_ok ? 'on' : 'off'}`
      : node.error ?? 'Looking for it';
    const sum = $('voice-sum');
    sum.textContent = state === 'problem' ? 'Not running' : state === 'off' ? 'Off' : node?.connected ? 'Speaker node connected' : 'Speaker node not found';
    sum.dataset.tone = state === 'problem' || (s.running && !node?.connected) ? 'warn' : '';
    $('voice-saying').textContent = s.saying?.text ?? '-';
    // The volume moves from the top bar and from "大声点" too: shown here unless it is being moved here
    if (s.volume != null && this.values && this.values.volume !== s.volume && !('volume' in this.pending)
        && Date.now() - (this.touched ?? 0) > 1500) {
      this.values.volume = s.volume;
      $('voice-volume').value = s.volume;
      this.showRanges();
    }
    const info = s.worker?.info;
    const llm = s.mode === 'light' ? 'rules only' : s.llm_problem ? `rules only (${s.llm_problem})` : 'rules and the language model';
    $('voice-engines').textContent = !s.running ? '-' : info
      ? `${info.asr}; understanding by ${llm}; ${info.echo_cancel ? 'echo cancelling on' : 'no echo cancelling'}`
        + (s.echo ? `, ${s.echo.reduced_db} dB of its own voice taken out last time` : '')
        + (info.speaker ? '; tells voices apart' : '; cannot tell voices apart (no speaker model)')
      : s.mode === 'light' ? 'Starting, without the graphics card' : 'Starting';
    // How fast the graphics card made its voice last time: under 1x it is slower than speaking (a power limit)
    const made = s.speech_made;
    const voice = $('voice-made');
    voice.textContent = !made ? 'Not measured yet' : made.rate >= 1
      ? `Made ${made.rate.toFixed(1)}x faster than it is spoken` + (made.first_ms != null ? `; first sound after ${(made.first_ms / 1000).toFixed(1)} s` : '')
      : `Made at only ${made.rate.toFixed(2)}x speaking speed: the graphics card is being held back (a quiet or power-saving mode?), so replies in its own words start late`
        + (made.first_ms != null ? ` (${(made.first_ms / 1000).toFixed(1)} s last time)` : '');
    voice.dataset.tone = made && made.rate < 1 ? 'warn' : '';
    if (s.last && (!this.lastHeard || (s.last.t_ms ?? 0) >= (this.lastHeard.t_ms ?? 0))) this.showHeard(s.last);
    this.showRecent(s.recent ?? []);
    // Waking and talking need the models; the node's own sounds need only the node
    for (const id of ['voice-wake', 'voice-test']) $(id).disabled = !s.running || !s.models_ready;
    for (const id of ['voice-chime', 'voice-alarm', 'voice-stop']) $(id).disabled = !s.running || !node?.connected;
  }
}

// The microphone at the top of every page: hidden while the assistant is off; one press wakes it.
export function wakeButton(button, label) {
  button.addEventListener('click', async () => {
    try {
      await post('wake');
    } catch {
      // the next state message shows why
    }
  });
  return (voice) => {
    button.hidden = !voice?.running;
    if (!voice?.running) return;
    button.dataset.state = voice.state ?? 'idle';
    label.textContent = voice.state === 'awake' ? `Listening ${voice.awake_s ?? ''} s` : voice.state === 'asking' ? 'Asking' : voice.state === 'alarm' ? 'Help called' : 'Wake';
  };
}
