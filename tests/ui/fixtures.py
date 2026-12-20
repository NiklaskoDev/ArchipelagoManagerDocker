"""Builds the files tests/ui/flows.mjs uploads: customchecks.apworld and pregenerated.zip.

    AP_DIR=/path/to/Archipelago SETUP_CODE=... python tests/ui/fixtures.py http://127.0.0.1:8080 /path/to/fixtures

Needs a throwaway manager with Archipelago and no users yet, and its setup code: it gets an administrator and a
generated game, whose multidata goes into the zip. The walkthrough itself then needs a fresh manager. AP_DIR is an
Archipelago checkout (only its ChecksFinder world is read, to repackage as the custom world).
"""
import os
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from helpers import build_apworld, make_game, pregenerated_zip  # noqa: E402

base, out = sys.argv[1].rstrip("/"), Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
admin = httpx.Client(base_url=base, headers={"X-Requested-With": "archipelago-manager"}, timeout=120)
r = admin.post("/api/auth/setup", json={"username": "admin", "password": "adminpass1", "code": os.environ["SETUP_CODE"]})
assert r.status_code == 200, r.text
game_id, _job = make_game(admin)
(out / "pregenerated.zip").write_bytes(pregenerated_zip(admin, game_id))
build_apworld(out / "customchecks.apworld", with_options=True)
print(f"fixtures written to {out}")
