/** DOM-only construction keeps index names and provenance out of HTML injection sinks. */
const waiting = new Set();
const loadStarts = new WeakMap();
const observer = new IntersectionObserver(entries => {
    for (const entry of entries) {
        if (!entry.isIntersecting)
            continue;
        const image = entry.target.querySelector('img');
        if (image.dataset.src) {
            image.loading = 'eager';
            loadStarts.get(image)?.();
            image.src = image.dataset.src;
            delete image.dataset.src;
        }
        observer.unobserve(entry.target);
        waiting.delete(entry.target);
    }
}, { rootMargin: '240px' });
export function pruneImages() {
    for (const frame of waiting)
        if (!frame.isConnected) {
            observer.unobserve(frame);
            waiting.delete(frame);
        }
}
export function element(tag, className = '', text = '') {
    const node = document.createElement(tag);
    node.className = className;
    node.textContent = text;
    return node;
}
export function button(text, action, className = '') {
    const node = element('button', className, text);
    node.type = 'button';
    node.onclick = action;
    return node;
}
export function imageFrame(url, alt, width, height, eager = false) {
    const frame = element('div', 'image-frame loading');
    const image = new Image();
    image.alt = alt;
    image.loading = eager ? 'eager' : 'lazy';
    image.decoding = 'async';
    if (width && height) {
        image.width = width;
        image.height = height;
        frame.style.aspectRatio = `${width} / ${height}`;
    }
    const status = element('span', 'image-status', '加载中');
    status.setAttribute('role', 'status');
    const retry = button('重试图片', () => { load(); }, 'image-retry');
    retry.hidden = true;
    retry.onclick = event => { event.preventDefault(); event.stopPropagation(); load(); };
    let attempt = 0;
    function load() {
        const generation = ++attempt;
        let timer;
        frame.classList.add('loading');
        frame.classList.remove('failed');
        status.textContent = '加载中';
        retry.hidden = true;
        image.onload = async () => {
            clearTimeout(timer);
            try {
                await image.decode();
                if (generation !== attempt)
                    return;
                frame.classList.remove('loading', 'failed');
                status.textContent = '';
                retry.hidden = true;
            }
            catch {
                fail();
            }
        };
        function fail() {
            if (generation !== attempt)
                return;
            clearTimeout(timer);
            frame.classList.remove('loading');
            frame.classList.add('failed');
            status.textContent = '图片未能加载';
            retry.hidden = false;
        }
        image.onerror = fail;
        const start = () => { timer = setTimeout(fail, 30000); };
        loadStarts.set(image, start);
        if (!eager && attempt === 1) {
            image.dataset.src = url;
            waiting.add(frame);
            observer.observe(frame);
        }
        else {
            image.loading = 'eager';
            start();
            image.src = attempt === 1 ? url : `${url}?retry=${Date.now()}`;
        }
    }
    frame.append(image, status, retry);
    load();
    return frame;
}
