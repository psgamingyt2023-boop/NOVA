/**
 * NOVA runs on Windows: a shortcut hint must say Ctrl there, not ⌘.
 *
 * The app is used on his laptop first and on a phone second, so every hint that names a
 * key goes through here instead of writing a Mac glyph into the UI.
 */
export const isMac = (): boolean =>
  typeof navigator !== 'undefined' && /mac/i.test(navigator.platform || '');

/** The modifier this machine actually uses, for a hint like "Ctrl+K". */
export const modKey = (): string => (isMac() ? '⌘' : 'Ctrl');

/** "Ctrl+K" on Windows and Linux, "⌘K" on a Mac. */
export const shortcut = (key: string): string => (isMac() ? `⌘${key}` : `Ctrl+${key}`);
