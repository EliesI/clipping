"""Orateurs d'une vidéo : visages présents sur une bonne part de la vidéo entière (empreintes SFace regroupées).
Un plan sans orateur est un B-roll, montré en entier."""
import numpy as np

from clipfactory.pipeline.analyze.tracking import Track


def _unit(v: np.ndarray) -> np.ndarray:
    return v / (np.linalg.norm(v, axis=-1, keepdims=True) + 1e-9)


def speaker_refs(frame_feats: list[list[list[float]]], min_share: float, sim: float) -> np.ndarray:
    """Empreintes de référence des orateurs. `frame_feats` : empreintes des visages de chaque image échantillonnée.
    Regroupement glouton par similarité cosinus ; un groupe est un orateur s'il est vu sur au moins `min_share`
    des images échantillonnées."""
    sums: list[np.ndarray] = []
    seen: list[set[int]] = []
    for fi, feats in enumerate(frame_feats):
        for f in feats:
            u = _unit(np.asarray(f, dtype=np.float32))
            if sums:
                scores = _unit(np.stack(sums)) @ u
                best = int(np.argmax(scores))
                if scores[best] >= sim:
                    sums[best] += u
                    seen[best].add(fi)
                    continue
            sums.append(u.copy())
            seen.append({fi})
    n = max(1, len(frame_feats))
    refs = [_unit(s) for s, frames in zip(sums, seen) if len(frames) / n >= min_share]
    return np.stack(refs) if refs else np.zeros((0, 128), np.float32)


def is_speaker(track: Track, refs: np.ndarray, sim: float, min_match: float = 0.5) -> bool:
    """Piste d'un orateur : au moins `min_match` de ses empreintes ressemblent à une référence.
    Sans aucune empreinte (corps seul, visage jamais vu), on ne peut pas la reconnaître : pas un orateur."""
    feats = [c.feat for c in track.pts.values() if c.feat is not None]
    if not feats or len(refs) == 0:
        return False
    scores = (_unit(np.asarray(feats, dtype=np.float32)) @ refs.T).max(axis=1)
    return float(np.mean(scores >= sim)) >= min_match
