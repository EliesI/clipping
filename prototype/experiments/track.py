"""Expérience : recadrage 9:16 qui SUIT les personnes (visage + repli sur le corps), au lieu d'un cadre fixe par plan.

Usage : python experiments/track.py <clip_id>
Sorties (experiments/) : <id>_tracked.mp4, <id>_debug.mp4 (détections + fenêtre de cadrage sur la source), <id>_tracks.json
"""
import json, subprocess, sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, "src")
import render as R  # noqa: E402  (bornes, plans, OCR, sous-titres : on réutilise le prototype)

OUT = Path("experiments")
CROP_WN = R.SRC_H * 9 / 16 / R.SRC_W   # largeur du cadre vertical, en fraction de la source
DEAD_ZONE = 0.035                       # le cadre ne bouge pas tant que la cible reste dans ±3.5 % de la largeur
SMOOTH_S = 0.35                         # lissage gaussien (s), sans retard car appliqué dans les deux sens


# ---------- détection ----------

def detect_all(frames):
    """Par image : corps (YOLO, GPU) et visages (YuNet), en coordonnées normalisées."""
    from ultralytics import YOLO
    yolo = YOLO("data/models/yolo11n.pt")
    det = cv2.FaceDetectorYN.create("data/models/yunet.onnx", "", (R.AW, R.AH), 0.75)
    out = []
    for k in range(0, len(frames), 32):
        batch = list(frames[k:k + 32])
        res = yolo.predict(batch, device=0, classes=[0], conf=0.4, imgsz=640, verbose=False)
        for f, r in zip(batch, res):
            persons = [[x0 / R.AW, y0 / R.AH, x1 / R.AW, y1 / R.AH] for x0, y0, x1, y1 in r.boxes.xyxy.cpu().numpy()]
            _, fc = det.detect(f)
            faces = [[(x + w / 2) / R.AW, (y + h / 2) / R.AH, w / R.AW]
                     for x, y, w, h, *rest in (fc if fc is not None else []) if rest[-1] > 0.75 and w > R.AW * 0.04]
            out.append({"persons": persons, "faces": faces})
    return out


def anchors(d):
    """Candidats à suivre dans une image : (x, y de la tête, taille, boîte). Visage si visible, sinon haut du corps."""
    cands, used = [], set()
    for p in d["persons"]:
        x0, y0, x1, y1 = p
        inside = [i for i, f in enumerate(d["faces"])
                  if x0 <= f[0] <= x1 and y0 <= f[1] <= y0 + 0.5 * (y1 - y0) and i not in used]
        if inside:
            i = max(inside, key=lambda i: d["faces"][i][2])
            used.add(i)
            f = d["faces"][i]
            cands.append((f[0], f[1], f[2], p, True))
        else:  # visage perdu (dos, tête levée, masque) : tête estimée à 12 % du haut du corps
            cands.append(((x0 + x1) / 2, y0 + 0.12 * (y1 - y0), 0.35 * (x1 - x0), p, False))
    for i, f in enumerate(d["faces"]):  # gros plans où YOLO ne voit pas de corps
        if i not in used:
            cands.append((f[0], f[1], f[2], [f[0] - f[2], f[1] - f[2], f[0] + f[2], f[1] + 3 * f[2]], True))
    return cands


def iou(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    return inter / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter + 1e-9)


def track_shot(dets, a, b, max_lost=12):
    """Associe les candidats d'image en image (IoU des boîtes) -> pistes {frame: (x, y, taille, boîte)}."""
    tracks = []  # {"pts": {i: cand}, "last": i}
    for i in range(a, b):
        cands = anchors(dets[i])
        live = [t for t in tracks if i - t["last"] <= max_lost]
        pairs = sorted(((iou(t["pts"][t["last"]][3], c[3]), ti, ci) for ti, t in enumerate(live)
                        for ci, c in enumerate(cands)), reverse=True)
        took_t, took_c = set(), set()
        for score, ti, ci in pairs:
            if score < 0.2 or ti in took_t or ci in took_c:
                continue
            live[ti]["pts"][i] = cands[ci]
            live[ti]["last"] = i
            took_t.add(ti); took_c.add(ci)
        for ci, c in enumerate(cands):
            if ci not in took_c:
                tracks.append({"pts": {i: c}, "last": i})
    return tracks


# ---------- trajectoire de caméra ----------

