from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from sift_engine.providers import Connection, ProviderError, complete
from sift_engine.security import ORIGINS, authorized

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


@app.get("/health")
def health() -> dict[str, str]:
    return {"service": "sift-engine", "status": "ready"}


app.add_middleware(
    CORSMiddleware,
    allow_origins=ORIGINS,
    allow_methods=["GET", "POST"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.post("/providers/test", dependencies=[Depends(authorized)])
async def test_connection(connection: Connection):
    try:
        await complete(connection, "Reply with OK.", "Connection test.", 24)
    except ProviderError as error:
        raise HTTPException(502, str(error)) from None
    return {"ok": True}
