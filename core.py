#!/usr/bin/env python3
"""
clipper.py - Clipping automatico locale (stile Opus Clip), zero servizi esterni.

Dipendenze: ffmpeg (nel PATH), pip install opencv-python numpy

Uso:
  python clipper.py video.mp4 --format 9:16 --clips 8 --min 20 --max 60
"""
import json
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
import re
import subprocess
import sys
import wave
from pathlib import Path

import cv2
import numpy as np

def _resolve_ffmpeg():
    try:
        import imageio_ffmpeg
        p = imageio_ffmpeg.get_ffmpeg_exe()
        if p and Path(p).exists():
            return p
    except Exception:
        pass
    bases = [Path(getattr(sys, "_MEIPASS", Path(__file__).parent)), Path(sys.executable).parent, Path(__file__).parent]
    for b in bases:
        for name in ("ffmpeg.exe", "ffmpeg"):
            c = b / name
            if c.exists():
                return str(c)
        c = b / "binaries" / "ffmpeg-win-x86_64-v7.1.exe"
        if c.exists():
            return str(c)
    return "ffmpeg"

FFMPEG = _resolve_ffmpeg()

FORMATS = {"9:16": (1080, 1920), "1:1": (1080, 1080), "4:5": (1080, 1350), "16:9": (1920, 1080)}
CASCADE = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
_CASCADE_LOCK = threading.Lock()
LOGO = Path(__file__).parent / "assets" / "logo.png"
WM_POS = {
    "br": "W-w-{m}:H-h-{m}", "bl": "{m}:H-h-{m}", "tr": "W-w-{m}:{m}", "tl": "{m}:{m}",
    "bc": "(W-w)/2:H-h-{m}", "tc": "(W-w)/2:{m}",
}


# ---------------------------------------------------------------- ingest
def run(cmd, **kw):
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kw)


def extract_audio(src: Path, wav: Path):
    if not wav.exists():
        run([FFMPEG, "-y", "-i", str(src), "-vn", "-ac", "1", "-ar", "16000", str(wav)])


