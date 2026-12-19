"""Game covers (archipelago/covers.py): the pictures, which games have one, and an administrator's choice."""
from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from ..archipelago import covers
from ..core import audit
from ..core.security import admin_user, current_user

router = APIRouter(prefix="/api")

GAME = Query(min_length=1, max_length=200)


def _error(e: covers.CoverError) -> HTTPException:
    return HTTPException(e.status, e.message)


@router.get("/covers")
def cover(game: str = GAME, v: int | None = None, _user: sqlite3.Row = Depends(current_user)):
    """A game's cover. Asked for with its version (index()), a browser keeps it for good: another cover has another
    version. Without one (a game not known yet, whose cover may be looked up now), it asks again each time."""
    found = covers.picture(game)
    if found is None:
        return JSONResponse({"detail": "No cover"}, status_code=404, headers={"Cache-Control": "no-store"})
    path, mime, version = found
    cache = "private, max-age=31536000, immutable" if v == version else "private, no-cache"
    return FileResponse(path, media_type=mime, headers={"Cache-Control": cache, "ETag": f'"{version}"'})


@router.get("/covers/index")
def cover_index(_user: sqlite3.Row = Depends(current_user)) -> dict:
    """The games whose cover is known, each with its version, 0 for a game without one."""
    return {"covers": covers.index()}


@router.get("/covers/about")
def cover_about(game: str = GAME, _admin: sqlite3.Row = Depends(admin_user)) -> dict:
    return covers.about(game)


class CoverSearch(BaseModel):
    query: str = Field(min_length=1, max_length=200)


@router.post("/covers/search")
async def cover_search(body: CoverSearch, _admin: sqlite3.Row = Depends(admin_user)) -> dict:
    try:
        return await run_in_threadpool(covers.search, body.query)
    except covers.CoverError as e:
        raise _error(e) from None


@router.get("/covers/preview/{pid}")
def cover_preview(pid: str, _admin: sqlite3.Row = Depends(admin_user)):
    found = covers.preview(pid)
    if found is None:
        raise HTTPException(404, "That picture is no longer here. Search again.")
    path, mime = found
    return FileResponse(path, media_type=mime)


class CoverChoice(BaseModel):
    game: str = Field(min_length=1, max_length=200)
    # a picture found by a search, no picture, or the one a lookup finds
    choice: str = Field(pattern="^(found|none|automatic)$")
    picture: str | None = Field(default=None, max_length=64)


@router.put("/covers")
async def choose_cover(body: CoverChoice, request: Request, _admin: sqlite3.Row = Depends(admin_user)) -> dict:
    try:
        if body.choice == "found":
            if not body.picture:
                raise HTTPException(400, "Choose a picture")
            result = await run_in_threadpool(covers.choose, body.game, body.picture)
        elif body.choice == "none":
            result = await run_in_threadpool(covers.none, body.game)
        else:
            result = await run_in_threadpool(covers.automatic, body.game)
    except covers.CoverError as e:
        raise _error(e) from None
    audit.note(request, target=("apworld", None, body.game), choice=body.choice)
    return result


@router.post("/covers/upload")
async def upload_cover(request: Request, game: str = GAME, _admin: sqlite3.Row = Depends(admin_user)) -> dict:
    """A picture of the administrator's own, as the request's body."""
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > covers.MAX_BYTES:
            raise HTTPException(413, f"The picture may be up to {covers.MAX_BYTES // (1024 * 1024)} MB")
    try:
        result = await run_in_threadpool(covers.upload, game, bytes(data))
    except covers.CoverError as e:
        raise _error(e) from None
    audit.note(request, target=("apworld", None, game), choice="upload")
    return result


@router.post("/covers/look-again")
async def look_again(request: Request, _admin: sqlite3.Row = Depends(admin_user)) -> dict:
    """Forgets every cover that was looked up, not those an administrator chose: they are looked up anew."""
    forgotten = await run_in_threadpool(covers.forget_found)
    audit.note(request, forgotten=forgotten)
    return {"forgotten": forgotten}
