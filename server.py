import json, os, re, shutil, socket, subprocess, sys, threading, time, traceback, uuid, webbrowser, zipfile, queue as pyqueue
from pathlib import Path
from werkzeug.exceptions import HTTPException
from flask import Flask, request, jsonify, send_from_directory, send_file
import core

ROOT = Path(__file__).parent
if getattr(sys, "frozen", False):
    DATA_ROOT = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "ClipperLocale"
else:
    DATA_ROOT = ROOT
WORK = DATA_ROOT / "lavoro"
WORK.mkdir(parents=True, exist_ok=True)
app = Flask(__name__)
JOBS = {}
QUEUE_FILE = WORK / "queue.json"
QUEUE_LOCK = threading.Lock()
JOB_QUEUE = None  # initialized at startup

def _load_queue():
    try:
        items = json.loads(QUEUE_FILE.read_text(encoding="utf-8"))
        if isinstance(items, list):
            return items
    except Exception:
        pass
    return []

def _save_queue(items):
    try:
        QUEUE_FILE.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception:
        pass

def _q_get(jid):
    for it in _load_queue():
        if it.get("id") == jid:
            return it
    return None

def _q_update(jid, **fields):
    with QUEUE_LOCK:
        items = _load_queue()
        for it in items:
            if it.get("id") == jid:
                it.update(fields)
                break
        _save_queue(items)
    # mirror live fields
    j = JOBS.get(jid)
    if j:
        j.update(fields)

def _q_upsert(item):
    with QUEUE_LOCK:
        items = _load_queue()
        found = False
        for i,it in enumerate(items):
            if it.get("id") == item.get("id"):
                items[i] = {**it, **item}
                found = True
                break
        if not found:
            items.append(item)
        _save_queue(items)

def _q_all():
    items = _load_queue()
    # enrich with live JOBS
    out = []
    for it in items:
        live = JOBS.get(it.get("id"), {})
        merged = {**it, **{k: live[k] for k in ["p","m","done","err","clips"] if k in live}}
        out.append(merged)
    return out

FAVD = DATA_ROOT / "preferiti"
FAVD.mkdir(parents=True, exist_ok=True)
FAVJ = FAVD / "preferiti.json"
HISTP = ROOT / "storico.json"


def hist():
    try:
        return json.loads(HISTP.read_text(encoding="utf-8"))
    except Exception:
        return []


def save_hist(lst):
    HISTP.write_text(json.dumps(lst, ensure_ascii=False, indent=1), encoding="utf-8")


def add_history(jid, name, o, clips):
    lst = [x for x in hist() if x.get("id") != jid]
    lst.append({"id": jid, "name": name, "when": time.strftime("%d/%m/%Y %H:%M"), "ts": time.time(),
                "fmt": o.get("fmt"), "variants": o.get("variants") or [o.get("fmt")],
                "blur": bool(o.get("blur")), "tmin": o.get("tmin"), "tmax": o.get("tmax"),
                "clip": len(clips), "clips": clips})
    save_hist(lst[-200:])


@app.errorhandler(Exception)
def on_error(e):  # sempre JSON, mai pagine HTML
    if isinstance(e, HTTPException):
        return jsonify(error=f"{e.code} {e.name}: {e.description}"), e.code
    traceback.print_exc()
    return jsonify(error=f"{type(e).__name__}: {e}"), 500


def favs():
    return json.loads(FAVJ.read_text(encoding="utf-8")) if FAVJ.exists() else []


def save_favs(lst):
    FAVJ.write_text(json.dumps(lst, ensure_ascii=False, indent=1), encoding="utf-8")


def cleanup_old_jobs():
    """Cancella i job in lavoro/ più vecchi di 24 ore."""
    cutoff = time.time() - 24 * 3600
    for d in WORK.iterdir():
        try:
            if d.is_dir() and d.stat().st_mtime < cutoff and d.name not in JOBS:
                shutil.rmtree(d, ignore_errors=True)
        except OSError:
            pass
    alive = [h for h in hist() if (WORK / str(h.get("id"))).exists()]
    if len(alive) != len(hist()):
        save_hist(alive)


def friendly(e):
    msg = str(e)
    if "No space left" in msg or "Errno 28" in msg:
        return ("Disco pieno: non c'è più spazio libero per salvare i clip. "
                "Libera spazio sul disco (i file di lavoro vecchi in 'lavoro' si cancellano da soli dopo 24 ore) "
                "e riprova.")
    return f"{type(e).__name__}: {e}"


