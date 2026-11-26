"""Configuration versionnée en YAML : limites des plateformes, modèles de style, profils, seuils de cadrage."""
import sys
from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, Field, StringConstraints, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from clipfactory.db.models import Profile, Template

Platform = Literal["tiktok", "youtube", "instagram"]
PLATFORMS: tuple[str, ...] = ("tiktok", "youtube", "instagram")


# Nom de police : écrit tel quel dans la ligne « Style: » de l'ASS, où une virgule ou un saut de ligne la casserait
FontName = Annotated[str, StringConstraints(pattern=r"^[^,\r\n]+$")]
HexColor = Annotated[str, StringConstraints(pattern=r"^#[0-9A-Fa-f]{6}$")]


class ConfigError(Exception):
    pass


class PlatformLimits(BaseModel):
    has_title: bool
    max_title: int | None
    max_description: int
    max_hashtags: int
    hashtags_in_description: bool


class TitleBar(BaseModel):
    enabled: bool = True
    font: FontName = "Montserrat ExtraBold"
    size: int = 72
    min_size: int = 44       # plus petit que ça, le titre n'est plus lisible : on signale le débordement
    max_lines: int = 2
    margin_v: int = 220      # sous la barre d'interface de TikTok / Reels en haut de l'écran
    margin_x: int = 80
    x: int | None = Field(None, ge=0, le=1080)   # centre horizontal du titre (déplacé dans l'éditeur) ; absent : centré
    box_padding: int = 16    # épaisseur du bandeau blanc autour du texte
    avoid_faces: bool = True     # visage sous le titre → bandeau réservé en haut, image en dessous
    avoid_faces_s: float = 0.3   # tolérance (s cumulées) avant de passer en bandeau
    face_gap: int = 30           # marge (px) entre le bas du titre et le haut du visage
    band_padding: int = 16       # marge du bandeau autour du cadre blanc du titre
    box_color: HexColor = "#FFFFFF"   # couleur du cadre derrière le titre
    text_color: HexColor = "#000000"
    box_opacity: float = Field(1.0, ge=0, le=1)   # 1 : cadre opaque


class Grade(BaseModel):
    """Étalonnage appliqué à l'image avant les sous-titres (valeurs des filtres ffmpeg eq / colorbalance / curves)."""
    brightness: float = 0.0
    contrast: float = 1.0
    saturation: float = 1.0
    gamma: float = 1.0
    shadows: tuple[float, float, float] = (0.0, 0.0, 0.0)     # décalage R, V, B dans les ombres (-1 à 1)
    midtones: tuple[float, float, float] = (0.0, 0.0, 0.0)
    highlights: tuple[float, float, float] = (0.0, 0.0, 0.0)
    curve: list[tuple[float, float]] = []                     # courbe de tons (entrée, sortie) entre 0 et 1
    vignette: float = 0.0                                     # angle du vignettage en radians, 0 = aucun


class Hook(BaseModel):
    """Accroche en cascade sur la première phrase du clip."""
    enabled: bool = False
    min_words: int = 4           # phrase plus courte (« Numéro 1. ») : l'accroche continue sur la suivante
    max_words: int = 10
    max_s: float = 4.0
    size: int = 110
    small_ratio: float = 0.6      # mots de 3 lettres ou moins
    keyword_ratio: float = 1.3
    step: float = 0.6             # décalage du mot suivant : part de la largeur du précédent
    leading: float = 0.85         # interligne en part de la taille
    margin_x: int = 70
    top: int = 300                # haut de la zone (descendu sous le titre si besoin)
    bottom: int = 1300
    glitch_fonts: list[FontName] = ["Standard Symbols PS", "Z003"]
    glitch_min_s: float = 0.02    # intervalle entre deux changements de police du mot-clé (irrégulier)
    glitch_max_s: float = 0.14
    sfx: bool = False             # tic à chaque changement de police + impact à la fin de l'accroche
    tick_gain: float = 0.5        # niveau des tics (1 = pleine échelle)
    impact: str | None = None     # fichier de assets/sfx/ (sans extension) joué à la fin de l'accroche
    impact_gain: float = 0.8
    impact_hit_s: float = 0.5     # instant du coup dans le fichier d'impact (aligné sur la fin de l'accroche)


