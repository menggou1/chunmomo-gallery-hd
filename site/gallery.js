"use strict";

const byId = (id) => document.getElementById(id);
const status = byId("status");
const select = byId("album-select");
const grid = byId("photos");
const viewer = byId("viewer");
const image = byId("photo-image");
const imageStatus = byId("image-status");
const original = byId("original");
const previous = byId("previous");
const next = byId("next");
const localAsset = /^assets\/[0-9a-f]{64}\.(jpg|png|webp)$/;
const releaseAsset = /^https:\/\/github\.com\/menggou1\/chunmomo-gallery-hd\/releases\/download\/[A-Za-z0-9][A-Za-z0-9._-]*\/[0-9a-f]{64}\.(jpg|png|webp)$/;
let albums = [];
let album;
let selection = 0;
let activeTile;

function assetUrl(asset) {
  if (localAsset.test(asset.url) || releaseAsset.test(asset.url)) return asset.url;
  throw new Error("Invalid gallery asset URL");
}

function tileFor(photo, index) {
  const cell = document.createElement("li");
  const tile = document.createElement("button");
  tile.type = "button";
  tile.className = "tile";

  const thumb = document.createElement("img");
  thumb.alt = "";
  thumb.loading = "lazy";
  thumb.decoding = "async";
  thumb.addEventListener("error", () => {
    const missing = document.createElement("span");
    missing.className = "missing";
    missing.textContent = "缩略图不可用";
    thumb.replaceWith(missing);
  }, {once: true});
  thumb.src = assetUrl(photo.variants.thumbnail);

  const caption = document.createElement("span");
  caption.className = "caption";
  caption.textContent = photo.name;
  tile.append(thumb, caption);
  tile.addEventListener("click", () => {
    activeTile = tile;
    showPhoto(index);
    viewer.showModal();
  });
  cell.append(tile);
  return cell;
}

function showAlbum(index) {
  album = albums[index];
  byId("album-title").textContent = album.title;
  byId("album-count").textContent = `${album.photos.length} 张图片`;
  grid.replaceChildren(...album.photos.map(tileFor));
}

function loadImage(asset, name) {
  const url = assetUrl(asset);
  image.alt = name;
  if (image.getAttribute("src") === url && image.complete && image.naturalWidth > 0) {
    image.hidden = false;
    imageStatus.hidden = true;
    return;
  }
  image.hidden = true;
  imageStatus.textContent = "正在加载图片";
  imageStatus.hidden = false;
  image.src = url;
}

function showPhoto(index) {
  selection = index;
  const photo = album.photos[index];
  byId("photo-name").textContent = photo.name;
  byId("photo-position").textContent = `${index + 1} / ${album.photos.length}`;
  previous.disabled = index === 0;
  next.disabled = index === album.photos.length - 1;
  original.removeAttribute("aria-disabled");
  original.textContent = "加载原图";
  loadImage(photo.variants.preview, photo.name);
}

function move(step) {
  const index = selection + step;
  if (index >= 0 && index < album.photos.length) showPhoto(index);
}

image.addEventListener("load", () => {
  image.hidden = false;
  imageStatus.hidden = true;
});
image.addEventListener("error", () => {
  image.hidden = true;
  imageStatus.textContent = "图片加载失败";
  imageStatus.hidden = false;
  if (original.getAttribute("aria-disabled") === "true") {
    original.removeAttribute("aria-disabled");
    original.textContent = "重试原图";
  }
});
original.addEventListener("click", () => {
  if (original.getAttribute("aria-disabled") === "true") return;
  const photo = album.photos[selection];
  original.setAttribute("aria-disabled", "true");
  original.textContent = "原图";
  loadImage(photo.variants.original, photo.name);
});
select.addEventListener("change", () => showAlbum(Number(select.value)));
previous.addEventListener("click", () => move(-1));
next.addEventListener("click", () => move(1));
byId("close").addEventListener("click", () => viewer.close());
viewer.addEventListener("close", () => {
  image.removeAttribute("src");
  activeTile?.focus();
});
document.addEventListener("keydown", (event) => {
  if (viewer.open && (event.key === "ArrowLeft" || event.key === "ArrowRight")) {
    event.preventDefault();
    move(event.key === "ArrowLeft" ? -1 : 1);
  }
});

async function start() {
  try {
    const response = await fetch("./index.json");
    if (!response.ok) throw new Error("Catalog request failed");
    const catalog = await response.json();
    if (catalog.schemaVersion !== 1 || !Array.isArray(catalog.albums)) throw new Error("Invalid catalog");
    albums = catalog.albums;
    if (!albums.length) {
      status.textContent = "暂无已发布相册";
      return;
    }
    select.replaceChildren(...albums.map((item, index) => new Option(item.title, index)));
    showAlbum(0);
    byId("album").hidden = false;
    status.hidden = true;
  } catch {
    status.textContent = "图库加载失败，请刷新重试";
  }
}

start();
