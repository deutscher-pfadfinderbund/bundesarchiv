"""A local cache, regenerable from canonical: never mirrored, freely prunable (README runbook)."""

import io
import logging
import os
import tempfile
import threading
from collections.abc import Callable
from enum import IntEnum
from pathlib import Path
from typing import BinaryIO

from PIL import Image, ImageOps  # noqa: TID251

from bundesarchiv.app import pdf
from bundesarchiv.domain.files import Derived, FileKind, derivations, file_kind
from bundesarchiv.domain.models import ULID, MediaRef
from bundesarchiv.persistence.errors import NotFound
from bundesarchiv.persistence.objectstore import ObjectStore
from bundesarchiv.persistence.repository import ArticleRepository

logger = logging.getLogger(__name__)


class Size(IntEnum):
    """A derived version by its longest side (px). Pillow's ``thumbnail`` preserves aspect ratio
    and never upscales, so a small original is left at its own size."""

    TILE = 480
    DISPLAY = 1600


#: Chosen by eye on legacy PDF text pages and photos; re-judge before changing.
_AVIF_QUALITY = 60

#: The largest image (in pixels, as its header claims) a version is made of: the web process
#: decodes it in a request. The legacy corpus' largest is a 58.7 MP JPEG (7324 x 8014,
#: 2026-10-06); the cap sits below Pillow's own bomb warning (``MAX_IMAGE_PIXELS``, 89.5 MP).
_MAX_PIXELS = 80_000_000

#: A file's bytes and the longest side wanted in, an RGB picture of the file out (no smaller than
#: wanted unless the file itself is), or None when the file yields none. May raise for the file's
#: content; ``_derive`` turns that into no version.
Renderer = Callable[[BinaryIO, int], Image.Image | None]

_derive_lock = threading.Lock()


def _picture(source: BinaryIO, longest_side: int) -> Image.Image | None:
    box = (longest_side, longest_side)
    with Image.open(source) as image:
        if image.width * image.height > _MAX_PIXELS:
            return None
        image.draft("RGB", box)  # a JPEG decodes at a reduced scale, still no smaller than box
        picture = image if image.mode == "RGB" else image.convert("RGB")
        picture.thumbnail(box)
        # turned after the downscale, so only one full-size copy is held
        return ImageOps.exif_transpose(picture)


#: The one place a file kind picks its renderer: every kind ``derivations`` gives a version.
_RENDERERS: dict[FileKind, Renderer] = {
    FileKind.IMAGE: _picture,
    FileKind.PDF: pdf.first_page,
}

_VERSION_OF_SIZE: dict[Size, Derived] = {Size.TILE: Derived.TILE, Size.DISPLAY: Derived.DISPLAY}


def renders(ref: MediaRef, size: Size = Size.TILE) -> bool:
    """Whether ``ref``'s kind has a version of ``size``, so a job or request for it can make one."""
    return _VERSION_OF_SIZE[size] in derivations(ref)


def thumbnail_path(thumbnail_root: Path, content_hash: str, size: Size = Size.TILE) -> Path:
    """The cache file for one blob's version of ``size``: written here, served by the web layer."""
    name = content_hash if size is Size.TILE else f"{content_hash}-{size.value}"
    return thumbnail_root / f"{name}.avif"


def is_cached(thumbnail_root: Path, content_hash: str, size: Size = Size.TILE) -> bool:
    """Whether the cache holds a version of ``size`` for the blob; an empty file is none."""
    try:
        return thumbnail_path(thumbnail_root, content_hash, size).stat().st_size > 0
    except OSError:
        return False


def version_size(
    thumbnail_root: Path, content_hash: str, size: Size = Size.TILE
) -> tuple[int, int] | None:
    """The width and height of the cached version of ``size``, read from its header (no decode) —
    the ratio of the file as a browser shows it; None while the cache holds no such version."""
    try:
        with Image.open(thumbnail_path(thumbnail_root, content_hash, size)) as version:
            return version.size
    except OSError:
        return None


def generate_thumbnail(
    store: ObjectStore, ulid: ULID, content_hash: str, thumbnail_root: Path
) -> bool:
    """True iff a tile was written; never raises for the file's content. Only the versions the
    cache lacks are derived: a key is the file's content hash. An image's display version is
    derived beside its tile, so a page can offer it before a lightbox asks."""
    articles = ArticleRepository(store)
    try:
        media = articles.load(ulid).article.media
    except NotFound:
        return False
    ref = next((entry for entry in media if entry.content_hash == content_hash), None)
    if ref is None:
        return False  # the file left the Article before the job ran
    if is_cached(thumbnail_root, content_hash):
        tile = False
    elif not (tile := _derive(articles, ulid, ref, thumbnail_root, Size.TILE)):
        return False  # bytes that yield no tile yield no display version either
    cached(articles, ulid, ref, thumbnail_root, Size.DISPLAY)
    return tile


def cached(
    articles: ArticleRepository, ulid: ULID, ref: MediaRef, thumbnail_root: Path, size: Size
) -> Path | None:
    """The cache file of ``ref``'s version of ``size``, derived first on a miss; None when the file
    yields none. ``ref`` is on Article ``ulid`` — the caller already loaded and authorized it.
    The kind is asked first: the same bytes under another kind may have a cached version."""
    if not renders(ref, size):
        return None
    path = thumbnail_path(thumbnail_root, ref.content_hash, size)
    if is_cached(thumbnail_root, ref.content_hash, size):
        return path
    with _derive_lock:  # a request that waited here finds the version its peer just made
        if is_cached(thumbnail_root, ref.content_hash, size) or _derive(
            articles, ulid, ref, thumbnail_root, size
        ):
            return path
    return None


def _derive(
    articles: ArticleRepository, ulid: ULID, ref: MediaRef, thumbnail_root: Path, size: Size
) -> bool:
    if not renders(ref, size):
        return False
    try:
        with articles.open_media(ulid, ref) as stream:
            avif = _avif(_RENDERERS[file_kind(ref)], stream, size)
    except NotFound:
        return False
    except Exception:  # untrusted bytes: any decoder or encoder failure means no version
        logger.warning("no %s version of %s", size.name, ref.content_hash, exc_info=True)
        return False
    if avif is None:
        return False
    _write_atomically(thumbnail_path(thumbnail_root, ref.content_hash, size), avif)
    return True


def _avif(render: Renderer, source: BinaryIO, size: Size) -> bytes | None:
    preview = render(source, size)
    if preview is None:
        return None
    preview.thumbnail((size, size))
    out = io.BytesIO()
    preview.save(out, format="AVIF", quality=_AVIF_QUALITY)
    return out.getvalue()


def _write_atomically(destination: Path, data: bytes) -> None:
    """The temp file is removed on any failure; after the rename there is nothing left to remove."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=destination.parent, suffix=".tmp", delete_on_close=False
    ) as tmp:
        tmp.write(data)
        os.fchmod(tmp.fileno(), 0o644)
        tmp.close()
        Path(tmp.name).replace(destination)
