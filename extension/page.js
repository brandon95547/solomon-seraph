// What runs inside the page. Each function is handed to the page whole, so it can use
// nothing from this file but its own arguments. They share one thing across calls, in
// the extension's own world of the page: `solomonItems`, the controls last listed.

/** The page's controls a person could use, numbered in the order given, and its text. */
export function listInPage(limit) {
  const CONTROLS =
    'a[href],button,input,select,textarea,summary,[contenteditable=""],[contenteditable="true"],' +
    '[role="button"],[role="link"],[role="checkbox"],[role="radio"],[role="switch"],[role="tab"],' +
    '[role="menuitem"],[role="menuitemcheckbox"],[role="menuitemradio"],[role="option"],' +
    '[role="combobox"],[role="textbox"],[role="searchbox"],[role="slider"],[role="treeitem"]';
  const TYPES = {
    a: 'Hyperlink',
    link: 'Hyperlink',
    button: 'Button',
    summary: 'Button',
    select: 'ComboBox',
    combobox: 'ComboBox',
    textarea: 'Edit',
    textbox: 'Edit',
    searchbox: 'Edit',
    checkbox: 'CheckBox',
    switch: 'CheckBox',
    menuitemcheckbox: 'CheckBox',
    radio: 'RadioButton',
    menuitemradio: 'RadioButton',
    tab: 'TabItem',
    menuitem: 'MenuItem',
    option: 'ListItem',
    treeitem: 'ListItem',
    slider: 'Slider',
  };
  const BUTTON_INPUTS = new Set(['button', 'submit', 'reset', 'image']);
  const clean = (text) => (text ?? '').replace(/\s+/g, ' ').trim();

  const all = (root) => {
    const found = [...root.querySelectorAll(CONTROLS)];
    for (const host of root.querySelectorAll('*')) if (host.shadowRoot) found.push(...all(host.shadowRoot));
    return found;
  };

  const typeOf = (el) => {
    const tag = el.tagName.toLowerCase();
    const role = el.getAttribute('role');
    if (role && TYPES[role]) return TYPES[role];
    if (el.isContentEditable) return 'Edit';
    if (tag === 'input') {
      if (el.type === 'checkbox') return 'CheckBox';
      if (el.type === 'radio') return 'RadioButton';
      if (el.type === 'range') return 'Slider';
      return BUTTON_INPUTS.has(el.type) ? 'Button' : 'Edit';
    }
    if (tag === 'img') return 'Image';
    return TYPES[tag] ?? 'Button';
  };

  const nameOf = (el, type) => {
    const labelledBy = (el.getAttribute('aria-labelledby') ?? '')
      .split(/\s+/)
      .map((id) => el.ownerDocument.getElementById(id)?.textContent ?? '')
      .join(' ');
    const names = [
      el.getAttribute('aria-label'),
      labelledBy,
      el.labels?.[0]?.textContent,
      type === 'Edit' ? el.getAttribute('placeholder') : el.innerText,
      BUTTON_INPUTS.has(el.type) ? el.value : '',
      el.getAttribute('title'),
      el.getAttribute('alt'),
      el.querySelector?.('img[alt]')?.getAttribute('alt'),
      el.getAttribute('placeholder'),
      el.getAttribute('name'),
    ];
    return (names.map(clean).find(Boolean) ?? '').slice(0, 90);
  };

  // A tick box is often an unseen input with a drawn one beside it: that is what gets the click.
  const seenPart = (el) => {
    // Too small to see, or parked off the page's left or top edge, where no scrolling reaches.
    const unseen = (box) => box.width < 4 || box.height < 4 || box.right + scrollX <= 0 || box.bottom + scrollY <= 0;
    if (!unseen(el.getBoundingClientRect()) && getComputedStyle(el).opacity !== '0') return el;
    if (el.type !== 'checkbox' && el.type !== 'radio') return null;
    const stand = el.labels?.[0] ?? el.parentElement;
    return stand && !unseen(stand.getBoundingClientRect()) ? stand : null;
  };

  const atPoint = (x, y) => {
    let el = document.elementFromPoint(x, y);
    while (el?.shadowRoot?.elementFromPoint(x, y) && el.shadowRoot.elementFromPoint(x, y) !== el) {
      el = el.shadowRoot.elementFromPoint(x, y);
    }
    return el;
  };
  const within = (outer, inner) => {
    for (let at = inner; at; at = at.parentNode ?? at.host) if (at === outer) return true;
    return false;
  };

  const wide = innerWidth;
  const tall = innerHeight;
  const inView = [];
  const beyond = [];
  let password = false;
  // A picture big enough to be one (not an icon) is listed too: to open, right-click or save.
  const pictures = [...document.querySelectorAll('img')].filter((img) => img.width >= 100 && img.height >= 100);
  for (const el of [...all(document), ...pictures]) {
    if (el.type === 'hidden' || el.type === 'file' || !el.checkVisibility()) continue;
    if (getComputedStyle(el).visibility === 'hidden') continue;
    if (el.type === 'password') password = true;
    const part = seenPart(el);
    if (!part) continue;
    const box = part.getBoundingClientRect();
    const type = typeOf(el);
    const name = nameOf(el, type);
    const item = { el, part, type, name, box };
    const x = box.left + box.width / 2;
    const y = box.top + box.height / 2;
    if (x < 0 || y < 0 || x > wide || y > tall) {
      beyond.push(item);
      continue;
    }
    // Something else lies over it there (a panel, a dialog): a person could not click it.
    const top = atPoint(x, y);
    if (top && !within(part, top) && !within(top, part) && !within(el, top)) continue;
    inView.push(item);
  }
  // A control inside another listed one (a button's icon link) is the same click: keep the outer.
  const outerOnly = (items) =>
    items.filter(({ el }) => !items.some((other) => other.el !== el && other.el.contains(el)));
  const items = [...outerOnly(inView), ...outerOnly(beyond)].slice(0, limit);
  globalThis.solomonItems = items.map(({ el, part }) => ({ el, part }));

  const stateOf = ({ el, type }) => {
    const states = [];
    if (type === 'CheckBox' || type === 'RadioButton') {
      const on = el.checked ?? el.getAttribute('aria-checked') === 'true';
      states.push(on ? 'on' : 'off');
    }
    if (el.disabled || el.getAttribute('aria-disabled') === 'true') states.push('disabled');
    if (el.getAttribute('aria-expanded') === 'true') states.push('open');
    if (el.getAttribute('aria-selected') === 'true') states.push('selected');
    if (type === 'Edit' && el.type !== 'password') {
      const held = clean(el.value ?? el.innerText).slice(0, 60);
      if (held) states.push(`holds "${held}"`);
    }
    return states.join(', ');
  };

  // The words on screen, in reading order, for what is not a control: a post, a comment, a count.
  const words = [];
  let room = 3000;
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node && room > 0; node = walker.nextNode()) {
    const text = clean(node.nodeValue);
    const parent = node.parentElement;
    if (text.length < 2 || !parent || /^(script|style|noscript)$/i.test(parent.tagName)) continue;
    const box = parent.getBoundingClientRect();
    if (box.bottom < 0 || box.top > tall || box.width < 2 || !parent.checkVisibility()) continue;
    words.push(text);
    room -= text.length;
  }

  return {
    password,
    below: beyond.length,
    scroll: { at: Math.round(scrollY), most: Math.round(document.documentElement.scrollHeight - tall) },
    text: words.join(' | ').slice(0, 3000),
    items: items.map((item) => ({ type: item.type, name: item.name, state: stateOf(item) })),
  };
}

