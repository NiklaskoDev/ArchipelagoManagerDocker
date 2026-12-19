"""A cover picture for each game, for the list of games and wherever a game is named.

Archipelago has no pictures of its games, so they are looked up on the internet: on SteamGridDB, the most complete and
consistent source of cover art (portrait pictures of the same size, also of fan games), once an administrator entered
an API key, and otherwise on Wikipedia, as the picture of the game's article. The server keeps a copy of each in the
data folder and serves it itself, so the players' browsers never ask another site, and a cover stays when the site is
gone. Cover art belongs to the games' publishers: it is not part of the manager, each server fetches its own.

A game is looked up the first time a page asks for its cover, and the whole list in the background once the list of
games is opened. A lookup that finds nothing is tried again after a week, one that got no answer after an hour.
Names do not always match (Archipelago's own games have no cover, SMZ3 is two games), so an administrator can choose
another picture from both sources, upload their own, or have none; a lookup leaves their choice alone.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from .. import __version__
from ..core import db, settings as app_settings
from ..core.config import CONFIG

log = logging.getLogger(__name__)

MAX_BYTES = 4 * 1024 * 1024  # of one picture
MISSING_AGAIN = 7 * 86400  # a game nothing was found for is looked up again after this long
FAILED_AGAIN = 3600  # and one whose lookup got no answer
PREVIEW_TTL = 3600  # the pictures an administrator picks from are kept this long
WIKIPEDIA_SIZE = 400  # the width of the pictures asked of Wikipedia
# SteamGridDB's portrait sizes: Steam's library covers, the newer and the older one
GRID_DIMENSIONS = "600x900,342x482,660x930"
_USER_AGENT = f"archipelago-manager/{__version__} (self-hosted Archipelago server manager)"
# Where pictures may come from: the hosts the sources serve them from, and the sources' own hosts (the fakes in tests)
_IMAGE_HOSTS = ("steamgriddb.com", "wikimedia.org", "wikipedia.org")
_KINDS = ((b"\xff\xd8\xff", "image/jpeg", "jpg"), (b"\x89PNG\r\n\x1a\n", "image/png", "png"),
          (b"GIF87a", "image/gif", "gif"), (b"GIF89a", "image/gif", "gif"))


class CoverError(Exception):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.message, self.status = message, status


# What a source can answer with besides covers: no connection, an error, or something else than it should
_TROUBLE = (urllib.error.URLError, OSError, ValueError, CoverError, AttributeError, TypeError, KeyError)


def kind(data: bytes) -> tuple[str, str] | None:
    """The type and file extension of a picture, from its first bytes: JPEG, PNG, WebP or GIF, nothing else (an SVG
    could hold a script)."""
    for magic, mime, ext in _KINDS:
        if data.startswith(magic):
            return mime, ext
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp", "webp"
    return None


def normalized(text: str) -> str:
    """For comparing names: without accents, case, punctuation and spaces ("Pokémon Red" is "pokemonred")."""
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]", "", plain)


def search_term(game: str) -> str:
    """What a game is looked up by: its name without what Archipelago adds in parentheses ("Celeste (Open World)")."""
    return re.sub(r"\s*\([^)]*\)", "", game).strip() or game


# ----------------------------------------------------------------------------------------------------------------------
# The sources
# ----------------------------------------------------------------------------------------------------------------------
def _fetch(url: str, headers: dict[str, str] | None = None, limit: int = 2 * 1024 * 1024) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT, **(headers or {})})
    with urllib.request.urlopen(request, timeout=15) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise CoverError("The answer is too big")
    return data


def _json(url: str, headers: dict[str, str] | None = None) -> Any:
    return json.loads(_fetch(url, headers))


def _image_url(url: Any) -> bool:
    """Whether a picture's address from a source's answer may be fetched: https on the sources' image hosts, or the
    scheme and host of a source's own address (the fakes in tests)."""
    if not isinstance(url, str):
        return False
    parts = urllib.parse.urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.scheme == "https" and any(host == h or host.endswith("." + h) for h in _IMAGE_HOSTS):
        return True
    return any((parts.scheme, parts.netloc) == urllib.parse.urlsplit(api)[:2]
               for api in (CONFIG.steamgriddb_api, CONFIG.wikipedia_api))


