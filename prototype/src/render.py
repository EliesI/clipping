"""Rend les clips de src/clips.json en 9:16 sous-titrés -> output/<id>.mp4

Pipeline par clip : bornes calées sur les mots -> détection des plans ->
visage par plan (recadrage) ou pas de visage (image entière sur fond flou)
-> sous-titres ASS mot par mot -> encodage.
"""
import json, re, subprocess, sys
from pathlib import Path

import cv2
import numpy as np

SRC = "data/source.mp4"


def probe_video():
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries",
                          "stream=width,height,r_frame_rate", "-of", "csv=p=0", SRC],
                         capture_output=True, text=True, check=True).stdout.strip().split(",")
    num, den = map(int, out[2].split("/"))
    return int(out[0]), int(out[1]), num / den, out[2]


SRC_W, SRC_H, FPS, FPS_STR = probe_video()
OUT_W, OUT_H = 1080, 1920
AW, AH = 640, 360  # résolution d'analyse
SUB_Y = 1380
FIXES = [(r"\bCloud\b", "Claude"), (r"\bClaudeCode\b", "Claude Code"),
         (r"\bWhisperflow\b", "Wispr Flow"), (r"\bmonstreux\b", "monstrueux"),
         (r"\bIronman\b", "Iron Man"), (r"\bprompte\b", "prompt"),
         (r"\bSarah\b", "Sara"), (r"\b(Toby|Toki|Kogi)\b", "Togi")]


def load_words():
    """Mots Whisper, en recollant les morceaux sans espace initial (l' + IA, pose + -moi)."""
    t = json.load(open("data/transcript.json"))
    out = []
    for w in (w for s in t["segments"] for w in s["words"]):
        if out and not w["w"].startswith(" ") and w["s"] - out[-1]["e"] < 0.3:
            out[-1] = dict(out[-1], w=out[-1]["w"] + w["w"], e=w["e"])
        else:
            out.append(dict(w))
    return out


def quietest(lo, hi):
    """Instant le plus silencieux (fenêtre de 40 ms) entre lo et hi, aligné sur une image."""
    pcm = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{lo:.3f}", "-to", f"{hi + 0.04:.3f}", "-i", SRC,
                          "-ac", "1", "-ar", "16000", "-f", "s16le", "-"], capture_output=True, check=True).stdout
    a = np.frombuffer(pcm, np.int16).astype(np.float32)
    best, best_t = None, lo
    for k in range(int((hi - lo) * FPS) + 1):  # candidats = instants d'image
        t = round((lo + k / FPS) * FPS) / FPS
        c = int((t - lo) * 16000)
        seg = a[max(0, c - 320):c + 320]
        if len(seg) and (best is None or np.mean(seg ** 2) < best):
            best, best_t = np.mean(seg ** 2), t
    return best_t


def refine_bounds(words, start, end):
    """Coupe dans le creux audio le plus profond entre le mot voisin et le premier/dernier mot."""
    i0 = min(range(len(words)), key=lambda i: abs(words[i]["s"] - start))
    i1 = min(range(len(words)), key=lambda i: abs(words[i]["e"] - end))
    lo = words[i0]["s"] - 0.3
    if i0 > 0:
        lo = max(lo, words[i0 - 1]["e"] - 0.05)
    hi = words[i1]["e"] + 0.4
    if i1 + 1 < len(words):
        hi = min(hi, words[i1 + 1]["s"] + 0.05)
    s = quietest(lo, words[i0]["s"] + 0.02)
    e = quietest(words[i1]["e"] - 0.05, hi)
    return s, e, words[i0:i1 + 1]


def read_frames(s, e):
    cmd = ["ffmpeg", "-v", "error", "-ss", f"{s:.3f}", "-to", f"{e:.3f}", "-i", SRC,
           "-vf", f"scale={AW}:{AH}", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, AH, AW, 3)


def detect_shots(frames, thresh=0.55, min_len=6):
    hists = []
    for f in frames:
        hsv = cv2.cvtColor(f, cv2.COLOR_BGR2HSV)
        h = cv2.calcHist([hsv], [0, 1], None, [32, 32], [0, 180, 0, 256])
        hists.append(cv2.normalize(h, h).flatten())
    # 2e signal : saut brutal de pixels, isolé par rapport au voisinage (un panoramique
    # donne des différences élevées mais continues) — attrape les coupes entre plans de même couleur
    small = [cv2.resize(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY), (64, 36)).astype(np.float32) for f in frames]
    diff = np.array([0.0] + [float(np.mean(np.abs(small[i] - small[i - 1]))) for i in range(1, len(small))])
    cuts = [0]
    for i in range(1, len(frames)):
        neigh = np.median(np.r_[diff[max(1, i - 6):i], diff[i + 1:i + 7]])
        is_cut = (cv2.compareHist(hists[i - 1], hists[i], cv2.HISTCMP_CORREL) < thresh
                  or (diff[i] > 18 and diff[i] > 3 * neigh))
        if is_cut and i - cuts[-1] >= min_len:
            cuts.append(i)
    if len(frames) - cuts[-1] < min_len and len(cuts) > 1:
        cuts.pop()  # plan final trop court : fusion avec le précédent
    return list(zip(cuts, cuts[1:] + [len(frames)]))


