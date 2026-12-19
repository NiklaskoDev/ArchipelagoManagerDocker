"""Copies of the servers' save files, so progress can be brought back after an accident.

While a game's save keeps changing, a copy is taken every half hour and the latest 48 are kept, about a day of play.
A copy is also taken before progress is reset or an older copy is restored, and whenever an admin asks; of those the
latest 20 are kept.

Also the backup of everything (the whole data folder as one zip) and putting one back (prepare_restore, apply_restore).
"""
from __future__ import annotations

import calendar
import json
import logging
import os
import re
import shutil
import sqlite3
import stat
import time
import zipfile
import zlib
from pathlib import Path, PurePosixPath

from . import gamepaths
from ..core import db
from ..core.config import CONFIG

log = logging.getLogger(__name__)

AUTO_INTERVAL = 30 * 60
KEEP_AUTO = 48
KEEP_OTHER = 20
_NAME = re.compile(r"^(\d{8}-\d{6})(?:-(\d+))?-(auto|manual|before-reset|before-restore|before-import)\.apsave$")


class BackupError(Exception):
    pass


def folder(game_id: int) -> Path:
    return gamepaths.game_dir(game_id) / "backups"


def listing(game_id: int) -> list[dict]:
    """The copies of a game's save, newest first. `saved_at` is when the server wrote that state."""
    result = []
    for path in folder(game_id).glob("*.apsave"):
        match = _NAME.match(path.name)
        if not match:
            continue
        stat = path.stat()
        result.append({"name": path.name, "reason": match.group(3), "size": stat.st_size, "saved_at": stat.st_mtime,
                       "created_at": calendar.timegm(time.strptime(match.group(1), "%Y%m%d-%H%M%S"))})
    # the time in the name, then the counter for several in one second
    result.sort(key=lambda b: (b["created_at"], int(_NAME.match(b["name"]).group(2) or 0)), reverse=True)
    return result


def path_of(game_id: int, name: str) -> Path:
    path = folder(game_id) / name
    if not _NAME.match(name) or not path.is_file():
        raise BackupError("No such backup")
    return path


def _read_complete(path: Path) -> bytes | None:
    """The save's bytes, or None while the server is in the middle of writing it (it writes in place)."""
    for _attempt in range(3):
        data = path.read_bytes()
        try:
            zlib.decompress(data)
            return data
        except zlib.error:
            time.sleep(0.5)
    return None


def create(game_id: int, reason: str) -> dict | None:
    """Copies the current save. None if the game has no save yet (or it could not be read whole)."""
    save = gamepaths.save_path(game_id)
    if not save.is_file():
        return None
    saved_at = save.stat().st_mtime
    data = _read_complete(save)
    if data is None:
        return None
    target_dir = folder(game_id)
    target_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    # Several copies in one second are numbered on, so they keep their order (also after old ones were pruned)
    taken = [int(m.group(2) or 0) for path in target_dir.iterdir() if (m := _NAME.match(path.name)) and m.group(1) == stamp]
    name = f"{stamp}-{max(taken) + 1}-{reason}.apsave" if taken else f"{stamp}-{reason}.apsave"
    tmp = target_dir / f".{name}.tmp"
    tmp.write_bytes(data)
    os.utime(tmp, (saved_at, saved_at))
    tmp.replace(target_dir / name)
    _prune(game_id)
    return next(b for b in listing(game_id) if b["name"] == name)


def _prune(game_id: int) -> None:
    entries = listing(game_id)
    autos = [b for b in entries if b["reason"] == "auto"]
    others = [b for b in entries if b["reason"] != "auto"]
    for entry in autos[KEEP_AUTO:] + others[KEEP_OTHER:]:
        (folder(game_id) / entry["name"]).unlink(missing_ok=True)


def maybe_auto(game_id: int) -> dict | None:
    """Takes the half-hourly copy if the save changed since the newest copy and the last automatic one is old enough."""
    save = gamepaths.save_path(game_id)
    if not save.is_file():
        return None
    entries = listing(game_id)
    if entries and max(b["saved_at"] for b in entries) >= save.stat().st_mtime:
        return None  # this state is already kept
    autos = [b for b in entries if b["reason"] == "auto"]
    if autos and time.time() - autos[0]["created_at"] < AUTO_INTERVAL:
        return None
    return create(game_id, "auto")


def restore(game_id: int, name: str) -> None:
    """Puts a copy back as the game's save, after keeping the current one. The server must not be running."""
    data = path_of(game_id, name).read_bytes()  # before the copy below, which may prune old copies
    if gamepaths.save_path(game_id).is_file():
        create(game_id, "before-restore")
    target = gamepaths.save_path(game_id)
    tmp = target.with_name(f".{target.name}.restore")
    tmp.write_bytes(data)
    tmp.replace(target)


