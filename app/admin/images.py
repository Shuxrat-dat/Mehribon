import io
import uuid
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

MAX_BYTES = 5 * 1024 * 1024
MAX_PIXELS = 25_000_000
MAX_SIDE = 1280
FORMATS = ("JPEG", "PNG", "WEBP")


def webp_path(image_path: str) -> str:
    """Копия фото для сайта лежит рядом с JPEG для бота."""
    return str(Path(image_path).with_suffix(".webp").as_posix())


def save_product_image(data: bytes, media_dir: Path) -> str:
    """Проверяет фото, сохраняет JPEG и WebP без метаданных. Возвращает путь к JPEG."""
    if len(data) > MAX_BYTES:
        raise ValueError("Rasm hajmi 5 MB dan oshmasin")
    try:
        image = Image.open(io.BytesIO(data), formats=FORMATS)
        if image.width * image.height > MAX_PIXELS:
            raise ValueError("Rasm o‘lchami juda katta")
        image = ImageOps.exif_transpose(image).convert("RGB")
    except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError) as error:
        raise ValueError("Faqat JPG, PNG yoki WEBP rasm yuklang") from error

    image.info.clear()  # EXIF (в том числе геометка), XMP и комментарии не сохраняются
    image.thumbnail((MAX_SIDE, MAX_SIDE))
    relative = f"products/{uuid.uuid4().hex}.jpg"
    target = media_dir / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    image.save(target, "JPEG", quality=85)
    image.save(media_dir / webp_path(relative), "WEBP", quality=80)
    return relative
