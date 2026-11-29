export type Theme = 'light' | 'dark';
interface HistoryEntry { id: string; visitedAt: string }
const key = 'chunmomo:hd:v1:';
const dataset = 'production:';
function storageKey(name: string) { return key + (name === 'theme' ? '' : dataset) + name; }
function read<T>(name: string, fallback: T): T {
  try { return JSON.parse(localStorage.getItem(storageKey(name)) ?? 'null') ?? fallback; } catch { return fallback; }
}
function write(name: string, value: unknown) {
  try { localStorage.setItem(storageKey(name), JSON.stringify(value)); } catch { /* Browsing works with storage disabled. */ }
}
export function favorites(): string[] {
  const value = read<unknown>('favorites', []);
  return Array.isArray(value) ? value.filter((v): v is string => typeof v === 'string' && /^[a-z0-9][a-z0-9_-]{0,63}$/.test(v)) : [];
}
export function toggleFavorite(id: string): boolean {
  const value = new Set(favorites());
  if (value.has(id)) value.delete(id); else value.add(id);
  write('favorites', [...value]);
  return value.has(id);
}
export function history(): HistoryEntry[] {
  const value = read<unknown>('history', []);
  return Array.isArray(value) ? value.filter((v): v is HistoryEntry => !!v && typeof v === 'object'
    && 'id' in v && typeof v.id === 'string' && /^[a-z0-9][a-z0-9_-]{0,63}$/.test(v.id)
    && 'visitedAt' in v && typeof v.visitedAt === 'string').slice(0, 50) : [];
}
export function visit(id: string) {
  write('history', [{ id, visitedAt: new Date().toISOString() }, ...history().filter(v => v.id !== id)].slice(0, 50));
}
export function theme(): Theme {
  const value = read<unknown>('theme', null);
  return value === 'light' || value === 'dark' ? value : matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
}
export function saveTheme(value: Theme) { write('theme', value); }