def delete(game_id: int, name: str) -> None:
    path_of(game_id, name).unlink()


# ----------------------------------------------------------------------------------------------------------------------
# the backup of everything: the whole data folder as one zip, for an administrator to download
# ----------------------------------------------------------------------------------------------------------------------
# passing files, the templates, which are made again at startup, and the further Archipelago versions, which are large
# and downloaded again from the settings page (versions.py)
_NOT_KEPT = {"tmp", "templates", "ap-versions"}
_DATABASE = {"manager.sqlite3", "manager.sqlite3-wal", "manager.sqlite3-shm", "manager.sqlite3-journal"}
# a restore's own folders: the backup waiting for the next start, and the data it replaced
PENDING = "restore-pending"
REPLACED_PREFIX = "before-restore-"


def _stays(name: str) -> bool:
    """Folders at the top of the data folder that backups leave out and a restore leaves where they are."""
    return name in _NOT_KEPT or name == PENDING or name.startswith(REPLACED_PREFIX)


def data_archive(target: Path) -> int:
    """Writes the data folder into a zip at `target` and returns its size. The database goes in as a consistent copy
    (SQLite's backup), not as the file that may be changing; a file that disappears while it is read is left out."""
    data = CONFIG.data_dir
    copy = target.with_suffix(".sqlite3")
    source, dest = sqlite3.connect(CONFIG.db_path), sqlite3.connect(copy)
    try:
        source.backup(dest)
    finally:
        source.close()
        dest.close()
    try:
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=6, strict_timestamps=False) as zf:
            zf.write(copy, "manager.sqlite3")
            for root, dirs, files in os.walk(data):
                here = Path(root).relative_to(data)
                if here == Path("."):
                    dirs[:] = [d for d in dirs if not _stays(d)]
                dirs.sort()
                for name in sorted(files):
                    path = Path(root) / name
                    if (here == Path(".") and name in _DATABASE) or path.is_symlink():
                        continue
                    try:
                        zf.write(path, (here / name).as_posix())
                    except FileNotFoundError:
                        pass
    finally:
        copy.unlink(missing_ok=True)
    return target.stat().st_size


# ----------------------------------------------------------------------------------------------------------------------
# putting a backup of everything back: the zip is checked and unpacked into the data folder (restore-pending/) while the
# manager runs, and swapped in for the data at its next start, before anything opens the database
# ----------------------------------------------------------------------------------------------------------------------
_PLAN = ".restore.json"   # in restore-pending/: who restored which file; written last, so its presence means complete
_MOVED = ".restore-moved"  # in restore-pending/: the old data is out of the way
SPACE_MARGIN = 256 * 1024 * 1024  # left free for the database, the logs and the game servers


class RestoreError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _members(zf: zipfile.ZipFile) -> list[tuple[zipfile.ZipInfo, PurePosixPath]]:
    """The zip's entries and where each goes in the data folder. A zip of the folder itself rather than of its contents
    has everything one folder down, which is left out of the path. What backups never hold is skipped, as are links."""
    names = {info.filename for info in zf.infolist()}
    prefix = ""
    if "manager.sqlite3" not in names:
        tops = {name.split("/", 1)[0] for name in names}
        if len(tops) == 1 and f"{next(iter(tops))}/manager.sqlite3" in names:
            prefix = f"{next(iter(tops))}/"
    members = []
    for info in zf.infolist():
        if not info.filename.startswith(prefix) or info.filename == prefix:
            continue
        name = info.filename[len(prefix):]
        path = PurePosixPath(name)
        if "\\" in name or path.is_absolute() or ".." in path.parts:
            raise RestoreError("This zip has files that would land outside the data folder")
        if stat.S_ISLNK(info.external_attr >> 16) or _stays(path.parts[0]) or path.parts[0] in (_PLAN, _MOVED) \
                or name == "manager.sqlite3-shm":  # rebuilt from the database and its -wal
            continue
        members.append((info, path))
    if not any(path == PurePosixPath("manager.sqlite3") for _info, path in members):
        raise RestoreError("This zip is not a backup of everything: it has no manager.sqlite3")
    return members


