from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse
from strawberry.fastapi import GraphQLRouter

from src.DBDefinitions.runtime import Database, DatabaseSettings
from src.GraphTypeDefinitions.GraphQLContext import GraphQLContext
from src.GraphTypeDefinitions.schema import schema

HTML_DIRECTORY = Path(__file__).resolve().parent / "src" / "Htmls"


@asynccontextmanager
async def lifespan(app: FastAPI):
    await Database().start(DatabaseSettings(
        #make_drop=True
    ))
    try:
        yield
    finally:
        await Database().stop()


async def get_gql_context(request: Request):
    return GraphQLContext(
        request=request,
        session_maker_factory=lambda: Database().session_maker,
    )


app = FastAPI(
    title='Event demo federated GraphQL endpoint',
    lifespan=lifespan,
)
app.include_router(GraphQLRouter(schema, context_getter=get_gql_context), prefix='/gql')


@app.get("/voyager", response_class=FileResponse)
async def voyager() -> FileResponse:
    return FileResponse(HTML_DIRECTORY / "voyager.html")


@app.get("/doc", response_class=FileResponse)
async def doc() -> FileResponse:
    return FileResponse(HTML_DIRECTORY / "liveschema.html")


@app.get("/ui", response_class=FileResponse)
async def ui() -> FileResponse:
    return FileResponse(HTML_DIRECTORY / "livedata.html")


@app.get("/test", response_class=FileResponse)
async def test() -> FileResponse:
    return FileResponse(HTML_DIRECTORY / "tests.html")
