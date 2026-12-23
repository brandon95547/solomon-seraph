// The keys a page is sent, as Screen Pilot names them (its extension/browser/keys.js).
const MODIFIERS = {
  alt: { bit: 1, key: 'Alt' },
  option: { bit: 1, key: 'Alt' },
  ctrl: { bit: 2, key: 'Control' },
  control: { bit: 2, key: 'Control' },
  cmd: { bit: 4, key: 'Meta' },
  command: { bit: 4, key: 'Meta' },
  meta: { bit: 4, key: 'Meta' },
  super: { bit: 4, key: 'Meta' },
  shift: { bit: 8, key: 'Shift' },
};
const CTRL = 2;
const META = 4;
const SHIFT = 8;

const NAMED = {
  enter: { key: 'Enter', code: 'Enter', windowsVirtualKeyCode: 13, text: '\r' },
  tab: { key: 'Tab', code: 'Tab', windowsVirtualKeyCode: 9 },
  escape: { key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 },
  backspace: { key: 'Backspace', code: 'Backspace', windowsVirtualKeyCode: 8 },
  delete: { key: 'Delete', code: 'Delete', windowsVirtualKeyCode: 46 },
  space: { key: ' ', code: 'Space', windowsVirtualKeyCode: 32, text: ' ' },
  arrowleft: { key: 'ArrowLeft', code: 'ArrowLeft', windowsVirtualKeyCode: 37 },
  arrowup: { key: 'ArrowUp', code: 'ArrowUp', windowsVirtualKeyCode: 38 },
  arrowright: { key: 'ArrowRight', code: 'ArrowRight', windowsVirtualKeyCode: 39 },
  arrowdown: { key: 'ArrowDown', code: 'ArrowDown', windowsVirtualKeyCode: 40 },
  home: { key: 'Home', code: 'Home', windowsVirtualKeyCode: 36 },
  end: { key: 'End', code: 'End', windowsVirtualKeyCode: 35 },
  pageup: { key: 'PageUp', code: 'PageUp', windowsVirtualKeyCode: 33 },
  pagedown: { key: 'PageDown', code: 'PageDown', windowsVirtualKeyCode: 34 },
};
const ALIASES = {
  return: 'enter',
  esc: 'escape',
  left: 'arrowleft',
  up: 'arrowup',
  right: 'arrowright',
  down: 'arrowdown',
  page_up: 'pageup',
  page_down: 'pagedown',
};

// A Mac runs these from the menu bar, so the key press has to name the command itself.
const MAC_COMMANDS = { a: 'selectAll', c: 'copy', v: 'paste', x: 'cut', z: 'undo' };

/** `"shift"` or `"ctrl+shift"` as Chrome's modifier bits. */
export function modifierBits(chord = '') {
  return chord
    .split('+')
    .filter(Boolean)
    .reduce((bits, name) => {
      const modifier = MODIFIERS[name.trim().toLowerCase()];
      if (!modifier) throw new Error(`"${name}" is not a modifier key.`);
      return bits | modifier.bit;
    }, 0);
}

function describeKey(name) {
  const lower = name.toLowerCase();
  const named = NAMED[ALIASES[lower] ?? lower];
  if (named) return named;
  const functionKey = /^f([1-9]|1[0-2])$/.exec(lower);
  if (functionKey) {
    const label = `F${functionKey[1]}`;
    return { key: label, code: label, windowsVirtualKeyCode: 111 + Number(functionKey[1]) };
  }
  if ([...name].length !== 1) throw new Error(`"${name}" is not a key.`);
  const upper = name.toUpperCase();
  const isLetter = /^[A-Z]$/.test(upper);
  const isDigit = /^\d$/.test(name);
  return {
    key: name,
    text: name,
    ...(isLetter && { code: `Key${upper}` }),
    ...(isDigit && { code: `Digit${name}` }),
    ...((isLetter || isDigit) && { windowsVirtualKeyCode: upper.charCodeAt(0) }),
  };
}

/** `"cmd+a"`, `"Enter"` or `"Backspace Backspace"` as the key presses Chrome is asked for. */
export function parseKeys(keys, { mac }) {
  return keys
    .trim()
    .split(/\s+/)
    .map((chord) => {
      // In "ctrl++" the last key is the plus sign itself.
      const parts =
        chord === '+' ? ['+'] : chord.endsWith('++') ? [...chord.slice(0, -2).split('+'), '+'] : chord.split('+');
      const key = describeKey(parts.at(-1));
      let modifiers = modifierBits(parts.slice(0, -1).join('+'));
      const command = mac && MAC_COMMANDS[key.key.toLowerCase()];
      if (command && modifiers & CTRL) modifiers = (modifiers & ~CTRL) | META;
      const { text, ...press } = key;
      const types = text && !(modifiers & ~SHIFT);
      return {
        ...press,
        modifiers,
        ...(types && { text: modifiers & SHIFT ? text.toUpperCase() : text }),
        ...(command && modifiers === META && { commands: [command] }),
      };
    });
}
