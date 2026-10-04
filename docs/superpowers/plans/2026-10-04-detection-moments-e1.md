# E1 — Détection des moments forts et banc de test — plan de mise en œuvre

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** repérer les moments forts d'une vidéo longue avec plusieurs signaux (clips des spectateurs, chat, son, « clippez », Opus), les proposer en ligne de commande (`clip moments`) et mesurer la détection sur un banc de rediffs Twitch (`clip eval`).

**Architecture:** un paquet `clipfactory/moments/` sans base ni compte : chaque signal produit des `Peak` horodatés, `fuse` les regroupe en candidats, `propose` les fait relire par Opus (transcription annotée) et choisit les pré-cochés ; `detect` orchestre avec un cache disque ; `evaluate` calcule rappel et volume contre les clips des spectateurs cachés (mode aveugle).

**Tech Stack:** Python 3.12, httpx, yt-dlp, ffmpeg (`ebur128`), faster-whisper (code existant), numpy, pydantic, typer, pytest. Tout tourne dans Docker (`worker-gpu` pour Whisper, `test` pour pytest).

**Spec:** `docs/superpowers/specs/2026-10-04-detection-moments-design.md`

## Global Constraints

- Branche `feat/detection-moments` (tirée de `develop`) ; PR vers `develop`. Conventional commits en français, messages courts, aucune attribution Claude.
- E1 n'écrit **rien en base** et ne touche pas au parcours du site.
- Le chat n'est **jamais stocké en clair** : seulement des compteurs par seconde (messages, émotes, « clip »). Aucun pseudo.
- Un signal indisponible renvoie `[]` + une raison ; il ne fait jamais échouer la détection.
- Réglages dans `config/moments.yaml` (valeurs par défaut si absent/invalide, avertissement journalisé, comme `clipfactory/landing.py`).
- Identifiants Twitch : `CF_TWITCH_CLIENT_ID`, `CF_TWITCH_CLIENT_SECRET` (dans `.env`, jamais dans le code ni les logs).
- Mode aveugle : les pics `community_clip` sont exclus de la fusion **et** des marqueurs envoyés à Opus.
- Peu de tests, ciblés (préférence de l'utilisateur) ; lancer avec `docker compose run --rm -T test pytest -q <fichiers>`.
- Textes affichés en français.

## Review Focus

1. Source sans aucun clip de spectateur ni chat (petite chaîne, fichier) → la détection rend quand même des moments (son, voix, Opus) ; testé en tâche 7.
2. Silence long ou micro coupé (loudness −70 LUFS) → pas de pics « son » sur la reprise du son par rapport au silence ; testé en tâche 3.
3. Clips des spectateurs sans `vod_offset` (null) ou d'une autre VOD → ignorés ; testé en tâche 5.
4. Réponse GraphQL du chat inattendue (erreur d'intégrité, format changé) → signal absent avec raison, pas d'exception ; testé en tâche 2.
5. Moment d'Opus hors bornes de la vidéo ou de durée négative → ignoré ; testé en tâche 6.

---

## File Structure

| Fichier | Rôle |
|---|---|
| `clipfactory/moments/__init__.py` | paquet (vide) |
| `clipfactory/moments/peaks.py` | `Peak`, constantes de type, `rolling_median`, `runs` |
| `clipfactory/moments/config.py` | `MomentsConfig` + `load_config` (`config/moments.yaml`) |
| `clipfactory/moments/fuse.py` | `Candidate`, `fuse` |
| `clipfactory/moments/chat.py` | compteurs du chat, pics, récupération GraphQL |
| `clipfactory/moments/audio.py` | téléchargement audio, loudness par seconde, pics |
| `clipfactory/moments/voice.py` | pics « clippez » depuis les mots de la transcription |
| `clipfactory/moments/twitch_api.py` | client Helix (jeton d'application, VOD, clips, rediffs), regroupements de clips |
| `clipfactory/moments/propose.py` | transcription annotée, appel Opus, fusion des notes, pré-cochage |
| `clipfactory/moments/detect.py` | source (URL/fichier), cache, orchestration, transcription Whisper d'un fichier audio |
| `clipfactory/moments/evaluate.py` | rappel, moments/heure, rapport, écart au lancement précédent |
| `prompts/propose/v1.md` | prompt Opus de proposition |
| `config/moments.yaml` | réglages |
| `config/eval/twitch.yaml` | chaînes et rediffs du banc |
| `clipfactory/settings.py` | + `twitch_client_id`, `twitch_client_secret` |
| `clipfactory/cli.py` | + `clip moments`, `clip eval choisir`, `clip eval lancer` |
| `tests/moments/…` | tests |

---

### Task 1: Pics, réglages et fusion

**Files:**
- Create: `clipfactory/moments/__init__.py`, `clipfactory/moments/peaks.py`, `clipfactory/moments/config.py`, `clipfactory/moments/fuse.py`, `config/moments.yaml`
- Test: `tests/moments/__init__.py`, `tests/moments/test_fuse.py`

**Interfaces:**
- Produces: `Peak(t: float, strength: float, kind: str, detail: str = "")` ; constantes `COMMUNITY="community_clip"`, `CHAT="chat"`, `AUDIO="audio"`, `VOICE="voice"` ; `rolling_median(x: np.ndarray, window: int) -> np.ndarray` ; `runs(mask: np.ndarray) -> list[tuple[int, int]]` (début inclus, fin exclue) ; `MomentsConfig` (champs `chat`, `audio`, `voice`, `fuse`, `propose`) ; `load_config(config_dir: Path) -> MomentsConfig` ; `Candidate(start, end, score, peaks)` avec `reasons() -> list[str]` ; `fuse(peaks: list[Peak], cfg: FuseCfg, blind: bool = False, duration_s: float | None = None) -> list[Candidate]` (trié par score décroissant).

- [ ] **Step 1: Écrire les tests**

```python
# tests/moments/test_fuse.py
import numpy as np

from clipfactory.moments.config import FuseCfg, load_config
from clipfactory.moments.fuse import fuse
from clipfactory.moments.peaks import AUDIO, CHAT, COMMUNITY, VOICE, Peak, rolling_median, runs


def test_close_peaks_merge_and_score_adds_kinds():
    cfg = FuseCfg(gap_s=30, pad_s=10, weights={CHAT: 1.0, AUDIO: 0.5, VOICE: 1.0, COMMUNITY: 1.0})
    peaks = [Peak(100, 0.4, CHAT, "chat ×4"), Peak(110, 0.6, AUDIO, "cri"), Peak(500, 0.9, VOICE, "« clippez »")]
    out = fuse(peaks, cfg)
    assert [(c.start, c.end) for c in out] == [(490, 510), (90, 120)]
    assert out[1].score == 0.4 + 0.3
    assert out[1].reasons() == ["chat ×4", "cri"]


def test_blind_mode_drops_community_clips_and_bounds_are_clamped():
    cfg = FuseCfg(gap_s=30, pad_s=20)
    peaks = [Peak(5, 1.0, COMMUNITY, "3 clips"), Peak(8, 0.5, CHAT, "chat ×3")]
    assert [c.reasons() for c in fuse(peaks, cfg, blind=True, duration_s=20)] == [["chat ×3"]]
    assert (fuse(peaks, cfg, duration_s=20)[0].start, fuse(peaks, cfg, duration_s=20)[0].end) == (0, 20)


def test_rolling_median_and_runs():
    x = np.array([1, 1, 9, 1, 1], dtype=float)
    assert rolling_median(x, 3).tolist() == [1, 1, 1, 1, 1]
    assert runs(np.array([0, 1, 1, 0, 1], dtype=bool)) == [(1, 3), (4, 5)]


def test_invalid_config_falls_back(tmp_path, caplog):
    (tmp_path / "moments.yaml").write_text("fuse: pas-un-objet\n")
    assert load_config(tmp_path).fuse.gap_s == 30
    assert "moments.yaml" in caplog.text
```

- [ ] **Step 2: Lancer, vérifier l'échec**

Run: `docker compose run --rm -T test pytest -q tests/moments/test_fuse.py`
Expected: FAIL (`ModuleNotFoundError: clipfactory.moments`)

- [ ] **Step 3: Implémenter**

```python
# clipfactory/moments/peaks.py
"""Pics horodatés produits par chaque signal, et outils de séries temporelles (une valeur par seconde)."""
from dataclasses import dataclass

import numpy as np

COMMUNITY, CHAT, AUDIO, VOICE = "community_clip", "chat", "audio", "voice"


@dataclass(frozen=True)
class Peak:
    t: float            # secondes dans la vidéo
    strength: float     # 0–1
    kind: str
    detail: str = ""    # raison affichée (« chat ×8 », « cri »…)


def rolling_median(x: np.ndarray, window: int) -> np.ndarray:
    """Médiane glissante centrée (bords répétés), même longueur que `x`."""
    if len(x) == 0:
        return x.astype(float)
    half = window // 2
    padded = np.pad(x.astype(float), (half, window - 1 - half), mode="edge")
    return np.median(np.lib.stride_tricks.sliding_window_view(padded, window), axis=1)


def runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """Plages contiguës à True : (début inclus, fin exclue)."""
    edges = np.diff(np.concatenate(([0], mask.astype(np.int8), [0])))
    return list(zip(np.flatnonzero(edges == 1).tolist(), np.flatnonzero(edges == -1).tolist()))
```

```python
# clipfactory/moments/config.py
"""Réglages de la détection (config/moments.yaml) ; valeurs par défaut si le fichier manque ou est invalide."""
import logging
from pathlib import Path

import yaml
from pydantic import BaseModel, ValidationError

from clipfactory.moments.peaks import AUDIO, CHAT, COMMUNITY, VOICE

log = logging.getLogger(__name__)


class ChatCfg(BaseModel):
    window_s: int = 10           # débit mesuré sur 10 s glissantes
    baseline_s: int = 300        # rythme normal : médiane sur 5 min
    ratio: float = 3.0           # pic si débit ≥ 3 × rythme normal
    min_rate: float = 5.0        # plancher du rythme normal (chats calmes)
    delay_s: float = 8.0         # le chat réagit après le moment
    emotes: list[str] = ["KEKW", "OMEGALUL", "LUL", "LULW", "ICANT", "Pog", "PogChamp", "POGGERS", "monkaS",
                         "WTF", "MDR", "PTDR", "XD", "😂", "🤣"]
    emote_boost: float = 0.3     # bonus d'intensité si beaucoup d'émotes de rire/choc
    clip_min: int = 3            # pic « le chat demande un clip » : ≥ 3 messages « clip » en 10 s


class AudioCfg(BaseModel):
    baseline_s: int = 300
    min_lu: float = 8.0          # pic si ≥ 8 LU au-dessus du niveau habituel
    min_len_s: int = 1
    floor_lufs: float = -50.0    # en dessous : silence, ignoré dans le niveau habituel


class VoiceCfg(BaseModel):
    pattern: str = r"^clip(pe|pez|per|pé|ez|s)?$"
    delay_s: float = 20.0        # on dit « clippez » après le moment


class FuseCfg(BaseModel):
    gap_s: float = 30
    pad_s: float = 15
    weights: dict[str, float] = {COMMUNITY: 1.0, CHAT: 0.8, AUDIO: 0.5, VOICE: 1.0}


class ProposeCfg(BaseModel):
    opus_weight: float = 0.6     # note finale = 10 × (w × note Opus/10 + (1 − w) × score des signaux)
    min_signal: float = 0.5      # candidat sans moment d'Opus gardé s'il atteint ce score
    min_score: float = 3.0       # note finale minimale pour être proposé
    max_per_hour: int = 15
    precheck_per_hour: int = 6
    precheck_min: float = 6.0
    min_duration_s: int = 10
    max_duration_s: int = 90


class MomentsConfig(BaseModel):
    chat: ChatCfg = ChatCfg()
    audio: AudioCfg = AudioCfg()
    voice: VoiceCfg = VoiceCfg()
    fuse: FuseCfg = FuseCfg()
    propose: ProposeCfg = ProposeCfg()


def load_config(config_dir: Path) -> MomentsConfig:
    path = config_dir / "moments.yaml"
    if not path.exists():
        return MomentsConfig()
    try:
        return MomentsConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")) or {})
    except (yaml.YAMLError, ValidationError) as e:
        log.warning("moments.yaml invalide, valeurs par défaut : %s", e)
        return MomentsConfig()
```

```python
# clipfactory/moments/fuse.py
"""Regroupe les pics proches en candidats notés : score = Σ poids(type) × intensité max du type, plafonné à 1."""
from dataclasses import dataclass, field

from clipfactory.moments.config import FuseCfg
from clipfactory.moments.peaks import COMMUNITY, Peak


@dataclass
class Candidate:
    start: float
    end: float
    score: float
    peaks: list[Peak] = field(default_factory=list)

    def reasons(self) -> list[str]:
        return [p.detail for p in self.peaks if p.detail]


def fuse(peaks: list[Peak], cfg: FuseCfg, blind: bool = False, duration_s: float | None = None) -> list[Candidate]:
    ps = sorted((p for p in peaks if not (blind and p.kind == COMMUNITY)), key=lambda p: p.t)
    groups: list[list[Peak]] = []
    for p in ps:
        if groups and p.t - groups[-1][-1].t <= cfg.gap_s:
            groups[-1].append(p)
        else:
            groups.append([p])
    out = []
    for g in groups:
        best: dict[str, float] = {}
        for p in g:
            best[p.kind] = max(best.get(p.kind, 0.0), p.strength)
        score = min(1.0, sum(cfg.weights.get(k, 0.0) * v for k, v in best.items()))
        start = max(0.0, g[0].t - cfg.pad_s)
        end = g[-1].t + cfg.pad_s if duration_s is None else min(duration_s, g[-1].t + cfg.pad_s)
        out.append(Candidate(start, end, score, g))
    return sorted(out, key=lambda c: -c.score)
```

```yaml
# config/moments.yaml
# Réglages de la détection des moments (clipfactory/moments/config.py) ; à ajuster avec `clip eval lancer`.
fuse:
  gap_s: 30
  pad_s: 15
  weights: {community_clip: 1.0, chat: 0.8, audio: 0.5, voice: 1.0}
propose:
  opus_weight: 0.6
  max_per_hour: 15
  precheck_per_hour: 6
  precheck_min: 6.0
```

`clipfactory/moments/__init__.py` et `tests/moments/__init__.py` : fichiers vides.

- [ ] **Step 4: Lancer, vérifier le succès**

Run: `docker compose run --rm -T test pytest -q tests/moments/test_fuse.py`
Expected: 4 passed

- [ ] **Step 5: Commit**

```bash
git add clipfactory/moments config/moments.yaml tests/moments
git commit -m "feat(moments): pics, réglages et fusion en candidats"
```

---

### Task 2: Signal du chat

**Files:**
- Create: `clipfactory/moments/chat.py`
- Test: `tests/moments/test_chat.py`

**Interfaces:**
- Consumes: `Peak`, `CHAT`, `rolling_median`, `runs` (tâche 1) ; `ChatCfg`.
- Produces: `ChatCounts(messages: list[int], emotes: list[int], clips: list[int])` (une case par seconde, sérialisable en JSON via `asdict`) ; `count_chat(comments: Iterable[tuple[float, str]], duration_s: float, cfg: ChatCfg) -> ChatCounts` ; `chat_peaks(counts: ChatCounts, cfg: ChatCfg) -> list[Peak]` ; `fetch_chat(vod_id: str, duration_s: float, cfg: ChatCfg, http: httpx.Client | None = None) -> tuple[ChatCounts | None, str]` (raison vide si OK, sinon motif de l'absence).

- [ ] **Step 1: Vérifier l'API du chat sur une vraie VOD (5 min)**

Le replay du chat passe par `https://gql.twitch.tv/gql` (Client-ID public `kimne78kx3ncx6brgo4mv6wki5h1ko`, opération `VideoCommentsByOffsetOrCursor`, requête persistée `sha256Hash` `b70a3591ff0f4e0313d126c6a1502d79a1c02baebb288227c582044aa76adf6a`). Avant de coder, lancer dans le conteneur `api` :

```bash
docker compose run --rm -T --no-deps api python -c "
import httpx, json
r = httpx.post('https://gql.twitch.tv/gql', headers={'Client-ID': 'kimne78kx3ncx6brgo4mv6wki5h1ko'}, json=[{
  'operationName': 'VideoCommentsByOffsetOrCursor',
  'variables': {'videoID': '<ID d’une rediff récente de vladede>', 'contentOffsetSeconds': 0},
  'extensions': {'persistedQuery': {'version': 1, 'sha256Hash': 'b70a3591ff0f4e0313d126c6a1502d79a1c02baebb288227c582044aa76adf6a'}}}])
print(r.status_code, json.dumps(r.json())[:800])"
```

Expected : `data.video.comments.edges[].node.contentOffsetSeconds` et `node.message.fragments[].text`, `pageInfo.hasNextPage`, `edges[].cursor`. Si la réponse diffère (erreur d'intégrité, autre forme), adapter `_page()` ci-dessous à la forme réelle et le noter dans le rapport de tâche ; si l'API est fermée, garder le code (le signal sera simplement absent) et le signaler.

- [ ] **Step 2: Écrire les tests**

```python
# tests/moments/test_chat.py
import httpx

from clipfactory.moments.chat import chat_peaks, count_chat, fetch_chat
from clipfactory.moments.config import ChatCfg


def test_burst_with_emotes_gives_one_peak_shifted_back():
    cfg = ChatCfg(delay_s=8)
    calm = [(float(t), "salut") for t in range(0, 600, 2)]               # 0,5 message/s
    burst = [(300 + i / 10, "KEKW KEKW") for i in range(80)]              # 80 messages en 8 s
    counts = count_chat(calm + burst, 600, cfg)
    peaks = chat_peaks(counts, cfg)
    assert len(peaks) == 1
    assert 290 <= peaks[0].t <= 302 and "rires" in peaks[0].detail and 0 < peaks[0].strength <= 1


def test_clip_requests_from_chat_make_a_peak():
    cfg = ChatCfg()
    msgs = [(float(t), "gg") for t in range(0, 600, 3)] + [(200 + i, "CLIP IT") for i in range(4)]
    assert any("clip" in p.detail for p in chat_peaks(count_chat(msgs, 600, cfg), cfg))


def test_unexpected_gql_answer_means_no_signal():
    http = httpx.Client(transport=httpx.MockTransport(
        lambda req: httpx.Response(200, json=[{"errors": [{"message": "failed integrity check"}]}])))
    counts, why = fetch_chat("123", 600, ChatCfg(), http=http)
    assert counts is None and "integrity" in why
```

- [ ] **Step 3: Lancer, vérifier l'échec**

Run: `docker compose run --rm -T test pytest -q tests/moments/test_chat.py`
Expected: FAIL (`ModuleNotFoundError`)

- [ ] **Step 4: Implémenter**

```python
# clipfactory/moments/chat.py
"""Signal du chat : replay de la VOD (API GraphQL publique de Twitch, non officielle), réduit à des compteurs par
seconde — aucun message ni pseudo n'est gardé — puis pics de débit par rapport au rythme normal du stream."""
import logging
import re
import time
from collections.abc import Iterable
from dataclasses import dataclass

import httpx
import numpy as np

from clipfactory.moments.config import ChatCfg
from clipfactory.moments.peaks import CHAT, Peak, rolling_median, runs

log = logging.getLogger(__name__)
GQL_URL = "https://gql.twitch.tv/gql"
GQL_CLIENT_ID = "kimne78kx3ncx6brgo4mv6wki5h1ko"
COMMENTS_HASH = "b70a3591ff0f4e0313d126c6a1502d79a1c02baebb288227c582044aa76adf6a"
CLIP_WORD = re.compile(r"\bclip", re.IGNORECASE)


@dataclass
class ChatCounts:
    messages: list[int]
    emotes: list[int]
    clips: list[int]


def count_chat(comments: Iterable[tuple[float, str]], duration_s: float, cfg: ChatCfg) -> ChatCounts:
    n = int(duration_s) + 1
    msgs, emo, clp = [0] * n, [0] * n, [0] * n
    emotes = set(cfg.emotes)
    for offset, text in comments:
        i = int(offset)
        if not 0 <= i < n:
            continue
        msgs[i] += 1
        if any(tok in emotes for tok in text.split()):
            emo[i] += 1
        if CLIP_WORD.search(text):
            clp[i] += 1
    return ChatCounts(msgs, emo, clp)


def chat_peaks(counts: ChatCounts, cfg: ChatCfg) -> list[Peak]:
    msgs = np.asarray(counts.messages, dtype=float)
    if msgs.sum() == 0:
        return []
    kernel = np.ones(cfg.window_s)
    rate = np.convolve(msgs, kernel, mode="same")
    emo = np.convolve(np.asarray(counts.emotes, dtype=float), kernel, mode="same")
    clips = np.convolve(np.asarray(counts.clips, dtype=float), kernel, mode="same")
    normal = np.maximum(rolling_median(rate, cfg.baseline_s), cfg.min_rate)
    excess = rate / normal
    peaks = []
    for a, b in runs(excess >= cfg.ratio):
        i = a + int(np.argmax(excess[a:b]))
        share = emo[i] / rate[i] if rate[i] else 0.0
        strength = min(1.0, excess[i] / (cfg.ratio * 2) + (cfg.emote_boost * share if share >= 0.3 else 0.0))
        detail = f"chat ×{excess[i]:.0f}" + (", rires" if share >= 0.3 else "")
        peaks.append(Peak(max(0.0, i - cfg.delay_s), strength, CHAT, detail))
    for a, b in runs(clips >= cfg.clip_min):
        i = a + int(np.argmax(clips[a:b]))
        peaks.append(Peak(max(0.0, i - cfg.delay_s), 0.7, CHAT, "le chat demande un clip"))
    return peaks


def _page(http: httpx.Client, vod_id: str, cursor: str | None) -> tuple[list[tuple[float, str]], str | None]:
    variables = {"videoID": vod_id, **({"cursor": cursor} if cursor else {"contentOffsetSeconds": 0})}
    r = http.post(GQL_URL, headers={"Client-ID": GQL_CLIENT_ID}, timeout=20, json=[{
        "operationName": "VideoCommentsByOffsetOrCursor", "variables": variables,
        "extensions": {"persistedQuery": {"version": 1, "sha256Hash": COMMENTS_HASH}}}])
    r.raise_for_status()
    body = r.json()[0]
    if body.get("errors"):
        raise ValueError(body["errors"][0].get("message", "erreur GraphQL"))
    comments = body["data"]["video"]["comments"]
    edges = comments["edges"]
    out = [(e["node"]["contentOffsetSeconds"],
            "".join(f.get("text", "") for f in e["node"]["message"]["fragments"])) for e in edges]
    nxt = edges[-1]["cursor"] if edges and comments["pageInfo"]["hasNextPage"] else None
    return out, nxt


def fetch_chat(vod_id: str, duration_s: float, cfg: ChatCfg,
               http: httpx.Client | None = None) -> tuple[ChatCounts | None, str]:
    """Compteurs du chat de la VOD, ou (None, raison) si le replay est indisponible."""
    http = http or httpx.Client()
    comments: list[tuple[float, str]] = []
    cursor: str | None = None
    try:
        while True:
            page, cursor = _page(http, vod_id, cursor)
            comments += page
            if cursor is None:
                break
            time.sleep(0.1)
    except (httpx.HTTPError, ValueError, KeyError, TypeError, IndexError) as e:
        log.warning("chat de la VOD %s indisponible : %s", vod_id, e)
        return None, f"chat indisponible : {e}"
    return count_chat(comments, duration_s, cfg), ""
```

- [ ] **Step 5: Lancer, vérifier le succès**

Run: `docker compose run --rm -T test pytest -q tests/moments/test_chat.py`
Expected: 3 passed

- [ ] **Step 6: Commit**

```bash
git add clipfactory/moments/chat.py tests/moments/test_chat.py
git commit -m "feat(moments): signal du chat (compteurs par seconde, pics de débit)"
```

---

### Task 3: Signal du son

**Files:**
- Create: `clipfactory/moments/audio.py`
- Test: `tests/moments/test_audio.py`

**Interfaces:**
- Consumes: `Peak`, `AUDIO`, `rolling_median`, `runs` ; `AudioCfg`.
- Produces: `download_audio(url: str, dest: Path) -> Path` (yt-dlp, piste audio seule ; renvoie le fichier écrit) ; `extract_audio(src: Path, dest: Path) -> Path` (fichier vidéo local → m4a) ; `loudness(path: Path) -> list[float]` (LUFS momentané moyen par seconde) ; `parse_ebur128(stderr: str) -> list[float]` ; `audio_peaks(lufs: list[float], cfg: AudioCfg) -> list[Peak]`.

- [ ] **Step 1: Écrire les tests**

```python
# tests/moments/test_audio.py
from clipfactory.moments.audio import audio_peaks, parse_ebur128
from clipfactory.moments.config import AudioCfg


def test_shout_is_a_peak():
    lufs = [-30.0] * 600
    lufs[300:303] = [-15.0, -14.0, -16.0]
    peaks = audio_peaks(lufs, AudioCfg(min_lu=8))
    assert len(peaks) == 1 and peaks[0].t == 301 and "son +16" in peaks[0].detail


def test_sound_coming_back_after_silence_is_not_a_peak():
    lufs = [-70.0] * 300 + [-30.0] * 300                   # micro coupé puis reprise normale
    assert audio_peaks(lufs, AudioCfg(min_lu=8)) == []


def test_parse_ebur128_averages_per_second():
    stderr = ("[Parsed_ebur128_0 @ 0x1] t: 0.1  TARGET:-23 LUFS    M: -30.0 S:-120.7     I: -70.0 LUFS\n"
              "[Parsed_ebur128_0 @ 0x1] t: 0.5  TARGET:-23 LUFS    M: -30.0 S:-120.7     I: -70.0 LUFS\n"
              "[Parsed_ebur128_0 @ 0x1] t: 1.2  TARGET:-23 LUFS    M: -20.0 S:-120.7     I: -70.0 LUFS\n")
    assert parse_ebur128(stderr) == [-30.0, -20.0]
```

- [ ] **Step 2: Lancer, vérifier l'échec**

Run: `docker compose run --rm -T test pytest -q tests/moments/test_audio.py`
Expected: FAIL (`ModuleNotFoundError`)

- [ ] **Step 3: Implémenter**

```python
# clipfactory/moments/audio.py
"""Signal du son : piste audio seule (jamais la vidéo), intensité sonore par seconde (ffmpeg ebur128), pics au-dessus
du niveau habituel du streamer (médiane glissante, silences exclus)."""
import re
import subprocess
from pathlib import Path

import numpy as np
import yt_dlp

from clipfactory.moments.config import AudioCfg
from clipfactory.moments.peaks import AUDIO, Peak, rolling_median, runs

M_LINE = re.compile(r"t:\s*([\d.]+)\s+TARGET.*?M:\s*(-?[\d.]+)")


def download_audio(url: str, dest: Path) -> Path:
    opts = {"format": "audio_only/bestaudio", "outtmpl": str(dest.with_suffix(".%(ext)s")), "quiet": True,
            "noprogress": True}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
        return Path(ydl.prepare_filename(info))


def extract_audio(src: Path, dest: Path) -> Path:
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-vn", "-ac", "1", "-c:a", "aac", "-b:a", "96k",
                    str(dest)], check=True)
    return dest


def parse_ebur128(stderr: str) -> list[float]:
    """Moyenne énergétique des mesures « M » (toutes les 100 ms) par seconde entière."""
    buckets: dict[int, list[float]] = {}
    for t, m in M_LINE.findall(stderr):
        buckets.setdefault(int(float(t)), []).append(float(m))
    if not buckets:
        return []
    out = []
    for sec in range(max(buckets) + 1):
        vals = buckets.get(sec)
        out.append(10 * np.log10(np.mean([10 ** (v / 10) for v in vals])) if vals else -70.0)
    return [round(float(v), 2) for v in out]


def loudness(path: Path) -> list[float]:
    done = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-vn", "-af", "ebur128",
                           "-f", "null", "-"], capture_output=True, text=True, check=True)
    return parse_ebur128(done.stderr)


def audio_peaks(lufs: list[float], cfg: AudioCfg) -> list[Peak]:
    x = np.asarray(lufs, dtype=float)
    if len(x) == 0:
        return []
    voiced = x > cfg.floor_lufs
    if not voiced.any():
        return []
    # niveau habituel calculé sans les silences : un silence remplacé par le niveau médian du stream
    filled = np.where(voiced, x, np.median(x[voiced]))
    normal = rolling_median(filled, cfg.baseline_s)
    excess = np.where(voiced, x - normal, 0.0)
    peaks = []
    for a, b in runs(excess >= cfg.min_lu):
        if b - a < cfg.min_len_s:
            continue
        i = a + int(np.argmax(excess[a:b]))
        peaks.append(Peak(float(i), min(1.0, excess[i] / (cfg.min_lu * 2)), AUDIO, f"son +{excess[i]:.0f} LU"))
    return peaks
```

- [ ] **Step 4: Lancer, vérifier le succès**

Run: `docker compose run --rm -T test pytest -q tests/moments/test_audio.py`
Expected: 3 passed

- [ ] **Step 5: Commit**

```bash
git add clipfactory/moments/audio.py tests/moments/test_audio.py
git commit -m "feat(moments): signal du son (intensité par seconde, pics)"
```

---

### Task 4: Signal « clippez ça »

**Files:**
- Create: `clipfactory/moments/voice.py`
- Test: `tests/moments/test_voice.py`

**Interfaces:**
- Consumes: `Word` (`clipfactory/pipeline/words.py` : clés `w`, `s`, `e`), `Peak`, `VOICE`, `VoiceCfg`.
- Produces: `voice_peaks(words: list[Word], cfg: VoiceCfg) -> list[Peak]`.

- [ ] **Step 1: Écrire le test**

```python
# tests/moments/test_voice.py
from clipfactory.moments.config import VoiceCfg
from clipfactory.moments.voice import voice_peaks


def test_clip_words_are_found_and_shifted_back():
    words = [{"w": " Clippez", "s": 120.0, "e": 120.5, "p": 0.9}, {"w": " ça!", "s": 120.5, "e": 120.8, "p": 0.9},
             {"w": " éclipse", "s": 300.0, "e": 300.5, "p": 0.9}, {"w": " clip.", "s": 10.0, "e": 10.4, "p": 0.9}]
    peaks = voice_peaks(words, VoiceCfg(delay_s=20))
    assert [(p.t, p.detail) for p in peaks] == [(0.0, "« clip »"), (100.0, "« clippez »")]
```

- [ ] **Step 2: Lancer, vérifier l'échec**

Run: `docker compose run --rm -T test pytest -q tests/moments/test_voice.py`
Expected: FAIL (`ModuleNotFoundError`)

- [ ] **Step 3: Implémenter**

```python
# clipfactory/moments/voice.py
"""Signal « clippez ça » : le streamer demande un clip (clip, clippez, faites un clip…) ; le moment visé est juste avant."""
import re

from clipfactory.moments.config import VoiceCfg
from clipfactory.moments.peaks import VOICE, Peak
from clipfactory.pipeline.words import Word

STRIP = re.compile(r"[^\w]+")


def voice_peaks(words: list[Word], cfg: VoiceCfg) -> list[Peak]:
    pattern = re.compile(cfg.pattern)
    peaks = []
    for w in words:
        token = STRIP.sub("", w["w"]).lower()
        if pattern.match(token):
            peaks.append(Peak(max(0.0, w["s"] - cfg.delay_s), 1.0, VOICE, f"« {token} »"))
    return sorted(peaks, key=lambda p: p.t)
```

- [ ] **Step 4: Lancer, vérifier le succès**

Run: `docker compose run --rm -T test pytest -q tests/moments/test_voice.py`
Expected: 1 passed

- [ ] **Step 5: Commit**

```bash
git add clipfactory/moments/voice.py tests/moments/test_voice.py
git commit -m "feat(moments): signal « clippez ça » dans la transcription"
```

---

### Task 5: API Twitch (VOD, clips des spectateurs, rediffs)

**Files:**
- Create: `clipfactory/moments/twitch_api.py`
- Modify: `clipfactory/settings.py` (ajouter deux champs près de `google_client_id`)
- Test: `tests/moments/test_twitch_api.py`

**Interfaces:**
- Consumes: `Peak`, `COMMUNITY`.
- Produces: `VodInfo(id: str, user_id: str, login: str, title: str, created_at: datetime, duration_s: float)` ; `ClipInfo(id: str, title: str, views: int, offset_s: float, duration_s: float)` ; `ClipGroup(t: float, count: int, views: int, titles: list[str])` ; `TwitchApi(client_id, secret, http=None)` avec `.video(vod_id) -> VodInfo`, `.clips(vod: VodInfo, limit: int = 1000) -> list[ClipInfo]`, `.archives(login: str, first: int = 20) -> list[VodInfo]` ; `parse_duration(s: str) -> float` ; `group_clips(clips: list[ClipInfo], gap_s: float = 30) -> list[ClipGroup]` ; `community_peaks(groups: list[ClipGroup]) -> list[Peak]` ; `TwitchUnavailable(Exception)`.
- Settings : `twitch_client_id: str = ""`, `twitch_client_secret: str = ""`.

- [ ] **Step 1: Écrire les tests**

```python
# tests/moments/test_twitch_api.py
import httpx

from clipfactory.moments.twitch_api import ClipInfo, TwitchApi, community_peaks, group_clips, parse_duration


def fake_twitch(req: httpx.Request) -> httpx.Response:
    if req.url.host == "id.twitch.tv":
        return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
    assert req.headers["Authorization"] == "Bearer tok" and req.headers["Client-Id"] == "cid"
    if req.url.path == "/helix/videos":
        return httpx.Response(200, json={"data": [{"id": "42", "user_id": "7", "user_login": "vladede",
            "title": "Rediff", "created_at": "2026-10-01T18:00:00Z", "duration": "3h2m10s"}]})
    if req.url.path == "/helix/clips":
        page = req.url.params.get("after")
        data = ([{"id": "a", "title": "LOL", "view_count": 120, "vod_offset": 600, "duration": 30, "video_id": "42"},
                 {"id": "b", "title": "x", "view_count": 5, "vod_offset": None, "duration": 20, "video_id": "42"}]
                if page is None else
                [{"id": "c", "title": "autre", "view_count": 9, "vod_offset": 50, "duration": 20, "video_id": "41"},
                 {"id": "d", "title": "LOL 2", "view_count": 40, "vod_offset": 610, "duration": 30, "video_id": "42"}])
        return httpx.Response(200, json={"data": data, "pagination": {} if page else {"cursor": "p2"}})
    return httpx.Response(404)


def test_vod_and_its_clips_only():
    api = TwitchApi("cid", "secret", http=httpx.Client(transport=httpx.MockTransport(fake_twitch)))
    vod = api.video("42")
    assert (vod.login, vod.duration_s) == ("vladede", 10930)
    clips = api.clips(vod)
    assert [c.id for c in clips] == ["a", "d"]                  # sans offset ou d'une autre VOD : ignorés
    groups = group_clips(clips)
    assert [(g.t, g.count, g.views) for g in groups] == [(617.5, 2, 160)]   # centre pondéré par les vues
    assert community_peaks(groups)[0].strength == 1.0 and "2 clips" in community_peaks(groups)[0].detail


def test_parse_duration():
    assert parse_duration("1h0m5s") == 3605 and parse_duration("45m") == 2700 and parse_duration("12s") == 12
```

- [ ] **Step 2: Lancer, vérifier l'échec**

Run: `docker compose run --rm -T test pytest -q tests/moments/test_twitch_api.py`
Expected: FAIL (`ModuleNotFoundError`)

- [ ] **Step 3: Implémenter**

Dans `clipfactory/settings.py`, sous `google_client_secret` :

```python
    twitch_client_id: str = ""        # application Twitch (dev.twitch.tv) : clips des spectateurs d'une rediff
    twitch_client_secret: str = ""
```

```python
# clipfactory/moments/twitch_api.py
"""API Helix officielle de Twitch (jeton d'application) : informations d'une VOD, clips des spectateurs de cette VOD,
dernières rediffs d'une chaîne ; regroupement des clips proches et pics « clips des spectateurs »."""
import math
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import httpx

from clipfactory.moments.peaks import COMMUNITY, Peak

HELIX = "https://api.twitch.tv/helix"
TOKEN_URL = "https://id.twitch.tv/oauth2/token"
DURATION = re.compile(r"(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?$")


class TwitchUnavailable(Exception):
    pass


@dataclass
class VodInfo:
    id: str
    user_id: str
    login: str
    title: str
    created_at: datetime
    duration_s: float


@dataclass
class ClipInfo:
    id: str
    title: str
    views: int
    offset_s: float
    duration_s: float


@dataclass
class ClipGroup:
    t: float
    count: int
    views: int
    titles: list[str]


def parse_duration(s: str) -> float:
    m = DURATION.match(s)
    if not m or not any(m.groups()):
        raise ValueError(f"durée Twitch illisible : {s}")
    h, mi, se = (int(x or 0) for x in m.groups())
    return float(h * 3600 + mi * 60 + se)


def _vod(d: dict) -> VodInfo:
    return VodInfo(d["id"], d["user_id"], d["user_login"], d["title"],
                   datetime.fromisoformat(d["created_at"].replace("Z", "+00:00")), parse_duration(d["duration"]))


class TwitchApi:
    def __init__(self, client_id: str, secret: str, http: httpx.Client | None = None):
        if not (client_id and secret):
            raise TwitchUnavailable("identifiants Twitch absents (CF_TWITCH_CLIENT_ID / CF_TWITCH_CLIENT_SECRET)")
        self.client_id, self.secret, self.http = client_id, secret, http or httpx.Client(timeout=20)
        self._token: str | None = None

    def _auth(self) -> str:
        r = self.http.post(TOKEN_URL, params={"client_id": self.client_id, "client_secret": self.secret,
                                              "grant_type": "client_credentials"})
        r.raise_for_status()
        return r.json()["access_token"]

    def _get(self, path: str, params: dict) -> dict:
        for attempt in range(2):
            self._token = self._token or self._auth()
            r = self.http.get(f"{HELIX}{path}", params=params,
                              headers={"Client-Id": self.client_id, "Authorization": f"Bearer {self._token}"})
            if r.status_code == 401 and attempt == 0:
                self._token = None           # jeton expiré : un nouveau, une fois
                continue
            r.raise_for_status()
            return r.json()
        raise TwitchUnavailable("jeton Twitch refusé")

    def video(self, vod_id: str) -> VodInfo:
        data = self._get("/videos", {"id": vod_id})["data"]
        if not data:
            raise TwitchUnavailable(f"VOD {vod_id} introuvable")
        return _vod(data[0])

    def clips(self, vod: VodInfo, limit: int = 1000) -> list[ClipInfo]:
        params = {"broadcaster_id": vod.user_id, "first": 100,
                  "started_at": vod.created_at.isoformat().replace("+00:00", "Z"),
                  "ended_at": (datetime.now(timezone.utc) + timedelta(minutes=1)).isoformat().replace("+00:00", "Z")}
        out: list[ClipInfo] = []
        seen = 0
        while seen < limit:
            body = self._get("/clips", params)
            for c in body["data"]:
                if c.get("video_id") == vod.id and c.get("vod_offset") is not None:
                    out.append(ClipInfo(c["id"], c["title"], int(c["view_count"]), float(c["vod_offset"]),
                                        float(c["duration"])))
            seen += len(body["data"])
            cursor = body.get("pagination", {}).get("cursor")
            if not cursor or not body["data"]:
                break
            params = {**params, "after": cursor}
        return out

    def archives(self, login: str, first: int = 20) -> list[VodInfo]:
        users = self._get("/users", {"login": login})["data"]
        if not users:
            raise TwitchUnavailable(f"chaîne {login} introuvable")
        return [_vod(d) for d in self._get("/videos", {"user_id": users[0]["id"], "type": "archive",
                                                        "first": first})["data"]]


def group_clips(clips: list[ClipInfo], gap_s: float = 30) -> list[ClipGroup]:
    """Clips dont les centres sont à moins de `gap_s` : un seul instant (centre pondéré par les vues)."""
    centers = sorted(((c.offset_s + c.duration_s / 2, c) for c in clips), key=lambda x: x[0])
    groups: list[list[tuple[float, ClipInfo]]] = []
    for item in centers:
        if groups and item[0] - groups[-1][-1][0] <= gap_s:
            groups[-1].append(item)
        else:
            groups.append([item])
    out = []
    for g in groups:
        views = sum(c.views for _, c in g)
        t = sum(t * max(c.views, 1) for t, c in g) / sum(max(c.views, 1) for _, c in g)
        out.append(ClipGroup(round(t, 1), len(g), views, [c.title for _, c in g]))
    return out


def community_peaks(groups: list[ClipGroup]) -> list[Peak]:
    if not groups:
        return []
    top = math.log1p(max(g.views for g in groups)) or 1.0
    return [Peak(g.t, round(math.log1p(g.views) / top, 3), COMMUNITY,
                 f"{g.count} clip{'s' if g.count > 1 else ''} de spectateurs ({g.views} vues)") for g in groups]
```

- [ ] **Step 4: Lancer, vérifier le succès**

Run: `docker compose run --rm -T test pytest -q tests/moments/test_twitch_api.py`
Expected: 2 passed

- [ ] **Step 5: Commit**

```bash
git add clipfactory/moments/twitch_api.py clipfactory/settings.py tests/moments/test_twitch_api.py
git commit -m "feat(moments): API Twitch (VOD, clips des spectateurs, rediffs)"
```

---

### Task 6: Propositions (Opus) et pré-cochage

**Files:**
- Create: `clipfactory/moments/propose.py`, `prompts/propose/v1.md`
- Test: `tests/moments/test_propose.py`

**Interfaces:**
- Consumes: `Candidate` (tâche 1) ; `ProposeCfg` ; `chunk_segments`, `RawSelectOut`, `SelectOut`, `parse_moments` (`clipfactory/pipeline/select.py`) ; `Brain` (`clipfactory/brain/base.py`, méthode `complete_json(prompt, schema) -> BrainResult`) ; `load_prompt` (`clipfactory/brain/prompts.py`).
- Produces: `Proposal(start: float, end: float, score: float, title: str, reason: str, reasons: list[str], prechecked: bool = False, opus: bool = False)` ; `annotate(segments: list[dict], candidates: list[Candidate]) -> str` ; `ask_opus(segments, candidates, brain, language: str, cfg: ProposeCfg) -> tuple[list[MomentOut], int, int]` (moments, jetons entrée, jetons sortie) ; `combine(moments: list[MomentOut], candidates: list[Candidate], cfg: ProposeCfg, duration_s: float) -> list[Proposal]` (triée par note décroissante, pré-cochage fait).

- [ ] **Step 1: Écrire les tests**

```python
# tests/moments/test_propose.py
from clipfactory.moments.config import ProposeCfg
from clipfactory.moments.fuse import Candidate
from clipfactory.moments.peaks import CHAT, COMMUNITY, Peak
from clipfactory.moments.propose import annotate, combine
from clipfactory.pipeline.select import MomentOut


def m(start, end, score, title="T"):
    return MomentOut(start=start, end=end, score=score, hook="h", reason="r", title_idea=title, flags=[])


def test_annotation_marks_the_segment_containing_the_candidate():
    segs = [{"start": 0, "end": 10, "text": "a"}, {"start": 10, "end": 20, "text": "b"}]
    text = annotate(segs, [Candidate(8, 16, 0.7, [Peak(12, 0.7, CHAT, "chat ×5")])])
    assert text.splitlines() == ["[0.0-10.0] a", ">>> SIGNAL vers 12 s : chat ×5", "[10.0-20.0] b"]


def test_combine_scores_prechecks_and_fills_uncovered_candidates():
    cfg = ProposeCfg(opus_weight=0.5, min_signal=0.5, min_score=3, precheck_per_hour=1, precheck_min=5)
    cands = [Candidate(100, 130, 0.8, [Peak(115, 0.8, CHAT, "chat ×6")]),
             Candidate(900, 930, 0.6, [Peak(915, 0.6, COMMUNITY, "2 clips de spectateurs (40 vues)")])]
    out = combine([m(95, 140, 8), m(2000, 2050, 4), m(50, 40, 9), m(3500, 3700, 9)], cands, cfg, duration_s=3600)
    assert len(out) == 2
    first, second = out
    assert (first.start, round(first.score, 1), first.prechecked, first.reasons) == (95, 8.0, True, ["chat ×6"])
    assert second.start == 900 and second.title.startswith("Moment à 0:15") and second.prechecked
```

(Moment d'Opus couvert → note 10 × (0,5 × 0,8 + 0,5 × 0,8) = 8, pré-coché ; candidat non couvert avec clips des
spectateurs → proposé (10 × 0,5 × 0,6 = 3) et toujours pré-coché ; moment 50→40 et moment au-delà de la durée
ignorés ; moment d'Opus noté 4 sans signal → 10 × 0,5 × 0,4 = 2 < 3, écarté.)

- [ ] **Step 2: Lancer, vérifier l'échec**

Run: `docker compose run --rm -T test pytest -q tests/moments/test_propose.py`
Expected: FAIL (`ModuleNotFoundError`)

- [ ] **Step 3: Écrire le prompt**

```markdown
<!-- prompts/propose/v1.md -->
Tu es un monteur expert en clips courts viraux (TikTok, YouTube Shorts, Instagram Reels), spécialiste des streams.

Voici la transcription horodatée d'une vidéo, ou d'une partie de vidéo (langue : $language).
Chaque ligne : [début-fin en secondes] texte.
Les lignes « >>> SIGNAL » ne sont pas de la parole : elles indiquent qu'à cet instant le chat s'est emballé, que le
son est monté (cri, rire), que le streamer a demandé un clip, ou que des spectateurs ont clippé ce passage. Le texte
ne montre ni le ton ni l'écran : un signal fort près d'un passage banal à l'écrit est souvent un vrai moment.

Trouve les moments qui feraient les meilleurs clips autonomes, en regardant en priorité autour des signaux, sans
ignorer les moments que seul le texte révèle. Un bon moment :
- accroche dès les 3 premières secondes ;
- se comprend sans le reste de la vidéo ;
- se termine sur une chute, une réponse ou une réaction ;
- dure entre $min_duration et $max_duration secondes ;
- commence au début d'une phrase et finit à la fin d'une phrase (ou de la réaction).

Pour chaque moment, donne :
- start, end : en secondes, repris des horodatages de la transcription ;
- score : de 0 à 10, 10 = très fortes chances de bien performer ; la plupart des moments valent moins de 7 ;
- hook : la phrase d'accroche telle qu'elle est prononcée ;
- reason : pourquoi ce moment fonctionne, en une phrase (cite le signal s'il y en a un) ;
- title_idea : un titre court et percutant, dans la langue de la vidéo ($language), 60 caractères au maximum ;
- flags : "sponsor" si passage sponsorisé ; "sensitive" s'il aborde drogue, maladie grave, violence, sexualité
  explicite ou incite à enfreindre la loi. Sinon, liste vide.

Propose tous les moments qui tiennent seuls, sans chevauchement important, du meilleur au moins bon. Aucun nombre
imposé. S'il n'y a aucun bon moment, renvoie une liste vide.

Transcription :
$transcript
```

- [ ] **Step 4: Implémenter**

```python
# clipfactory/moments/propose.py
"""Propositions : Opus relit la transcription annotée des signaux ; sa note et celle des signaux sont combinées ; les
candidats forts qu'il n'a pas retenus restent proposés ; pré-cochage des meilleurs (et de tous les clips des spectateurs)."""
from dataclasses import dataclass, field
from string import Template

from clipfactory.brain.base import Brain
from clipfactory.brain.prompts import load_prompt
from clipfactory.moments.config import ProposeCfg
from clipfactory.moments.fuse import Candidate
from clipfactory.moments.peaks import COMMUNITY
from clipfactory.pipeline.select import MomentOut, RawSelectOut, SelectOut, chunk_segments, parse_moments


@dataclass
class Proposal:
    start: float
    end: float
    score: float                     # 0–10
    title: str
    reason: str
    reasons: list[str] = field(default_factory=list)
    prechecked: bool = False
    opus: bool = False
    community: bool = False


def hms(t: float) -> str:
    t = int(t)
    return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}"


def annotate(segments: list[dict], candidates: list[Candidate]) -> str:
    """Transcription au format de `select`, avec une ligne « >>> SIGNAL » avant le segment où tombe chaque candidat."""
    pending = sorted(candidates, key=lambda c: (c.start + c.end) / 2)
    lines = []
    for seg in segments:
        while pending and (pending[0].start + pending[0].end) / 2 < seg["end"]:
            c = pending.pop(0)
            lines.append(f">>> SIGNAL vers {round((c.start + c.end) / 2)} s : {', '.join(c.reasons())}")
        lines.append(f"[{seg['start']:.1f}-{seg['end']:.1f}] {seg['text']}")
    return "\n".join(lines)


def ask_opus(segments: list[dict], candidates: list[Candidate], brain: Brain, language: str,
             cfg: ProposeCfg) -> tuple[list[MomentOut], int, int]:
    template, _ = load_prompt("propose")
    moments, tin, tout = [], 0, 0
    for chunk in chunk_segments(segments):
        lo, hi = chunk[0]["start"], chunk[-1]["end"]
        inside = [c for c in candidates if lo <= (c.start + c.end) / 2 < hi]
        prompt = Template(template).safe_substitute(language=language, min_duration=cfg.min_duration_s,
                                                    max_duration=cfg.max_duration_s,
                                                    transcript=annotate(chunk, inside))
        res = brain.complete_json(prompt, SelectOut.model_json_schema())
        moments += parse_moments(RawSelectOut.model_validate(res.data).moments)
        tin, tout = tin + (res.input_tokens or 0), tout + (res.output_tokens or 0)
    return moments, tin, tout


def _overlaps(a0: float, a1: float, c: Candidate, margin: float = 15) -> bool:
    return a0 - margin < c.end and c.start < a1 + margin


def combine(moments: list[MomentOut], candidates: list[Candidate], cfg: ProposeCfg,
            duration_s: float) -> list[Proposal]:
    w = cfg.opus_weight
    used: set[int] = set()
    out: list[Proposal] = []
    for mo in moments:
        if not (0 <= mo.start < mo.end <= duration_s):
            continue
        near = [i for i, c in enumerate(candidates) if _overlaps(mo.start, mo.end, c)]
        used.update(near)
        signal = max((candidates[i].score for i in near), default=0.0)
        reasons = [r for i in near for r in candidates[i].reasons()]
        out.append(Proposal(mo.start, mo.end, 10 * (w * mo.score / 10 + (1 - w) * signal), mo.title_idea, mo.reason,
                            reasons, opus=True,
                            community=any(p.kind == COMMUNITY for i in near for p in candidates[i].peaks)))
    for i, c in enumerate(candidates):
        if i in used or c.score < cfg.min_signal:
            continue
        mid = (c.start + c.end) / 2
        out.append(Proposal(c.start, c.end, 10 * (1 - w) * c.score if moments else 10 * c.score,
                            f"Moment à {hms(mid)}", ", ".join(c.reasons()), c.reasons(),
                            community=any(p.kind == COMMUNITY for p in c.peaks)))
    out = [p for p in out if p.score >= cfg.min_score or p.community]
    out.sort(key=lambda p: -p.score)
    hours = max(duration_s / 3600, 1.0)
    out = out[: max(1, round(cfg.max_per_hour * hours))]
    budget = max(1, round(cfg.precheck_per_hour * hours))
    for p in out:
        if p.community or (budget > 0 and p.score >= cfg.precheck_min):
            p.prechecked = True
            budget -= 0 if p.community else 1
    return out
```

Note : sans Opus (`moments` vide, mode `--sans-ia`), la note d'un candidat = 10 × son score de signaux.

- [ ] **Step 5: Lancer, vérifier le succès**

Run: `docker compose run --rm -T test pytest -q tests/moments/test_propose.py`
Expected: 2 passed

- [ ] **Step 6: Commit**

```bash
git add clipfactory/moments/propose.py prompts/propose tests/moments/test_propose.py
git commit -m "feat(moments): propositions d'Opus sur la transcription annotée, pré-cochage"
```

---

### Task 7: Détection de bout en bout et commande `clip moments`

**Files:**
- Create: `clipfactory/moments/detect.py`
- Modify: `clipfactory/cli.py` (nouvelle commande `moments`)
- Test: `tests/moments/test_detect.py`

**Interfaces:**
- Consumes: tout ce qui précède ; `whisper_model` (`clipfactory/pipeline/transcribe.py`), `read_audio` (`clipfactory/media.py`), `merge_fragments` (`clipfactory/pipeline/words.py`), `get_brain`, `get_settings`, `load_costs`/`brain_eur` (`clipfactory/costs.py`).
- Produces: `Source(kind: Literal["twitch_vod", "url", "file"], ref: str)` ; `parse_source(arg: str) -> Source` ; `Detection(duration_s: float, proposals: list[Proposal], community: list[ClipGroup], missing: list[str], brain_eur: float, input_tokens: int, output_tokens: int)` ; `detect(source: Source, cache: Path, cfg: MomentsConfig, *, blind: bool = False, use_ai: bool = True, brain: Brain | None = None, transcribe_fn: Callable[[Path], dict] | None = None, twitch: TwitchApi | None = None, signals_to_opus: bool = True) -> Detection` ; `transcribe_file(audio: Path) -> dict` (même format que `transcript.json` : `language`, `duration`, `segments`, `words`).

Cache (`cache` = un dossier par source) : `info.json`, `clips.json`, `chat.json` (asdict de `ChatCounts`) ou `chat-absent.txt`, `audio.*`, `lufs.json`, `transcript.json`, `opus-<version>.json` (moments + jetons). Chaque étape lit le cache s'il existe, sinon calcule et l'écrit.

- [ ] **Step 1: Écrire les tests**

```python
# tests/moments/test_detect.py
import json

from clipfactory.brain.base import BrainResult
from clipfactory.moments.config import MomentsConfig
from clipfactory.moments.detect import Source, detect, parse_source


def test_parse_source():
    assert parse_source("https://www.twitch.tv/videos/2890845214") == Source("twitch_vod", "2890845214")
    assert parse_source("https://youtu.be/abc").kind == "url"


class FakeBrain:
    backend, model = "fake", "claude-opus-5-5"

    def complete_json(self, prompt, schema):
        assert ">>> SIGNAL" in prompt
        return BrainResult({"moments": [{"start": 290, "end": 330, "score": 8, "hook": "h", "reason": "cri",
                                         "title_idea": "Il hurle", "flags": []}]}, self.model, 10, 1000, 100)


def test_file_source_without_chat_or_clips_still_gives_moments(tmp_path):
    cache = tmp_path / "c"
    cache.mkdir()
    lufs = [-30.0] * 600
    lufs[300:303] = [-12.0] * 3
    (cache / "lufs.json").write_text(json.dumps(lufs))
    (cache / "info.json").write_text(json.dumps({"duration_s": 600, "title": "x"}))
    transcript = {"language": "fr", "duration": 600, "words": [],
                  "segments": [{"start": float(t), "end": float(t + 10), "text": "bla"} for t in range(0, 600, 10)]}
    (cache / "transcript.json").write_text(json.dumps(transcript))
    det = detect(Source("file", str(tmp_path / "v.mp4")), cache, MomentsConfig(), brain=FakeBrain())
    assert det.proposals[0].title == "Il hurle" and det.proposals[0].reasons
    assert "clips des spectateurs" in " ".join(det.missing) and "chat" in " ".join(det.missing)
    assert det.input_tokens == 1000 and det.brain_eur > 0
```

(Le fichier `v.mp4` n'existe pas : le test prouve que le cache (`lufs.json`, `info.json`, `transcript.json`) évite toute extraction audio et toute transcription.)

- [ ] **Step 2: Lancer, vérifier l'échec**

Run: `docker compose run --rm -T test pytest -q tests/moments/test_detect.py`
Expected: FAIL (`ModuleNotFoundError`)

- [ ] **Step 3: Implémenter**

```python
# clipfactory/moments/detect.py
"""Détection de bout en bout pour une source (rediff Twitch, lien, fichier) avec un cache disque par source : signaux,
fusion, propositions. Aucune base, aucun compte (E1)."""
import json
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal

from clipfactory.brain.base import Brain
from clipfactory.brain.prompts import load_prompt
from clipfactory.costs import brain_eur, load_costs
from clipfactory.moments import audio as audio_sig
from clipfactory.moments.chat import ChatCounts, chat_peaks, fetch_chat
from clipfactory.moments.config import MomentsConfig
from clipfactory.moments.fuse import fuse
from clipfactory.moments.peaks import Peak
from clipfactory.moments.propose import Proposal, ask_opus, combine
from clipfactory.moments.twitch_api import ClipGroup, ClipInfo, TwitchApi, community_peaks, group_clips
from clipfactory.moments.voice import voice_peaks
from clipfactory.pipeline.select import MomentOut
from clipfactory.settings import get_settings

TWITCH_VOD = re.compile(r"twitch\.tv/videos/(\d+)")


@dataclass(frozen=True)
class Source:
    kind: Literal["twitch_vod", "url", "file"]
    ref: str

    @property
    def url(self) -> str:
        return f"https://www.twitch.tv/videos/{self.ref}" if self.kind == "twitch_vod" else self.ref


@dataclass
class Detection:
    duration_s: float
    proposals: list[Proposal]
    community: list[ClipGroup] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    brain_eur: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0


def parse_source(arg: str) -> Source:
    if m := TWITCH_VOD.search(arg):
        return Source("twitch_vod", m.group(1))
    if re.match(r"https?://", arg):
        return Source("url", arg)
    return Source("file", arg)


def _cached(path: Path, compute: Callable[[], object]):
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    value = compute()
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    return value


def transcribe_file(audio: Path) -> dict:
    """Whisper sur un fichier audio (GPU) ; même format que transcript.json du pipeline."""
    from clipfactory.media import read_audio
    from clipfactory.pipeline.transcribe import whisper_model
    from clipfactory.pipeline.words import merge_fragments
    segments, info = whisper_model(get_settings().whisper_model).transcribe(
        read_audio(audio), language=None, word_timestamps=True, beam_size=5,
        vad_filter=True, vad_parameters={"min_silence_duration_ms": 300})
    segs, raw = [], []
    for seg in segments:
        segs.append({"start": seg.start, "end": seg.end, "text": seg.text.strip()})
        raw += [{"w": w.word, "s": w.start, "e": w.end, "p": round(w.probability, 3)} for w in seg.words or []]
    return {"language": info.language, "duration": info.duration, "segments": segs, "words": merge_fragments(raw)}


def _audio_file(source: Source, cache: Path) -> Path:
    found = sorted(cache.glob("audio.*"))
    if found:
        return found[0]
    if source.kind == "file":
        return audio_sig.extract_audio(Path(source.ref), cache / "audio.m4a")
    return audio_sig.download_audio(source.url, cache / "audio")


def detect(source: Source, cache: Path, cfg: MomentsConfig, *, blind: bool = False, use_ai: bool = True,
           brain: Brain | None = None, transcribe_fn: Callable[[Path], dict] | None = None,
           twitch: TwitchApi | None = None, signals_to_opus: bool = True) -> Detection:
    """`signals_to_opus=False` : référence « Opus seul » du banc (texte sans marqueurs, sans candidats)."""
    cache.mkdir(parents=True, exist_ok=True)
    settings = get_settings()
    missing: list[str] = []
    peaks: list[Peak] = []
    groups: list[ClipGroup] = []
    info: dict = {}
    if source.kind == "twitch_vod":
        try:
            api = twitch or TwitchApi(settings.twitch_client_id, settings.twitch_client_secret)
            vod = None

            def _info() -> dict:
                nonlocal vod
                vod = api.video(source.ref)
                return {"duration_s": vod.duration_s, "title": vod.title, "login": vod.login,
                        "created_at": vod.created_at.isoformat()}
            info = _cached(cache / "info.json", _info)

            def _clips() -> list:
                return [asdict(c) for c in api.clips(vod or api.video(source.ref))]
            groups = group_clips([ClipInfo(**c) for c in _cached(cache / "clips.json", _clips)], cfg.fuse.gap_s)
            peaks += community_peaks(groups)
        except Exception as e:   # noqa: BLE001 — un signal en panne (API, réseau) ne bloque pas la détection
            missing.append(f"clips des spectateurs indisponibles : {e}")
        chat_path, absent = cache / "chat.json", cache / "chat-absent.txt"
        if not chat_path.exists() and not absent.exists():
            counts, why = fetch_chat(source.ref, float(info.get("duration_s", 0) or 0), cfg.chat)
            if counts is None:
                absent.write_text(why, encoding="utf-8")
            else:
                chat_path.write_text(json.dumps(asdict(counts)), encoding="utf-8")
        if chat_path.exists():
            peaks += chat_peaks(ChatCounts(**json.loads(chat_path.read_text(encoding="utf-8"))), cfg.chat)
        else:
            missing.append(absent.read_text(encoding="utf-8") or "chat indisponible")
    else:
        missing += ["clips des spectateurs : source hors Twitch", "chat : source hors Twitch"]

    lufs = _cached(cache / "lufs.json", lambda: audio_sig.loudness(_audio_file(source, cache)))
    duration = float(info.get("duration_s") or len(lufs))
    if not (cache / "info.json").exists():
        (cache / "info.json").write_text(json.dumps({"duration_s": duration}), encoding="utf-8")
    peaks += audio_sig.audio_peaks(lufs, cfg.audio)

    transcript = _cached(cache / "transcript.json",
                         lambda: (transcribe_fn or transcribe_file)(_audio_file(source, cache)))
    peaks += voice_peaks(transcript["words"], cfg.voice)

    candidates = fuse(peaks, cfg.fuse, blind=blind, duration_s=duration) if signals_to_opus else []
    moments: list[MomentOut] = []
    tin = tout = 0
    if use_ai:
        _, version = load_prompt("propose")
        key = ("aveugle" if blind else "complet") if signals_to_opus else "texte"
        opus_path = cache / f"opus-{version.replace('/', '-')}-{key}.json"
        if opus_path.exists():
            saved = json.loads(opus_path.read_text(encoding="utf-8"))
        else:
            from clipfactory.brain.factory import get_brain
            found, tin, tout = ask_opus(transcript["segments"], candidates, brain or get_brain(settings),
                                        transcript["language"], cfg.propose)
            saved = {"moments": [mo.model_dump() for mo in found], "input_tokens": tin, "output_tokens": tout}
            opus_path.write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")
        moments = [MomentOut.model_validate(mo) for mo in saved["moments"]]
        tin, tout = saved["input_tokens"], saved["output_tokens"]
    cost = brain_eur(load_costs(settings.config_dir), settings.brain_model, tin, tout) if use_ai else 0.0
    return Detection(duration, combine(moments, candidates, cfg.propose, duration), groups, missing, cost, tin, tout)
```

Dans `clipfactory/cli.py`, ajouter (avant les sous-applications, après les commandes existantes de `app`) :

```python
@app.command("moments")
def moments_cmd(source: str = typer.Argument(..., help="Lien (rediff Twitch, YouTube…) ou fichier vidéo"),
                aveugle: bool = typer.Option(False, "--aveugle", help="Sans les clips des spectateurs"),
                sans_ia: bool = typer.Option(False, "--sans-ia", help="Signaux seuls, sans Opus (gratuit)"),
                en_json: bool = typer.Option(False, "--json", help="Sortie JSON brute")) -> None:
    """Moments forts proposés pour une vidéo (E1, sans compte). À lancer dans le conteneur worker-gpu."""
    import hashlib
    from dataclasses import asdict

    from clipfactory.moments.config import load_config
    from clipfactory.moments.detect import detect, parse_source
    from clipfactory.moments.propose import hms
    from clipfactory.settings import get_settings
    st = get_settings()
    src = parse_source(source)
    cache = st.data_dir / "moments" / (src.ref if src.kind == "twitch_vod"
                                       else hashlib.sha1(src.ref.encode()).hexdigest()[:16])
    det = detect(src, cache, load_config(st.config_dir), blind=aveugle, use_ai=not sans_ia)
    if en_json:
        typer.echo(json.dumps(asdict(det), ensure_ascii=False, indent=2))
        return
    for p in det.proposals:
        typer.echo(f"{'[x]' if p.prechecked else '[ ]'} {hms(p.start)}–{hms(p.end)}  {p.score:4.1f}  {p.title}"
                   f"  ({', '.join(p.reasons) or p.reason})")
    typer.echo(f"\n{len(det.proposals)} moments · {sum(p.prechecked for p in det.proposals)} pré-cochés · "
               f"IA {det.brain_eur:.2f} €")
    for why in det.missing:
        typer.echo(f"absent : {why}")
```

(Ajouter `import json` en tête de `cli.py` : il n'y est pas encore.)

- [ ] **Step 4: Lancer, vérifier le succès**

Run: `docker compose run --rm -T test pytest -q tests/moments/`
Expected: tous les tests de `tests/moments/` passent.

- [ ] **Step 5: Essai réel (une courte vidéo locale, sans IA)**

Run: `docker compose run --rm -T worker-gpu clip moments data/videos/4/source.mp4 --sans-ia` (ou tout fichier vidéo local de quelques minutes)
Expected: une liste (éventuellement vide) puis « absent : clips des spectateurs : source hors Twitch », sans erreur.

- [ ] **Step 6: Commit**

```bash
git add clipfactory/moments/detect.py clipfactory/cli.py tests/moments/test_detect.py
git commit -m "feat(moments): détection de bout en bout et commande clip moments"
```

---

### Task 8: Banc de test `clip eval`

**Files:**
- Create: `clipfactory/moments/evaluate.py`, `config/eval/twitch.yaml`
- Modify: `clipfactory/cli.py` (sous-application `eval` : `choisir`, `lancer`)
- Test: `tests/moments/test_evaluate.py`

**Interfaces:**
- Consumes: `Detection`, `Proposal`, `ClipGroup`, `detect`, `Source`, `TwitchApi`, `load_config`.
- Produces: `VodScore(vod_id: str, login: str, hours: float, recall_views: float, recall_count: float, recall_prechecked: float, per_hour: float, prechecked_per_hour: float, brain_eur: float, missing: list[str])` ; `score_vod(vod_id: str, login: str, det: Detection, reference: list[ClipGroup], margin_s: float = 30) -> VodScore` ; `summary(scores: list[VodScore]) -> dict` (moyennes pondérées par les heures) ; `diff(current: dict, previous: dict | None) -> list[str]`.

La **référence** vient de `clips.json` en cache (regroupée par `group_clips`), indépendamment du mode aveugle de la détection.

- [ ] **Step 1: Écrire les tests**

```python
# tests/moments/test_evaluate.py
from clipfactory.moments.detect import Detection
from clipfactory.moments.evaluate import diff, score_vod, summary
from clipfactory.moments.propose import Proposal
from clipfactory.moments.twitch_api import ClipGroup


def test_recall_weighted_by_views_and_volume():
    ref = [ClipGroup(100, 3, 900, ["a"]), ClipGroup(2000, 1, 100, ["b"])]
    det = Detection(7200, [Proposal(110, 150, 8, "t", "r", prechecked=True), Proposal(5000, 5050, 5, "t", "r")])
    s = score_vod("1", "vladede", det, ref)
    assert (s.recall_views, s.recall_count, s.recall_prechecked) == (0.9, 0.5, 0.9)
    assert (s.per_hour, s.prechecked_per_hour) == (1.0, 0.5)


def test_vod_without_any_clip_counts_for_volume_only():
    s = score_vod("2", "poach", Detection(3600, [Proposal(10, 40, 5, "t", "r")]), [])
    total = summary([s])
    assert total["recall_views"] is None and total["per_hour"] == 1.0


def test_diff_reports_change():
    assert diff({"recall_views": 0.8, "per_hour": 10.0}, {"recall_views": 0.7, "per_hour": 12.0}) == \
        ["rappel (vues) : 70% → 80%", "moments/heure : 12.0 → 10.0"]
```

- [ ] **Step 2: Lancer, vérifier l'échec**

Run: `docker compose run --rm -T test pytest -q tests/moments/test_evaluate.py`
Expected: FAIL (`ModuleNotFoundError`)

- [ ] **Step 3: Implémenter**

```python
# clipfactory/moments/evaluate.py
"""Banc de test : la détection (en aveugle) retrouve-t-elle les instants clippés par les spectateurs ?"""
from dataclasses import dataclass, field

from clipfactory.moments.detect import Detection
from clipfactory.moments.twitch_api import ClipGroup


@dataclass
class VodScore:
    vod_id: str
    login: str
    hours: float
    recall_views: float | None
    recall_count: float | None
    recall_prechecked: float | None
    per_hour: float
    prechecked_per_hour: float
    brain_eur: float
    missing: list[str] = field(default_factory=list)


def _found(g: ClipGroup, props, margin: float) -> bool:
    return any(p.start - margin <= g.t <= p.end + margin for p in props)


def score_vod(vod_id: str, login: str, det: Detection, reference: list[ClipGroup], margin_s: float = 30) -> VodScore:
    hours = det.duration_s / 3600
    pre = [p for p in det.proposals if p.prechecked]
    total_views = sum(g.views for g in reference)
    if reference:
        rv = sum(g.views for g in reference if _found(g, det.proposals, margin_s)) / total_views if total_views else None
        rc = sum(_found(g, det.proposals, margin_s) for g in reference) / len(reference)
        rp = sum(g.views for g in reference if _found(g, pre, margin_s)) / total_views if total_views else None
    else:
        rv = rc = rp = None
    return VodScore(vod_id, login, round(hours, 2), rv, rc, rp, round(len(det.proposals) / hours, 1),
                    round(len(pre) / hours, 1), round(det.brain_eur, 3), det.missing)


def _mean(scores: list[VodScore], key: str) -> float | None:
    vals = [(getattr(s, key), s.hours) for s in scores if getattr(s, key) is not None]
    hours = sum(h for _, h in vals)
    return round(sum(v * h for v, h in vals) / hours, 3) if hours else None


def summary(scores: list[VodScore]) -> dict:
    hours = sum(s.hours for s in scores)
    return {"rediffs": len(scores), "heures": round(hours, 1),
            "recall_views": _mean(scores, "recall_views"), "recall_count": _mean(scores, "recall_count"),
            "recall_prechecked": _mean(scores, "recall_prechecked"),
            "per_hour": _mean(scores, "per_hour"), "prechecked_per_hour": _mean(scores, "prechecked_per_hour"),
            "brain_eur": round(sum(s.brain_eur for s in scores), 2)}


LABELS = {"recall_views": ("rappel (vues)", True), "recall_count": ("rappel (clips)", True),
          "recall_prechecked": ("rappel pré-cochés", True), "per_hour": ("moments/heure", False),
          "prechecked_per_hour": ("pré-cochés/heure", False)}


def diff(current: dict, previous: dict | None) -> list[str]:
    if not previous:
        return []
    out = []
    for key, (label, pct) in LABELS.items():
        a, b = previous.get(key), current.get(key)
        if a is None or b is None or a == b:
            continue
        out.append(f"{label} : {a:.0%} → {b:.0%}" if pct else f"{label} : {a:.1f} → {b:.1f}")
    return out
```

```yaml
# config/eval/twitch.yaml
# Banc de test de la détection : `clip eval choisir` remplit `rediffs` (2 dernières rediffs > 2 h avec ≥ 10 clips
# de spectateurs par chaîne) ; `clip eval lancer` mesure la détection en aveugle sur ces rediffs.
chaines: [vladede, zapokk, itachi, poach, rebeudeter]
rediffs: []
```

Dans `clipfactory/cli.py` :

```python
eval_app = typer.Typer(help="Banc de test de la détection des moments ; à lancer dans le conteneur worker-gpu",
                       no_args_is_help=True)
app.add_typer(eval_app, name="eval")


def _eval_file() -> Path:
    from clipfactory.settings import get_settings
    return get_settings().config_dir / "eval" / "twitch.yaml"


@eval_app.command("choisir")
def eval_choose(par_chaine: int = typer.Option(2, help="Rediffs par chaîne"),
                min_heures: float = typer.Option(2.0), min_clips: int = typer.Option(10)) -> None:
    """Ajoute au banc les dernières rediffs de chaque chaîne (assez longues, assez clippées)."""
    import yaml

    from clipfactory.moments.twitch_api import TwitchApi
    from clipfactory.settings import get_settings
    st = get_settings()
    api = TwitchApi(st.twitch_client_id, st.twitch_client_secret)
    data = yaml.safe_load(_eval_file().read_text(encoding="utf-8"))
    known = {r["id"] for r in data.get("rediffs") or []}
    rediffs = list(data.get("rediffs") or [])
    for login in data["chaines"]:
        picked = 0
        for vod in api.archives(login):
            if picked >= par_chaine:
                break
            if vod.id in known or vod.duration_s < min_heures * 3600:
                continue
            if len(api.clips(vod, limit=300)) < min_clips:
                continue
            rediffs.append({"id": vod.id, "chaine": login, "titre": vod.title,
                            "heures": round(vod.duration_s / 3600, 1), "date": vod.created_at.date().isoformat()})
            picked += 1
        typer.echo(f"{login} : {picked} rediff(s) ajoutée(s)")
    data["rediffs"] = rediffs
    _eval_file().write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


@eval_app.command("lancer")
def eval_run(sans_ia: bool = typer.Option(False, "--sans-ia", help="Signaux seuls (gratuit)"),
             etiquette: str = typer.Option("", "--etiquette", help="Nom du lancement dans le rapport"),
             opus_seul: bool = typer.Option(False, "--opus-seul",
                                            help="Référence : Opus sur le texte seul (la sélection actuelle)")) -> None:
    """Détection en aveugle sur chaque rediff du banc ; rappel, volume, coût, écart au lancement précédent."""
    from dataclasses import asdict
    from datetime import datetime

    import yaml

    from clipfactory.moments.config import load_config
    from clipfactory.moments.detect import Source, detect
    from clipfactory.moments.evaluate import diff, score_vod, summary
    from clipfactory.moments.twitch_api import ClipInfo, group_clips
    from clipfactory.settings import get_settings
    st = get_settings()
    cfg = load_config(st.config_dir)
    data = yaml.safe_load(_eval_file().read_text(encoding="utf-8"))
    scores = []
    for r in data.get("rediffs") or []:
        cache = st.data_dir / "eval" / str(r["id"])
        det = detect(Source("twitch_vod", str(r["id"])), cache, cfg, blind=True, use_ai=not sans_ia,
                     signals_to_opus=not opus_seul)
        clips_path = cache / "clips.json"
        ref = group_clips([ClipInfo(**c) for c in json.loads(clips_path.read_text())], cfg.fuse.gap_s) \
            if clips_path.exists() else []
        s = score_vod(str(r["id"]), r["chaine"], det, ref)
        scores.append(s)
        rv = "—" if s.recall_views is None else f"{s.recall_views:.0%}"
        typer.echo(f"{r['chaine']:<12} {r['id']}  {s.hours:4.1f} h  rappel {rv:>4}  "
                   f"{s.per_hour:4.1f}/h  pré-cochés {s.prechecked_per_hour:3.1f}/h  IA {s.brain_eur:.2f} €")
    total = summary(scores)
    runs = st.data_dir / "eval" / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    previous = sorted(runs.glob("*.json"))
    prev = json.loads(previous[-1].read_text())["total"] if previous else None
    name = datetime.now().strftime("%Y-%m-%d-%H%M") + (f"-{etiquette}" if etiquette else "")
    (runs / f"{name}.json").write_text(json.dumps({"total": total, "rediffs": [asdict(s) for s in scores],
                                                   "sans_ia": sans_ia, "opus_seul": opus_seul}, ensure_ascii=False, indent=2))
    typer.echo(f"\nTotal : {json.dumps(total, ensure_ascii=False)}")
    for line in diff(total, prev):
        typer.echo(f"  {line}")
```

- [ ] **Step 4: Lancer, vérifier le succès**

Run: `docker compose run --rm -T test pytest -q tests/moments/`
Expected: tous les tests de `tests/moments/` passent.

- [ ] **Step 5: Commit**

```bash
git add clipfactory/moments/evaluate.py config/eval clipfactory/cli.py tests/moments/test_evaluate.py
git commit -m "feat(moments): banc de test clip eval (choisir, lancer)"
```

---

### Task 9: Premier passage du banc et mesure de référence

Nécessite `CF_TWITCH_CLIENT_ID` / `CF_TWITCH_CLIENT_SECRET` dans `.env` (fournis par l'utilisateur). Coût IA du premier lancement complet : ~7 € (demander l'accord de l'utilisateur avant l'étape 3).

- [ ] **Step 1: Choisir les rediffs**

Run: `docker compose run --rm -T worker-gpu clip eval choisir`
Expected: « vladede : 2 rediff(s) ajoutée(s) » … ; `config/eval/twitch.yaml` liste ~10 rediffs.

- [ ] **Step 2: Passage sans IA (gratuit) — remplit le cache (audio, chat, clips, transcription)**

Run: `docker compose run --rm -T worker-gpu clip eval lancer --sans-ia --etiquette signaux`
Expected: une ligne par rediff puis le total ; aucun « absent » inattendu (sinon corriger avant d'aller plus loin).

- [ ] **Step 3: Référence « Opus seul » (sélection actuelle)**

Run: `docker compose run --rm -T worker-gpu clip eval lancer --opus-seul --etiquette opus-seul`
Expected: rappel de la sélection actuelle (texte seul) par chaîne et au total ; c'est la base de comparaison.

- [ ] **Step 4: Passage complet**

Run: `docker compose run --rm -T worker-gpu clip eval lancer --etiquette e1`
Expected: rappel pondéré et volume par chaîne ; écart avec la référence « opus-seul ».

- [ ] **Step 5: Rapport à l'utilisateur**

Tableau : rappel (vues, clips, pré-cochés), moments/heure, coût, signaux absents, par chaîne et total, comparé à « opus-seul ». Proposer les réglages à ajuster (`config/moments.yaml`) si le rappel < 75 % ou > 15 moments/heure.

- [ ] **Step 6: Commit**

```bash
git add config/eval/twitch.yaml config/moments.yaml clipfactory tests
git commit -m "chore(moments): rediffs du banc et premiers réglages"
```