/** Where to click for item `number`, brought into view first; or why it can't be clicked. */
export function aimInPage(number) {
  const item = globalThis.solomonItems?.[number - 1];
  if (!item) return { error: `There is no item #${number}. Call desktop_elements to see the numbered list.` };
  const { el, part } = item;
  if (!el.isConnected) {
    return { error: `Item #${number} is no longer on the page. Call desktop_elements again.` };
  }
  part.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' });
  const box = part.getBoundingClientRect();
  const point = { x: box.left + box.width / 2, y: box.top + box.height / 2 };
  const within = (outer, inner) => {
    for (let at = inner; at; at = at.parentNode ?? at.host) if (at === outer) return true;
    return false;
  };
  let top = document.elementFromPoint(point.x, point.y);
  while (top?.shadowRoot?.elementFromPoint(point.x, point.y)) {
    const inner = top.shadowRoot.elementFromPoint(point.x, point.y);
    if (inner === top) break;
    top = inner;
  }
  if (top && !within(part, top) && !within(top, part) && !within(el, top)) {
    const over = (top.getAttribute('aria-label') || top.innerText || top.tagName).replace(/\s+/g, ' ').trim();
    return { error: `Item #${number} is covered by “${over.slice(0, 60)}”. Close that or click it first.` };
  }
  globalThis.solomonAimed = el;
  return { point, typed: el.matches('input,textarea,select') || el.isContentEditable };
}

