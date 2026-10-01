"""Étape metadata : titre, légende et hashtags par plateforme ; les éléments imposés sont ajoutés sans le cerveau."""
import json
import logging
import re
from string import Template

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from clipfactory.brain.base import Brain
from clipfactory.brain.factory import get_brain
from clipfactory.brain.prompts import load_prompt
from clipfactory.brain.service import ask_validated
from clipfactory.config import PlatformLimits, ProfileRules, load_platforms, profile_config
from clipfactory.db.models import Clip, ClipMetadata, ClipState, Task, Video
from clipfactory.errors import InvalidBrainResponse
from clipfactory.pipeline.words import load_transcript, words_between
from clipfactory.settings import get_settings
from clipfactory.storage import video_dir

log = logging.getLogger(__name__)


class PlatformMetaOut(BaseModel):
    title: str | None = None
    description: str
    hashtags: list[str] = []


class ClipMetaOut(BaseModel):
    clip_id: int
    hook_keyword: str | None = None
    tiktok: PlatformMetaOut | None = None
    youtube: PlatformMetaOut | None = None
    instagram: PlatformMetaOut | None = None


class MetadataOut(BaseModel):
    clips: list[ClipMetaOut]


def normalize_hashtag(tag: str) -> str | None:
    body = re.sub(r"\W", "", tag.lstrip("#"))
    return f"#{body}" if body else None


def merge_hashtags(required: list[str], generated: list[str]) -> list[str]:
    out, seen = [], set()
    for raw in [*required, *generated]:
        tag = normalize_hashtag(raw)
        if tag and tag.lower() not in seen:
            seen.add(tag.lower())
            out.append(tag)
    return out


def truncate(text: str, limit: int) -> str:
    if limit <= 0:
        return ""
    text = text.strip()
    if len(text) <= limit:
        return text
    cut = text[:limit - 1]
    if " " in cut:
        cut = cut[:cut.rfind(" ")]
    return cut.rstrip() + "…"


def finalize(meta: PlatformMetaOut, limits: PlatformLimits, rules: ProfileRules) -> PlatformMetaOut:
    """Ajoute hashtags, mentions et suffixe imposés, puis tronque le texte généré (jamais les éléments imposés)."""
    tags = merge_hashtags(rules.required_hashtags, meta.hashtags)[:limits.max_hashtags]
    required_lines = [" ".join(rules.required_mentions), rules.caption_suffix]
    if limits.hashtags_in_description:
        required_lines.append(" ".join(tags))
    required = "\n".join(x for x in required_lines if x)
    room = limits.max_description - (len(required) + 1 if required else 0)
    body = truncate(meta.description, max(room, 0))
    description = "\n".join(x for x in [body, required] if x)
    title = truncate(meta.title, limits.max_title) if limits.has_title and meta.title and limits.max_title else None
    return PlatformMetaOut(title=title, description=description, hashtags=tags)


def write_metadata(s: Session, task: Task, brain: Brain | None = None) -> None:
    settings = get_settings()
    video = s.get(Video, task.video_id)
    profile = profile_config(s, video.profile_id)
    limits = load_platforms(settings.config_dir)
    query = select(Clip).where(Clip.video_id == video.id,
                               Clip.state.not_in([ClipState.REJECTED, ClipState.AUTO_REJECTED]))
    if ids := task.payload.get("clip_ids"):
        query = query.where(Clip.id.in_(ids))
    clips = s.scalars(query.order_by(Clip.id)).all()
    if not clips:
        return
    words = load_transcript(video_dir(video.id) / "transcript.json")["words"]
    items = [{"clip_id": c.id, "duration_s": round(c.end_s - c.start_s, 1), "title_idea": c.moment.title_idea,
              "hook": c.moment.hook, "text": " ".join(w["w"].strip() for w in words_between(words, c.start_s, c.end_s))}
             for c in clips]
    template, version = load_prompt("metadata")
    prompt = Template(template).safe_substitute(
        language=video.language or "la langue du clip", platforms=", ".join(profile.platforms),
        limits=json.dumps({p: limits[p].model_dump() for p in profile.platforms}, ensure_ascii=False),
        clips=json.dumps(items, ensure_ascii=False, indent=1))
    try:
        out = ask_validated(s, task, brain or get_brain(settings), stage="metadata", prompt=prompt,
                            prompt_version=version, model=MetadataOut,
                            limit_per_hour=settings.brain_max_calls_per_hour)
    except InvalidBrainResponse as e:  # spec §6 : repli déterministe plutôt que d'échouer la vidéo
        log.warning("métadonnées : %s ; repli déterministe", e)
        out = MetadataOut(clips=[])
    by_clip = {c.clip_id: c for c in out.clips}
    for clip in clips:
        answer = by_clip.get(clip.id)
        if answer and answer.hook_keyword and answer.hook_keyword.strip():
            clip.hook_keyword = answer.hook_keyword.strip()
        for platform in profile.platforms:
            meta = getattr(answer, platform, None) if answer else None
            if meta is None:  # repli déterministe si le cerveau a oublié ce clip ou cette plateforme
                meta = PlatformMetaOut(title=clip.moment.title_idea, description=clip.moment.hook, hashtags=[])
            if limits[platform].has_title and not (meta.title or "").strip():
                meta = meta.model_copy(update={"title": clip.moment.title_idea})
            final = finalize(meta, limits[platform], profile.rules)
            row = s.scalar(select(ClipMetadata).where(ClipMetadata.clip_id == clip.id,
                                                      ClipMetadata.platform == platform))
            if row is not None and row.edited:
                continue
            row = row or ClipMetadata(clip_id=clip.id, platform=platform)
            row.title, row.description, row.hashtags = final.title, final.description, final.hashtags
            row.prompt_version = version
            s.add(row)
    s.flush()
