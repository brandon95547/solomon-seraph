import { describe, expect, it } from 'vitest';
import { DEFAULTS, readSettings } from './settings';

describe('readSettings', () => {
  it('starts on the defaults when nothing is saved or the blob is broken', () => {
    expect(readSettings(null)).toEqual(DEFAULTS);
    expect(readSettings('{nope')).toEqual(DEFAULTS);
  });

  it('keeps the saved look and drops settings the HUD no longer has', () => {
    const saved = JSON.stringify({ solomon: 3, accent: 'gold', orb: 'classic', wakeWord: true, lang: 'en-US' });
    expect(readSettings(saved)).toEqual({ accent: 'gold', orb: 'classic' });
  });

  it('puts settings from before Solomon back on its violet', () => {
    expect(readSettings(JSON.stringify({ accent: 'gold' })).accent).toBe('solomon');
  });

  it('ignores an accent or orb style that no longer exists', () => {
    expect(readSettings(JSON.stringify({ solomon: 3, accent: 'crimson', orb: 'humanoid' }))).toEqual(DEFAULTS);
  });
});
