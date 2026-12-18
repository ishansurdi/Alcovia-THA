"""Start the service:  python -m app  (listens on http://127.0.0.1:8000, or PORT if set)."""
import os

import uvicorn

from app.main import create_app

if __name__ == "__main__":
    uvicorn.run(create_app(), host="127.0.0.1", port=int(os.environ.get("PORT", 8000)))
