import { assetUrl, loadJson, parseAlbum, parseCatalog, selectAlbums } from './data.js';
import { favorites, history, saveTheme, theme, toggleFavorite, visit } from './storage.js';
import { button, element, imageFrame, pruneImages } from './ui.js';
const app = document.querySelector('#app');
document.documentElement.dataset.theme = theme();
const header = element('header', 'header');
const brand = element('a', 'brand', 'Chunmomo Gallery');
brand.href = '#';
const nav = element('nav', 'nav');
nav.setAttribute('aria-label', '主导航');
const all = element('a', 'nav-link', '全部相册');
all.href = '#';
const saved = element('a', 'nav-link', '我的收藏');
saved.href = '#favorites';
const recent = element('a', 'nav-link', '最近浏览');
recent.href = '#history';
const themeButton = button('切换主题', () => {
    const value = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
    document.documentElement.dataset.theme = value;
    saveTheme(value);
}, 'theme-button');
themeButton.setAttribute('aria-label', '切换深浅色主题');
nav.append(all, saved, recent, themeButton);
header.append(brand, nav);
const main = element('main');
main.id = 'main';
const footer = element('footer', 'footer');
const source = element('a', '', '源码仓库');
source.href = 'https://github.com/menggou1/chunmomo-gallery-hd';
const copyright = element('a', '', '版权声明');
copyright.href = 'https://github.com/menggou1/chunmomo-gallery-hd#权利与联系';
footer.append(source, copyright);
const skip = element('a', 'skip-link', '跳到内容');
skip.href = '#main';
app.append(skip, header, main, footer);
let catalog;
let generation = 0;
let closePreview;
let photoLayout;
let query = '', tag = '', sort = 'oldest';
let displayMode = 'waterfall';
const pageSize = 24;
let page = 1;
let previousMode = '';
function failure(error, retry) {
    const box = element('div', 'message');
    box.setAttribute('role', 'alert');
    box.append(element('h2', '', '暂时无法展示'), element('p', '', error instanceof Error ? error.message : '网络连接出现问题'), button('重新加载', retry, 'primary'));
    main.replaceChildren(box);
}
function favoriteButton(album, onChange) {
    const control = button('', () => {
        toggleFavorite(album.id);
        update();
        onChange?.();
    }, 'favorite');
    function update() {
        const active = favorites().includes(album.id);
        control.textContent = active ? '♥' : '♡';
        control.setAttribute('aria-label', `${active ? '取消收藏' : '收藏'} ${album.name}`);
        control.setAttribute('aria-pressed', String(active));
    }
    update();
    return control;
}
function renderCatalog(mode) {
    if (mode !== previousMode)
        page = 1;
    previousMode = mode;
    const section = element('section', 'collection');
    section.setAttribute('aria-label', '相册列表');
    const total = element('span', 'muted');
    total.setAttribute('role', 'status');
    const toolbar = element('div', 'toolbar');
    const searchLabel = element('label', 'search');
    searchLabel.append(element('span', '', '搜索'));
    const search = element('input');
    search.type = 'search';
    search.placeholder = '相册名称或编号';
    search.setAttribute('aria-label', '搜索相册名称或编号');
    search.value = query;
    searchLabel.append(search);
    const sortLabel = element('label', 'select-label', '排序');
    const order = element('select');
    order.setAttribute('aria-label', '相册排序');
    for (const [value, label] of [['oldest', '编号升序'], ['newest', '编号降序'], ['name', '名称排序'], ['count', '图片数量']]) {
        const option = element('option', '', label);
        option.value = value;
        order.append(option);
    }
    order.value = sort;
    sortLabel.append(order);
    const displayLabel = element('label', 'select-label', '展示');
    const display = element('select');
    display.setAttribute('aria-label', '展示方式');
    for (const [value, label] of [['waterfall', '瀑布流'], ['paged', '分页']]) {
        const option = element('option', '', label);
        option.value = value;
        display.append(option);
    }
    display.value = displayMode;
    displayLabel.append(display);
    const tools = element('div', 'toolbar-right');
    tools.append(total, sortLabel, displayLabel);
    toolbar.append(searchLabel, tools);
    const filters = element('div', 'filters');
    filters.setAttribute('aria-label', '分类筛选');
    const grid = element('div', 'album-grid');
    const sentinel = element('div', 'sentinel');
    let limit = pageSize;
    let pageCount = 1;
    const navigation = element('form', 'page-navigation');
    navigation.setAttribute('aria-label', '相册分页');
    const first = button('首页', () => moveToPage(1));
    const previous = button('上一页', () => moveToPage(page - 1));
    const next = button('下一页', () => moveToPage(page + 1));
    const last = button('尾页', () => moveToPage(pageCount));
    const pageInput = element('input');
    pageInput.type = 'text';
    pageInput.inputMode = 'numeric';
    pageInput.setAttribute('aria-label', '页码');
    const pageTotal = element('span', 'muted');
    pageTotal.setAttribute('aria-live', 'polite');
    const go = element('button', '', '跳转');
    go.type = 'submit';
    navigation.append(first, previous, pageInput, pageTotal, go, next, last);
    navigation.onsubmit = event => {
        event.preventDefault();
        const value = pageInput.value.trim();
        moveToPage(/^\d+$/.test(value) ? Number(value) : page);
    };
    function moveToPage(value) {
        page = Math.max(1, Math.min(pageCount, value));
        update();
        window.scrollTo(0, 0);
    }
    const tags = [...new Set(catalog.albums.flatMap(a => a.tags))];
    const filterButtons = tags.map(value => {
        const control = button(value, () => {
            tag = tag === value ? '' : value;
            limit = pageSize;
            page = 1;
            update();
            filterButtons.forEach((b, i) => b.setAttribute('aria-pressed', String(tags[i] === tag)));
        }, 'filter');
        control.setAttribute('aria-pressed', String(value === tag));
        filters.append(control);
        return control;
    });
    function update() {
        const eligible = catalog.albums.filter(a => mode === 'favorites' ? favorites().includes(a.id)
            : mode === 'history' ? history().some(h => h.id === a.id) : true);
        let selected = selectAlbums(eligible, query, tag, sort);
        if (mode === 'history' && sort === 'oldest') {
            const ids = history().map(h => h.id);
            selected = selected.sort((a, b) => ids.indexOf(a.id) - ids.indexOf(b.id));
        }
        const itemCount = selected.reduce((n, a) => n + a.imageCount, 0);
        const videoCount = selected.reduce((n, a) => n + a.videoCount, 0);
        total.textContent = `${selected.length} 本相册 · ${mediaCountLabel(itemCount, videoCount)}`;
        const paged = displayMode === 'paged';
        pageCount = Math.max(1, Math.ceil(selected.length / pageSize));
        page = Math.min(page, pageCount);
        navigation.hidden = !paged || !selected.length;
        first.disabled = previous.disabled = page === 1;
        next.disabled = last.disabled = page === pageCount;
        pageInput.value = String(page);
        pageTotal.textContent = `/ ${pageCount}`;
        const start = paged ? (page - 1) * pageSize : 0;
        const end = paged ? start + pageSize : limit;
        grid.replaceChildren();
        pruneImages();
        for (const album of selected.slice(start, end)) {
            const card = element('article', 'album-card');
            const link = element('a', 'cover-link');
            link.href = `#album/${album.id}`;
            link.setAttribute('aria-label', `打开相册 ${album.name}`);
            link.append(imageFrame(assetUrl(catalog.repository, album.releaseTag, album.cover), album.name));
            const overlay = element('div', 'cover-overlay');
            overlay.append(element('span', 'album-number', album.id), element('span', 'picture-count', album.videoCount ? mediaCountLabel(album.imageCount, album.videoCount) : `${album.imageCount} 张`));
            const info = element('div', 'card-info');
            const title = element('a', 'album-title', album.name);
            title.href = `#album/${album.id}`;
            const text = element('div');
            const heading = element('h3');
            heading.append(title);
            text.append(heading);
            info.append(text, favoriteButton(album, mode === 'favorites' ? update : undefined));
            card.append(link, overlay, info);
            grid.append(card);
        }
        if (!selected.length)
            grid.append(element('p', 'empty', '暂无相册'));
        sentinel.hidden = paged || selected.length <= limit;
    }
    const pagination = new IntersectionObserver(entries => {
        if (sentinel.isConnected && entries.some(e => e.isIntersecting) && !sentinel.hidden) {
            limit += pageSize;
            update();
        }
        if (!sentinel.isConnected)
            pagination.disconnect();
    });
    pagination.observe(sentinel);
    search.oninput = () => { query = search.value; limit = pageSize; page = 1; update(); };
    order.onchange = () => { sort = order.value; page = 1; update(); };
    display.onchange = () => { displayMode = display.value; limit = pageSize; page = 1; update(); };
    section.append(toolbar, filters, grid, sentinel, navigation);
    filters.hidden = tags.length === 0;
    main.replaceChildren(section);
    update();
}
function mediaCountLabel(count, videos) {
    if (!videos)
        return `${count} 张图片`;
    if (videos === count)
        return `${videos} 段视频`;
    return `${count - videos} 张图片 · ${videos} 段视频`;
}
async function renderAlbum(id, current) {
    const summary = catalog.albums.find(a => a.id === id);
    if (!summary) {
        failure(new Error('找不到这个相册'), () => { location.hash = ''; });
        return;
    }
    main.replaceChildren(element('p', 'message', '正在打开相册…'));
    try {
        const album = parseAlbum(await loadJson(`albums/${id}.json`), summary);
        if (current !== generation)
            return;
        visit(id);
        const heading = element('section', 'album-heading');
        const back = element('a', 'back-link', '返回全部相册');
        back.href = '#';
        heading.append(back, element('span', 'album-number', album.id), element('h1', '', album.name), element('span', 'muted', mediaCountLabel(album.imageCount, album.videoCount)));
        const grid = element('div', 'photo-grid');
        grid.setAttribute('aria-label', album.videoCount ? '相册媒体' : '相册图片');
        const figures = album.images.map((picture, index) => {
            const figure = element('figure', 'photo');
            const thumbnail = picture.variants.thumbnail;
            const frame = imageFrame(assetUrl(catalog.repository, album.releaseTag, picture.thumbnail), `${album.name} · ${picture.filename}`, thumbnail.width, thumbnail.height);
            const open = button('', () => preview(album, index, open), 'open-photo');
            open.setAttribute('aria-label', `${picture.mediaType === 'video' ? '播放' : '预览'} ${picture.filename}`);
            figure.append(frame, open);
            if (picture.mediaType === 'video') {
                const marker = element('span', 'video-indicator', '▶');
                marker.setAttribute('aria-hidden', 'true');
                figure.append(marker);
            }
            grid.append(figure);
            return figure;
        });
        main.replaceChildren(heading, grid);
        const ratios = album.images.map(({ variants }) => variants.thumbnail.width / variants.thumbnail.height);
        function layout() {
            const width = grid.getBoundingClientRect().width;
            if (!width)
                return;
            const gap = parseFloat(getComputedStyle(grid).columnGap);
            const targetHeight = Math.max(200, Math.min(440, width / 3.4));
            const count = ratios.length;
            const costs = new Array(count + 1).fill(Infinity);
            const rowEnds = new Array(count);
            const rowHeights = new Array(count);
            costs[count] = 0;
            // Balance the whole album before placing rows, including the last one.
            // This avoids leaving one or two tiny photos on an otherwise empty row.
            for (let start = count - 1; start >= 0; start--) {
                let ratio = 0;
                for (let end = start + 1; end <= count; end++) {
                    ratio += ratios[end - 1];
                    const rowHeight = (width - gap * (end - start - 1)) / ratio;
                    if (rowHeight <= 0)
                        break;
                    const deviation = (rowHeight - targetHeight) / targetHeight;
                    const cost = deviation ** 2 * (end - start) + costs[end];
                    if (cost < costs[start]) {
                        costs[start] = cost;
                        rowEnds[start] = end;
                        rowHeights[start] = rowHeight;
                    }
                    // Adding further images can only shrink this row.
                    if (rowHeight < targetHeight * 0.55)
                        break;
                }
            }
            for (let start = 0; start < count; start = rowEnds[start]) {
                const end = rowEnds[start];
                const rowHeight = rowHeights[start];
                const displayHeight = end === count ? Math.min(rowHeight, targetHeight * 1.25) : rowHeight;
                for (let i = start; i < end; i++) {
                    // Round down so fractional CSS pixels cannot wrap the final tile.
                    figures[i].style.width = `${Math.floor(ratios[i] * displayHeight * 64) / 64}px`;
                    figures[i].style.height = `${displayHeight}px`;
                }
            }
        }
        layout();
        photoLayout = new ResizeObserver(layout);
        photoLayout.observe(grid);
    }
    catch (error) {
        if (current === generation)
            failure(error, () => { void route(); });
    }
}
function preview(album, start, opener) {
    closePreview?.();
    let index = start;
    const dialog = element('dialog', 'lightbox');
    dialog.setAttribute('aria-label', '大图预览');
    const top = element('div', 'lightbox-top');
    const counter = element('span', 'visually-hidden');
    counter.setAttribute('aria-live', 'polite');
    const close = button('关闭', () => dialog.close());
    const quality = element('select');
    quality.style.padding = '6px 10px';
    quality.style.height = '35px';
    quality.setAttribute('aria-label', '图片版本');
    for (const [value, label] of [['preview', '预览图'], ['thumbnail', '缩略图'], ['original', '原图']]) {
        const option = element('option', '', label);
        option.value = value;
        quality.append(option);
    }
    const download = element('a', '', '下载高清');
    download.download = '';
    quality.onchange = () => update();
    top.append(counter, quality, download, close);
    const stage = element('div', 'lightbox-stage');
    const controls = element('div', 'lightbox-controls');
    const previous = button('上一张', () => move(-1));
    const next = button('下一张', () => move(1));
    controls.append(previous, next);
    dialog.append(top, stage, controls);
    function update() {
        const picture = album.images[index];
        download.href = assetUrl(catalog.repository, album.releaseTag, picture.variants.original.url);
        stage.querySelector('video')?.pause();
        quality.hidden = picture.mediaType === 'video';
        download.textContent = picture.mediaType === 'video' ? '下载原视频' : picture.metadataChecked ? '下载高清（已净化）' : '下载高清（待扫描）';
        counter.textContent = `${album.name} · ${index + 1} / ${album.images.length}`;
        previous.disabled = index === 0;
        next.disabled = index === album.images.length - 1;
        if (picture.mediaType === 'video') {
            const video = element('video');
            video.controls = true;
            video.preload = 'metadata';
            video.playsInline = true;
            video.poster = assetUrl(catalog.repository, album.releaseTag, picture.thumbnail);
            video.setAttribute('aria-label', picture.filename);
            const retry = button('视频未能加载，重试', () => { retry.hidden = true; video.load(); }, 'image-retry');
            retry.hidden = true;
            video.onerror = () => { retry.hidden = false; };
            video.src = assetUrl(catalog.repository, album.releaseTag, picture.variants.preview.url);
            stage.replaceChildren(video, retry);
            return;
        }
        stage.replaceChildren(imageFrame(assetUrl(catalog.repository, album.releaseTag, picture.variants[quality.value].url), `${album.name} · ${picture.filename}`, picture.width, picture.height, true));
    }
    function move(step) { index = Math.max(0, Math.min(album.images.length - 1, index + step)); quality.value = 'preview'; update(); }
    dialog.onkeydown = event => {
        if (event.target instanceof HTMLVideoElement)
            return;
        if (event.key === 'ArrowLeft') {
            event.preventDefault();
            move(-1);
        }
        if (event.key === 'ArrowRight') {
            event.preventDefault();
            move(1);
        }
        if (event.key === 'Home') {
            event.preventDefault();
            index = 0;
            quality.value = 'preview';
            update();
        }
        if (event.key === 'End') {
            event.preventDefault();
            index = album.images.length - 1;
            quality.value = 'preview';
            update();
        }
    };
    let touchStart = 0;
    stage.ontouchstart = event => { if (album.images[index].mediaType === 'video')
        return; touchStart = event.changedTouches[0].clientX; };
    stage.ontouchend = event => {
        if (album.images[index].mediaType === 'video')
            return;
        const distance = event.changedTouches[0].clientX - touchStart;
        if (Math.abs(distance) > 50)
            move(distance > 0 ? -1 : 1);
    };
    dialog.onclick = event => { if (event.target === dialog)
        dialog.close(); };
    dialog.onclose = () => { stage.querySelector('video')?.pause(); dialog.remove(); document.body.classList.remove('preview-open'); closePreview = undefined; opener?.focus(); };
    closePreview = () => dialog.close();
    document.body.append(dialog);
    document.body.classList.add('preview-open');
    update();
    dialog.showModal();
    close.focus();
}
async function route() {
    closePreview?.();
    photoLayout?.disconnect();
    photoLayout = undefined;
    const current = ++generation;
    main.replaceChildren();
    pruneImages();
    const path = location.hash.slice(1);
    header.hidden = path.startsWith('album/');
    footer.hidden = path.startsWith('album/');
    for (const link of [all, saved, recent]) {
        if (link.hash.slice(1) === path || (link === all && !path))
            link.setAttribute('aria-current', 'page');
        else
            link.removeAttribute('aria-current');
    }
    if (path.startsWith('album/'))
        await renderAlbum(path.slice(6), current);
    else
        renderCatalog(path);
    window.scrollTo(0, 0);
}
async function boot() {
    main.replaceChildren(element('p', 'message', '正在加载相册…'));
    try {
        catalog = parseCatalog(await loadJson('albums.json'));
        await route();
    }
    catch (error) {
        failure(error, () => { void boot(); });
    }
}
window.addEventListener('hashchange', () => { if (catalog)
    void route(); });
void boot();
