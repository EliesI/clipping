"""Montage d'un clip : uniquement les écarts à l'automatique, en temps source (spec éditeur §5)."""
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError, model_validator

from clipfactory.config import FontName, TemplateConfig

MAX_EXTEND_S = 30.0
MIN_DURATION_S = 5.0
MIN_CAM_PX = 40                     # zone de webcam choisie à la main : taille minimale
MAX_DURATION_S = 180.0
HEX = r"^#[0-9A-Fa-f]{6}$"
Layout = Literal["S0", "S1", "DUO", "STACK", "FIT", "GAME"]   # GAME : jeu sur fond flou


class _Span(BaseModel):
    start: float
    end: float

    @model_validator(mode="after")
    def positive(self):
        if self.end <= self.start:
            raise ValueError("la fin doit être après le début")
        return self


class Trim(_Span):
    pass


class Cut(_Span):
    """Passage retiré à l'intérieur du clip (temps source)."""


OUT_W, OUT_H = 1080, 1920
MIN_ZONE_PX = 16
MAX_ZONES = 6
MAX_OVERLAYS = 20
ZoneRole = Literal["main", "p0", "p1", "image", "game", "cam"]


def _dst_ok(d: list[int]) -> bool:
    return (len(d) == 4 and d[2] >= MIN_ZONE_PX and d[3] >= MIN_ZONE_PX and d[0] >= 0 and d[1] >= 0
            and d[0] + d[2] <= OUT_W and d[1] + d[3] <= OUT_H)


def _src_ok(r: list[float]) -> bool:
    return (len(r) == 4 and all(0 <= v <= 1 for v in r) and r[2] > 0 and r[3] > 0
            and r[0] + r[2] <= 1 + 1e-6 and r[1] + r[3] <= 1 + 1e-6)


class ZoneSlot(BaseModel):
    """Zone de la mise en page d'un segment : destination en pixels de sortie ; source normalisée (fixe) ou absente
    (automatique : suit l'analyse, recalculée au format de la destination)."""
    role: ZoneRole
    dst: list[int]
    src: list[float] | None = None

    @model_validator(mode="after")
    def _check(self):
        if not _dst_ok(self.dst):
            raise ValueError(f"zone : destination [x, y, l, h] dans {OUT_W}×{OUT_H}, au moins {MIN_ZONE_PX} px")
        if self.src is not None and not _src_ok(self.src):
            raise ValueError("zone : source [x, y, l, h] normalisée attendue")
        return self


class Overlay(_Span):
    """Incrustation : rectangle (normalisé) de la vidéo d'origine, ou d'une image importée (`asset` : logo, PNG
    transparent compris), collé sur la sortie (pixels) le temps du span, avec un fondu d'entrée et de sortie."""
    src: list[float] = [0.0, 0.0, 1.0, 1.0]
    dst: list[int]
    asset: str | None = None
    fade: float = Field(0.0, ge=0, le=3)

    @model_validator(mode="after")
    def _check(self):
        if not _src_ok(self.src):
            raise ValueError("incrustation : source [x, y, l, h] normalisée attendue")
        if not _dst_ok(self.dst):
            raise ValueError(f"incrustation : destination [x, y, l, h] dans {OUT_W}×{OUT_H}, au moins {MIN_ZONE_PX} px")
        return self


