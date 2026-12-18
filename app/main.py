"""HTTP layer: three routes that hand everything to the Toolbox."""
from fastapi import FastAPI, Request

from app.data_cleaner import DataCleaner
from app.store import DataStore
from app.toolbox import Toolbox


def create_app(store: DataStore | None = None) -> FastAPI:
    if store is None:
        DataCleaner().run()
        store = DataStore()
    toolbox = Toolbox(store)
    app = FastAPI(title="Alcovia assistant tools")

    @app.get("/tools")
    def list_tools() -> dict:
        return toolbox.describe()

    @app.post("/tools/{tool_name}")
    async def call_tool(tool_name: str, request: Request) -> dict:
        try:
            body = await request.json()
        except ValueError:
            body = None
        return toolbox.call(tool_name, body)

    @app.post("/reset")
    def reset() -> dict:
        store.reset()
        return {"ok": True, "data": {"message": "Original data restored and action log cleared."}}

    return app
