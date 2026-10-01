"""Sous-titres ASS façon TikTok : 2-3 mots à la fois, mot prononcé surligné, bandeau titre optionnel."""
import re

from clipfactory.config import TemplateConfig, TitleBar
from clipfactory.pipeline.render.fonts import text_width
from clipfactory.pipeline.words import Word

GAP_S = 0.35


def ass_color(hex_rgb: str, alpha: int = 0) -> str:
    r, g, b = (int(hex_rgb.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    return f"&H{alpha:02X}{b:02X}{g:02X}{r:02X}"


def ass_time(t: float) -> str:
    t = max(t, 0.0)
    cs = int(round(t * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def clean_word(text: str, uppercase: bool) -> str:
    t = re.sub(r"[«»\"“”,.…;:]", "", text.strip())
    t = t.replace("\\", "").replace("{", "(").replace("}", ")")  # jamais de balise ASS venant du texte
    return (t.upper() if uppercase else t).strip()


def clean_title(text: str, uppercase: bool) -> str:
    t = text.replace("\\", "").replace("{", "(").replace("}", ")")  # jamais de balise ASS venant du titre
    t = re.sub(r"\r?\n", r"\\N", t).strip()  # saut de ligne ASS ajouté après retrait des antislashs
    return t.upper() if uppercase else t


def group_words(words: list[Word], per_group: int, max_chars: int) -> list[list[dict]]:
    groups: list[list[dict]] = []
    cur: list[dict] = []
    for w in words:
        t = clean_word(w["w"], True)
        if not t:
            continue
        item = {**w, "t": t}
        if cur and (len(cur) == per_group
                    or sum(len(x["t"]) + 1 for x in cur) + len(t) > max_chars
                    or w["s"] - cur[-1]["e"] > GAP_S
                    or re.search(r"[.?!,]$", cur[-1]["w"].strip())):
            groups.append(cur)
            cur = []
        cur.append(item)
    if cur:
        groups.append(cur)
    return groups


def group_font_size(group: list[dict], tpl: TemplateConfig) -> int:
    n_chars = sum(len(x["t"]) + 1 for x in group) - 1
    return tpl.size if n_chars <= tpl.max_chars else int(tpl.size * tpl.max_chars / n_chars)


def _two_line_split(words: list[str], font: str, size: int) -> list[str]:
    """Coupe entre deux mots qui équilibre le mieux la largeur des deux lignes."""
    best = min(range(1, len(words)), key=lambda i: max(text_width(" ".join(words[:i]), font, size),
                                                      text_width(" ".join(words[i:]), font, size)))
    return [" ".join(words[:best]), " ".join(words[best:])]


def layout_title(text: str, tb: TitleBar, out_w: int = 1080) -> tuple[str, int, bool]:
    """Titre prêt pour ASS : lignes (≤ tb.max_lines, coupe équilibrée), taille (la plus grande qui tient,
    au moins tb.min_size) et si le tout tient dans la largeur. Les sauts de ligne déjà présents sont gardés."""
    limit = out_w - 2 * tb.margin_x - 2 * tb.box_padding
    words = text.split()
    for size in range(tb.size, tb.min_size - 1, -2):
        if "\\N" in text:
            options = [text.split("\\N")]
        else:
            options = [[text]] + ([_two_line_split(words, tb.font, size)] if tb.max_lines >= 2 and len(words) > 1 else [])
        for lines in options:
            if max(text_width(line.strip(), tb.font, size) for line in lines) <= limit:
                return "\\N".join(line.strip() for line in lines), size, True
    lines = text.split("\\N") if "\\N" in text else (_two_line_split(words, tb.font, tb.min_size) if len(words) > 1 else [text])
    return "\\N".join(line.strip() for line in lines), tb.min_size, False


def build_ass(words: list[Word], t0: float, dur: float, title: str | None, tpl: TemplateConfig,
              seams: list[tuple[float, float]], out_w: int = 1080, out_h: int = 1920, band: int = 0) -> str:
    groups = group_words(words, tpl.words_per_group, tpl.max_chars)
    if not tpl.uppercase:
        for g in groups:
            for x in g:
                x["t"] = clean_word(x["w"], False)
                if tpl.lowercase:
                    x["t"] = x["t"].lower()
    hl = "{\\c" + ass_color(tpl.highlight) + "&\\fscx108\\fscy108}" if tpl.highlight else ""
    events = []
    for gi, g in enumerate(groups):
        g_end = g[-1]["e"] + 0.2
        if gi + 1 < len(groups):
            g_end = min(g_end + 0.3, groups[gi + 1][0]["s"])
        size = group_font_size(g, tpl)
        fs = "" if size == tpl.size else "{\\fs%d}" % size
        for i, w in enumerate(g):
            s = w["s"] if i else g[0]["s"]
            e = g[i + 1]["s"] if i + 1 < len(g) else g_end
            y = band + (out_h - band) // 2 if any(a <= s - t0 < b for a, b in seams) else tpl.y
            text = fs + " ".join((hl + x["t"] + "{\\r}" + fs) if j == i and hl else x["t"]
                                 for j, x in enumerate(g))
            events.append(f"Dialogue: 1,{ass_time(s - t0)},{ass_time(e - t0)},Sub,,0,0,0,,"
                          f"{{\\pos({out_w // 2},{y})}}{text}")
            if tpl.shadow_blur:  # ombre douce : le même texte en noir translucide, flouté, juste en dessous
                plain = fs + " ".join(x["t"] for x in g)
                events.append(f"Dialogue: 0,{ass_time(s - t0)},{ass_time(e - t0)},Sub,,0,0,0,,"
                              f"{{\\pos({out_w // 2},{y + tpl.shadow})\\1c&H000000&\\1a&H60&\\bord0\\shad0"
                              f"\\blur{tpl.shadow_blur:g}}}{plain}")
    tb = tpl.title_bar
    title_text = clean_title(title, tpl.uppercase) if title else ""
    if tb.enabled and title_text:
        text, size, _ = layout_title(title_text, tb, out_w)
        fs = "" if size == tb.size else "{\\fs%d}" % size
        # en bandeau, le titre est centré verticalement dans le bandeau (MarginV de l'événement)
        mv = (band - (text.count("\\N") + 1) * size) // 2 if band else 0
        events.append(f"Dialogue: 2,{ass_time(0)},{ass_time(dur)},Title,,0,0,{mv},,{fs}{text}")
    return "\n".join([
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {out_w}", f"PlayResY: {out_h}", "WrapStyle: 2", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
        "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
        "MarginL, MarginR, MarginV, Encoding",
        f"Style: Sub,{tpl.font},{tpl.size},{ass_color(tpl.color)},{ass_color(tpl.color)},&H00000000,&H80000000,"
        f"{-1 if tpl.bold else 0},0,0,0,100,100,{tpl.spacing:g},0,1,{tpl.outline},{0 if tpl.shadow_blur else tpl.shadow},5,"
        f"{tpl.margin_x},{tpl.margin_x},0,1",
        f"Style: Title,{tb.font},{tb.size},&H00000000,&H00000000,&H00FFFFFF,&H00FFFFFF,"
        f"0,0,0,0,100,100,0,0,3,{tb.box_padding},0,8,{tb.margin_x},{tb.margin_x},{tb.margin_v},1",
        "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
        *events, ""])