class GameBand(BaseModel):
    """Cadrage « jeu sur fond flou » (GAME) : part de la largeur du jeu gardée nette, décalage vertical (px)."""
    frac: float = Field(0.70, ge=0.5, le=1.0)
    offset_y: int = Field(-80, ge=-600, le=600)


class CamSplit(BaseModel):
    """Mise en page « webcam en haut, jeu en bas » (streams de jeu)."""
    cam_h: int = Field(608, ge=200, le=1200)   # hauteur de la zone webcam en sortie ; le jeu occupe le reste
    sharpen: float = Field(0.8, ge=0, le=3)    # netteté de la webcam agrandie (masque flou, 0 : aucune)
    title_gap: int = Field(52, ge=-1200, le=1900)   # du haut de la zone jeu au haut du texte du titre (négatif : au-dessus)


class TemplateConfig(BaseModel):
    font: FontName = "Montserrat Black"
    size: int = 80
    color: str = "#FFFFFF"
    highlight: str | None = "#FFD400"   # None : pas de mise en valeur du mot prononcé
    outline: int = 7
    shadow: int = 4
    shadow_blur: float = 0     # > 0 : ombre douce floutée (calque à part) au lieu de l'ombre nette de libass
    spacing: float = 0         # espacement des lettres en px (négatif : lettres resserrées)
    bold: bool = False         # graisse grasse de la famille `font` (pour les familles sans nom « … Bold » dédié)

    @property
    def font_query(self) -> str:
        """Police à mesurer, telle que libass la choisira (famille + graisse)."""
        return f"{self.font}:bold" if self.bold else self.font
    y: int = 1380
    x: int = Field(540, ge=0, le=1080)   # centre horizontal des sous-titres (déplacés dans l'éditeur)
    margin_x: int = 60
    words_per_group: int = 3
    max_chars: int = 18
    uppercase: bool = True
    lowercase: bool = False    # sous-titres tout en minuscules (si uppercase est faux) ; le titre garde sa casse
    title_bar: TitleBar = TitleBar()
    hook: Hook = Hook()
    grade: Grade | None = None       # dans le YAML : nom d'un preset de config/grades/
    subtitles: bool = True           # faux : ni sous-titres mot à mot ni accroche (le titre reste)
    layout: Literal["auto", "camsplit"] = "auto"   # camsplit : webcam en haut, jeu en bas, tout le clip
    camsplit: CamSplit = CamSplit()
    game_band: GameBand = GameBand()                # cadrage GAME (et camsplit sans webcam trouvée)


class ProfileRules(BaseModel):
    min_duration_s: float = 20
    max_duration_s: float = 90
    min_score: float = 7
    excluded_flags: list[str] = ["sponsor", "sensitive"]
    required_hashtags: list[str] = []
    required_mentions: list[str] = []
    caption_suffix: str = ""
    brief: str = ""                  # ce que ce compte cherche : transmis au cerveau quand il choisit les moments


class ProfileConfig(BaseModel):
    name: str
    template: str
    platforms: list[Platform]
    rules: ProfileRules = ProfileRules()


class FramingParams(BaseModel):
    """Seuils validés sur le prototype (spec §5.2 et §7)."""
    analysis_w: int = 640
    analysis_h: int = 360
    dead_zone: float = 0.035
    smooth_s: float = 0.35
    presence_window: int = 6
    dominance: float = 2.5
    dominance_exit: float = 1.6
    dominance_smooth_s: float = 1.5
    min_run_s: float = 0.8
    fit_ratio: float = 0.9
    min_presence: float = 0.3
    min_face_ratio: float = 0.3
    secondary_ratio: float = 0.35
    stack_face_frac: float = 0.28
    text_band: float = 0.62
    zoom_max_h: int = 800
    ocr_step: int = 5
    speaker_step_s: float = 2.0     # échantillonnage de la vidéo entière pour trouver les orateurs
    speaker_min_share: float = 0.10  # part des images échantillonnées où un visage doit apparaître
    speaker_sim: float = 0.363       # similarité cosinus SFace « même personne »
    speaker_min_match: float = 0.5   # part des empreintes d'une piste qui doivent ressembler à un orateur
    # zone jeu (camsplit) : False = cadrage fixe au centre (jeu à la 3e personne : le perso y est presque toujours ;
    # suivre les corps détectés faisait sauter le cadre d'un PNJ à l'autre et à chaque angle de caméra du jeu)
    game_follow: bool = False


