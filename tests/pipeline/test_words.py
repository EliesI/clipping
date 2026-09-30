from clipfactory.pipeline.words import merge_fragments, words_between


def w(text, s, e):
    return {"w": text, "s": s, "e": e, "p": 0.9}


def test_merge_fragments_glues_pieces_without_leading_space():
    raw = [w(" Et", 0, 0.2), w(" l", 0.2, 0.3), w("'IA", 0.3, 0.6), w(" pose", 1.0, 1.2), w("-moi", 1.2, 1.4),
           w(" loin", 3.0, 3.2), w("tain", 3.6, 3.8)]
    merged = merge_fragments(raw)
    assert [x["w"] for x in merged] == [" Et", " l'IA", " pose-moi", " loin", "tain"]
    assert merged[1]["s"] == 0.2 and merged[1]["e"] == 0.6


def test_words_between():
    words = [w(" a", 0, 1), w(" b", 1, 2), w(" c", 2, 3)]
    assert [x["w"] for x in words_between(words, 1.0, 3.0)] == [" b", " c"]
