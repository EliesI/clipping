import re

import pytest

from clipfactory.config import TemplateConfig, TitleBar
from clipfactory.pipeline.render.fonts import text_width
from clipfactory.pipeline.render.subtitles import (
    ass_color, ass_time, build_ass, clean_title, clean_word, group_words, layout_title, phrases,
)

TPL = TemplateConfig()


def w(text, s, e):
    return {"w": text, "s": s, "e": e, "p": 0.9}


def test_color_and_time():
    assert ass_color("#FFD400") == "&H0000D4FF"
    assert ass_time(3725.456) == "1:02:05.46"
    assert ass_time(-1) == "0:00:00.00"


def test_clean_word_sanitizes_ass_syntax():
    assert clean_word(" «Bonjour»,", True) == "BONJOUR"
    assert clean_word(" {\\b1}hack}", True) == "(B1)HACK)"
    assert clean_word(" ...", True) == ""


def test_grouping_rules():
    words = [w(" un", 0, 0.2), w(" deux", 0.2, 0.4), w(" trois", 0.4, 0.6), w(" quatre", 0.6, 0.8),  # 3 max
             w(" fin.", 0.8, 1.0), w(" après", 1.0, 1.2),                                              # ponctuation
             w(" pause", 2.0, 2.2),                                                                     # silence > 0.35 s
             w(" anticonstitutionnellement", 2.2, 3.0), w(" long", 3.0, 3.2)]                           # trop de caractères
    groups = [[x["t"] for x in g] for g in group_words(words, 3, 18)]
    assert groups == [["UN", "DEUX", "TROIS"], ["QUATRE", "FIN"], ["APRÈS"], ["PAUSE"],
                      ["ANTICONSTITUTIONNELLEMENT"], ["LONG"]]


def dialogues(ass, style="Sub"):
    return [l for l in ass.splitlines() if l.startswith("Dialogue:") and f",{style}," in l]


def test_one_event_per_word_with_one_highlight():
    words = [w(" a", 0, 0.3), w(" b", 0.3, 0.6), w(" c", 0.6, 0.9)]
    ass = build_ass(words, 0.0, 1.0, "Titre", TPL, [])
    subs = dialogues(ass)
    assert len(subs) == 3
    assert all(l.count("\\c&H0000D4FF&") == 1 for l in subs)
    assert all("\\pos(540,1380)" in l for l in subs)
    assert len(dialogues(ass, "Title")) == 1 and "TITRE" in dialogues(ass, "Title")[0]


def test_highlight_follows_spoken_word():
    words = [w(" a", 0, 0.3), w(" b", 0.3, 0.6), w(" c", 0.6, 0.9)]
    subs = dialogues(build_ass(words, 0.0, 1.0, None, TPL, []))
    # le mot surligné change à chaque évènement : A, puis B, puis C
    for line, word in zip(subs, "ABC"):
        assert "\\fscy108}" + word + "{\\r}" in line


def test_seam_moves_subtitles_to_middle():
    words = [w(" a", 1.0, 1.3), w(" b", 5.0, 5.3)]
    subs = dialogues(build_ass(words, 0.0, 6.0, None, TPL, [(0.5, 2.0)]))
    assert "\\pos(540,960)" in subs[0] and "\\pos(540,1380)" in subs[1]
    assert "\\pos(540,1380)" not in subs[0] and "\\pos(540,960)" not in subs[1]


def test_long_group_shrinks_font_and_title_can_be_disabled():
    tpl = TemplateConfig(title_bar=TitleBar(enabled=False))
    ass = build_ass([w(" multi-multi-multi-millionaire", 0, 1)], 0.0, 1.0, "Titre", tpl, [])
    assert "\\fs49" in dialogues(ass)[0]  # 80 * 18 / 29
    assert dialogues(ass, "Title") == []


def test_short_group_keeps_default_font_size():
    assert "{\\fs" not in dialogues(build_ass([w(" a", 0, 1)], 0.0, 1.0, None, TPL, []))[0]


def test_times_are_relative_to_clip_start():
    ass = build_ass([w(" a", 100.5, 101.0)], 100.0, 2.0, None, TPL, [])
    assert dialogues(ass)[0].split(",")[1] == "0:00:00.50"


def test_no_ass_override_injection_from_words_or_title():
    generated = {"\\pos(540,1380)", "\\c&H0000D4FF&\\fscx108\\fscy108", "\\r", "\\an8\\pos(540,220)"}
    for tpl in (TPL, TemplateConfig(uppercase=False)):
        ass = build_ass([w(" {\\fs999}hack", 0, 1)], 0.0, 1.0, "{\\p1}x\\N", tpl, [])
        for line in dialogues(ass) + dialogues(ass, "Title"):
            text = line.split(",,", 1)[1]
            assert set(re.findall(r"\{([^}]*)\}", text)) <= generated
            assert "\\N" not in text and "\\p1" not in text


def title_lines(title, tpl=TPL):
    return dialogues(build_ass([w(" a", 0, 1)], 0.0, 1.0, title, tpl, []), "Title")