def load_signals(wav: Path):
    """Segnali per secondo: energia, speech-likelihood, dinamica, silenzio."""
    with wave.open(str(wav)) as w:
        sr = w.getframerate()
        a = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
    nsec = len(a) // sr
    if nsec <= 0:
        z = np.zeros(1, dtype=np.float32)
        return {"energy": z, "speech": z, "dyn": z, "silence": z}
    a = a[: nsec * sr].reshape(nsec, sr)
    rms = np.sqrt((a ** 2).mean(axis=1)).astype(np.float32)
    # speech likelihood: rapporto energia banda voce (300-3400Hz)
    freqs = np.fft.rfftfreq(sr, 1 / sr)
    voice = (freqs >= 300) & (freqs <= 3400)
    win = np.hanning(sr).astype(np.float32)
    spec = np.abs(np.fft.rfft(a * win, axis=1))
    p = spec * spec
    tot = p.sum(axis=1) + 1e-9
    speech = (p[:, voice].sum(axis=1) / tot).astype(np.float32)
    # dinamica: variazione dentro il secondo (sotto-finestre da 200ms)
    sw = max(1, sr // 5)
    m = sr // sw
    if m > 1:
        sub = a[:, : m * sw].reshape(nsec, m, sw)
        srms = np.sqrt((sub ** 2).mean(axis=2))
        dyn = (srms.std(axis=1) / (srms.mean(axis=1) + 1e-6)).astype(np.float32)
    else:
        dyn = np.zeros(nsec, dtype=np.float32)
    silence = (rms < 0.015).astype(np.float32)

    def norm(x):
        x = x.astype(np.float32)
        lo, hi = float(x.min()), float(x.max())
        if hi - lo < 1e-9:
            return np.zeros_like(x)
        return (x - lo) / (hi - lo)

    return {"energy": norm(rms), "speech": norm(speech), "dyn": norm(dyn), "silence": silence, "rms_raw": rms}


def visual_bonus(src, start, dur, fps, w, h):
    """Bonus leggero 0..1 da volto/movimento, campionando pochi frame."""
    try:
        cap = cv2.VideoCapture(str(src))
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(start * fps))
        n = max(1, int(dur * fps))
        samples = min(4, n)
        step = max(1, n // samples)
        face_hits = 0
        motion = 0.0
        prev = None
        seen = 0
        scale = 320 / max(1, w)
        for k in range(samples):
            target = k * step
            # advance sequentially
            for _ in range(step if k else 0):
                ok, _fr = cap.read()
                if not ok:
                    cap.release()
                    return 0.0
            ok, fr = cap.read()
            if not ok:
                break
            g = cv2.cvtColor(cv2.resize(fr, (320, int(h * scale))), cv2.COLOR_BGR2GRAY)
            with _CASCADE_LOCK:
                faces = CASCADE.detectMultiScale(g, 1.15, 5, minSize=(20, 20))
            if len(faces):
                face_hits += 1
            if prev is not None:
                diff = cv2.absdiff(prev, g)
                motion += float(diff.mean()) / 255.0
            prev = g
            seen += 1
        cap.release()
        if seen == 0:
            return 0.0
        face_score = face_hits / seen
        motion_score = min(1.0, motion / max(1, seen - 1) * 6.0)
        return 0.65 * face_score + 0.35 * motion_score
    except Exception:
        return 0.0


# ---------------------------------------------------------------- tracking
def crop_size(w, h, tw, th):
    ar = tw / th
    if ar < w / h:
        cw, ch = int(h * ar), h
    else:
        cw, ch = w, int(w / ar)
    return cw - cw % 2, ch - ch % 2


def analyze(src, start, dur, fps, w, h):
    """Passo 1: posizione orizzontale del volto (campionata) + cambi scena."""
    cap = cv2.VideoCapture(str(src))
    cap.set(cv2.CAP_PROP_POS_FRAMES, int(start * fps))
    n = int(dur * fps)
    raw = np.full(n, np.nan)
    cuts = [0]
    prev_hist, prev_c = None, None
    scale = 320 / w
    step = max(1, round(fps / 6))
    count = n
    for i in range(n):
        ok, fr = cap.read()
        if not ok:
            count = i
            break
        g = cv2.cvtColor(cv2.resize(fr, (320, int(h * scale))), cv2.COLOR_BGR2GRAY)
        hist = cv2.calcHist([g], [0], None, [64], [0, 256])
        cv2.normalize(hist, hist)
        if prev_hist is not None and i - cuts[-1] > fps * 0.5 \
                and cv2.compareHist(prev_hist, hist, cv2.HISTCMP_CORREL) < 0.7:
            cuts.append(i)
            prev_c = None  # nuova scena: resetta il soggetto
        prev_hist = hist
        if i % step == 0:
            with _CASCADE_LOCK:
                faces = CASCADE.detectMultiScale(g, 1.15, 5, minSize=(20, 20))
            if len(faces):
                if prev_c is None:
                    f = max(faces, key=lambda f: f[2] * f[3])  # il più grande
                else:
                    f = min(faces, key=lambda f: abs((f[0] + f[2] / 2) / scale - prev_c))  # il più vicino
                prev_c = (f[0] + f[2] / 2) / scale
                raw[i] = prev_c
            else:
                # nessun volto: stima il soggetto dal "peso" dei contorni per colonna
                ed = cv2.Canny(g, 60, 140)
                prof = ed.sum(axis=0).astype(np.float32)
                tot = prof.sum()
                if tot > 0:
                    c = float((prof * np.arange(len(prof))).sum() / tot) / scale
                    if prev_c is None or abs(c - prev_c) < w * 0.3:
                        raw[i] = c
    cap.release()
    return raw[:count], cuts + [count]


def smooth_path(raw, fps, crop_w, frame_w):
    idx = np.where(~np.isnan(raw))[0]
    if len(idx) == 0:
        return np.full(len(raw), frame_w / 2)  # nessun volto: crop centrale
    p = np.interp(np.arange(len(raw)), idx, raw[idx])
    k = max(1, int(fps * 0.8))
    pad = np.pad(p, (k, k), mode="edge")
    p = np.convolve(pad, np.ones(2 * k + 1) / (2 * k + 1), mode="same")[k:-k]
    out = np.empty_like(p)
    cam, dz, vmax = p[0], crop_w * 0.08, crop_w * 0.6 / fps  # dead-zone + limite velocità
    for i, t in enumerate(p):
        d = t - cam
        if abs(d) > dz:
            cam += float(np.clip(d - np.sign(d) * dz, -vmax, vmax))
        out[i] = cam
    return np.clip(out, crop_w / 2, frame_w - crop_w / 2)


def build_path(raw, cuts, fps, crop_w, w):
    path = np.empty(len(raw))
    for a, b in zip(cuts[:-1], cuts[1:]):
        if b > a:
            path[a:b] = smooth_path(raw[a:b], fps, crop_w, w)
    return path


# ---------------------------------------------------------------- render
TAGS = {"9:16": "9x16", "1:1": "1x1", "4:5": "4x5", "16:9": "16x9"}


def out_size(w, h, fmt):
    """Dimensione di uscita nel formato scelto, senza ridurre la risoluzione originale."""
    tw0, th0 = FORMATS[fmt]
    ar = tw0 / th0
    if ar < w / h:
        ch, cw = h, int(round(h * ar))
    else:
        cw, ch = w, int(round(w / ar))
    return max(2, cw - cw % 2), max(2, ch - ch % 2)


def wm_overlay(tw, style="br"):
    """Filtro scala logo (RGBA) + espressione overlay. Ritorna (scale, overlay, extra_input)."""
    logo_w = max(48, int(round(tw * 0.18)))
    m = max(12, int(round(tw * 0.03)))
    pos = WM_POS.get(style, WM_POS["br"]).format(m=m)
    return f"format=rgba,scale={logo_w}:-1,setsar=1[wms];", f"overlay={pos}", ["-i", str(LOGO)]


OPUS_META = ["-metadata", "comment=Creato con Opus", "-metadata", "encoder=Opus", "-metadata", "artist=Opus"]
_HW_ENC = None


def get_video_encoder():
    global _HW_ENC
    if _HW_ENC is not None:
        return _HW_ENC
    try:
        out = subprocess.run([FFMPEG, "-hide_banner", "-encoders"], capture_output=True, text=True)
        txt = (out.stdout or "") + (out.stderr or "")
    except Exception:
        txt = ""
    # prefer nvenc > qsv > amf
    for name, args in [
        ("h264_nvenc", ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "18", "-pix_fmt", "yuv420p"]),
        ("h264_qsv",   ["-c:v", "h264_qsv", "-preset", "veryfast", "-global_quality", "18", "-pix_fmt", "yuv420p"]),
        ("h264_amf",   ["-c:v", "h264_amf", "-quality", "speed", "-rc", "cqp", "-qp_i", "18", "-qp_p", "18", "-pix_fmt", "yuv420p"]),
    ]:
        if name in txt:
            _HW_ENC = args
            return _HW_ENC
    _HW_ENC = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p"]
    return _HW_ENC


