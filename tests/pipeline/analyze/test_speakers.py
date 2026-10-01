import numpy as np

from clipfactory.pipeline.analyze.speakers import is_speaker, speaker_refs
from clipfactory.pipeline.analyze.tracking import Cand, Track

RNG = np.random.default_rng(0)
A, B = RNG.normal(size=128), RNG.normal(size=128)  # deux personnes (empreintes quasi orthogonales)


def noisy(v):
    return (v + RNG.normal(scale=0.3, size=128)).tolist()


def test_speakers_are_faces_seen_on_a_good_share_of_the_video():
    # A sur 60 images sur 100, B (figurant de B-roll) sur 5
    frames = [[noisy(A)] if i < 60 else [] for i in range(100)]
    for i in range(60, 65):
        frames[i] = [noisy(B)]
    refs = speaker_refs(frames, min_share=0.10, sim=0.363)
    assert refs.shape == (1, 128)
    assert float(refs[0] @ (A / np.linalg.norm(A))) > 0.9


def test_two_hosts_and_no_face_at_all():
    frames = [[noisy(A), noisy(B)] for _ in range(20)]
    assert speaker_refs(frames, 0.10, 0.363).shape == (2, 128)
    assert speaker_refs([[] for _ in range(20)], 0.10, 0.363).shape == (0, 128)


def track(feats):
    return Track(pts={i: Cand(0.5, 0.3, 0.1, (0.4, 0.2, 0.6, 0.9), True, f) for i, f in enumerate(feats)})


def test_is_speaker_votes_on_the_track_embeddings():
    refs = speaker_refs([[noisy(A)] for _ in range(10)], 0.10, 0.363)
    assert is_speaker(track([noisy(A), None, noisy(A), None]), refs, 0.363)
    assert not is_speaker(track([noisy(B), None, noisy(B)]), refs, 0.363)
    assert not is_speaker(track([None, None]), refs, 0.363)       # visage jamais reconnu
    assert not is_speaker(track([noisy(A)]), np.zeros((0, 128)), 0.363)  # vidéo sans orateur