def steamgriddb(term: str, key: str, *, games: int = 1, per_game: int = 1, exact: bool = True) -> list[dict]:
    """Covers from SteamGridDB: of the game named like the term (with exact, only one whose name matches it, or the
    one it is part of: "Pokemon Red and Blue" finds Pokémon Red), or of the first few it finds."""
    auth = {"Authorization": f"Bearer {key}"}
    found = _json(f"{CONFIG.steamgriddb_api}/search/autocomplete/{urllib.parse.quote(term, safe='')}", auth)
    candidates = [g for g in (found.get("data") or []) if isinstance(g, dict) and g.get("id")]
    want = normalized(term)
    if exact:
        same = [g for g in candidates if normalized(str(g.get("name", ""))) == want]
        partial = [g for g in candidates if (name := normalized(str(g.get("name", "")))) and (name in want or want in name)]
        candidates = same or partial
    covers = []
    for game in candidates[:games]:
        grids = _json(f"{CONFIG.steamgriddb_api}/grids/game/{int(game['id'])}?dimensions={GRID_DIMENSIONS}"
                      "&types=static&nsfw=false&humor=false", auth)
        for grid in (grids.get("data") or [])[:per_game]:
            url = grid.get("thumb") or grid.get("url")
            if _image_url(url):
                covers.append({"source": "steamgriddb", "url": url, "title": str(game.get("name", "")),
                               "page_url": f"https://www.steamgriddb.com/game/{int(game['id'])}"})
    return covers


def wikipedia(term: str, *, limit: int = 1, exact: bool = True) -> list[dict]:
    """The pictures of Wikipedia's articles about the game: with exact, only articles whose title holds its name
    ("The Legend of Zelda: A Link to the Past" for "A Link to the Past", "Doom (1993 video game)" for "DOOM 1993")."""
    query = urllib.parse.urlencode({
        "action": "query", "format": "json", "formatversion": "2", "generator": "search",
        "gsrsearch": f"{term} video game", "gsrnamespace": "0", "gsrlimit": "8", "prop": "pageimages|info",
        "inprop": "url", "piprop": "thumbnail", "pithumbsize": str(WIKIPEDIA_SIZE), "pilicense": "any", "redirects": "1"})
    found = _json(f"{CONFIG.wikipedia_api}?{query}")
    pages = sorted((found.get("query") or {}).get("pages") or [], key=lambda p: p.get("index", 0))
    want = normalized(term)
    covers = []
    for page in pages:
        title, url = str(page.get("title", "")), (page.get("thumbnail") or {}).get("source")
        if (exact and want not in normalized(title)) or not _image_url(url):
            continue
        covers.append({"source": "wikipedia", "url": url, "title": title,
                       "page_url": page.get("fullurl") or f"https://en.wikipedia.org/wiki/{urllib.parse.quote(title)}"})
        if len(covers) == limit:
            break
    return covers


def _download(url: str) -> tuple[bytes, str, str]:
    data = _fetch(url, limit=MAX_BYTES)
    what = kind(data)
    if what is None:
        raise CoverError("That is not a picture")
    return data, *what


# ----------------------------------------------------------------------------------------------------------------------
# The covers kept
# ----------------------------------------------------------------------------------------------------------------------
_locks: dict[str, threading.Lock] = {}
_locks_lock = threading.Lock()
_lookups = threading.Semaphore(3)  # lookups at the same time: a page opens many covers at once


def _lock(game: str) -> threading.Lock:
    with _locks_lock:
        return _locks.setdefault(game, threading.Lock())


def _row(game: str) -> Any:
    return db.query_one("SELECT * FROM game_covers WHERE game = ?", (game,))


def version(row: Any) -> int:
    """Changes whenever a game's cover does: the pictures' addresses carry it, so browsers keep each for long."""
    return int(row["updated_at"] * 1000)