def test_title_keeps_punctuation():
    assert clean_title('"Sober" but 20 beers.', True) == '"SOBER" BUT 20 BEERS.'
    assert title_lines('"Sober" but 20 beers.')[0].endswith('}"SOBER" BUT 20 BEERS.')


def test_title_newline_becomes_ass_break_on_one_line():
    lines = title_lines("a\nb")
    assert len(lines) == 1 and lines[0].endswith("A\\NB")
    assert clean_title("a\r\nb", False) == "a\\Nb"


def test_title_has_only_its_placement_tag_and_blank_title_emits_nothing():
    assert title_lines("{\\p1}x")[0].endswith(",,{\\an8\\pos(540,220)}(P1)X")
    assert title_lines("   ") == []


# --- bandeau titre : taille, retour à la ligne, débordement ---

TB = TitleBar()
LIMIT = 1080 - 2 * TB.margin_x - 2 * TB.box_padding


def lines_of(text):
    return text.split("\\N")


def test_short_title_one_line_full_size():
    text, size, fits = layout_title("QUEL MODÈLE CHOISIR ?", TB)
    assert (lines_of(text), size, fits) == (["QUEL MODÈLE CHOISIR ?"], TB.size, True)


def test_long_title_split_in_two_balanced_lines_that_fit():
    text, size, fits = layout_title("ARRÊTE DE STRUCTURER TES PROMPTS, FAIS PLUTÔT ÇA", TB)
    lines = lines_of(text)
    assert fits and len(lines) == 2 and " ".join(lines) == "ARRÊTE DE STRUCTURER TES PROMPTS, FAIS PLUTÔT ÇA"
    widths = [text_width(line, TB.font, size) for line in lines]
    assert max(widths) <= LIMIT
    assert min(widths) > 0.5 * max(widths)  # coupe équilibrée, pas un mot isolé


def test_very_long_title_shrinks_then_reports_overflow():
    long = "UN TITRE BEAUCOUP TROP LONG POUR TENIR SUR DEUX LIGNES MÊME EN RÉDUISANT LA TAILLE DU TEXTE"
    text, size, fits = layout_title(long, TB)
    assert size == TB.min_size and fits is False and len(lines_of(text)) == 2


def test_explicit_line_breaks_are_kept():
    text, size, fits = layout_title("\"SOBER\" BUT 20 BEERS.\\N\"NATTY\" BUT ON TRT.", TB)
    assert lines_of(text) == ["\"SOBER\" BUT 20 BEERS.", "\"NATTY\" BUT ON TRT."] and fits


def test_title_event_uses_layout_size_and_margin():
    ass = build_ass([], 0.0, 5.0, "Arrête de structurer tes prompts, fais plutôt ça", TPL, [])
    title = dialogues(ass, "Title")[0]
    assert "\\N" in title
    style = next(l for l in ass.splitlines() if l.startswith("Style: Title"))
    assert style.split(",")[2] == str(TB.size) and style.split(",")[-2] == str(TB.margin_v)


def test_seam_follows_title_band():
    subs = dialogues(build_ass([w(" a", 1.0, 1.3)], 0.0, 6.0, None, TPL, [(0.5, 2.0)], band=400))
    assert "\\pos(540,1160)" in subs[0]


def test_minimal_style_one_word_no_highlight_soft_shadow():
    tpl = TemplateConfig(font="Nimbus Sans", bold=True, highlight=None, outline=0, shadow=3, shadow_blur=8, spacing=-4,
                         words_per_group=1, uppercase=False, lowercase=True, y=960)
    ass = build_ass([w(" Someone", 0, 0.4), w(" is", 0.4, 0.6)], 0.0, 1.0, None, tpl, [])
    subs = dialogues(ass)
    crisp = [d for d in subs if d.startswith("Dialogue: 1")]
    soft = [d for d in subs if d.startswith("Dialogue: 0")]
    assert [d.rsplit("}", 1)[1] for d in crisp] == ["someone", "is"]
    assert not any("\\fscx108" in d for d in subs)                    # pas de mot mis en valeur
    assert len(soft) == 2 and all("\\blur8" in d and "\\pos(540,963)" in d for d in soft)
    style = next(l for l in ass.splitlines() if l.startswith("Style: Sub"))
    assert style.split(",")[7] == "-1" and ",-4,0,1,0,0,5," in style                                  # espacement -4, sans contour ni ombre nette


def _style(ass, name):
    return next(line for line in ass.splitlines() if line.startswith(f"Style: {name},"))


def test_default_title_style_is_unchanged():
    ass = build_ass([w(" salut", 0, 0.5)], 0, 1, "Titre", TPL, [])
    assert _style(ass, "Title") == ("Style: Title,Montserrat ExtraBold,72,&H00000000,&H00000000,&H00FFFFFF,"
                                    "&H00FFFFFF,0,0,0,0,100,100,0,0,3,16,0,8,80,80,220,1")