def work(jid, src, o):
    j = JOBS[jid]
    def cb(p, m):
        j["p"], j["m"] = p, m
        _q_update(jid, p=p, m=m)
    try:
        _q_update(jid, status="running", p=0.01, m="Avvio...")
        j["clips"] = core.process(src, WORK / jid / "out", o["fmt"], o["n"], o["tmin"], o["tmax"],
                                  o.get("crop"), cb, variants=o.get("variants"), blur=bool(o.get("blur")),
                                  wm=o.get("wm") if o.get("wm", {}).get("on") else None)
    except Exception as e:
        traceback.print_exc()
        err = friendly(e)
        j["err"], j["m"] = err, "Errore: " + err
        _q_update(jid, status="error", err=err, m=j["m"], done=True)
    else:
        add_history(jid, j.get("name", "video"), o, j["clips"])
        _q_update(jid, status="done", p=1.0, m="Fatto!", done=True, clips=j["clips"])
    finally:
        cleanup_old_jobs()
    j["done"] = True


@app.get("/")
def index():
    return send_from_directory(ROOT, "index.html")


@app.get("/assets/<path:name>")
def assets(name):
    return send_from_directory(ROOT / "assets", name)


@app.post("/api/start")
def start():
    f = request.files.get("video")
    if not f or "opts" not in request.form:
        return jsonify(error="Nessun video ricevuto dal server"), 400
    o = json.loads(request.form["opts"])
    need = (request.content_length or 0) + 1_500_000_000
    free = shutil.disk_usage(WORK).free
    if free < need:
        return jsonify(error=f"Spazio disco insufficiente: liberi {free / 1e9:.1f} GB, "
                             f"servono almeno {need / 1e9:.1f} GB (video + modello + clip). "
                             f"Libera spazio e riprova."), 507
    jid = uuid.uuid4().hex[:8]
    d = WORK / jid
    d.mkdir()
    suf = re.sub(r"[^A-Za-z0-9.]", "", Path(f.filename or "").suffix)[:8] or ".mp4"
    src = d / ("input" + suf)
    f.save(src)
    item = {"id": jid, "name": f.filename or "video", "p": 0, "m": "In coda...", "done": False,
            "err": None, "clips": [], "status": "queued", "ts": time.time(), "opts": o}
    JOBS[jid] = {k: item[k] for k in ["p","m","done","clips","err","name"]}
    _q_upsert(item)
    if JOB_QUEUE is not None:
        JOB_QUEUE.put((jid, str(src), o))
    else:
        threading.Thread(target=work, args=(jid, src, o), daemon=True).start()
    return jsonify(id=jid)


@app.get("/api/job/<jid>")
def job(jid):
    j = JOBS.get(jid)
    if j: return jsonify(j)
    q = _q_get(jid)
    if q: return jsonify({**q})
    return jsonify({"err": "job non trovato", "done": True})


@app.get("/api/jobs")
def jobs():
    return jsonify(jobs=_q_all())


@app.get("/clips/<jid>/<name>")
def clip(jid, name):
    return send_from_directory(WORK / Path(jid).name / "out", Path(name).name, as_attachment=bool(request.args.get("dl")))


@app.get("/api/zip/<jid>")
def zipall(jid):
    out = WORK / Path(jid).name / "out"
    z = out / "clip_tutti.zip"
    with zipfile.ZipFile(z, "w", zipfile.ZIP_STORED) as zf:
        for m in sorted(out.glob("clip_*.mp4")):
            zf.write(m, m.name)
    return send_file(z, as_attachment=True, download_name="clip_tutti.zip")


@app.delete("/api/clip/<jid>/<int:idx>")
def del_clip(jid, idx):
    out = WORK / Path(jid).name / "out"
    cj = out / "clips.json"
    if not cj.exists():
        return jsonify(error="Clip non trovato"), 404
    meta = json.loads(cj.read_text(encoding="utf-8"))
    item = next((x for x in meta if x.get("id") == idx), None)
    if not item:
        return jsonify(error="Clip non trovato"), 404
    names = [f["file"] for f in item.get("files") or [{"file": item["file"]}]]
    for n in names:
        (out / Path(n).name).unlink(missing_ok=True)
    meta = [x for x in meta if x.get("id") != idx]
    cj.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    lst = hist()
    for h in lst:
        if h.get("id") == jid:
            h["clips"] = [c for c in h.get("clips", []) if c.get("id") != idx]
            h["clip"] = len(h["clips"])
    save_hist(lst)
    keys = {jid + "/" + n for n in names}
    fl = favs()
    for f in fl:
        if f.get("key") in keys:
            (FAVD / f["file"]).unlink(missing_ok=True)
    save_favs([f for f in fl if f.get("key") not in keys])
    return jsonify(clips=meta)


