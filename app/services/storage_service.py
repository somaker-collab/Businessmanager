"""Product image upload service backed by Firebase Storage with strict validation."""

from __future__ import annotations

import os
import secrets
from typing import Any, Optional

ALLOWED_EXTENSIONS = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
}
MAX_IMAGE_BYTES = 5 * 1024 * 1024  # 5 MB


def _matches_magic_bytes(content_type: str, data: bytes) -> bool:
    if content_type == "image/jpeg":
        return data.startswith(b"\xff\xd8\xff")
    if content_type == "image/png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if content_type == "image/gif":
        return data.startswith((b"GIF87a", b"GIF89a"))
    if content_type == "image/webp":
        return len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    return False


def upload_product_image(
    storage_bucket: Any,
    retailer_id: str,
    product_id: str,
    file_bytes: bytes,
    content_type: str,
    app_static_dir: Optional[str] = None,
    allow_local_dev_fallback: bool = False,
) -> str:
    """Validate and upload a product image to Firebase Storage (or dev local folder)."""
    ctype = (content_type or "").lower().split(";")[0].strip()
    if ctype not in ALLOWED_EXTENSIONS:
        raise ValueError("Unsupported image format. Allowed: JPEG, PNG, WebP, GIF.")
    if not file_bytes:
        raise ValueError("Image file is empty.")
    if len(file_bytes) > MAX_IMAGE_BYTES:
        raise ValueError("Image exceeds 5 MB limit.")
    if not _matches_magic_bytes(ctype, file_bytes):
        raise ValueError("Image content does not match declared file type.")

    ext = ALLOWED_EXTENSIONS[ctype]
    filename = f"{secrets.token_hex(8)}{ext}"
    object_path = f"retailers/{retailer_id}/products/{product_id}/{filename}"

    if storage_bucket is not None:
        blob = storage_bucket.blob(object_path)
        blob.upload_from_string(file_bytes, content_type=ctype)
        blob.make_public()
        return str(blob.public_url)

    if allow_local_dev_fallback and app_static_dir:
        dest_dir = os.path.join(app_static_dir, "uploads", retailer_id, product_id)
        os.makedirs(dest_dir, exist_ok=True)
        dest_path = os.path.join(dest_dir, filename)
        with open(dest_path, "wb") as fh:
            fh.write(file_bytes)
        return f"/uploads/{retailer_id}/{product_id}/{filename}"

    raise RuntimeError(
        "Firebase Storage bucket is not configured. Set FIREBASE_STORAGE_BUCKET "
        "or supply an external HTTPS product image URL."
    )
