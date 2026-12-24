// What runs inside the page in Firefox, beside the shared page.js. Each function is handed to
// the page whole, so it can use nothing from this file but its own arguments. A click or key
// made here does not count as the user's own, so what the browser itself would do with it
// (moving the focus, sending a form, scrolling) is done here too.

/** Presses the item last aimed at. The address, if it is a link that opens a new tab. */
export function pressInPage({ right, double }) {
  const el = globalThis.solomonAimed;
  const item = globalThis.solomonItems.find((each) => each.el === el);
  const box = item.part.getBoundingClientRect();
  const x = box.left + box.width / 2;
  const y = box.top + box.height / 2;
  let target = document.elementFromPoint(x, y) ?? item.part;
  while (target.shadowRoot?.elementFromPoint(x, y) && target.shadowRoot.elementFromPoint(x, y) !== target) {
    target = target.shadowRoot.elementFromPoint(x, y);
  }
  const button = right ? 2 : 0;
  const about = { bubbles: true, cancelable: true, composed: true, view: window, clientX: x, clientY: y, button };
  const pointer = { ...about, pointerId: 1, pointerType: 'mouse', isPrimary: true };
  const send = (Kind, type, more) => target.dispatchEvent(new Kind(type, { ...about, ...more }));

  // A link for a new tab is opened by the extension; a click on a file box opens no window.
  let address = '';
  const lastWord = (event) => {
    const link = event.composedPath().find((each) => each.matches?.('a[href]'));
    if (event.defaultPrevented || !link || !/^https?:/.test(link.href)) return;
    if (!link.target || /^_(self|top|parent)$/.test(link.target)) return;
    event.preventDefault();
    address = link.href;
  };
  window.addEventListener('click', lastWord);

  send(PointerEvent, 'pointerover', pointer);
  send(MouseEvent, 'mouseover');
  send(PointerEvent, 'pointermove', { ...pointer, button: -1 });
  send(MouseEvent, 'mousemove', { button: 0 });
  for (let detail = 1; detail <= (double ? 2 : 1); detail += 1) {
    const buttons = right ? 2 : 1;
    send(PointerEvent, 'pointerdown', { ...pointer, buttons, pressure: 0.5 });
    // As in a real press, a page that takes the mouse press for itself keeps the focus where it is.
    if (send(MouseEvent, 'mousedown', { buttons, detail })) {
      const takes = (each) => each.tabIndex >= 0 || each.isContentEditable;
      let at = target;
      while (at && !(at instanceof HTMLElement && takes(at))) at = at.parentElement ?? at.getRootNode().host;
      const named = target.closest?.('label')?.control;
      if (at) at.focus({ preventScroll: true });
      else if (!named) document.activeElement?.blur?.();
    }
    if (right) send(MouseEvent, 'contextmenu', { buttons });
    send(PointerEvent, 'pointerup', pointer);
    send(MouseEvent, 'mouseup', { detail });
    if (!right) send(PointerEvent, 'click', { ...pointer, detail });
  }
  if (double && !right) send(MouseEvent, 'dblclick', { detail: 2 });
  window.removeEventListener('click', lastWord);
  return { address };
}

/** Types `text` where the cursor is, as the browser's own editing does, so the page hears of it. */
export function insertInPage(text) {
  if (document.execCommand('insertText', false, text)) return;
  let el = document.activeElement;
  while (el?.shadowRoot?.activeElement) el = el.shadowRoot.activeElement;
  // Not every kind of field takes that (a number or date box): then its value is set.
  if (!el?.matches('input,textarea')) return;
  el.value = text;
  el.dispatchEvent(new InputEvent('input', { bubbles: true, composed: true, inputType: 'insertText', data: text }));
  el.dispatchEvent(new Event('change', { bubbles: true }));
}