def _check_database(path: Path) -> dict:
    """What the backup's database holds, once it is sure to be the manager's and readable by this version of it."""
    try:
        conn = sqlite3.connect(path, isolation_level=None)  # a -wal next to it (a zip made by hand) is taken in
        try:
            if conn.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise RestoreError("The database in this backup is damaged")
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            if not version or not {"users", "games"} <= tables:
                raise RestoreError("This zip is not a backup of everything: its database is not the manager's")
            if version > db.SCHEMA_VERSION:
                raise RestoreError(f"This backup comes from a newer version of the manager (database version {version}, "
                                   f"this one reads up to {db.SCHEMA_VERSION}). Update the manager first.")
            count = lambda sql: conn.execute(sql).fetchone()[0]  # noqa: E731
            return {"users": count("SELECT count(*) FROM users"), "games": count("SELECT count(*) FROM games"),
                    "configs": count("SELECT count(*) FROM configs") if "configs" in tables else 0}
        finally:
            conn.close()
    except sqlite3.DatabaseError:
        raise RestoreError("The database in this backup cannot be read") from None


def prepare_restore(archive: Path, *, by: str, filename: str) -> dict:
    """Checks a backup of everything and unpacks it into restore-pending/, to take the data's place at the next start
    (apply_restore). Returns what it holds: how many users, games and configs. Raises RestoreError."""
    pending = CONFIG.data_dir / PENDING
    shutil.rmtree(pending, ignore_errors=True)
    try:
        zf = zipfile.ZipFile(archive)
    except (zipfile.BadZipFile, OSError):
        raise RestoreError("This is not a zip file") from None
    with zf:
        members = _members(zf)
        needed = sum(info.file_size for info, _path in members)
        if needed + SPACE_MARGIN > shutil.disk_usage(CONFIG.data_dir).free:
            raise RestoreError(f"Unpacking this backup takes {needed // 2**20} MB, more than the data folder's disk has "
                               f"free. Make room and try again.", 507)
        pending.mkdir()
        root = pending.resolve()
        try:
            for info, path in members:
                target = pending.joinpath(*path.parts)
                if not target.resolve().is_relative_to(root):
                    raise RestoreError("This zip has files that would land outside the data folder")
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as source, open(target, "wb") as out:
                    shutil.copyfileobj(source, out, 1 << 20)
                # the times stay: they tell when a save or a copy of it was written (listing() above)
                written = time.mktime((*info.date_time, 0, 0, -1))
                os.utime(target, (written, written))
            found = _check_database(pending / "manager.sqlite3")
            plan = pending / f"{_PLAN}.tmp"
            plan.write_text(json.dumps({"by": by, "file": filename, "at": time.time(), **found}), encoding="utf-8")
            plan.replace(pending / _PLAN)
        except zipfile.BadZipFile as e:
            shutil.rmtree(pending, ignore_errors=True)
            raise RestoreError(f"This zip is damaged: {e}") from None
        except BaseException:
            shutil.rmtree(pending, ignore_errors=True)
            raise
    return found


def restore_waiting() -> bool:
    return (CONFIG.data_dir / PENDING / _PLAN).is_file()


def apply_restore() -> dict | None:
    """At startup, before the database is opened: a backup that prepare_restore made ready takes the place of the data.
    What it replaces moves into before-restore-<time>/ in the data folder, to be deleted by hand once it is not needed.
    Every step is a rename; a start cut short on the way carries on where it stopped. Returns the plan (who restored
    which file, and the folder the old data went to), or None when there was nothing to restore."""
    data = CONFIG.data_dir
    pending = data / PENDING
    if not pending.is_dir():
        return None
    if not (pending / _PLAN).is_file():  # unpacking was cut short
        shutil.rmtree(pending, ignore_errors=True)
        return None
    plan = json.loads((pending / _PLAN).read_text(encoding="utf-8"))
    if "kept_in" not in plan:
        plan["kept_in"] = REPLACED_PREFIX + time.strftime("%Y-%m-%d-%H%M%S")
        tmp = pending / f"{_PLAN}.tmp"
        tmp.write_text(json.dumps(plan), encoding="utf-8")
        tmp.replace(pending / _PLAN)
    if not (pending / _MOVED).exists():
        aside = data / plan["kept_in"]
        aside.mkdir(exist_ok=True)
        for entry in sorted(data.iterdir()):
            if not _stays(entry.name):
                entry.rename(aside / entry.name)
        (pending / _MOVED).touch()
    for entry in sorted(pending.iterdir()):
        if entry.name not in (_PLAN, _MOVED):
            entry.rename(data / entry.name)
    shutil.rmtree(pending)
    log.warning("Restored everything from the backup %s (by %s); the data it replaced is in %s",
                plan.get("file") or "?", plan.get("by"), data / plan["kept_in"])
    return plan
