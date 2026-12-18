"""Start the service:  python -m app

Listens on port 8000 on every interface, so it is also reachable from outside a container.
Set PORT or HOST to change that, for example HOST=127.0.0.1 for this machine only.
"""
import os

import uvicorn

from app.main import create_app

if __name__ == "__main__":
    uvicorn.run(create_app(), host=os.environ.get("HOST", "0.0.0.0"), port=int(os.environ.get("PORT", 8000)))