@app.post("/api/hook/<jid>/<int:idx>")
def make_hook(jid, idx):
    out = WORK / Path(jid).name / "out"
    cj = out / "clips.json"
    if not cj.exists():
        return jsonify(error="Clip non trovato"), 404
    meta = json.loads(cj.read_text(encoding="utf-8"))
    item = next((x for x in meta if x.get("id") == idx), None)
    if not item:
        return jsonify(error="Clip non trovato"), 404
    d = request.get_json(force=True) or {}
    text = str(d.get("text", "")).strip()[:80]
    bw = bool(d.get("bw"))
    try:
        dur = float(d.get("dur", 2.0))
    except Exception:
        dur = 2.0
    try:
        start = float(d.get("start", 0.0))
    except Exception:
        start = 0.0
    dur = max(0.5, min(8.0, dur))
    start = max(0.0, start)
    src_name = Path(str(d.get("file") or item.get("file") or "")).name
    src = out / src_name
    if not src.exists():
        return jsonify(error="File clip non trovato"), 404
    base = src.stem
    suf = "_hookbw" if bw else "_hook"
    out_name = f"{base}{suf}.mp4"
    try:
        core.render_hook(src, out_name, text, bw=bw, dur=dur, start=start, outdir=out)
    except Exception as e:
        traceback.print_exc()
        return jsonify(error=f"Hook fallito: {e}"), 500
    return jsonify(file=out_name, url=f"/clips/{jid}/{out_name}?dl=1")


@app.post("/api/hook-fav/<fid>")
def make_hook_fav(fid):
    lst = favs()
    item = next((x for x in lst if x.get("id") == fid), None)
    if not item:
        return jsonify(error="Preferito non trovato"), 404
    src = FAVD / Path(str(item.get("file", ""))).name
    if not src.exists():
        return jsonify(error="File preferito non trovato"), 404
    d = request.get_json(force=True) or {}
    bw = bool(d.get("bw"))
    try:
        dur = float(d.get("dur", 2.0))
    except Exception:
        dur = 2.0
    try:
        start = float(d.get("start", 0.0))
    except Exception:
        start = 0.0
    dur = max(0.5, min(8.0, dur))
    start = max(0.0, start)
    out_name = f"hook_{uuid.uuid4().hex[:8]}_{Path(src.name).stem}.mp4"
    try:
        core.render_hook(src, out_name, "", bw=bw, dur=dur, start=start, outdir=FAVD)
    except Exception as e:
        traceback.print_exc()
        return jsonify(error=f"Hook fallito: {e}"), 500
    return jsonify(file=out_name, url=f"/fav/{out_name}?dl=1")


@app.get("/api/history")
def get_history():
    alive = [h for h in hist() if (WORK / str(h.get("id")) / "out").exists()]
    used = 0
    for p in WORK.rglob("*"):
        try:
            if p.is_file():
                used += p.stat().st_size
        except OSError:
            pass
    items = [{k: h.get(k) for k in ("id", "name", "when", "clip", "fmt", "blur", "variants", "clips")} for h in reversed(alive)]
    return jsonify(items=items, used=used)


@app.get("/api/history/<jid>")
def get_history_one(jid):
    h = next((x for x in hist() if x.get("id") == jid), None)
    if not h or not (WORK / Path(jid).name / "out").exists():
        return jsonify(error="Progetto non più disponibile: i file di lavoro sono scaduti."), 404
    return jsonify(h)


@app.delete("/api/history/<jid>")
def del_history(jid):
    save_hist([x for x in hist() if x.get("id") != jid])
    shutil.rmtree(WORK / Path(jid).name, ignore_errors=True)
    return jsonify(ok=True)


@app.get("/api/favs")
def get_favs():
    return jsonify(favs())


@app.post("/api/fav")
def add_fav():
    d = request.get_json(force=True)
    src = WORK / Path(d["jid"]).name / "out" / Path(d["file"]).name
    if not src.exists():
        return jsonify(error="Clip non trovato"), 404
    key = d["jid"] + "/" + d["file"]
    lst = favs()
    for x in lst:
        if x["key"] == key:
            return jsonify(x)
    fid = uuid.uuid4().hex[:10]
    shutil.copy2(src, FAVD / f"fav_{fid}.mp4")
    item = {"id": fid, "key": key, "file": f"fav_{fid}.mp4", "title": d.get("title", ""), "start": d.get("start"),
            "end": d.get("end"), "score": d.get("score"), "saved": time.strftime("%d/%m/%Y %H:%M")}
    save_favs(lst + [item])
    return jsonify(item)


