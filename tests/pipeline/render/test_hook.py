import re

from clipfactory.config import Hook, TemplateConfig
from clipfactory.pipeline.render.hook import hook_span, keyword_index, layout
from clipfactory.pipeline.render.subtitles import build_ass

HK = Hook(enabled=True)
MINIMAL = TemplateConfig(font="Nimbus Sans", bold=True, highlight=None, outline=0, shadow=3, shadow_blur=8,
                         spacing=-4, words_per_group=1, uppercase=False, lowercase=True, y=960, hook=HK)


def w(text, s, e):
    return {"w": text, "s": s, "e": e, "p": 0.9}


SENTENCE = [w(" Someone", 0.0, 0.4), w(" is", 0.4, 0.6), w(" listening", 0.6, 1.0), w(" to", 1.0, 1.1),
            w(" the", 1.1, 1.2), w(" music.", 1.2, 1.7), w(" And", 2.0, 2.2), w(" then", 2.2, 2.5)]


def test_hook_is_the_first_sentence_bounded_by_words_time_and_cut():
    assert hook_span(SENTENCE, 0.0, HK, None) == 6                      # s'arrête au point
    assert hook_span(SENTENCE, 0.0, Hook(enabled=True, max_words=4), None) == 4
    assert hook_span(SENTENCE, 0.0, HK, first_cut=1.05) == 4            # coupe de plan pendant « the »
    assert hook_span(SENTENCE, 0.0, HK, first_cut=0.5) == 0             # trop court : pas de cascade
    short_first = [w(" Numéro", 0.0, 0.3), w(" 1.", 0.3, 0.5), w(" Tu", 0.6, 0.7), w(" ouvres", 0.7, 1.0),
                   w(" Google", 1.0, 1.3), w(" Maps.", 1.3, 1.6), w(" Numéro", 1.8, 2.0)]
    assert hook_span(short_first, 0.0, HK, None) == 6                   # « Numéro 1. » prolongée


def test_keyword_from_brain_else_longest_full_word():
    texts = ["someone", "is", "listening", "to", "the", "music"]
    assert keyword_index(texts, "Music") == 5
    assert keyword_index(texts, "absent") == 2 and keyword_index(texts, None) == 2


def test_layout_staircase_stays_on_screen():
    texts = ["someone", "is", "listening", "to", "the", "music", "you", "showed", "them"]
    zone = (70, 400, 1010, 1300)
    places = layout(texts, 5, HK, "Nimbus Sans:bold", -4, zone)
    ys = [y for _, y, _ in places]
    assert ys == sorted(ys) and ys[0] == 400                             # une ligne par mot, vers le bas
    assert places[2][0] > places[0][0]                                   # escalier vers la droite
    assert places[5][2] > places[2][2] > places[1][2]                    # mot-clé > mot plein > petit mot
    assert all(70 <= x <= 1010 for x, _, _ in places) and ys[-1] + places[-1][2] <= 1300


def test_cascade_events_accumulate_then_normal_subtitles_resume():
    ass = build_ass(SENTENCE, 0.0, 3.0, None, MINIMAL, [], hook_keyword="music")
    lines = [l for l in ass.splitlines() if l.startswith("Dialogue: 1")]
    hook = [l for l in lines if "\\an7" in l]
    normal = [l for l in lines if "\\an7" not in l]
    # chaque mot de l'accroche reste jusqu'au mot suivant la phrase (2,0 s)
    someone = next(l for l in hook if l.endswith("}someone"))
    assert someone.split(",")[1:3] == ["0:00:00.00", "0:00:02.00"]
    # le mot-clé change de police en boucle (tranches de 0,125 s)
    music = [l for l in hook if l.endswith("music")]
    assert len(music) >= 3 and any("\\fnStandard Symbols PS" in l for l in music) and any("\\fnZ003" in l for l in music)
    assert not any(re.search(r"\}[.:]|[.:]$", l) for l in hook)          # que des mots, aucune ponctuation
    # après l'accroche : un mot à la fois au centre, comme d'habitude
    assert [re.sub(r"\{.*\}", "", l.rsplit(",,", 1)[1]) for l in normal] == ["and", "then"]


def test_hook_starts_below_the_title():
    ass = build_ass(SENTENCE, 0.0, 3.0, "Un titre", MINIMAL, [], band=208)
    first = next(l for l in ass.splitlines() if "\\an7" in l)
    y = int(re.search(r"\\pos\(\d+,(\d+)\)", first).group(1))
    assert y >= 300
