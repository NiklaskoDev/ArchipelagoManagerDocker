"""Profiles (accounts/profiles.py): any user's name, picture and how they play, for everyone who is signed in."""
from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, HTTPException

from ..accounts import profiles
from ..core.security import current_user, is_admin
from .games import can_see

router = APIRouter(prefix="/api")


@router.get("/profiles/{username}")
def user_profile(username: str, user: sqlite3.Row = Depends(current_user)) -> dict:
    """A user's profile by their name. A disabled account has none, but for the administrators."""
    person = profiles.find(username)
    if not person or (person["disabled"] and not is_admin(user)):
        raise HTTPException(404, "No such user")
    return profiles.profile(person, user, lambda game: can_see(game, user))
