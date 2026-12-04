import secrets

from fastapi import HTTPException, Request

ORIGINS = [
    "tauri://localhost",
    "http://tauri.localhost",
    "https://tauri.localhost",
    "http://127.0.0.1:1420",
]
SESSION = secrets.token_urlsafe(32)


def authorized(request: Request) -> None:
    supplied = request.headers.get("authorization", "")
    if not secrets.compare_digest(supplied.encode(), ("Bearer " + SESSION).encode()):
        raise HTTPException(401, "Open Sift to start a desktop session.")
    if request.headers.get("origin") not in [None, *ORIGINS]:
        raise HTTPException(403, "Untrusted origin.")
