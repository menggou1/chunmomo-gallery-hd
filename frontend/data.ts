import { legacyLayout } from './legacy-layout.js';
/** HD v1 -> legacy view model. The renderer and CSS retain the legacy layout. */
interface Asset { url: string; width: number; height: number; bytes: number; sha256: string }
interface Photo { name: string; position: number; sourceSHA256?: string; historicalMetadata?: { sha256: string }; mediaType?: 'image' | 'video'; durationMs?: number; variants: Record<string, Asset> }
interface HDAlbum { id: string; title: string; photos: Photo[] }
interface HDIndex { schemaVersion: number; albums: HDAlbum[] }
export interface AlbumSummary {
  id: string; name: string; releaseTag: string; cover: string; imageCount: number; videoCount: number;
  totalBytes: number; tags: string[];
}
export interface Picture {
  mediaType: 'image' | 'video'; durationMs?: number; metadataChecked: boolean; filename: string; thumbnail: string; width: number; height: number; variants: Record<string, Asset>;
}
export interface Album extends AlbumSummary { images: Picture[] }
export interface Catalog { repository: string; albums: AlbumSummary[] }

export function assetUrl(_repository: string, _tag: string, url: string): string {
  if (/^assets\/(?:[0-9a-f]{64}|[0-9]{3,}-(?:original|preview|thumbnail))\.(jpg|png|webp|mp4)$/.test(url)
    || /^https:\/\/github\.com\/menggou1\/chunmomo-gallery-hd\/releases\/download\/[A-Za-z0-9][A-Za-z0-9._-]*\/(?:[0-9a-f]{64}|[0-9]{3,}-(?:original|preview|thumbnail))\.(jpg|png|webp|mp4)$/.test(url)) return url;
  throw new Error('资源地址格式不正确');
}
export function parseCatalog(value: unknown): Catalog {
  const candidate = value as HDIndex;
  if (candidate?.schemaVersion !== 1 || !Array.isArray(candidate.albums)) throw new Error('相册索引格式不兼容，请更新应用或联系维护者');
  const ids = new Set<string>();
  for (const album of candidate.albums) {
    if (!/^[a-z0-9][a-z0-9_-]{0,63}$/.test(album.id) || ids.has(album.id) || typeof album.title !== 'string'
      || !Array.isArray(album.photos) || !album.photos.length) throw new Error('相册索引内容不一致');
    ids.add(album.id);
    for (const photo of album.photos) {
      if (photo.mediaType === 'video' && (!(photo.durationMs! > 0) || !photo.variants?.original?.url.endsWith('.mp4') || !photo.variants?.preview?.url.endsWith('.mp4'))) throw new Error('视频索引内容不一致');
      if (photo.mediaType !== undefined && photo.mediaType !== 'image' && photo.mediaType !== 'video') throw new Error('媒体类型不正确');
      if (typeof photo.name !== 'string') throw new Error('图片索引内容不一致');
      for (const key of ['thumbnail', 'preview', 'original']) {
        const asset = photo.variants?.[key];
        if (!asset || !(asset.width > 0 && asset.height > 0)) throw new Error('图片索引内容不一致');
        assetUrl('', '', asset.url);
        if (asset.url.endsWith('.mp4') !== (photo.mediaType === 'video' && key !== 'thumbnail')) throw new Error('媒体与附件类型不一致');
      }
    }
  }
  const index = candidate;
  return { repository: '', albums: index.albums.map(album => ({
    id: album.id, name: album.title, releaseTag: '', cover: album.photos[0].variants.thumbnail.url,
    imageCount: album.photos.length, videoCount: album.photos.filter(photo => photo.mediaType === 'video').length, totalBytes: album.photos.reduce((n, p) => n + p.variants.original.bytes, 0), tags: []
  })) };
}
export function parseAlbum(value: unknown, summary: AlbumSummary): Album {
  const album = value as HDAlbum;
  const parsed = parseCatalog({ schemaVersion: 1, albums: [album] }).albums[0];
  if (album?.id !== summary.id || parsed.name !== summary.name || album.photos.length !== summary.imageCount || parsed.videoCount !== summary.videoCount) throw new Error('相册索引与总索引不一致');
  // Keep the reference frame geometry: older resized assets rounded dimensions
  // differently. Only use real reference metadata when the complete count agrees.
  const layout = legacyLayout[album.id];
  const useReference = layout?.length === album.photos.length && !album.photos.some(photo => photo.mediaType === 'video');
  return { ...summary, images: album.photos.map(photo => ({
    mediaType: photo.mediaType ?? 'image', durationMs: photo.durationMs, metadataChecked: photo.mediaType !== 'video' && (typeof photo.sourceSHA256 === 'string' || typeof photo.historicalMetadata?.sha256 === 'string'),
    filename: photo.mediaType === 'video' ? photo.name : `${String(photo.position).padStart(3, '0')}.webp`, thumbnail: photo.variants.thumbnail.url,
    width: useReference ? layout[photo.position - 1][0] : photo.variants.original.width,
    height: useReference ? layout[photo.position - 1][1] : photo.variants.original.height, variants: photo.variants
  })) };
}
export async function loadJson(path: string): Promise<unknown> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 15000);
  try {
    const response = await fetch(path === 'albums.json' ? './index.json' : `./${path}`,  { signal: controller.signal, cache: 'no-cache' });
    if (!response.ok) throw new Error(`索引暂时无法加载（${response.status}）`);
    return await response.json();
  } finally { clearTimeout(timer); }
}

export function selectAlbums(albums: AlbumSummary[], query: string, tag: string, sort: string): AlbumSummary[] {
  const term = query.trim().toLocaleLowerCase();
  return albums.filter(a => (!term || `${a.id} ${a.name}`.toLocaleLowerCase().includes(term))
    && (!tag || a.tags.includes(tag))).sort((a, b) => sort === 'name'
      ? a.name.localeCompare(b.name, 'zh-CN') : sort === 'count' ? b.imageCount - a.imageCount || Number(a.id) - Number(b.id)
        : sort === 'newest' ? Number(b.id) - Number(a.id) : Number(a.id) - Number(b.id));
}