def find_faces(det, frame):
    """Visages principaux (cx, cy, w normalisés), du plus grand au plus petit ; ignore figurants et incrustations."""
    det.setInputSize((AW, AH))
    _, faces = det.detect(frame)
    if faces is None:
        return []
    faces = sorted((f for f in faces if f[14] > 0.75 and f[2] > AW * 0.06), key=lambda f: -f[2])
    if not faces:
        return []
    main_w = faces[0][2]
    return [((x + w / 2) / AW, (y + h / 2) / AH, w / AW) for x, y, w, h in (f[:4] for f in faces[:2])
            if w >= 0.5 * main_w]


TEXT_BAND = 0.62   # les textes incrustés du monteur vivent sous cette hauteur
ZOOM_H = 800       # hauteur source max du recadrage zoomé, qui passe au-dessus de ces textes
OCR_STEP = 5


def text_runs(ocr, frames, a, b):
    """Intervalles [a, b) du plan où un texte incrusté occupe le bas de l'image."""
    y0 = int(AH * TEXT_BAND)
    hits = []
    for i in range(a, b, OCR_STEP):
        res, _ = ocr(frames[i, y0:], use_cls=False)
        tops = [y0 + min(pt[1] for pt in r[0]) for r in (res or [])
                if r[2] > 0.85 and len(re.sub(r"\W", "", r[1])) >= 4]
        if tops:
            hits.append((i, min(tops) / AH))
    runs = []
    for i, top in hits:  # élargit d'un pas de chaque côté et fusionne les trous courts
        lo, hi = max(a, i - OCR_STEP), min(b, i + OCR_STEP + 1)
        if runs and lo - runs[-1][1] <= 2 * OCR_STEP:
            runs[-1][1] = hi
            runs[-1][2] = min(runs[-1][2], top)
        else:
            runs.append([lo, hi, top])
    # colle aux bords du plan pour éviter des segments dézoomés de quelques images
    for r in runs:
        if r[0] - a < 8: r[0] = a
        if b - r[1] < 8: r[1] = b
    return runs


def content_box(frames, a, b):
    """Boîte englobant la zone utile d'un plan sans visage (ex. capture d'écran sur fond noir)."""
    g = np.max([cv2.cvtColor(frames[i], cv2.COLOR_BGR2GRAY) for i in range(a, b, 5)], axis=0)
    ys, xs = np.nonzero(g > 90)
    if len(xs) == 0:
        return None
    x0, x1, y0, y1 = np.percentile(xs, 2), np.percentile(xs, 98), np.percentile(ys, 2), np.percentile(ys, 98)
    pad = 0.04 * AW
    x0, x1 = max(0, x0 - pad) / AW, min(AW, x1 + pad) / AW
    y0, y1 = max(0, y0 - pad) / AH, min(AH, y1 + pad) / AH
    if (x1 - x0) * (y1 - y0) > 0.7:
        return None  # contenu plein cadre : rien à resserrer
    w = max(x1 - x0, 0.4)  # pas plus de 2.5x d'agrandissement
    cx = (x0 + x1) / 2
    x0 = min(max(cx - w / 2, 0), 1 - w)
    return [round(x0, 4), round(y0, 4), round(w, 4), round(y1 - y0, 4)]


