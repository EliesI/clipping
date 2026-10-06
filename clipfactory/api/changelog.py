"""Notes de version : liste (page de la barre latérale), dernière version à montrer, version vue."""
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from clipfactory import changelog
from clipfactory.api.deps import SessionDep, current_user

router = APIRouter()


@router.get("/me/changelog")
def my_changelog(request: Request, s: SessionDep, locale: str = "fr") -> dict:
    user = current_user(request, s)
    releases = changelog.load().releases
    return {"releases": [changelog.view(r, locale) for r in releases],
            "unseen": changelog.unseen(user.seen_release, user.created_at)}


class SeenIn(BaseModel):
    version: str = Field(min_length=1, max_length=20)


@router.post("/me/changelog/seen", status_code=204)
def mark_seen(body: SeenIn, request: Request, s: SessionDep) -> None:
    user = current_user(request, s)
    if body.version not in {r.version for r in changelog.load().releases}:
        raise HTTPException(422, {"code": "unknown_version"})
    user.seen_release = body.version
    s.commit()
