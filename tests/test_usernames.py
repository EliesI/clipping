from clipfactory.usernames import suggest_username, username_problem


def free(_):
    return False


def test_normalisation_and_accents():
    assert suggest_username("Élodie.Durand+Pub", free) == "elodie_durand_pub"
    assert suggest_username("  --Jean__Paul--  ", free) == "jean_paul"
    assert suggest_username("MAJ123", free) == "maj123"


def test_too_short_gets_prefix():
    assert suggest_username("ab", free) == "user_ab"
    assert suggest_username("!!", free) == "user"
    assert suggest_username("", free) == "user"


def test_too_long_is_cut_without_trailing_underscore():
    out = suggest_username("a" * 23 + "_" + "b" * 5, free)
    assert out == "a" * 23 and username_problem(out) is None
    assert len(suggest_username("x" * 80, free)) == 24


def test_taken_adds_numeric_suffix_within_limit():
    taken = {"bob", "bob2"}
    assert suggest_username("bob", taken.__contains__) == "bob3"
    full = "c" * 24
    out = suggest_username(full, {full}.__contains__)
    assert out == "c" * 23 + "2" and len(out) == 24


def test_reserved_gets_suffix():
    assert suggest_username("Admin", free) == "admin2"
    assert suggest_username("root", {"root2"}.__contains__) == "root3"


def test_always_valid():
    for base in ("éàü", "___", "a_b", "名前", "9", "me", "x" * 30):
        assert username_problem(suggest_username(base, free)) is None


def test_strict_format():
    for bad in ("abc\n", "\u212aelvin", "café", "abc "):
        assert username_problem(bad) == "invalid", repr(bad)


def test_brand_name_is_reserved():
    # nom du produit (web/src/config/brand.ts) : personne ne peut se faire passer pour le compte officiel
    assert username_problem("clipy") == "reserved"
    assert suggest_username("Clipy", free) == "clipy2"