class FramingSegment(_Span):
    layout: Layout | None = None
    x: float | None = Field(None, ge=0, le=1)
    zoom: int | None = Field(None, gt=0)
    y: float | None = Field(None, ge=0, le=1)        # centre vertical du cadre unique (absent : en haut)
    # écran partagé recadré à la main : [cx, cy, largeur] normalisés par panneau, du haut vers le bas
    panels: list[list[float]] | None = None
    # personne à suivre, cliquée dans l'éditeur : [instant source, x, y] (x, y normalisés) ; calculé à l'analyse
    follow: list[float] | None = None
    # mise en page réglée à la main : zones (ordre = empilement, la dernière devant) et fond hors des zones
    zones: list[ZoneSlot] | None = Field(None, max_length=MAX_ZONES)
    background: Literal["blur", "black"] | None = None

    @model_validator(mode="after")
    def _panels(self):
        p = self.panels
        if p is not None and (len(p) != 2 or any(len(b) != 3 or not all(0 <= v <= 1 for v in b) or b[2] <= 0
                                                 for b in p)):
            raise ValueError("écran partagé : deux cadres [cx, cy, largeur] entre 0 et 1 attendus")
        f = self.follow
        if f is not None and (len(f) != 3 or not 0 <= f[1] <= 1 or not 0 <= f[2] <= 1
                              or not self.start - 1e-6 <= f[0] <= self.end + 1e-6):
            raise ValueError("suivi : [instant dans le segment, x, y] attendu, x et y entre 0 et 1")
        return self


class WordEdit(BaseModel):
    text: str | None = Field(None, max_length=60)
    start: float | None = None
    end: float | None = None
    hidden: bool = False
    group: int | None = None     # mots fusionnés dans l'éditeur : même entier = un seul sous-titre


class StyleEdit(BaseModel):
    template: str
    overrides: dict[str, Any] = {}


class TitleEdit(BaseModel):
    text: str | None = Field(None, max_length=200)
    enabled: bool | None = None


class Band(_Span):
    text: str = Field(min_length=1, max_length=200)
    y: int = Field(ge=0, le=1920)
    x: int | None = Field(None, ge=0, le=1080)   # centre horizontal (bandeau ajusté au texte) ; absent : centré
    font: FontName = "Montserrat ExtraBold"
    bold: bool = False
    size: int = Field(64, ge=12, le=300)
    color: str = Field("#FFFFFF", pattern=HEX)
    background: str = Field("#000000", pattern=HEX)
    padding: int = Field(18, ge=0, le=80)
    full_width: bool = True


class Broll(_Span):
    asset: str
    fit: Literal["cover", "contain"] = "cover"
    sound: bool = False
    offset: float = Field(0.0, ge=0)


class Music(_Span):
    asset: str
    offset: float = Field(0.0, ge=0)
    volume: float = Field(0.25, ge=0, le=1)


class Montage(BaseModel):
    trim: Trim
    framing: list[FramingSegment] = []
    words: dict[int, WordEdit] = {}
    style: StyleEdit
    title: TitleEdit = TitleEdit()
    hook_keyword: str | None = Field(None, max_length=60)
    bands: list[Band] = []
    broll: list[Broll] = []
    music: list[Music] = []
    overlays: list[Overlay] = Field([], max_length=MAX_OVERLAYS)
    voice_volume: float = Field(1.0, ge=0, le=1.5)
    cuts: list[Cut] = []
    # points de coupe du clip posés dans l'éditeur (touche C) : ils délimitent des morceaux à supprimer ; sans effet
    # sur le rendu par eux-mêmes (un morceau supprimé devient un passage coupé)
    splits: list[float] = Field([], max_length=500)
    markers: list[float] = Field([], max_length=200)   # repères posés dans la timeline (touche M), temps source
    # webcam de la mise en page camsplit : [x, y, w, h] px source ; [] : pas de webcam ; None : celle de la vidéo
    cam_box: list[int] | None = None

    @model_validator(mode="after")
    def _cam_box(self) -> "Montage":
        b = self.cam_box
        if b:
            if len(b) != 4:
                raise ValueError("zone de webcam : [x, y, w, h] attendu")
            if b[0] < 0 or b[1] < 0 or b[2] < MIN_CAM_PX or b[3] < MIN_CAM_PX:
                raise ValueError(f"zone de webcam : x, y ≥ 0 et au moins {MIN_CAM_PX} px de côté")
        return self


def deep_merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in over.items():
        out[k] = deep_merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


