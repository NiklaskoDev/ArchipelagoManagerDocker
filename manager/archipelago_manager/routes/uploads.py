"""Uploaded files, written to the server's disk as they come in."""
from __future__ import annotations

from pathlib import Path

from fastapi import HTTPException, UploadFile

from ..core.config import CONFIG


async def save_upload(file: UploadFile, target: Path) -> int:
    """Writes an uploaded file to target a megabyte at a time and returns its size. Stops with 413 once it is larger
    than an upload may be; what was written so far is the caller's to remove, as on any other error."""
    size = 0
    with open(target, "wb") as out:
        while chunk := await file.read(1 << 20):
            size += len(chunk)
            if size > CONFIG.max_upload_bytes:
                raise HTTPException(413, "File is too large")
            out.write(chunk)
    return size