def render(src, clip, idx, fmt, fps, w, h, outdir: Path, crop=None, blur=False, tag=None, wm=None, title=None, base_name=None):
    tw, th = out_size(w, h, fmt)
    base = base_name or f"clip_{idx:02d}_{tag or TAGS.get(fmt, 'out')}"
    out_name = base + ".mp4"
    use_wm = bool(wm) and LOGO.exists()
    audio = ["-c:a", "aac", "-b:a", "160k"]
    meta = [*OPUS_META, "-metadata", f"title={(title or base)[:120]}"]
    enc = [*get_video_encoder(), *meta]
    dur = clip["end"] - clip["start"]
    wmpre, wmov, wmin = wm_overlay(tw, wm.get("pos", "br")) if use_wm else ("", "", [])

    if blur:  # formato originale riempito con sfondo sfocato (nessun tracking)
        fc = (f"[0:v]split=2[bg][fg];"
              f"[bg]scale={tw}:{th}:force_original_aspect_ratio=increase,crop={tw}:{th},boxblur=18:4[bgb];"
              f"[fg]scale={tw}:{th}:force_original_aspect_ratio=decrease:force_divisible_by=2[fgs];"
              f"[bgb][fgs]overlay=(W-w)/2:(H-h)/2[vv]")
        if use_wm:
            fc += f";[1:v]{wmpre}[vv][wms]{wmov}[v]"
            cmd = [FFMPEG, "-y", "-ss", str(clip["start"]), "-t", str(dur), "-i", str(src),
                   *wmin, "-filter_complex", fc, "-map", "[v]", "-map", "0:a?", *enc, *audio, "-shortest", out_name]
        else:
            cmd = [FFMPEG, "-y", "-ss", str(clip["start"]), "-t", str(dur), "-i", str(src),
                   "-filter_complex", fc, "-map", "[vv]", "-map", "0:a?", *enc, *audio, "-shortest", out_name]
        run(cmd, cwd=outdir)
        return out_name

    cw, ch = crop_size(w, h, tw, th)
    if crop:  # ritaglio fisso scelto dall'utente, nessun movimento
        cw, ch = int(cw * crop["s"]) // 2 * 2, int(ch * crop["s"]) // 2 * 2
        n = int(dur * fps)
        path = np.full(n, float(np.clip(crop["cx"] * w, cw / 2, w - cw / 2)))
        y0 = int(np.clip(crop["cy"] * h - ch / 2, 0, h - ch))
    else:
        raw, cuts = analyze(src, clip["start"], dur, fps, w, h)
        n = len(raw)
        path = build_path(raw, cuts, fps, cw, w)
        y0 = (h - ch) // 2
    if use_wm:
        fc = "[0:v]null[base];[2:v]" + wmpre + "[base][wms]" + wmov + "[v]"
        cmd = [FFMPEG, "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{tw}x{th}", "-r", str(fps), "-i", "-",
               "-ss", str(clip["start"]), "-t", str(n / fps), "-i", str(src.resolve()), *wmin,
               "-filter_complex", fc, "-map", "[v]", "-map", "1:a?", *enc, *audio, "-shortest", out_name]
    else:
        cmd = [FFMPEG, "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{tw}x{th}", "-r", str(fps), "-i", "-",
               "-ss", str(clip["start"]), "-t", str(n / fps), "-i", str(src.resolve()),
               "-map", "0:v", "-map", "1:a?", *enc, *audio, "-shortest", out_name]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd=outdir)
    cap = cv2.VideoCapture(str(src))
    cap.set(cv2.CAP_PROP_POS_FRAMES, int(clip["start"] * fps))
    for i in range(n):
        ok, fr = cap.read()
        if not ok:
            break
        x = int(round(path[i] - cw / 2))
        x = max(0, min(w - cw, x))
        y = y0
        crop_fr = fr[y:y + ch, x:x + cw]
        p.stdin.write(cv2.resize(crop_fr, (tw, th), interpolation=cv2.INTER_AREA).tobytes())
    cap.release()
    p.stdin.close()
    if p.wait() != 0:
        raise RuntimeError(f"ffmpeg fallito sul clip {idx}")
    return out_name