def plan_shots(frames, shots):
    from rapidocr_onnxruntime import RapidOCR
    det = cv2.FaceDetectorYN.create("data/models/yunet.onnx", "", (AW, AH), 0.75)
    ocr = RapidOCR()
    plan = []
    crop_wn = SRC_H * 9 / 16 / SRC_W  # largeur du cadre vertical, en fraction de la source
    for a, b in shots:
        idx = range(a, b, 2)
        seen = [f for f in (find_faces(det, frames[i]) for i in idx) if f]
        if len(seen) < 0.6 * len(idx):
            box = content_box(frames, a, b)
            if box:  # capture d'écran sur fond sombre : on montre la zone utile en entier
                plan.append({"a": a, "b": b, "mode": "fit", "box": box})
            else:    # scène filmée sans visage : l'action est en général au centre
                plan.append({"a": a, "b": b, "mode": "face", "cx": 0.5, "spread": 0.0, "zoom": False})
            continue
        duos = [sorted(f, key=lambda v: v[0]) for f in seen if len(f) == 2]
        if len(duos) >= 0.5 * len(seen):
            left = [min(d[0][0] - d[0][2] / 2, d[1][0] - d[1][2] / 2) for d in duos]
            right = [max(d[0][0] + d[0][2] / 2, d[1][0] + d[1][2] / 2) for d in duos]
            if np.median(right) - np.median(left) <= 0.9 * crop_wn:
                # les deux tiennent dans un seul cadre vertical : on centre entre eux
                plan.append({"a": a, "b": b, "mode": "face", "zoom": False,
                             "cx": float((np.median(left) + np.median(right)) / 2), "spread": 0.0})
            else:
                # trop éloignés : écran partagé, personne de gauche en haut
                plan.append({"a": a, "b": b, "mode": "stack",
                             "people": [[float(np.median([d[k][0] for d in duos])),
                                         float(np.median([d[k][1] for d in duos])),
                                         float(np.median([d[k][2] for d in duos]))] for k in (0, 1)]})
            continue
        xs = [f[0][0] for f in seen]
        base = {"mode": "face", "cx": float(np.median(xs)), "spread": float(np.ptp(xs))}
        cur = a
        for lo, hi, top in text_runs(ocr, frames, a, b):
            if lo > cur:
                plan.append({"a": cur, "b": lo, **base, "zoom": False})
            # s'arrête au-dessus du texte (marge pour un éventuel cadre autour, ex. barre de chat)
            zh = int(min(ZOOM_H, (top - 0.05) * SRC_H)) // 2 * 2
            plan.append({"a": lo, "b": hi, **base, "zoom": zh})
            cur = hi
        if cur < b:
            plan.append({"a": cur, "b": b, **base, "zoom": False})
    return plan


def shot_filter(p, i):
    if p["mode"] == "face":
        ch = p["zoom"] or SRC_H
        cw = round(ch * 9 / 16 / 2) * 2
        x = int(min(max(p["cx"] * SRC_W - cw / 2, 0), SRC_W - cw))
        return f"crop={cw}:{ch}:{x}:0,scale={OUT_W}:{OUT_H}:flags=lanczos,setsar=1"
    if p["mode"] == "stack":
        ph_out = OUT_H // 2
        crops = []
        for cx, cy, fw in p["people"]:
            pw = min(max(fw * SRC_W / 0.28, 540), 1200)  # visage ≈ 28 % de la largeur du panneau
            ph = min(pw * ph_out / OUT_W, SRC_H)
            pw = ph * OUT_W / ph_out
            x = min(max(cx * SRC_W - pw / 2, 0), SRC_W - pw)
            y = min(max(cy * SRC_H - 0.4 * ph, 0), SRC_H - ph)  # visage dans le tiers haut du panneau
            crops.append(f"crop={int(pw)}:{int(ph)}:{int(x)}:{int(y)},scale={OUT_W}:{ph_out}:flags=lanczos,setsar=1")
        return (f"split[t{i}][u{i}];[t{i}]{crops[0]}[top{i}];[u{i}]{crops[1]}[bot{i}];"
                f"[top{i}][bot{i}]vstack,setsar=1")
    fg = f"scale={OUT_W}:-2:flags=lanczos"
    if p["box"]:
        x0, y0, w, h = p["box"]
        # zone utile agrandie à la largeur de sortie, hauteur plafonnée à 60 % de l'écran
        fg = (f"crop={int(w * SRC_W)}:{int(h * SRC_H)}:{int(x0 * SRC_W)}:{int(y0 * SRC_H)},"
              f"scale={OUT_W}:{int(OUT_H * 0.6)}:force_original_aspect_ratio=decrease:flags=lanczos")
    return (f"split[p{i}][q{i}];[p{i}]scale={OUT_W}:{OUT_H}:force_original_aspect_ratio=increase,"
            f"crop={OUT_W}:{OUT_H},gblur=sigma=40,eq=brightness=-0.15[bg{i}];"
            f"[q{i}]{fg}[fg{i}];[bg{i}][fg{i}]overlay=(W-w)/2:(H-h)/2-80,setsar=1")


def clean(word, extra=()):
    w = word.strip()
    for pat, rep in [*FIXES, *extra]:
        w = re.sub(pat, rep, w)
    return re.sub(r"[«»\"“”,.…;:]", "", w).upper().strip()


def ass_time(t):
    t = max(t, 0)
    return f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"