def test_title_box_and_text_colors():
    tpl = TemplateConfig(title_bar=TitleBar(box_color="#000000", text_color="#FFFFFF", box_opacity=0.88))
    style = _style(build_ass([w(" salut", 0, 0.5)], 0, 1, "Titre", tpl, []), "Title").split(",")
    # texte blanc opaque ; cadre (contour en BorderStyle 3) noir à 88 % d'opacité : alpha ASS 0x1F
    assert style[3:7] == ["&H00FFFFFF", "&H00FFFFFF", "&H1F000000", "&H1F000000"]


def test_subtitles_off_keeps_only_the_title():
    tpl = TemplateConfig(subtitles=False, hook={"enabled": True, "min_words": 1})
    words = [w(" Salut.", 0, 0.5), w(" toi", 0.6, 1.0), w(" encore", 1.1, 1.5)]
    ass = build_ass(words, 0, 2, "Titre", tpl, [], hook_keyword="salut")
    dialogues = [line for line in ass.splitlines() if line.startswith("Dialogue:")]
    assert len(dialogues) == 1 and ",Title," in dialogues[0] and "TITRE" in dialogues[0]



def test_title_drops_characters_missing_from_the_title_font():
    from clipfactory.pipeline.render.subtitles import title_text
    tpl = TemplateConfig(uppercase=False)
    assert title_text("Quand l'adversaire joue pas fairplay 😤", tpl) == "Quand l'adversaire joue pas fairplay"
    assert title_text("😤 Le\nretour 🔥 du roi", tpl) == "Le\\Nretour du roi"
    assert title_text("Déjà « vu » — 100 % !", tpl) == "Déjà « vu » — 100 % !"      # couvert : inchangé
    ass = build_ass([w(" salut", 0, 0.5)], 0, 1, "Pari gagné 😤", TPL, [])
    title = next(line for line in ass.splitlines() if ",Title,title," in line)
    assert title.endswith("}PARI GAGNÉ") and "😤" not in ass


def test_title_made_only_of_emoji_is_not_drawn():
    ass = build_ass([w(" salut", 0, 0.5)], 0, 1, "😤🔥", TPL, [])
    assert ",Title," not in "\n".join(line for line in ass.splitlines() if line.startswith("Dialogue:"))


def test_group_words_keeps_a_merged_group_together():
    from clipfactory.pipeline.render.subtitles import group_words
    ws = [{"w": f" mot{i}", "s": i * 0.3, "e": i * 0.3 + 0.25} for i in range(6)]
    for i in (1, 2, 3):
        ws[i]["g"] = 7                                       # trois mots fusionnés dans l'éditeur
    groups = group_words(ws, 2, 18)
    assert [[x["t"] for x in g] for g in groups] == [["MOT0"], ["MOT1", "MOT2", "MOT3"], ["MOT4", "MOT5"]]
    plain = group_words([{k: v for k, v in w.items() if k != "g"} for w in ws], 2, 18)
    assert [len(g) for g in plain] == [2, 2, 2]               # sans groupe : inchangé


def test_phrases_follow_the_subtitle_groups_with_transcript_indices():
    words = [{**w(t, s, s + 0.2), "i": 40 + k} for k, (t, s) in
             enumerate([(" un", 0.0), (" deux", 0.2), (" trois", 0.4), (" quatre", 0.6), (" ...", 0.7), (" fin", 2.0)])]
    tpl = TemplateConfig(words_per_group=3, hook=TPL.hook.model_copy(update={"enabled": False}))
    out = phrases(words, 0.0, tpl, None, None)
    assert [(p["kind"], p["words"]) for p in out] == [("subtitle", [40, 41, 42]), ("subtitle", [43]), ("subtitle", [45])]
    assert out[0]["start"] == 0.0 and round(out[0]["end"], 3) == 0.6
    assert phrases(words, 0.0, tpl.model_copy(update={"subtitles": False}), None, None) == []


# --- éditeur : éléments placés et nommés, contours ---

def test_elements_are_named_and_moved_by_x():
    tpl = TemplateConfig(x=300, title_bar=TitleBar(x=700, margin_v=400))
    boxes: dict = {}
    ass = build_ass([w(" salut", 0, 0.5)], 0.0, 1.0, "Titre", tpl, [], boxes=boxes)
    assert "Sub,sub,0,0,0,,{\\pos(300,1380)}" in ass
    assert "Title,title,0,0,0,,{\\an8\\pos(700,400)}TITRE" in ass
    t = boxes["title"]["box"]
    assert (t[0] + t[2]) / 2 == pytest.approx(700, abs=1) and t[1] == 400 - tpl.title_bar.box_padding
    assert boxes["title"]["band"] == 0
    sub = boxes["subs"][0]
    assert (sub["start"], sub["end"], sub["x"], sub["y"]) == (0.0, 0.7, 300, 1380) and sub["w"] > 0 and sub["h"] == 80 + 2 * 7


def test_default_positions_are_unchanged():
    ass = build_ass([w(" salut", 0, 0.5)], 0.0, 1.0, "Titre", TPL, [])
    assert "{\\pos(540,1380)}" in ass and "{\\an8\\pos(540,220)}TITRE" in ass