def _ff_escape_drawtext(txt):
    return txt.replace('\\','\\\\').replace(':','\\:').replace("'","\\'").replace('%','\\%').replace('\n',' ')

def _probe_av(src):
    cap = cv2.VideoCapture(str(src))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 1080)
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 1920)
    cap.release()
    if fps <= 0 or fps > 120: fps = 30
    return w, h, fps


def render_hook(src, out_name, text="", bw=False, dur=2.0, start=0.0, outdir=None):
    """Esporta: hook (segmento selezionato) + 1s delay nero + clip originale."""
    src = Path(src)
    outdir = Path(outdir) if outdir else src.parent
    outdir.mkdir(parents=True, exist_ok=True)
    start = max(0.0, float(start or 0.0))
    dur = max(0.5, min(8.0, float(dur or 2.0)))
    end = start + dur
    delay = 0.5
    w, h, fps = _probe_av(src)
    fps = round(float(fps), 3)

    hook_v = f"[0:v]trim=start={start}:end={end},setpts=PTS-STARTPTS"
    if bw:
        hook_v += ",hue=s=0"
    hook_v += f",scale={w}:{h}:flags=lanczos,fps={fps},format=yuv420p[hv]"
    hook_a = f"[0:a]atrim=start={start}:end={end},asetpts=PTS-STARTPTS,aresample=async=1:first_pts=0[audhv]"

    gap_v = f"color=c=black:s={w}x{h}:r={fps}:d={delay},format=yuv420p[gv]"
    gap_a = f"anullsrc=r=44100:cl=stereo:d={delay},asetpts=PTS-STARTPTS[ga]"

    main_v = f"[0:v]setpts=PTS-STARTPTS,scale={w}:{h}:flags=lanczos,fps={fps},format=yuv420p[mv]"
    main_a = "[0:a]asetpts=PTS-STARTPTS,aresample=async=1:first_pts=0[ma]"

    fc = ";".join([hook_v, hook_a, gap_v, gap_a, main_v, main_a,
                   "[hv][audhv][gv][ga][mv][ma]concat=n=3:v=1:a=1[v][a]"])
    cmd = [FFMPEG, "-y", "-i", str(src), "-filter_complex", fc,
           "-map", "[v]", "-map", "[a]",
           "-c:v", "libx264", "-preset", "slow", "-crf", "16", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart",
           *OPUS_META, "-metadata", f"title={Path(out_name).stem[:120]}",
           str(outdir / out_name)]
    run(cmd, cwd=outdir)
    return out_name