def camera_path(track, a, b, key=0):
    """Trajectoire lissée d'une coordonnée (0 = x, 1 = y) : trous comblés, zone morte, lissage sans retard."""
    n = b - a
    raw = np.full(n, np.nan)
    for i, c in track["pts"].items():
        raw[i - a] = c[key]
    known = np.flatnonzero(~np.isnan(raw))
    raw = np.interp(np.arange(n), known, raw[known])  # interpole dans les trous, tient la valeur aux bords
    raw = np.array([np.median(raw[max(0, k - 2):k + 3]) for k in range(n)])  # retire les détections aberrantes
    cam = np.empty(n)
    cam[0] = raw[0]
    for k in range(1, n):  # zone morte : on ne rattrape que l'excédent
        delta = raw[k] - cam[k - 1]
        cam[k] = cam[k - 1] + np.sign(delta) * max(0.0, abs(delta) - DEAD_ZONE)
    sigma = SMOOTH_S * R.FPS
    kx = np.arange(-int(3 * sigma), int(3 * sigma) + 1)
    kern = np.exp(-kx ** 2 / (2 * sigma ** 2)); kern /= kern.sum()
    padded = np.pad(cam, len(kx) // 2, mode="edge")
    return np.convolve(padded, kern, mode="valid")[:n]


def plan(frames, dets, shots):
    from rapidocr_onnxruntime import RapidOCR
    ocr = RapidOCR()
    shots_plan = []
    for a, b in shots:
        n = b - a
        tracks = [t for t in track_shot(dets, a, b) if len(t["pts"]) >= 0.3 * n]
        weight = lambda t: sum(c[2] for c in t["pts"].values())  # présence × taille : écarte les figurants
        tracks.sort(key=weight, reverse=True)
        # une "personne" = visage vu sur >= 30 % de sa piste ; un corps sans tête (mains, pieds, figurant
        # de dos) ne sert que de relais quand le visage est perdu, ou de secours centré sur l'action
        people = [t for t in tracks if sum(c[4] for c in t["pts"].values()) >= 0.3 * len(t["pts"])]
        tracks = people or tracks[:1]
        if tracks and len(tracks) > 1 and weight(tracks[1]) < 0.35 * weight(tracks[0]):
            tracks = tracks[:1]
        tracks = tracks[:2]
        zoom = np.full(n, R.SRC_H)
        for lo, hi, top in R.text_runs(ocr, frames, a, b):  # texte incrusté : zoom au-dessus, comme le prototype
            zoom[lo - a:hi - a] = int(min(R.ZOOM_H, (top - 0.05) * R.SRC_H)) // 2 * 2
        if not tracks:
            shots_plan.append({"a": a, "b": b, "layout": ["S0"] * n, "x": [0.5] * n, "zoom": zoom.tolist()})
            continue
        order = np.argsort([np.mean([c[0] for c in t["pts"].values()]) for t in tracks])  # gauche -> haut
        tracks = [tracks[k] for k in order]
        xs = [camera_path(t, a, b) for t in tracks]
        layout = choose_layout(tracks, xs, a, b) if len(tracks) == 2 else ["S0"] * n
        x = np.array([xs[0][k] if L == "S0" else xs[-1][k] if L == "S1" else (xs[0][k] + xs[-1][k]) / 2
                      for k, L in enumerate(layout)])
        p = {"a": a, "b": b, "layout": layout, "x": x.tolist(), "zoom": zoom.tolist()}
        if "STACK" in layout:
            p["sx"] = [v.tolist() for v in xs]
            p["sy"] = [camera_path(t, a, b, key=1).tolist() for t in tracks]
            p["size"] = [float(np.median([c[2] for c in t["pts"].values()])) for t in tracks]
        shots_plan.append(p)
    return shots_plan


MIN_RUN_S = 0.8     # durée minimale d'un cadrage avant de pouvoir en changer
DOMINANCE = 2.5     # surface d'une personne / l'autre au-delà de laquelle on ne montre qu'elle
DOMINANCE_EXIT = 1.6


def choose_layout(tracks, xs, a, b):
    """Cadrage image par image pour deux personnes :
    S0 / S1 = une seule (l'autre est perdue, ou l'une domine l'image), DUO = les deux dans un cadre, STACK = écran partagé."""
    n = b - a
    seen = np.array([[a + k in t["pts"] for k in range(n)] for t in tracks])
    # présente = détectée dans les ±6 images (ignore les ratés isolés du détecteur)
    present = np.array([np.convolve(s, np.ones(13), mode="same") > 0 for s in seen])
    areas = []
    for t in tracks:
        raw = np.full(n, np.nan)
        for i, c in t["pts"].items():
            x0, y0, x1, y1 = c[3]
            raw[i - a] = (x1 - x0) * (y1 - y0)
        known = np.flatnonzero(~np.isnan(raw))
        areas.append(np.interp(np.arange(n), known, raw[known]))
    size = max(np.median([c[2] for c in t["pts"].values()]) for t in tracks)
    # rapport de surface lissé sur 1.5 s (une traction fait varier la taille du corps à chaque répétition)
    log_r = np.log(np.maximum(areas[0], 1e-6) / np.maximum(areas[1], 1e-6))
    half = int(0.75 * R.FPS)
    log_r = np.array([np.median(log_r[max(0, k - half):k + half + 1]) for k in range(n)])
    labels, dom = [], None
    for k in range(n):
        p0, p1 = present[0][k], present[1][k]
        # hystérésis : on entre en dominance à 2.5x, on n'en sort que sous 1.6x
        if dom is None and abs(log_r[k]) >= np.log(DOMINANCE):
            dom = "S0" if log_r[k] > 0 else "S1"
        elif dom is not None and abs(log_r[k]) < np.log(DOMINANCE_EXIT):
            dom = None
        if p0 and p1:
            if dom:
                labels.append(dom)
            elif abs(xs[0][k] - xs[1][k]) + size > 0.9 * CROP_WN:
                labels.append("STACK")
            else:
                labels.append("DUO")
        elif p0 or p1:
            labels.append("S0" if p0 else "S1")
        else:
            labels.append(labels[-1] if labels else ("S0" if areas[0][0] >= areas[1][0] else "S1"))
    # hystérésis : un cadrage trop court est absorbé par le précédent (ou le suivant en début de plan)
    min_run = int(MIN_RUN_S * R.FPS)
    changed = True
    while changed:
        changed = False
        runs, start = [], 0
        for k in range(1, n + 1):
            if k == n or labels[k] != labels[start]:
                runs.append((start, k))
                start = k
        if len(runs) == 1:
            break
        for r, (lo, hi) in enumerate(runs):
            if hi - lo < min_run:
                fill = labels[runs[r - 1][0]] if r > 0 else labels[runs[r + 1][0]]
                labels[lo:hi] = [fill] * (hi - lo)
                changed = True
                break
    return labels


# ---------- rendu image par image ----------

def crop_single(frame, cx, ch):
    ch = int(ch)
    cw = int(round(ch * 9 / 16))
    x = int(min(max(cx * R.SRC_W - cw / 2, 0), R.SRC_W - cw))
    return cv2.resize(frame[:ch, x:x + cw], (R.OUT_W, R.OUT_H), interpolation=cv2.INTER_CUBIC), [(x, 0, cw, ch)]


def crop_stack(frame, xs, ys, sizes):
    ph_out, panels, rects = R.OUT_H // 2, [], []
    for cx, cy, fw in zip(xs, ys, sizes):
        pw = min(max(fw * R.SRC_W / 0.28, 540), 1200)
        ph = min(pw * ph_out / R.OUT_W, R.SRC_H)
        pw = ph * R.OUT_W / ph_out
        x = int(min(max(cx * R.SRC_W - pw / 2, 0), R.SRC_W - pw))
        y = int(min(max(cy * R.SRC_H - 0.4 * ph, 0), R.SRC_H - ph))
        panels.append(cv2.resize(frame[y:y + int(ph), x:x + int(pw)], (R.OUT_W, ph_out), interpolation=cv2.INTER_CUBIC))
        rects.append((x, y, int(pw), int(ph)))
    return np.vstack(panels), rects


def main(clip_id):
    clip = next(c for c in json.load(open("src/clips.json")) if c["id"] == clip_id)
    s, e, words = R.refine_bounds(R.load_words(), clip["start"], clip["end"])
    dur = e - s
    frames = R.read_frames(s, e)
    shots = R.detect_shots(frames)
    dets = detect_all(frames)
    sp = plan(frames, dets, shots)
    def runs(p):  # [(début s, fin s, cadrage)] pour lire le plan d'un coup d'œil
        out, lo = [], 0
        for k in range(1, len(p["layout"]) + 1):
            if k == len(p["layout"]) or p["layout"][k] != p["layout"][lo]:
                out.append((round((p["a"] + lo) / R.FPS, 2), round((p["a"] + k) / R.FPS, 2), p["layout"][lo]))
                lo = k
        return out

    seams = [(lo, hi) for p in sp for lo, hi, L in runs(p) if L == "STACK"]
    ass = OUT / f"{clip_id}.ass"
    ass.write_text(R.build_ass(words, s, dur, clip["title"], seams, clip.get("fixes", ())))

    dec = subprocess.Popen(["ffmpeg", "-v", "error", "-ss", f"{s:.3f}", "-to", f"{e:.3f}", "-i", R.SRC,
                            "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], stdout=subprocess.PIPE)
    enc = subprocess.Popen(["ffmpeg", "-v", "error", "-y",
                            "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{R.OUT_W}x{R.OUT_H}", "-r", R.FPS_STR, "-i", "-",
                            "-ss", f"{s:.3f}", "-to", f"{e:.3f}", "-i", R.SRC,
                            "-filter_complex", f"[0:v]ass={ass}[v];[1:a]loudnorm=I=-14:TP=-1.5:LRA=11,"
                            f"afade=t=in:d=0.05,afade=t=out:st={dur - 0.15:.2f}:d=0.15,aresample=48000[a]",
                            "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "slow", "-crf", "18",
                            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
                            str(OUT / f"{clip_id}_tracked.mp4")], stdin=subprocess.PIPE)
    dbg = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", "960x540",
                            "-r", R.FPS_STR, "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "26",
                            "-pix_fmt", "yuv420p", str(OUT / f"{clip_id}_debug.mp4")], stdin=subprocess.PIPE)
    size = R.SRC_W * R.SRC_H * 3
    i, shot_i = 0, 0
    while True:
        buf = dec.stdout.read(size)
        if len(buf) < size:
            break
        frame = np.frombuffer(buf, np.uint8).reshape(R.SRC_H, R.SRC_W, 3)
        while shot_i + 1 < len(sp) and i >= sp[shot_i]["b"]:
            shot_i += 1
        p = sp[shot_i]
        k = min(i, p["b"] - 1) - p["a"]
        L = p["layout"][k]
        if L == "STACK":
            out, rects = crop_stack(frame, [x[k] for x in p["sx"]], [y[k] for y in p["sy"]], p["size"])
            for j, (_, y, _, h) in enumerate(rects):  # panneau bloqué contre le bord haut/bas de la source ?
                p.setdefault("clamped", [0, 0])[j] += int(y <= 0 or y + h >= R.SRC_H - 1)
        else:
            out, rects = crop_single(frame, p["x"][k], p["zoom"][k])
        enc.stdin.write(out.tobytes())

        vis = cv2.resize(frame, (960, 540))
        d = dets[min(i, len(dets) - 1)]
        for x0, y0, x1, y1 in d["persons"]:
            cv2.rectangle(vis, (int(x0 * 960), int(y0 * 540)), (int(x1 * 960), int(y1 * 540)), (255, 160, 0), 1)
        for fx, fy, fw in d["faces"]:
            cv2.circle(vis, (int(fx * 960), int(fy * 540)), int(fw * 480), (0, 220, 255), 2)
        for (x, y, w, h) in rects:
            cv2.rectangle(vis, (x // 2, y // 2), ((x + w) // 2, (y + h) // 2), (0, 255, 0), 3)
        cv2.putText(vis, f"{i / R.FPS:5.2f}s {L}", (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 255), 2)
        dbg.stdin.write(vis.tobytes())
        i += 1
    for proc in (enc, dbg):
        proc.stdin.close()
        proc.wait()
    dec.wait()
    report = []
    for p in sp:
        r = {"runs": runs(p)}
        if "sy" in p:  # diagnostic : les deux panneaux montent/descendent-ils ensemble ?
            v0, v1 = np.diff(p["sy"][0]), np.diff(p["sy"][1])
            r["y_velocity_corr"] = round(float(np.corrcoef(v0, v1)[0, 1]), 2) if v0.std() and v1.std() else None
            n_stack = p["layout"].count("STACK")
            r["stack_frames_clamped"] = [f"{c}/{n_stack}" for c in p.get("clamped", [0, 0])]
        report.append(r)
    json.dump({"start": s, "end": e, "shots": report}, open(OUT / f"{clip_id}_tracks.json", "w"), indent=1)
    print(json.dumps({"id": clip_id, "frames": i, "analysed": len(frames), "shots": len(sp)}))


if __name__ == "__main__":
    main(sys.argv[1])