/** One key press (keys.js), and what the browser does with that key when the page leaves it alone. */
export function keyInPage({ key, code = '', windowsVirtualKeyCode: keyCode = 0, modifiers, text, commands }) {
  const [alt, ctrl, cmd, shift] = [1, 2, 4, 8].map((bit) => Boolean(modifiers & bit));
  let el = document.activeElement ?? document.body;
  while (el.shadowRoot?.activeElement) el = el.shadowRoot.activeElement;
  const about = {
    key,
    code,
    keyCode,
    bubbles: true,
    cancelable: true,
    composed: true,
    view: window,
    altKey: alt,
    ctrlKey: ctrl,
    metaKey: cmd,
    shiftKey: shift,
  };
  const send = (type, more) => el.dispatchEvent(new KeyboardEvent(type, { ...about, ...more }));

  const field = el.matches('input:not([type=checkbox],[type=radio],[type=button],[type=submit]),textarea');
  const edits = field || el.isContentEditable;

  const focusNext = () => {
    const stops = [...document.querySelectorAll('a[href],button,input,select,textarea,summary,[tabindex],[contenteditable]')]
      .filter((each) => each.tabIndex >= 0 && !each.disabled && each.checkVisibility({ visibilityProperty: true }));
    const step = shift ? -1 : 1;
    const at = stops.indexOf(el);
    const next = at < 0 ? (shift ? stops.length - 1 : 0) : (at + step + stops.length) % stops.length;
    stops[next]?.focus();
  };

  const moveCursor = () => {
    const back = /ArrowLeft|ArrowUp|Home/.test(key);
    if (field) {
      const { value, selectionStart: from, selectionEnd: to } = el;
      if (from === null) return;
      const most = value.length;
      const lineStart = value.lastIndexOf('\n', from - 1) + 1;
      const lineEnd = value.indexOf('\n', to) < 0 ? most : value.indexOf('\n', to);
      const column = from - lineStart;
      const spots = {
        ArrowLeft: cmd ? lineStart : from === to || shift ? Math.max(0, from - 1) : from,
        ArrowRight: cmd ? lineEnd : from === to || shift ? Math.min(most, to + 1) : to,
        ArrowUp: lineStart ? Math.min(value.lastIndexOf('\n', lineStart - 2) + 1 + column, lineStart - 1) : 0,
        ArrowDown: lineEnd < most ? Math.min(lineEnd + 1 + column, `${value}\n`.indexOf('\n', lineEnd + 1)) : most,
        Home: lineStart,
        End: lineEnd,
      };
      const spot = spots[key];
      if (!shift) el.setSelectionRange(spot, spot);
      else if (back) el.setSelectionRange(spot, to, 'backward');
      else el.setSelectionRange(from, spot, 'forward');
      return;
    }
    const by = { ArrowUp: 'line', ArrowDown: 'line', Home: 'lineboundary', End: 'lineboundary' }[key];
    getSelection().modify(shift ? 'extend' : 'move', back ? 'backward' : 'forward', by ?? 'character');
  };

  const choose = () => {
    const step = /ArrowUp|ArrowLeft/.test(key) ? -1 : 1;
    let at = el.selectedIndex + step;
    while (el.options[at]?.disabled) at += step;
    if (!el.options[at]) return;
    el.selectedIndex = at;
    el.dispatchEvent(new Event('input', { bubbles: true }));
    el.dispatchEvent(new Event('change', { bubbles: true }));
  };

  const enter = () => {
    if (el.isContentEditable) document.execCommand(shift ? 'insertLineBreak' : 'insertParagraph');
    else if (el.matches('textarea')) document.execCommand('insertText', false, '\n');
    else if (field) el.form?.requestSubmit(el.form.querySelector('[type=submit],button:not([type])'));
    else if (el.matches('a[href],button,summary,[type=button],[type=submit]')) el.click();
  };

  const browserDoes = () => {
    if (commands) {
      if (commands[0] === 'paste') document.execCommand('paste');
      else document.execCommand(commands[0]);
      return;
    }
    if (key === 'Tab') return focusNext();
    if (key === 'Enter') return enter();
    if (key === 'Escape') {
      const dialog = [...document.querySelectorAll('dialog')].findLast((each) => each.matches(':modal'));
      if (dialog?.dispatchEvent(new Event('cancel', { cancelable: true }))) dialog.close();
      return;
    }
    if (edits && key === 'Backspace') return document.execCommand('delete');
    if (edits && key === 'Delete') return document.execCommand('forwardDelete');
    if (/^Arrow/.test(key) && el.matches('select')) return choose();
    if (/^(Arrow|Home$|End$)/.test(key)) {
      if (edits) return moveCursor();
      if (key === 'Home') scrollTo({ top: 0, behavior: 'instant' });
      if (key === 'End') scrollTo({ top: document.documentElement.scrollHeight, behavior: 'instant' });
      return;
    }
    if (text && edits) document.execCommand('insertText', false, text);
  };

  const presses = send('keydown') && (!text || send('keypress', { charCode: text.charCodeAt(0) }));
  if (presses) browserDoes();
  const released = send('keyup');
  // A button or tick box is pressed when the space bar is let go.
  if (presses && released && key === ' ' && el.matches('button,summary,[type=checkbox],[type=radio],[type=button],[type=submit]')) {
    el.click();
  }
}

/** Before a press, in the page's own world: a file window it asks for is noted, not opened. */
export function catchFileRequest() {
  const kept = Symbol.for('solomon.file');
  window[kept]?.stop();
  const proto = HTMLInputElement.prototype;
  const { click, showPicker } = proto;
  const state = { input: null };
  const note = (input) => {
    if (input.type !== 'file' || input.disabled) return false;
    state.input = input;
    return true;
  };
  const onClick = (event) => {
    const [target] = event.composedPath();
    if (target instanceof HTMLInputElement && note(target)) event.preventDefault();
  };
  // Clicked by its label or by the page's script; one that is not on the page is only seen here.
  window.addEventListener('click', onClick, true);
  proto.click = function () {
    if (this.isConnected || !note(this)) click.call(this);
  };
  proto.showPicker = function () {
    if (!note(this)) showPicker.call(this);
  };
  state.stop = () => {
    window.removeEventListener('click', onClick, true);
    Object.assign(proto, { click, showPicker });
  };
  window[kept] = state;
}

/** After a press, in the page's own world: whether the page asked for a file. */
export function fileRequested() {
  const state = window[Symbol.for('solomon.file')];
  state?.stop();
  return Boolean(state?.input);
}

/** Puts `files` in the box the page `asked` with, or else the one `findFileInput` left in `fileInput`. */
export function giveFilesInPage(files, asked) {
  const input = asked ? window[Symbol.for('solomon.file')]?.input : globalThis.fileInput;
  if (!input || (files.length > 1 && !input.multiple)) return { taken: false };
  const held = new DataTransfer();
  for (const { name, kind, base64 } of files) {
    const bytes = Uint8Array.from(atob(base64), (letter) => letter.charCodeAt(0));
    held.items.add(new File([bytes], name, { type: kind }));
  }
  input.files = held.files;
  input.dispatchEvent(new Event('input', { bubbles: true }));
  input.dispatchEvent(new Event('change', { bubbles: true }));
  return { taken: input.files.length === files.length };
}