# ---------------------------------------------------------------- pipeline
# ---------------------------------------------------------------- pipeline
def _wav_duration(wav):
    try:
        with wave.open(str(wav)) as w:
            return w.getnframes() / float(w.getframerate() or 1)
    except Exception:
        return 0.0


def pick_by_energy(energy, n, tmin, tmax, wav=None, src=None, fps=30, w=0, h=0):
    """Selezione semplice e veloce: distribuisce i clip nel video (nessun punteggio)."""
    n = max(1, int(n))
    tmin = max(5, int(tmin))
    tmax = max(tmin, int(tmax))
    dur_total = _wav_duration(wav) if wav else 0.0
    if dur_total <= 0 and src is not None:
        try:
            cap = cv2.VideoCapture(str(src))
            f = cap.get(cv2.CAP_PROP_FPS) or 30
            frames = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0
            cap.release()
            dur_total = frames / float(f or 30)
        except Exception:
            dur_total = 0.0
    if dur_total <= 0:
        dur_total = float(tmax * n)
    clip_dur = min(tmax, max(tmin, int((tmin + tmax) / 2)))
    clip_dur = min(clip_dur, max(2, int(dur_total)))
    if n == 1:
        starts = [max(0.0, (dur_total - clip_dur) / 2)]
    else:
        usable = max(0.0, dur_total - clip_dur)
        starts = [usable * i / (n - 1) for i in range(n)]
    out = []
    for i, s in enumerate(starts, 1):
        s = max(0.0, min(float(s), max(0.0, dur_total - 2)))
        e = min(dur_total, s + clip_dur)
        if e - s < 2:
            continue
        out.append({"start": float(s), "end": float(e), "title": f"Clip {i}"})
    if not out:
        out = [{"start": 0.0, "end": float(min(dur_total, clip_dur)), "title": "Clip 1"}]
    return out
def process(src, out, fmt="9:16", n=8, tmin=20, tmax=60, crop=None, cb=lambda p, m: None,
            variants=None, blur=False, wm=None):
    src, out = Path(src), Path(out)
    cache = out / ".cache" / src.stem
    cache.mkdir(parents=True, exist_ok=True)
    variants = [v for v in (variants or [fmt]) if v in FORMATS] or [fmt]
    cap = cv2.VideoCapture(str(src))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30
    w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    cap.release()
    cb(0.03, "Estraggo l'audio...")
    wav = cache / "audio.wav"
    extract_audio(src, wav)
    cb(0.3, "Scelgo i clip migliori...")
    clips = pick_by_energy(None, n, tmin, tmax, wav=wav, src=src, fps=fps, w=w, h=h)

    def render_one(i, c):
        files = []
        total = len(variants) + (1 if blur else 0)
        for k, vfmt in enumerate(variants):
            tag = TAGS[vfmt]
            name = render(src, c, i, vfmt, fps, w, h, out, crop, False, tag, wm)
            files.append({"file": name, "fmt": vfmt, "blur": False})
        if blur:
            vfmt = variants[0]
            tag = TAGS[vfmt] + "_blur"
            name = render(src, c, i, vfmt, fps, w, h, out, crop, True, tag, wm)
            files.append({"file": name, "fmt": vfmt, "blur": True})
        return {"id": i, "file": files[0]["file"], "files": files, "start": float(c["start"]),
                "end": float(c["end"]), "title": f"Clip {i}"}

    meta_by_id = {}
    done = 0
    total_clips = max(1, len(clips))
    workers = min(2, total_clips)
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(render_one, i, c): i for i, c in enumerate(clips, 1)}
        for fut in as_completed(futs):
            i = futs[fut]
            meta_by_id[i] = fut.result()
            done += 1
            cb(0.3 + 0.7 * done / total_clips, f"Render clip {done}/{total_clips}...")
    meta = [meta_by_id[i] for i in sorted(meta_by_id)]
    (out / "clips.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    cb(1.0, "Fatto!")
    return meta
