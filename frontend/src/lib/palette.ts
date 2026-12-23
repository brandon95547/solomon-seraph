/** A color from the palette in index.css, for code that draws on a canvas. Read once. */
const cache = new Map<string, string>();

export function paletteColor(name: string): string {
  let c = cache.get(name);
  if (!c) {
    c = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    if (c) cache.set(name, c);
  }
  return c || '#8b5cf6';
}
