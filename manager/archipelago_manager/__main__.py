"""`python -m archipelago_manager` starts the web server, and starts it again after a restore of everything
(core/restart.py)."""
import os
import sys

import uvicorn

from archipelago_manager.core import restart

if __name__ == "__main__":
    server = uvicorn.Server(uvicorn.Config("archipelago_manager.main:app", host=os.environ.get("HOST", "0.0.0.0"),
                                           port=int(os.environ.get("PORT", "8080")), log_level="info", access_log=False))
    restart.set_stopper(lambda: setattr(server, "should_exit", True))
    try:
        server.run()
    except KeyboardInterrupt:
        pass
    if restart.requested:
        sys.stdout.flush()
        sys.stderr.flush()
        os.execv(sys.executable, [sys.executable, "-m", "archipelago_manager"])
    if not server.started:
        sys.exit(3)  # as uvicorn.run does when the app could not start
