"""Sous-titres ASS façon TikTok : 2-3 mots à la fois, mot prononcé surligné, bandeau titre optionnel,
accroche en cascade optionnelle."""
import re
from dataclasses import dataclass

from clipfactory.config import TemplateConfig, TitleBar
from clipfactory.pipeline.render.fonts import drop_missing_glyphs, text_width
from clipfactory.pipeline.render.hook import (
    font_query, font_sequence, glitch_switches, hook_span, keyword_index, layout, parse_font,
)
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


def title_text(title: str | None, tpl: TemplateConfig) -> str:
    """Titre tel qu'il sera écrit : nettoyé, sans les caractères que la police du titre n'a pas (émojis)."""
    return drop_missing_glyphs(clean_title(title, tpl.uppercase), tpl.title_bar.font) if title else ""


def group_words(words: list[Word], per_group: int, max_chars: int) -> list[list[dict]]:
    groups: list[list[dict]] = []
    cur: list[dict] = []
    for w in words:
        t = clean_word(w["w"], True)
        if not t:
            continue
        item = {**w, "t": t}
        g, prev = w.get("g"), (cur[-1].get("g") if cur else None)
        if cur and g is not None and g == prev:
            pass                                       # groupe fusionné dans l'éditeur : jamais coupé
        elif cur and (g is not None or prev is not None or len(cur) == per_group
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


def _soft_shadow(start: float, end: float, place: str, tpl: TemplateConfig, text: str, name: str = "sub") -> str:
    """Ombre douce : le même texte en noir translucide, flouté, juste en dessous (calque 0)."""
    return (f"Dialogue: 0,{ass_time(start)},{ass_time(end)},Sub,{name},0,0,0,,"
            f"{{{place}\\1c&H000000&\\1a&H60&\\bord0\\shad0\\blur{tpl.shadow_blur:g}}}{text}")


@dataclass
class HookTiming:
    """Accroche en cascade d'un clip (temps en s, relatifs au début du clip)."""
    n: int                    # mots de la transcription consommés par l'accroche
    texts: list[str]          # textes affichés
    starts: list[float]       # apparition de chaque mot
    kidx: int                 # mot-clé
    switches: list[float]     # changements de police du mot-clé (le premier : son apparition)
    fonts: list[int]          # police à chaque changement : 0 = celle du modèle, k = glitch_fonts[k - 1]
    end: float                # fin de l'accroche


def plan_hook(words: list[Word], t0: float, tpl: TemplateConfig, keyword: str | None,
              first_cut: float | None) -> HookTiming | None:
    """Calendrier de l'accroche, partagé par les sous-titres et les effets sonores."""
    hk = tpl.hook
    n = hook_span(words, t0, hk, first_cut) if hk.enabled and tpl.subtitles else 0
    if not n:
        return None
    items = [(w["s"] - t0, clean_word(w["w"], tpl.uppercase)) for w in words[:n]]
    items = [(s, t.lower() if tpl.lowercase and not tpl.uppercase else t) for s, t in items if t]
    if len(items) < hk.min_words:
        return None
    texts = [t for _, t in items]
    starts = [round(s, 3) for s, _ in items]
    kidx = keyword_index(texts, keyword)
    end = round((words[n]["s"] if n < len(words) else words[n - 1]["e"] + 0.5) - t0, 3)
    seed = int(round(t0 * 1000))
    switches = (glitch_switches(starts[kidx], end, hk.glitch_min_s, hk.glitch_max_s, seed=seed)
                if hk.glitch_fonts else [starts[kidx]])
    fonts = font_sequence(len(switches), len(hk.glitch_fonts) + 1, seed=seed + 1)
    return HookTiming(n, texts, starts, kidx, switches, fonts, end)


def _glitch_override(spec: str, text: str, size: int, tpl: TemplateConfig) -> str:
    """Balises ASS d'une police de glitch ; resserrée en largeur si elle est plus large que la police du modèle,
    pour que le mot reste à sa place sans sortir de l'écran."""
    family, bold, italic = parse_font(spec)
    base = text_width(text, tpl.font_query, size)
    width = text_width(text, font_query(spec), size)
    squeeze = f"\\fscx{int(100 * base / width)}" if width > base * 1.02 else ""
    return f"\\fn{family}\\b{int(bold)}\\i{int(italic)}{squeeze}"


def _hook_events(hook: HookTiming, tpl: TemplateConfig, title_bottom: int, out_w: int) -> list[str]:
    """Les mots s'accumulent jusqu'à la fin de l'accroche ; le mot-clé change de police à chaque instant de
    `hook.switches` (même horloge que les tics sonores)."""
    hk = tpl.hook
    zone = (hk.margin_x, max(hk.top, title_bottom + 40), out_w - hk.margin_x, hk.bottom)
    places = layout(hook.texts, hook.kidx, hk, tpl.font_query, tpl.spacing, zone)
    events = []
    for i, (t, start, (x, y, size)) in enumerate(zip(hook.texts, hook.starts, places)):
        if i == hook.kidx:
            fonts = [""] + [_glitch_override(spec, t, size, tpl) for spec in hk.glitch_fonts]
            bounds = hook.switches + [hook.end]
            slices = [(a, b, fonts[f]) for (a, b), f in zip(zip(bounds, bounds[1:]), hook.fonts) if b > a]
        else:
            slices = [(start, hook.end, "")]
        for a, b, font in slices:
            over = f"\\an7\\fs{size}{font}"
            events.append(f"Dialogue: 1,{ass_time(a)},{ass_time(b)},Sub,hook,0,0,0,,{{\\pos({x},{y}){over}}}{t}")
            if tpl.shadow_blur:
                events.append(_soft_shadow(a, b, f"\\pos({x},{y + tpl.shadow}){over}", tpl, t, "hook"))
    return events


def _wrap_band(band, out_w: int) -> list[str]:
    """Lignes d'une bande : sauts de ligne tapés gardés, puis coupe à la largeur de l'image."""
    query = f"{band.font}:bold" if band.bold else band.font
    text = clean_title(band.text, False)
    lines = []
    for para in text.split("\\N"):   # sauts de ligne tapés gardés, puis coupe à la largeur de l'image
        cur = ""
        for word in para.split():
            trial = f"{cur} {word}".strip()
            if cur and text_width(trial, query, band.size) > out_w - 120:
                lines.append(cur)
                cur = word
            else:
                cur = trial
        lines.append(cur)
    return lines


def _band_rect(band, lines: list[str], out_w: int) -> tuple[float, float, float, float]:
    """Contour [gauche, haut, droite, bas] d'une bande en pixels de sortie."""
    query = f"{band.font}:bold" if band.bold else band.font
    text_h = len(lines) * band.size
    if band.full_width:
        return 0, band.y, out_w, band.y + text_h + 2 * band.padding
    cx = out_w // 2 if band.x is None else band.x
    w = max(text_width(line, query, band.size) for line in lines)
    return cx - w / 2 - band.padding, band.y - band.padding, cx + w / 2 + band.padding, band.y + text_h + band.padding


def place_bands(bands: list, out_w: int, out_h: int) -> list:
    """Comme libass entre deux textes à leur place naturelle : une bande affichée en même temps qu'une précédente
    et qui la recouvrirait est descendue juste sous elle (sans sortir de l'image)."""
    placed: list[tuple] = []
    out = []
    for b in bands:
        lines = _wrap_band(b, out_w)
        for _ in range(len(placed) + 1):
            x0, y0, x1, y1 = _band_rect(b, lines, out_w)
            hit = next((r for s, e, r in placed if b.start < e and s < b.end and x0 < r[2] and r[0] < x1
                        and y0 < r[3] and r[1] < y1), None)
            if hit is None:
                break
            below = round(hit[3]) + (0 if b.full_width else b.padding)
            if below + (y1 - y0) > out_h:
                break
            b = b.model_copy(update={"y": below})
        placed.append((b.start, b.end, _band_rect(b, lines, out_w)))
        out.append(b)
    return out


def _band_lines(band, i: int, t0: float, out_w: int, boxes: dict | None = None,
                req_y: int | None = None) -> tuple[str, list[str]]:
    """Style et événements ASS d'une bande (nommés `band<i>`). Pleine largeur : rectangle dessiné (\\p1) sous le
    texte ; sinon boîte ajustée au texte (BorderStyle 3), centrée sur `band.x` (absent : au milieu)."""
    query = f"{band.font}:bold" if band.bold else band.font
    lines = _wrap_band(band, out_w)
    fg, bg = ass_color(band.color), ass_color(band.background)
    border = 1 if band.full_width else 3
    style = (f"Style: Band{i},{band.font},{band.size},{fg},{fg},{bg},{bg},{-1 if band.bold else 0},0,0,0,"
             f"100,100,0,0,{border},{0 if band.full_width else band.padding},0,8,60,60,0,1")
    start, end = ass_time(band.start - t0), ass_time(band.end - t0)
    events = []
    text_h = len(lines) * band.size
    cx = out_w // 2 if band.full_width or band.x is None else band.x
    if band.full_width:
        h = text_h + 2 * band.padding
        events.append(f"Dialogue: 3,{start},{end},Band{i},band{i},0,0,0,,"
                      f"{{\\an7\\pos(0,{band.y})\\p1\\bord0\\shad0\\1c{bg[:2]}{bg[4:]}&}}m 0 0 l {out_w} 0 {out_w} {h} 0 {h}")
        top, box = band.y + band.padding, [0, band.y, out_w, band.y + h]
    else:
        top = band.y
        w = max(text_width(line, query, band.size) for line in lines)
        box = [round(cx - w / 2 - band.padding), band.y - band.padding, round(cx + w / 2 + band.padding),
               band.y + text_h + band.padding]
    events.append(f"Dialogue: 4,{start},{end},Band{i},band{i},0,0,0,,{{\\an8\\pos({cx},{top})}}" + "\\N".join(lines))
    if boxes is not None:
        # y : hauteur affichée (une bande écartée d'une autre est plus bas) ; req_y : celle du montage
        boxes.setdefault("bands", []).append({"i": i, "box": box, "start": round(band.start - t0, 3),
                                              "end": round(band.end - t0, 3), "y": band.y,
                                              "req_y": band.y if req_y is None else req_y})
    return style, events


def build_ass(words: list[Word], t0: float, dur: float, title: str | None, tpl: TemplateConfig,
              seams: list[tuple[float, float]], out_w: int = 1080, out_h: int = 1920, band: int = 0,
              hook_keyword: str | None = None, first_cut: float | None = None, bands: list = (),
              boxes: dict | None = None, band_ids: list[int] | None = None) -> str:
    """`hook_keyword` : mot-clé de l'accroche (cerveau) ; `first_cut` : première coupe de plan (s, relatif au clip).
    Chaque élément est placé par \\pos et nommé (champ Name : title, sub, hook, band<i>) pour l'éditeur ; `boxes`,
    s'il est donné, reçoit leurs contours en pixels de sortie (titre, groupes de sous-titres, bandes)."""
    tb = tpl.title_bar
    text_of_title = title_text(title, tpl)
    title_layout = layout_title(text_of_title, tb, out_w) if tb.enabled and text_of_title else None
    title_bottom = band or (tb.margin_v + (title_layout[0].count("\\N") + 1) * title_layout[1] + tb.box_padding
                            if title_layout else 0)
    box_alpha = int(round((1 - tb.box_opacity) * 255))   # cadre du titre : alpha ASS (0 = opaque)
    hook = plan_hook(words, t0, tpl, hook_keyword, first_cut)
    events = _hook_events(hook, tpl, title_bottom, out_w) if hook else []
    words = words[hook.n:] if hook else words
    groups = group_words(words, tpl.words_per_group, tpl.max_chars) if tpl.subtitles else []
    if not tpl.uppercase:
        for g in groups:
            for x in g:
                x["t"] = clean_word(x["w"], False)
                if tpl.lowercase:
                    x["t"] = x["t"].lower()
    hl = "{\\c" + ass_color(tpl.highlight) + "&\\fscx108\\fscy108}" if tpl.highlight else ""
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
            events.append(f"Dialogue: 1,{ass_time(s - t0)},{ass_time(e - t0)},Sub,sub,0,0,0,,"
                          f"{{\\pos({tpl.x},{y})}}{text}")
            if tpl.shadow_blur:
                events.append(_soft_shadow(s - t0, e - t0, f"\\pos({tpl.x},{y + tpl.shadow})", tpl,
                                           fs + " ".join(x["t"] for x in g)))
        if boxes is not None:
            label = " ".join(x["t"] for x in g)
            width = text_width(label, tpl.font_query, size) + tpl.spacing * max(0, len(label) - 1) + 2 * tpl.outline
            boxes.setdefault("subs", []).append({
                "start": round(g[0]["s"] - t0, 3), "end": round(g_end - t0, 3), "w": round(width), "x": tpl.x,
                "h": size + 2 * tpl.outline, "y": y, "words": [x.get("i") for x in g]})
    if title_layout:
        text, size, _ = title_layout
        fs = "" if size == tb.size else "\\fs%d" % size
        n_lines = text.count("\\N") + 1
        # en bandeau, le titre est centré verticalement dans le bandeau ; sinon le haut du texte est à margin_v
        top = (band - n_lines * size) // 2 if band else tb.margin_v
        cx = out_w // 2 if tb.x is None else tb.x
        events.append(f"Dialogue: 2,{ass_time(0)},{ass_time(dur)},Title,title,0,0,0,,{{\\an8\\pos({cx},{top}){fs}}}{text}")
        if boxes is not None:
            w = max(text_width(line, tb.font, size) for line in text.split("\\N"))
            p = tb.box_padding
            boxes["title"] = {"box": [round(cx - w / 2 - p), top - p, round(cx + w / 2 + p), top + n_lines * size + p],
                              "band": band}
    band_styles = []
    # band_ids : indice de chaque bande dans le montage (des bandes entièrement coupées ne sont pas rendues)
    ids = band_ids if band_ids is not None else list(range(len(bands)))
    for i, b, req in zip(ids, place_bands(list(bands), out_w, out_h), bands):
        style, evs = _band_lines(b, i, t0, out_w, boxes, req.y)
        band_styles.append(style)
        events.extend(evs)
    return "\n".join([
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {out_w}", f"PlayResY: {out_h}", "WrapStyle: 2", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
        "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
        "MarginL, MarginR, MarginV, Encoding",
        f"Style: Sub,{tpl.font},{tpl.size},{ass_color(tpl.color)},{ass_color(tpl.color)},&H00000000,&H80000000,"
        f"{-1 if tpl.bold else 0},0,0,0,100,100,{tpl.spacing:g},0,1,{tpl.outline},{0 if tpl.shadow_blur else tpl.shadow},5,"
        f"{tpl.margin_x},{tpl.margin_x},0,1",
        f"Style: Title,{tb.font},{tb.size},{ass_color(tb.text_color)},{ass_color(tb.text_color)},"
        f"{ass_color(tb.box_color, box_alpha)},{ass_color(tb.box_color, box_alpha)},"
        f"0,0,0,0,100,100,0,0,3,{tb.box_padding},0,8,{tb.margin_x},{tb.margin_x},{tb.margin_v},1",
        *band_styles,
        "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
        *events, ""])


def phrases(words: list[Word], t0: float, tpl: TemplateConfig, hook_keyword: str | None,
            first_cut: float | None) -> list[dict]:
    """Découpage affiché par `build_ass` (accroche puis groupes de sous-titres), pour l'éditeur : indices des mots
    dans la transcription (`i` des mots effectifs) et bornes en temps source."""
    hook = plan_hook(words, t0, tpl, hook_keyword, first_cut)
    n = hook.n if hook else 0
    out = []
    # bornes en temps source (`s0`, `e0` : mots recalés après des passages coupés)
    src = lambda w, k: w.get(f"{k}0", w[k])   # noqa: E731
    if n:
        out.append({"kind": "hook", "words": [w["i"] for w in words[:n]], "start": src(words[0], "s"),
                    "end": src(words[n - 1], "e")})
    for g in group_words(words[n:], tpl.words_per_group, tpl.max_chars) if tpl.subtitles else []:
        out.append({"kind": "subtitle", "words": [x["i"] for x in g], "start": src(g[0], "s"), "end": src(g[-1], "e")})
    return out