# Écart toléré aux bornes du clip pour ce qu'on y pose : les bornes viennent des images (44,0333… s à 30 i/s),
# l'éditeur arrondit au centième.
BOUND_EPS = 0.01


def check_montage(m: Montage, *, clip_start: float, clip_end: float, source_duration: float,
                  stack_spans: list[tuple[float, float]], templates: dict[str, dict], assets: set[str],
                  source_size: tuple[int, int] | None = None) -> list[str]:
    """Cohérence du montage par rapport au clip, à sa vidéo et aux fichiers importés. Liste vide = valide."""
    errors: list[str] = []
    t = m.trim
    if t.start < clip_start - MAX_EXTEND_S - 1e-6 or t.end > clip_end + MAX_EXTEND_S + 1e-6:
        errors.append(f"les bornes ne peuvent pas dépasser de plus de {MAX_EXTEND_S:g} s celles du clip d'origine")
    if t.start < 0 or t.end > source_duration + 1e-6:
        errors.append("les bornes sortent de la vidéo source")
    cuts = sorted(m.cuts, key=lambda c: c.start)
    for c in cuts:
        if c.start < t.start - BOUND_EPS or c.end > t.end + BOUND_EPS:
            errors.append(f"passage coupé {c.start:.2f}–{c.end:.2f} : hors des bornes du clip")
    for a, b in zip(cuts, cuts[1:]):
        if b.start < a.end - 1e-6:
            errors.append(f"les passages coupés {a.start:.2f}–{a.end:.2f} et {b.start:.2f}–{b.end:.2f} se chevauchent")
    kept = t.end - t.start - sum(max(0.0, min(c.end, t.end) - max(c.start, t.start)) for c in cuts)
    if not MIN_DURATION_S <= kept <= MAX_DURATION_S:
        errors.append(f"la durée du clip doit être entre {MIN_DURATION_S:g} et {MAX_DURATION_S:g} s"
                      + (" (passages coupés retirés)" if cuts else ""))
    segs = sorted(m.framing, key=lambda s: s.start)
    for a, b in zip(segs, segs[1:]):
        if b.start < a.end - 1e-6:
            errors.append(f"les segments de cadrage {a.start:.2f}–{a.end:.2f} et {b.start:.2f}–{b.end:.2f} se chevauchent")
    for s in segs:
        if s.layout == "STACK" and not s.panels and not any(lo - 1e-6 <= s.start and s.end <= hi + 1e-6 for lo, hi in stack_spans):
            errors.append(f"écran partagé impossible entre {s.start:.2f} et {s.end:.2f} s : une seule personne détectée")
    for kind, items in (("bande", m.bands), ("B-roll", m.broll), ("musique", m.music), ("incrustation", m.overlays)):
        for i, it in enumerate(items, 1):
            if it.start < t.start - BOUND_EPS or it.end > t.end + BOUND_EPS:
                errors.append(f"{kind} {i} : hors des bornes du clip")
    for it in [*m.broll, *m.music, *(o for o in m.overlays if o.asset)]:
        if it.asset not in assets:
            errors.append(f"fichier importé introuvable : {it.asset}")
    if m.cam_box and source_size and (m.cam_box[0] + m.cam_box[2] > source_size[0]
                                      or m.cam_box[1] + m.cam_box[3] > source_size[1]):
        errors.append(f"zone de webcam hors de l'image ({source_size[0]}×{source_size[1]})")
    if m.style.template not in templates:
        errors.append(f"modèle de style inconnu : {m.style.template}")
    else:
        unknown = sorted(set(m.style.overrides) - set(TemplateConfig.model_fields))
        if unknown:
            errors.append(f"réglages de style inconnus : {', '.join(unknown)}")
        else:
            try:
                TemplateConfig.model_validate(deep_merge(templates[m.style.template], m.style.overrides))
            except ValidationError as e:
                fields = sorted({str(err["loc"][0]) for err in e.errors()})
                errors.append(f"réglages de style invalides : {', '.join(fields)}")
    return errors