/** What the page looks like now, to tell what an action changed. */
export function observeInPage() {
  const clean = (text) => (text ?? '').replace(/\s+/g, ' ').trim();
  const label = (el) => {
    if (!el || el === document.body) return '';
    const name = clean(
      el.getAttribute('aria-label') || el.labels?.[0]?.textContent || el.getAttribute('placeholder') || el.innerText,
    ).slice(0, 60);
    const kind =
      el.matches('input,textarea') || el.isContentEditable
        ? 'Edit'
        : el.getAttribute('role') || el.tagName.toLowerCase();
    return name ? `${kind} “${name}”` : kind;
  };
  let focus = document.activeElement;
  while (focus?.shadowRoot?.activeElement) focus = focus.shadowRoot.activeElement;
  const dialogs = [
    ...document.querySelectorAll('dialog[open],[aria-modal="true"],[role="dialog"],[role="alertdialog"]'),
  ]
    .filter((el) => el.checkVisibility())
    .map((el) =>
      clean(el.getAttribute('aria-label') || el.querySelector('h1,h2,h3,[role="heading"]')?.textContent).slice(0, 60),
    );
  const menus = [...document.querySelectorAll('[role="menu"],[role="listbox"]')].filter((el) =>
    el.checkVisibility(),
  ).length;
  const aimed = globalThis.solomonAimed;
  const held = (el) => (el?.matches?.('input,textarea,select') ? el.value : el?.isContentEditable ? el.innerText : null);
  return {
    address: location.href,
    title: document.title,
    focus: label(focus),
    dialogs,
    menus,
    words: document.body.innerText.length,
    scrolled: Math.round(scrollY),
    controls: document.querySelectorAll('a[href],button,input,[role="button"],[role="menuitem"],[role="option"]')
      .length,
    checked: aimed?.isConnected ? (aimed.checked ?? aimed.getAttribute('aria-checked')) : null,
    open: aimed?.isConnected ? aimed.getAttribute('aria-expanded') : null,
    field: held(focus),
    // Focus landing on the very thing that was pressed is no news.
    onAimed: Boolean(aimed) && focus === aimed,
  };
}

/** The field that has the cursor: its name, whether it takes typing, and what it holds. */
export function cursorInPage(selectAll) {
  let el = document.activeElement;
  while (el?.shadowRoot?.activeElement) el = el.shadowRoot.activeElement;
  const typed = el && (el.matches('input:not([type=checkbox]):not([type=radio]),textarea') || el.isContentEditable);
  if (!typed) return { typed: false };
  const fill = el.autocomplete ?? '';
  const password = el.type === 'password' || /\b(current|new)-password/.test(fill);
  // A password may be typed into a page this Mac serves (a test login), never a website's.
  const local = ['localhost', '127.0.0.1', '[::1]'].includes(location.hostname);
  const secret = /\b(cc-|one-time-code)/.test(fill) || (password && !local);
  if (selectAll && !secret) {
    if (el.select) el.select();
    else getSelection().selectAllChildren(el);
  }
  const name = (
    el.getAttribute('aria-label') ||
    el.labels?.[0]?.textContent ||
    el.getAttribute('placeholder') ||
    el.name ||
    ''
  )
    .replace(/\s+/g, ' ')
    .trim();
  return { typed: true, secret, name: name.slice(0, 60), holds: secret || password ? '' : (el.value ?? el.innerText ?? '') };
}

/** Where each listed item is now, for the numbers drawn on a picture of the page. */
export function boxesInPage() {
  return {
    scale: devicePixelRatio,
    boxes: (globalThis.solomonItems ?? []).map(({ part }) => {
      if (!part.isConnected) return null;
      const box = part.getBoundingClientRect();
      return [Math.round(box.left), Math.round(box.top), Math.round(box.width), Math.round(box.height)];
    }),
  };
}

