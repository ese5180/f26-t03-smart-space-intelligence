// S²I's own on/off switch, at the bottom of the rail (the user, 11/21: "在hub里加一个开关，启动雷达灯带和语音助手的").
// Off, the radar is not read, the light strip goes dark and the voice assistant stops; the Hub keeps running so that
// the same switch turns it all on again. Switching off asks first, as every switch that stops S²I watching does.
import {ask} from './guard.js';

const $ = (id) => document.getElementById(id);

export class Power {
  constructor(needsHelp) {
    this.needsHelp = needsHelp;   // () => whether someone may need help now, which switching off would end
    this.on = true;
    this.busy = false;
    $('power').addEventListener('click', () => this.flip());
  }

  show(safety) {
    if (!safety || this.busy) return;
    this.on = safety.system !== false;
    $('power').setAttribute('aria-pressed', String(this.on));
    $('power').setAttribute('aria-label', this.on ? 'S²I is on. Switch it off' : 'S²I is off. Switch it on');
    $('power-label').textContent = this.on ? 'On' : 'Off';
  }

  async flip() {
    const on = !this.on;
    if (!on) {
      const warn = this.needsHelp() ? 'Someone may need help right now: switching off ends the check-in and the alarm. ' : '';
      const sure = await ask({title: 'Switch S²I off?', ok: 'Switch off', keep: 'Keep it on',
        body: `${warn}The radar stops being read, the light strip goes dark and the voice assistant stops, which frees the graphics card. Nobody is checked on or told about a fall until S²I is switched on again.`});
      if (!sure) return;
    }
    this.busy = true;
    $('power').disabled = true;
    try {
      const reply = await fetch('/api/settings', {method: 'PUT', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({system: {on}})});
      if (reply.ok) {
        this.busy = false;
        this.show({system: on});
        document.dispatchEvent(new Event('s2i-settings'));   // the pages showing these switches read them again
      }
    } finally {
      this.busy = false;
      $('power').disabled = false;
    }
  }
}
