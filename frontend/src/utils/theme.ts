import { useSyncExternalStore } from 'react';

export type Theme = 'light' | 'dark';

/** Also read by the inline script in index.html, which sets the theme before the first paint. */
const STORAGE_KEY = 'classoverflow_theme';
const BAR_COLOR: Record<Theme, string> = { light: '#ffffff', dark: '#1f1d1a' };

const root = document.documentElement;
const systemDark = window.matchMedia('(prefers-color-scheme: dark)');
const listeners = new Set<() => void>();

const readChoice = (): Theme | null => {
  try {
    const stored = localStorage.getItem(STORAGE_KEY);
    return stored === 'light' || stored === 'dark' ? stored : null;
  } catch {
    return null; // Storage is blocked: follow the system.
  }
};

const getTheme = (): Theme => (root.dataset.theme === 'dark' ? 'dark' : 'light');

const apply = (theme: Theme): void => {
  root.dataset.theme = theme;
  document.querySelector('meta[name="theme-color"]')?.setAttribute('content', BAR_COLOR[theme]);
  listeners.forEach((notify) => notify());
};

const applyPreferred = (): void => apply(readChoice() ?? (systemDark.matches ? 'dark' : 'light'));

// Until someone chooses, the app follows the system; a choice made in one tab reaches the others.
systemDark.addEventListener('change', applyPreferred);
window.addEventListener('storage', (event) => {
  if (event.key === STORAGE_KEY || event.key === null) applyPreferred();
});

export const toggleTheme = (): void => {
  const next: Theme = getTheme() === 'dark' ? 'light' : 'dark';
  try {
    localStorage.setItem(STORAGE_KEY, next);
  } catch {
    // Storage is blocked: the choice lasts until the page is reloaded.
  }
  apply(next);
};

const subscribe = (notify: () => void) => {
  listeners.add(notify);
  return () => {
    listeners.delete(notify);
  };
};

/** The <html data-theme> attribute is the single source of truth; this reads it. */
export const useTheme = (): Theme => useSyncExternalStore(subscribe, getTheme);