def build_ass(words, t0, dur, title, seam_spans=(), fixes=()):
    """seam_spans : intervalles (s) en écran partagé, où les sous-titres passent sur la jonction."""
    words = [dict(w, t=clean(w["w"], fixes)) for w in words]
    words = [w for w in words if w["t"]]
    groups, cur = [], []
    for w in words:
        if cur and (len(cur) == 3 or sum(len(x["t"]) + 1 for x in cur) + len(w["t"]) > 18
                    or w["s"] - cur[-1]["e"] > 0.35 or re.search(r"[.?!,]$", cur[-1]["w"].strip())):
            groups.append(cur)
            cur = []
        cur.append(w)
    if cur:
        groups.append(cur)

    hl = r"{\c&H0000D4FF&\fscx108\fscy108}"
    ev = []
    for gi, g in enumerate(groups):
        g_end = g[-1]["e"] + 0.2
        if gi + 1 < len(groups):
            g_end = min(g_end + 0.3, groups[gi + 1][0]["s"])
        for i, w in enumerate(g):
            s = w["s"] if i else g[0]["s"]
            e = g[i + 1]["s"] if i + 1 < len(g) else g_end
            n_chars = sum(len(x["t"]) + 1 for x in g)
            fs = r"{\fs%d}" % min(80, int(80 * 18 / n_chars)) if n_chars > 18 else ""  # tient dans la largeur
            txt = fs + " ".join((hl + x["t"] + r"{\r}" + fs) if j == i else x["t"] for j, x in enumerate(g))
            y = OUT_H // 2 if any(a <= s - t0 < b for a, b in seam_spans) else SUB_Y
            ev.append(f"Dialogue: 1,{ass_time(s - t0)},{ass_time(e - t0)},Sub,,0,0,0,,{{\\pos(540,{y})}}{txt}")
    title_txt = title.upper().replace("\n", r"\N")
    ev.append(f"Dialogue: 2,{ass_time(0)},{ass_time(dur)},Title,,0,0,0,,{title_txt}")
    return f"""[Script Info]
ScriptType: v4.00+
PlayResX: {OUT_W}
PlayResY: {OUT_H}
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Sub,Montserrat Black,80,&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,7,4,5,60,60,0,1
Style: Title,Montserrat ExtraBold,50,&H00000000,&H00000000,&H00FFFFFF,&H00FFFFFF,0,0,0,0,100,100,0,0,3,16,0,8,80,80,70,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
""" + "\n".join(ev) + "\n"


def render(clip, all_words):
    s, e, words = refine_bounds(all_words, clip["start"], clip["end"])
    dur = e - s
    frames = read_frames(s, e)
    plan = plan_shots(frames, detect_shots(frames))
    out = Path("output")
    (out / "tmp").mkdir(parents=True, exist_ok=True)
    ass = out / "tmp" / f"{clip['id']}.ass"
    seams = [(p["a"] / FPS, p["b"] / FPS) for p in plan if p["mode"] == "stack"]
    ass.write_text(build_ass(words, s, dur, clip["title"], seams, clip.get("fixes", ())))

    n = len(plan)
    fc = [f"[0:v]split={n}" + "".join(f"[s{i}]" for i in range(n)) if n > 1 else "[0:v]null[s0]"]
    for i, p in enumerate(plan):
        fc.append(f"[s{i}]trim=start_frame={p['a']}:end_frame={p['b']},setpts=PTS-STARTPTS,{shot_filter(p, i)}[v{i}]")
    fc.append("".join(f"[v{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=0,setsar=1,ass={ass}[vout]")
    fc.append(f"[0:a]loudnorm=I=-14:TP=-1.5:LRA=11,afade=t=in:d=0.05,afade=t=out:st={dur - 0.15:.2f}:d=0.15,aresample=48000[aout]")
    dst = out / f"{clip['id']}.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{s:.3f}", "-to", f"{e:.3f}", "-i", SRC,
                    "-filter_complex", ";".join(fc), "-map", "[vout]", "-map", "[aout]",
                    "-c:v", "libx264", "-preset", "slow", "-crf", "18", "-pix_fmt", "yuv420p", "-r", FPS_STR,
                    "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(dst)], check=True)
    info = {"id": clip["id"], "start": s, "end": e, "dur": round(dur, 2),
            "shots": [{k: (round(v, 3) if isinstance(v, float) else v) for k, v in p.items()} for p in plan],
            "text": " ".join(w["w"].strip() for w in words)}
    print(json.dumps(info, ensure_ascii=False))
    return info


if __name__ == "__main__":
    clips = json.load(open("src/clips.json"))
    only = sys.argv[1:]
    words = load_words()
    report = [render(c, words) for c in clips if not only or c["id"] in only]
    json.dump(report, open("output/tmp/report.json", "w"), ensure_ascii=False, indent=1)