def _store(game: str, source: str, *, data: bytes | None = None, ext: str = "", mime: str | None = None,
           title: str | None = None, page_url: str | None = None, chosen: bool = False) -> Any:
    """Keeps what was found or chosen for a game, in place of what it had, and removes the old picture."""
    old = _row(game)
    now = time.time()
    if old is not None and now * 1000 <= version(old):
        now = (version(old) + 1) / 1000  # a new version, also within the same millisecond
    name = None
    if data is not None:
        name = f"{hashlib.sha1(game.encode()).hexdigest()[:16]}-{int(now * 1000)}.{ext}"
        tmp = CONFIG.covers_dir / f".{name}.tmp"
        tmp.write_bytes(data)
        tmp.replace(CONFIG.covers_dir / name)
    db.execute("INSERT INTO game_covers(game, source, file, mime, title, page_url, chosen, updated_at) "
               "VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(game) DO UPDATE SET source = excluded.source, file = excluded.file, "
               "mime = excluded.mime, title = excluded.title, page_url = excluded.page_url, chosen = excluded.chosen, "
               "updated_at = excluded.updated_at",
               (game, source, name, mime, title, page_url, int(chosen), now))
    if old is not None and old["file"] and old["file"] != name:
        (CONFIG.covers_dir / old["file"]).unlink(missing_ok=True)
    return _row(game)


def _due(row: Any) -> bool:
    """Whether a game is (again) to be looked up."""
    if row is None:
        return True
    if row["chosen"] or row["file"]:
        return False
    wait = {"missing": MISSING_AGAIN, "failed": FAILED_AGAIN}.get(row["source"])
    return wait is not None and time.time() - row["updated_at"] > wait


def lookup(game: str) -> Any:
    """A game's cover, looked up first if it has none yet (or it is time to try again) and lookups are on."""
    row = _row(game)
    if not _due(row) or not app_settings.get_setting("cover_lookup"):
        return row
    with _lock(game), _lookups:
        row = _row(game)  # another request may have looked it up meanwhile
        if not _due(row):
            return row
        key = app_settings.get_setting("steamgriddb_key")
        term = search_term(game)
        answered = False
        # SteamGridDB first, with a key; Wikipedia when it has nothing, or does not answer (or takes the key no more)
        for find in ([lambda: steamgriddb(term, key)] if key else []) + [lambda: wikipedia(term)]:
            try:
                found = find()
                answered = True
            except _TROUBLE as e:
                log.info("Looking up the cover of %s: %s", game, getattr(e, "reason", e))
                continue
            for cover in found:
                try:
                    data, mime, ext = _download(cover["url"])
                except _TROUBLE:
                    continue
                return _store(game, cover["source"], data=data, ext=ext, mime=mime, title=cover["title"],
                              page_url=cover["page_url"])
        return _store(game, "missing" if answered else "failed")


def picture(game: str) -> tuple[Path, str, int] | None:
    """The file of a game's cover, its type and version, looking it up if need be."""
    row = lookup(game)
    if row is None or not row["file"]:
        return None
    path = CONFIG.covers_dir / row["file"]
    return (path, row["mime"], version(row)) if path.is_file() else None


def index() -> dict[str, int]:
    """Every game whose cover is known: its version, or 0 for a game that has none (the pages show its initials)."""
    return {r["game"]: version(r) if r["file"] else 0
            for r in db.query("SELECT game, file, updated_at FROM game_covers WHERE file IS NOT NULL "
                              "OR source IN ('none', 'missing')")}


def about(game: str) -> dict:
    """What an administrator sees of a game's cover: where it comes from, and whether they chose it."""
    row = _row(game)
    return {"game": game, "source": row["source"] if row else None, "title": row["title"] if row else None,
            "page_url": row["page_url"] if row else None, "chosen": bool(row and row["chosen"]),
            "version": version(row) if row and row["file"] else 0}


_warming = threading.Lock()


def warm(games: list[str]) -> None:
    """Looks up every game that has no cover yet, one after the other in the background, so the list of games shows
    them all the next time."""
    if not app_settings.get_setting("cover_lookup") or not _warming.acquire(blocking=False):
        return
    known = {r["game"]: r for r in db.query("SELECT * FROM game_covers")}
    due = [g for g in games if _due(known.get(g))]

    def run() -> None:
        try:
            for game in due:
                if not app_settings.get_setting("cover_lookup"):
                    break
                lookup(game)
        except Exception:  # noqa: BLE001 - a background task: it must not die silently with the lock held
            log.exception("Looking up covers failed")
        finally:
            _warming.release()

    if due:
        threading.Thread(target=run, name="covers", daemon=True).start()
    else:
        _warming.release()


