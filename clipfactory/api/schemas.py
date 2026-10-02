from typing import Literal

from pydantic import BaseModel, model_validator


class VideoIn(BaseModel):
    url: str | None = None
    path: str | None = None   # nom d'un fichier de data/inbox
    profile: str = "default"

    @model_validator(mode="after")
    def one_source(self) -> "VideoIn":
        # une chaîne vide ou blanche équivaut à une source absente
        self.url = self.url.strip() if self.url and self.url.strip() else None
        self.path = self.path if self.path and self.path.strip() else None
        if (self.url is None) == (self.path is None):
            raise ValueError("donner soit `url`, soit `path`")
        return self


class VideoOut(BaseModel):
    id: int
    state: str
    url: str | None
    title: str | None
    existing: bool = False


class ClipSummary(BaseModel):
    id: int
    video_id: int
    state: str
    start_s: float
    end_s: float
    qa_score: float | None
    title_idea: str


class TaskOut(BaseModel):
    id: int
    kind: str
    state: str
    video_id: int | None
    clip_id: int | None
    attempts: int
    duration_ms: int | None
    error: str | None
    payload: dict


class VideoDetail(VideoOut):
    language: str | None
    duration_s: float | None
    error: str | None
    owner_email: str | None = None
    clips: list[ClipSummary]
    tasks: list[TaskOut]


class PlatformText(BaseModel):
    title: str | None = None
    description: str | None = None
    hashtags: list[str] | None = None


class ClipDetail(ClipSummary):
    hook: str
    qa_report: dict | None
    metadata: dict[str, dict]
    renders: list[str]


class ClipPatch(BaseModel):
    state: Literal["approved", "rejected", "to_review"] | None = None
    metadata: dict[Literal["tiktok", "youtube", "instagram"], PlatformText] | None = None


class RerenderIn(BaseModel):
    template: str