@app.delete("/api/fav/<fid>")
def del_fav(fid):
    lst = favs()
    for x in lst:
        if x["id"] == fid:
            (FAVD / x["file"]).unlink(missing_ok=True)
    save_favs([x for x in lst if x["id"] != fid])
    return jsonify(ok=True)


@app.get("/fav/<name>")
def fav_file(name):
    return send_from_directory(FAVD, Path(name).name, as_attachment=bool(request.args.get("dl")))


PORT = 8765
URL = f"http://127.0.0.1:{PORT}"


def is_running():
    with socket.socket() as s:
        s.settimeout(0.4)
        return s.connect_ex(("127.0.0.1", PORT)) == 0


def open_app(url):
    """Apre l'interfaccia come finestra dedicata (senza scheda del browser)."""
    if os.environ.get("CLIPPER_NO_BROWSER"):
        return
    pf = os.environ.get("PROGRAMFILES", "")
    pf86 = os.environ.get("PROGRAMFILES(X86)", "")
    local = os.environ.get("LOCALAPPDATA", "")
    exes = [
        rf"{pf}\Google\Chrome\Application\chrome.exe",
        rf"{pf86}\Google\Chrome\Application\chrome.exe",
        rf"{local}\Google\Chrome\Application\chrome.exe",
        rf"{pf86}\Microsoft\Edge\Application\msedge.exe",
        rf"{pf}\Microsoft\Edge\Application\msedge.exe",
    ]
    for exe in exes:
        if os.path.exists(exe):
            subprocess.Popen([exe, f"--app={url}", "--window-size=1280,900", "--no-first-run"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
    webbrowser.open(url)  # fallback: browser predefinito


def _queue_worker():
    while True:
        jid, src, o = JOB_QUEUE.get()
        try:
            if jid in JOBS and not JOBS[jid].get("done"):
                work(jid, src, o)
        except Exception:
            traceback.print_exc()
            _q_update(jid, status="error", err="Errore worker", done=True, m="Errore worker")
        finally:
            JOB_QUEUE.task_done()


def init_queue():
    global JOB_QUEUE
    if JOB_QUEUE is not None:
        return
    JOB_QUEUE = pyqueue.Queue()
    items = _load_queue()
    changed = False
    for it in items:
        jid = it.get("id")
        if not jid: continue
        JOBS[jid] = {k: it.get(k) for k in ["p","m","done","clips","err","name"] if k in it}
        JOBS[jid].setdefault("p", 0); JOBS[jid].setdefault("m",""); JOBS[jid].setdefault("done", False)
        JOBS[jid].setdefault("clips", []); JOBS[jid].setdefault("err", None); JOBS[jid].setdefault("name", it.get("name","video"))
        status = it.get("status")
        if status in ("queued","running"):
            d = WORK / Path(str(jid)).name
            inp = next(d.glob("input.*"), None)
            if inp and inp.exists():
                it["status"] = "queued"; it["done"] = False; it["err"] = None; it["m"] = "In coda..."
                JOBS[jid].update({"p": 0, "m": "In coda...", "done": False, "err": None})
                JOB_QUEUE.put((jid, str(inp), it.get("opts") or {}))
                changed = True
            else:
                it["status"] = "error"; it["done"] = True; it["err"] = "Input mancante dopo riavvio"; it["m"] = "Input mancante"
                JOBS[jid].update({"done": True, "err": it["err"], "m": it["m"]})
                changed = True
    if changed:
        _save_queue(items)
    t = threading.Thread(target=_queue_worker, daemon=True)
    t.start()


if __name__ == "__main__":
    no_browser = bool(os.environ.get("CLIPPER_NO_BROWSER"))
    if is_running():
        print("Clipper gia attivo su", URL)
        if not no_browser:
            open_app(URL)
        sys.exit(0)
    cleanup_old_jobs()
    init_queue()
    print("Clipper locale attivo su", URL, "- chiudi questa finestra per fermarlo.")
    if not no_browser:
        threading.Timer(1.0, lambda: open_app(URL)).start()
    app.run(host="127.0.0.1", port=PORT, threaded=True)
