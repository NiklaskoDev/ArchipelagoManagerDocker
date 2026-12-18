"""Profiles: any user's name, picture, friendship with the viewer and how they play."""
import json
import time

import pytest

from helpers import APClient, make_game, save_now, wait_for, wait_state

pytestmark = pytest.mark.ap


def profile(client, name):
    r = client.get(f"/api/profiles/{name}")
    assert r.status_code == 200, r.text
    return r.json()


def test_a_profile_counts_every_game_and_names_the_ones_the_viewer_sees(admin, make_user):
    ann_name, ann = make_user("ann")
    bob_name, bob = make_user("bob")
    gid, _job = make_game(admin, names=("Pro", "File"), owners={"Pro": ann, "File": bob})
    hidden, _job = make_game(admin, names=("Fil", "Es"), owners={"Fil": ann})  # Bob is not in this one

    # before anyone played
    mine = profile(ann, ann_name)
    assert mine["me"] is True and mine["friend"] is None and mine["games_together"] is None
    assert mine["username"] == ann_name and mine["role"] == "user" and mine["member_since"] and mine["avatar"] is None
    stats = mine["stats"]
    assert (stats["games"], stats["playing"], stats["finished"], stats["slots"], stats["goals"]) == (2, 2, 0, 2, 0)
    assert stats["locations"] == 50 and stats["checked"] == 0 and stats["yamls"] == 2
    assert stats["fastest_goal"] is None and stats["last_played"] is None
    assert mine["worlds"] == [{"game": "ChecksFinder", "slots": 2, "goals": 0}]
    assert {g["id"] for g in mine["recent"]} == {gid, hidden}

    # Bob sees the numbers of both games, but only the game he is in by name
    theirs = profile(bob, ann_name.upper())  # names in any case, as everywhere
    assert theirs["me"] is False and theirs["friend"] == "none" and theirs["games_together"] == 1
    assert theirs["stats"]["games"] == 2
    assert [g["id"] for g in theirs["recent"]] == [gid]
    game = theirs["recent"][0]
    assert game["slots"] == [{"name": "Pro", "game": "ChecksFinder", "goal": False, "released": False}] and game["players"] == 2
    assert game["outcome"] == "playing" and game["locations"] == 25

    # friends: asked, asked you, friends
    assert bob.post("/api/friends", json={"username": ann_name}).status_code == 200
    assert profile(bob, ann_name)["friend"] == "asked"
    assert profile(ann, bob_name)["friend"] == "asked_you"
    assert ann.post(f"/api/friends/{profile(ann, bob_name)['id']}/accept").status_code == 200
    friendship = profile(bob, ann_name)
    assert friendship["friend"] == "friends" and friendship["friends_since"] and friendship["stats"]["friends"] == 1

    # playing: checks, the last time they played, and a goal timed from the first check of the game
    admin.post(f"/api/games/{gid}/start")
    port = wait_state(admin, gid, "running")["port"]
    with APClient(port, "Pro", "ChecksFinder") as client:
        client.check(3)
    save_now(admin, gid)
    checked = wait_for(lambda: (p := profile(bob, ann_name))["stats"]["checked"] == 3 and p, timeout=60, message="the checks")
    assert checked["stats"]["last_played"] and checked["stats"]["goals"] == 0
    with APClient(port, "Pro", "ChecksFinder") as client:
        client.ws.send(json.dumps([{"cmd": "StatusUpdate", "status": 30}]))
        time.sleep(1)
    save_now(admin, gid)
    played = wait_for(lambda: (p := profile(bob, ann_name))["stats"]["goals"] and p, timeout=60, message="the goal")
    stats = played["stats"]
    assert stats["goals"] == 1 and stats["checked"] >= 3  # (the server may send the rest of the world at the goal)
    assert stats["fastest_goal"]["game"] == {"id": gid, "name": played["recent"][0]["name"]}
    assert stats["fastest_goal"]["seconds"] > 0 and stats["average_goal"] == stats["fastest_goal"]["seconds"]
    assert played["worlds"] == [{"game": "ChecksFinder", "slots": 2, "goals": 1}]
    assert played["recent"][0]["slots"][0]["goal"] is True and played["recent"][0]["checked"] == stats["checked"]
    admin.post(f"/api/games/{gid}/stop")

    # nobody by that name; a disabled account only for the administrators
    assert bob.get("/api/profiles/nobody-by-this-name").status_code == 404
    assert admin.patch(f"/api/users/{played['id']}", json={"disabled": True}).status_code == 200
    assert bob.get(f"/api/profiles/{ann_name}").status_code == 404
    assert profile(admin, ann_name)["disabled"] is True
    admin.patch(f"/api/users/{played['id']}", json={"disabled": False})
    for game_id in (gid, hidden):
        admin.delete(f"/api/games/{game_id}")
