const key = 'chunmomo:hd:v1:';
const dataset = 'production:';
function storageKey(name) { return key + (name === 'theme' ? '' : dataset) + name; }
function read(name, fallback) {
    try {
        return JSON.parse(localStorage.getItem(storageKey(name)) ?? 'null') ?? fallback;
    }
    catch {
        return fallback;
    }
}
function write(name, value) {
    try {
        localStorage.setItem(storageKey(name), JSON.stringify(value));
    }
    catch { /* Browsing works with storage disabled. */ }
}
export function favorites() {
    const value = read('favorites', []);
    return Array.isArray(value) ? value.filter((v) => typeof v === 'string' && /^[a-z0-9][a-z0-9_-]{0,63}$/.test(v)) : [];
}
export function toggleFavorite(id) {
    const value = new Set(favorites());
    if (value.has(id))
        value.delete(id);
    else
        value.add(id);
    write('favorites', [...value]);
    return value.has(id);
}
export function history() {
    const value = read('history', []);
    return Array.isArray(value) ? value.filter((v) => !!v && typeof v === 'object'
        && 'id' in v && typeof v.id === 'string' && /^[a-z0-9][a-z0-9_-]{0,63}$/.test(v.id)
        && 'visitedAt' in v && typeof v.visitedAt === 'string').slice(0, 50) : [];
}
export function visit(id) {
    write('history', [{ id, visitedAt: new Date().toISOString() }, ...history().filter(v => v.id !== id)].slice(0, 50));
}
export function theme() {
    const value = read('theme', null);
    return value === 'light' || value === 'dark' ? value : matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
}
export function saveTheme(value) { write('theme', value); }
