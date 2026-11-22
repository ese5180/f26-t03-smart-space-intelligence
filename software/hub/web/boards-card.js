// Every board S²I uses, each with a name of its own (the user, 11/21: "之后板子要给名称 所有板子要一一对应"). The Hub
// knows each by its chip, names a new one by itself, and keeps each node with one gateway (boards.py). Here a board is
// renamed to say where it is, or forgotten once it is gone for good.
import {ask} from './guard.js';

const $ = (id) => document.getElementById(id);
const KIND = {gateway: 'Gateway', radar: 'Radar node', light: 'Light node', speaker: 'Speaker node'};

function shortKey(key) {
  return key.length > 17 ? `${key.slice(0, 8)}…${key.slice(-6)}` : key;
}

export class BoardsCard {
  constructor(moment) {
    this.moment = moment;   // (t_ms) -> words for when
    this.signature = '';
    this.busy = false;
  }

  // boards: the Hub's list; here: the ids of the boards connected now
  show(boards, here) {
    const list = $('board-list');
    if (!boards || this.busy || list.contains(document.activeElement)) return;   // never under someone typing
    const signature = JSON.stringify([boards, [...here].sort()]);
    if (signature === this.signature) return;
    this.signature = signature;
    $('boards-card').hidden = false;
    $('boards-empty').hidden = boards.length > 0;
    list.replaceChildren(...boards.map((board) => this.item(board, here.has(board.id))));
  }

  item(board, now) {
    const item = Object.assign(document.createElement('li'), {className: 'board'});
    item.dataset.now = String(now);
    const name = Object.assign(document.createElement('input'), {type: 'text', value: board.name, maxLength: 40,
      className: 'board-name', ariaLabel: `Name of ${board.name}`, spellcheck: false});
    name.addEventListener('keydown', (event) => {
      if (event.key === 'Enter') name.blur();
      if (event.key === 'Escape') {
        name.value = board.name;
        name.blur();
      }
    });
    name.addEventListener('change', () => this.rename(board, name));
    const what = [KIND[board.kind] ?? board.kind, board.kind === 'gateway' ? null
      : board.owner_name ? `with ${board.owner_name}` : 'not with any gateway'].filter(Boolean).join(', ');
    const words = Object.assign(document.createElement('p'), {className: 'board-words'});
    words.append(Object.assign(document.createElement('span'), {textContent: what}),
      Object.assign(document.createElement('span'), {className: 'board-when', textContent: now ? 'Connected now' : `Last seen ${this.moment(board.last_ms)}`}),
      Object.assign(document.createElement('code'), {textContent: shortKey(board.key), title: board.key}));
    const forget = Object.assign(document.createElement('button'), {type: 'button', className: 'button quiet', textContent: 'Forget'});
    forget.addEventListener('click', () => this.forget(board));
    item.append(name, words, forget);
    return item;
  }

  async rename(board, input) {
    const wanted = input.value.trim();
    if (!wanted || wanted === board.name) {
      input.value = board.name;
      return;
    }
    const reply = await this.send(`/api/boards/${encodeURIComponent(board.id)}`, {method: 'PUT',
      headers: {'Content-Type': 'application/json'}, body: JSON.stringify({name: wanted})});
    if (!reply) input.value = board.name;
    else $('boards-note').textContent = `${board.name} is now called ${wanted}.`;
  }

  async forget(board) {
    const node = board.kind !== 'gateway';
    const sure = await ask({title: `Forget ${board.name}?`, ok: 'Forget it', keep: 'Keep it',
      body: node ? `Its gateway may then take another ${KIND[board.kind].toLowerCase()}. If ${board.name} is seen again it is named again, as a new board.`
        : `Its nodes are let go, for whichever gateway has them next. If ${board.name} is seen again it is named again, as a new board.`});
    if (!sure) return;
    if (await this.send(`/api/boards/${encodeURIComponent(board.id)}`, {method: 'DELETE'})) {
      $('boards-note').textContent = `${board.name} is forgotten.`;
    }
  }

  // The reply's list, shown at once; null and a note when it did not work
  async send(url, options) {
    this.busy = true;
    try {
      const reply = await fetch(url, options);
      const body = await reply.json().catch(() => null);
      if (!reply.ok) {
        $('boards-note').textContent = (Array.isArray(body?.detail) ? body.detail[0]?.msg : body?.detail) ?? 'That did not work. Try again.';
        return null;
      }
      this.busy = false;
      this.signature = '';
      return body;
    } catch {
      $('boards-note').textContent = 'S²I Hub is not responding. Try again in a moment.';
      return null;
    } finally {
      this.busy = false;
    }
  }
}