def forget_found() -> int:
    """Forgets the covers that were looked up (not those an administrator chose), so they are looked up again: when the
    SteamGridDB key changes, or an administrator asks."""
    rows = db.query("SELECT game, file FROM game_covers WHERE chosen = 0")
    db.execute("DELETE FROM game_covers WHERE chosen = 0")
    for row in rows:
        if row["file"]:
            (CONFIG.covers_dir / row["file"]).unlink(missing_ok=True)
    return len(rows)


# ----------------------------------------------------------------------------------------------------------------------
# An administrator's choice
# ----------------------------------------------------------------------------------------------------------------------
# The pictures found for an administrator to pick from, by id: kept in the tmp folder for an hour
_previews: dict[str, dict] = {}
_previews_lock = threading.Lock()


def _preview_dir() -> Path:
    path = CONFIG.tmp_dir / "cover-previews"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _drop_old_previews() -> None:
    now = time.time()
    with _previews_lock:
        for pid, entry in list(_previews.items()):
            if now - entry["at"] > PREVIEW_TTL:
                entry["path"].unlink(missing_ok=True)
                del _previews[pid]


def search(term: str) -> dict:
    """Pictures for an administrator to choose from, from both sources: those SteamGridDB has of the first games it
    finds, and those of Wikipedia's first articles. Each is fetched here, to be shown from this server."""
    term = term.strip()
    if not term:
        raise CoverError("Enter what to search for")
    _drop_old_previews()
    key = app_settings.get_setting("steamgriddb_key")
    found, problems = [], []
    for name, find in (("SteamGridDB", (lambda: steamgriddb(term, key, games=3, per_game=4, exact=False)) if key else None),
                       ("Wikipedia", lambda: wikipedia(term, limit=6, exact=False))):
        if find is None:
            continue
        try:
            found += find()
        except _TROUBLE as e:
            problems.append(f"{name}: {getattr(e, 'reason', e)}")
    results = []
    for cover in found:
        pid = hashlib.sha1(cover["url"].encode()).hexdigest()[:24]
        with _previews_lock:
            known = _previews.get(pid)
        if known is None:
            try:
                data, mime, ext = _download(cover["url"])
            except _TROUBLE:
                continue
            path = _preview_dir() / f"{pid}.{ext}"
            path.write_bytes(data)
            with _previews_lock:
                _previews[pid] = known = {**cover, "path": path, "mime": mime, "ext": ext, "at": time.time()}
        results.append({"id": pid, "source": cover["source"], "title": cover["title"], "page_url": cover["page_url"]})
    return {"results": results, "problems": problems, "steamgriddb": bool(key)}


def preview(pid: str) -> tuple[Path, str] | None:
    with _previews_lock:
        entry = _previews.get(pid)
    return (entry["path"], entry["mime"]) if entry and entry["path"].is_file() else None


def choose(game: str, pid: str) -> dict:
    with _previews_lock:
        entry = _previews.get(pid)
    if entry is None or not entry["path"].is_file():
        raise CoverError("That picture is no longer here. Search again.", 404)
    _store(game, entry["source"], data=entry["path"].read_bytes(), ext=entry["ext"], mime=entry["mime"],
           title=entry["title"], page_url=entry["page_url"], chosen=True)
    return about(game)


def upload(game: str, data: bytes) -> dict:
    if len(data) > MAX_BYTES:
        raise CoverError(f"The picture may be up to {MAX_BYTES // (1024 * 1024)} MB", 413)
    what = kind(data)
    if what is None:
        raise CoverError("Upload a JPEG, PNG, WebP or GIF picture")
    _store(game, "upload", data=data, ext=what[1], mime=what[0], chosen=True)
    return about(game)


def none(game: str) -> dict:
    _store(game, "none", chosen=True)
    return about(game)


def automatic(game: str) -> dict:
    """Forgets an administrator's choice: the game is looked up again."""
    row = _row(game)
    if row is not None:
        db.execute("DELETE FROM game_covers WHERE game = ?", (game,))
        if row["file"]:
            (CONFIG.covers_dir / row["file"]).unlink(missing_ok=True)
    lookup(game)
    return about(game)
