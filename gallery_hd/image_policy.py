"""Shared static-image decoding policy for filtering and derivatives."""
from contextlib import contextmanager
import os
import warnings

from PIL import Image

from .storage import GalleryError

# Bound full-resolution decoding and simultaneous RGB/RGBA copies.
DEFAULT_PIXELS = 105_000_000
MAX_PIXELS = 110_000_000
DEFAULT_MEMORY_MIB = 2048
BYTES_PER_PIXEL_ESTIMATE = 16


@contextmanager
def static_image(path, relative_path):
    details = "format=unknown size=unknown frames=unknown"
    try:
        limit = int(os.environ.get("GALLERY_MAX_IMAGE_PIXELS", DEFAULT_PIXELS))
        if not 1 <= limit <= MAX_PIXELS:
            raise GalleryError("图片像素预算配置超出安全范围。")
        memory_mib = int(os.environ.get("GALLERY_IMAGE_MEMORY_MIB", DEFAULT_MEMORY_MIB))
        if not 256 <= memory_mib <= DEFAULT_MEMORY_MIB:
            raise GalleryError("图片内存预算配置超出安全范围。")
        limit = min(limit, memory_mib * 1024**2 // BYTES_PER_PIXEL_ESTIMATE)
        Image.MAX_IMAGE_PIXELS = limit
        with warnings.catch_warnings():
            # Pillow still raises DecompressionBombError beyond twice the limit.
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            with Image.open(path, formats=("JPEG", "PNG", "WEBP", "MPO")) as image:
                frames = getattr(image, "n_frames", 1)
                details = f"format={image.format} size={image.width}x{image.height} frames={frames}"
                if image.width * image.height > limit:
                    raise GalleryError("图片超过配置的像素预算。")
                if frames > 1 and image.format != "MPO":
                    raise GalleryError("时序动画不支持静态处理。")
                image.seek(0)
                image.load()
                yield image
    except (OSError, ValueError, Image.DecompressionBombError, GalleryError) as error:
        reason = str(error) if isinstance(error, (GalleryError, Image.DecompressionBombError)) else type(error).__name__
        raise GalleryError(f"{relative_path}: {details}; {reason}") from None