/** Scrolls what a person would be scrolling, by most of a screen; says whether anything moved. */
export function scrollInPage(direction) {
  const scrolls = (el) => el.scrollHeight > el.clientHeight + 40 && /auto|scroll/.test(getComputedStyle(el).overflowY);
  // An open dialog's own scroller first, then the page, then the biggest scroller on screen.
  const dialog = [...document.querySelectorAll('dialog[open],[aria-modal="true"],[role="dialog"]')].findLast((el) =>
    el.checkVisibility(),
  );
  const inner = [...(dialog ?? document).querySelectorAll('*')]
    .filter((el) => el.clientHeight > 200 && scrolls(el))
    .sort((one, other) => other.clientHeight * other.clientWidth - one.clientHeight * one.clientWidth);
  const page = document.scrollingElement;
  const candidates = dialog ? inner : [page, ...inner];
  const step = Math.round(innerHeight * 0.85) * (direction === 'up' ? -1 : 1);
  for (const el of candidates) {
    const before = el.scrollTop;
    el.scrollBy({ top: step, behavior: 'instant' });
    if (el.scrollTop !== before) return { moved: true };
  }
  return { moved: false };
}

/** The picture that item `number` is or holds: its address and what it is called. */
export function pictureInPage(number) {
  const el = globalThis.solomonItems?.[number - 1]?.el;
  if (!el?.isConnected) return { error: `There is no item #${number} on the page now. Call desktop_elements again.` };
  const drawn = (img) => img.width * img.height;
  const img = el.matches('img')
    ? el
    : [...el.querySelectorAll('img')].sort((one, other) => drawn(other) - drawn(one))[0];
  const painted = /url\(["']?([^"')]+)/.exec(getComputedStyle(el).backgroundImage)?.[1];
  const address = img?.currentSrc || img?.src || painted;
  if (!address) return { error: `Item #${number} is not a picture and holds none.` };
  return {
    address: new URL(address, location.href).href,
    name: (img?.alt ?? '').replace(/\s+/g, ' ').trim().slice(0, 60),
  };
}

/** A picture's own bytes, for one the page made itself (blob: or data:), which only the page can read. */
export async function bytesInPage(address) {
  // With the user's sign-in, as the page itself would ask for it.
  const blob = await (await fetch(address, { credentials: 'include' })).blob();
  const bytes = new Uint8Array(await blob.arrayBuffer());
  let text = '';
  for (let at = 0; at < bytes.length; at += 32768) text += String.fromCharCode(...bytes.subarray(at, at + 32768));
  return { base64: btoa(text), kind: blob.type };
}

/** The file input a file should go to, left in `fileInput`. As Screen Pilot finds it. */
export function findFileInput() {
  const open = (element) => element.checkVisibility();
  const dialogs = [
    ...document.querySelectorAll('dialog[open], [aria-modal="true"], [role="dialog"], [role="alertdialog"]'),
  ].filter(open);
  // The input itself is often hidden, but what it sits in is on screen.
  const inputs = (root) =>
    [...root.querySelectorAll('input[type="file"]:not(:disabled)')].filter((input) => open(input.parentElement));
  // With a dialog open, the file is for the dialog, never for the page behind it.
  const scope = dialogs.findLast((dialog) => inputs(dialog).length) ?? (dialogs.length ? null : document);
  const found = scope ? inputs(scope) : [];
  if (!found.length) return { found: 0 };
  // Of several, the one nearest the field in use: the one that shares the most parents with it.
  const parents = (element) => {
    const list = [];
    for (let at = element; at; at = at.parentElement) list.push(at);
    return list;
  };
  const focus = new Set(parents(document.activeElement ?? document.body));
  const shared = (input) => parents(input).filter((parent) => focus.has(parent)).length;
  const ranked = found
    .map((input) => ({ input, shared: shared(input) }))
    .sort((one, other) => other.shared - one.shared);
  if (ranked.length > 1 && ranked[0].shared === ranked[1].shared) return { found: ranked.length };
  globalThis.fileInput = ranked[0].input;
  return { found: 1, several: ranked[0].input.multiple };
}
