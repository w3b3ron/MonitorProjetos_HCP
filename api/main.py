from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy import text

from .database import engine, initialize_database
from . import routes



@asynccontextmanager
async def lifespan(_: FastAPI):
    initialize_database()
    yield


app = FastAPI(title="HCP Monitoramento API", lifespan=lifespan)

app.include_router(routes.router, prefix="/api")

@app.get("/health")
def health():
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))
    return {"status": "ok"}
