"""The manager restarting itself, which a restore of everything needs (backups.apply_restore runs at the start).

`python -m archipelago_manager`, the container's command, hands over a way to end the web server. Once it has stopped
(the game servers saved and stopped, as on any stop), __main__ starts the manager anew in the same process (os.execv),
so the container keeps running. Started some other way, the manager cannot restart itself: someone restarts it.
"""
from __future__ import annotations

from collections.abc import Callable

_stop: Callable[[], None] | None = None
requested = False


def set_stopper(stop: Callable[[], None]) -> None:
    global _stop
    _stop = stop


def possible() -> bool:
    return _stop is not None


def request() -> None:
    """Ends the web server so that __main__ starts it again."""
    global requested
    if _stop is not None:
        requested = True
        _stop()