def _read(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def load_platforms(config_dir: Path) -> dict[str, PlatformLimits]:
    raw = _read(config_dir / "platforms.yaml")
    return {name: PlatformLimits(**raw[name]) for name in PLATFORMS}


def load_grades(config_dir: Path) -> dict[str, Grade]:
    return {p.stem: Grade(**_read(p)) for p in sorted((config_dir / "grades").glob("*.yaml"))}


def load_templates(config_dir: Path) -> dict[str, TemplateConfig]:
    grades = load_grades(config_dir)
    out = {}
    for p in sorted((config_dir / "templates").glob("*.yaml")):
        raw = _read(p)
        if isinstance(raw.get("grade"), str):
            if raw["grade"] not in grades:
                raise ConfigError(f"modèle {p.name} : étalonnage inconnu « {raw['grade']} »")
            raw["grade"] = grades[raw["grade"]]
        out[p.stem] = TemplateConfig(**raw)
    return out


def load_profiles(config_dir: Path, templates: dict[str, TemplateConfig]) -> dict[str, ProfileConfig]:
    out = {}
    for p in sorted((config_dir / "profiles").glob("*.yaml")):
        try:
            prof = ProfileConfig(name=p.stem, **_read(p))
        except ValidationError as e:
            raise ConfigError(f"profil {p.name} invalide : {e}") from e
        if prof.template not in templates:
            raise ConfigError(f"profil {p.name} : modèle de style inconnu « {prof.template} »")
        out[prof.name] = prof
    return out


def load_framing(config_dir: Path) -> FramingParams:
    path = config_dir / "framing.yaml"
    return FramingParams(**_read(path)) if path.exists() else FramingParams()


def sync_to_db(s: Session, config_dir: Path) -> None:
    """Crée ou met à jour les modèles de style et les profils par leur nom (idempotent)."""
    templates = load_templates(config_dir)
    rows: dict[str, Template] = {}
    for name, cfg in templates.items():
        row = s.scalar(select(Template).where(Template.name == name)) or Template(name=name)
        row.config = cfg.model_dump()
        s.add(row)
        rows[name] = row
    s.flush()
    for name, prof in load_profiles(config_dir, templates).items():
        row = s.scalar(select(Profile).where(Profile.name == name)) or Profile(name=name)
        row.template_id = rows[prof.template].id
        row.platforms = list(prof.platforms)
        row.rules = prof.rules.model_dump()
        s.add(row)
    s.flush()
    # modèle retiré de config/templates : supprimé s'il ne sert plus (aucun rendu, aucun profil) ; sinon gardé
    from clipfactory.db.models import Render
    for row in s.scalars(select(Template).where(Template.name.not_in(list(templates)))).all():
        used = s.scalar(select(Render.id).where(Render.template_id == row.id).limit(1)) is not None or \
            s.scalar(select(Profile.id).where(Profile.template_id == row.id).limit(1)) is not None
        if not used:
            s.delete(row)
    s.flush()


def profile_config(s: Session, profile_id: int) -> ProfileConfig:
    row = s.get(Profile, profile_id)
    return ProfileConfig(name=row.name, template=row.template.name, platforms=row.platforms,
                         rules=ProfileRules(**row.rules))


if __name__ == "__main__" and sys.argv[1:] == ["sync"]:
    from clipfactory.db.session import session_factory
    from clipfactory.settings import get_settings

    with session_factory()() as session:
        sync_to_db(session, get_settings().config_dir)
        session.commit()
    print("config synchronisée")
