"""Écriture lisible des soldes (e-mails, CLI) : clips et durée d'analyse."""


def hours(minutes: int, locale: str = "fr") -> str:
    """240 → « 4 h », 130 → « 2 h 10 », 45 → « 45 min »."""
    minutes = max(0, int(minutes))
    h, m = divmod(minutes, 60)
    if not h:
        return f"{m} min"
    return f"{h} h" if not m else f"{h} h {m:02d}"


def clips(n: int, locale: str = "fr") -> str:
    n = int(n)
    return f"{n} clip" if abs(n) <= 1 else f"{n} clips"


def both(n_clips: int, n_minutes: int, locale: str = "fr") -> str:
    """« 30 clips et 4 h d'analyse » / « 30 clips and 4 h of analysis »."""
    if locale == "en":
        return f"{clips(n_clips, locale)} and {hours(n_minutes, locale)} of analysis"
    return f"{clips(n_clips, locale)} et {hours(n_minutes, locale)} d'analyse"
