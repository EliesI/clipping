"""Description TikTok d'un clip, à la demande (bouton de la page du clip) : Claude écrit l'accroche, les hashtags et une
éventuelle alerte à partir des paroles du clip ; le crédit du stream et la mention Clipy sont ajoutés ici."""
from string import Template

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from clipfactory.brain.base import Brain
from clipfactory.brain.factory import get_brain
from clipfactory.brain.prompts import load_prompt
from clipfactory.brain.service import ask_validated
from clipfactory.db.models import Clip, ClipMetadata
from clipfactory.montage.store import get_montage
from clipfactory.pipeline.metadata import merge_hashtags
from clipfactory.pipeline.words import words_between
from clipfactory.settings import get_settings
from clipfactory.storage import read_transcript

MAX_HASHTAGS = 5
CLIPY_MENTION = "clip fait avec Clipy (clipy.fr)"
CLIPY_MENTION_EN = "clip made with Clipy (clipy.fr)"


class CaptionOut(BaseModel):
    hook: str
    hashtags: list[str] = []
    warning: str | None = None


def clip_text(clip: Clip, montage=None) -> str:
    """Paroles du clip tel qu'il est monté : découpe de l'éditeur si elle existe, passages retirés exclus."""
    start, end = (montage.trim.start, montage.trim.end) if montage else (clip.start_s, clip.end_s)
    words = words_between(read_transcript(clip.video_id)["words"], start, end)
    cuts = montage.cuts if montage else []
    kept = [w for w in words if not any(c.start <= (w["s"] + w["e"]) / 2 <= c.end for c in cuts)]
    return " ".join(w["w"].strip() for w in kept)


def assemble(hook: str, hashtags: list[str], channel: str | None, clipy: bool, lang: str = "fr") -> str:
    en = lang == "en"
    stream = (f"🎬 Stream by {channel}" if en else f"🎬 Stream de {channel}") if channel else ""
    mention = (CLIPY_MENTION_EN if en else CLIPY_MENTION) if clipy else ""
    credit = " — ".join(x for x in [stream, mention] if x)
    return "\n\n".join(x for x in [hook.strip(), credit, " ".join(hashtags)] if x)


def generate(s: Session, clip: Clip, *, clipy: bool, lang: str = "fr", brain: Brain | None = None) -> dict:
    """Écrit la description TikTok du clip (rangée comme ses métadonnées TikTok) et la renvoie avec l'alerte."""
    settings = get_settings()
    video = clip.video
    montage, _ = get_montage(s, clip.id)
    duration = (montage.trim.end - montage.trim.start - sum(c.end - c.start for c in montage.cuts) if montage
                else clip.end_s - clip.start_s)
    template, version = load_prompt("caption")
    prompt = Template(template).safe_substitute(
        language=video.language or "la langue du clip", video_title=video.title or "—", channel=video.channel or "—",
        duration=round(duration), title_idea=clip.moment.title_idea or "—", hook=clip.moment.hook or "—",
        text=clip_text(clip, montage) or "(aucune parole)")
    out = ask_validated(s, None, brain or get_brain(settings, "caption"), stage="caption", prompt=prompt,
                        prompt_version=version, model=CaptionOut, limit_per_hour=settings.brain_max_calls_per_hour)
    tags = merge_hashtags([], out.hashtags)[:MAX_HASHTAGS]
    description = assemble(out.hook, tags, video.channel, clipy, lang)
    row = s.scalar(select(ClipMetadata).where(ClipMetadata.clip_id == clip.id, ClipMetadata.platform == "tiktok"))
    row = row or ClipMetadata(clip_id=clip.id, platform="tiktok")
    row.description, row.hashtags, row.prompt_version, row.edited = description, tags, version, True
    s.add(row)
    s.flush()
    return {"description": description, "hashtags": tags, "warning": (out.warning or "").strip() or None}
