import io
import json
import os
import shutil
import time
from pathlib import Path

import pytest

import server


@pytest.fixture()
def client(tmp_path, monkeypatch):
    # isolate data dirs
    monkeypatch.setattr(server, "WORK", tmp_path / "lavoro")
    monkeypatch.setattr(server, "DATA_ROOT", tmp_path)
    server.WORK.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(server, "FAVD", tmp_path / "preferiti")
    server.FAVD.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(server, "FAVJ", server.FAVD / "preferiti.json")
    monkeypatch.setattr(server, "HISTP", tmp_path / "storico.json")
    monkeypatch.setattr(server, "QUEUE_FILE", server.WORK / "queue.json")
    monkeypatch.setattr(server, "JOBS", {})
    server.app.config.update(TESTING=True)
    with server.app.test_client() as c:
        yield c


def _tiny_mp4(path: Path):
    # generate a tiny valid mp4 with ffmpeg if available; fallback to minimal bytes
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        try:
            import imageio_ffmpeg
            ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
        except Exception:
            ffmpeg = None
    if ffmpeg:
        cmd = [ffmpeg, "-y", "-f", "lavfi", "-i", "color=c=black:s=320x240:d=1", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-t", "1", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path)]
        import subprocess
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        path.write_bytes(b"\x00")


def test_home(client):
    r = client.get("/")
    assert r.status_code == 200
    assert b"Opus" in r.data


def test_start_validation(client):
    r = client.post("/api/start", data={})
    assert r.status_code == 400
    r = client.post("/api/start", data={"opts": "{bad", "video": (io.BytesIO(b"x"), "v.mp4")})
    assert r.status_code == 400
    bad_opts = {"fmt": "9:16", "n": 0, "tmin": 10, "tmax": 20}
    r = client.post("/api/start", data={"opts": json.dumps(bad_opts), "video": (io.BytesIO(b"x"), "v.mp4")})
    assert r.status_code == 400


def test_hook_validation(client):
    r = client.post("/api/hook/bad!/1", json={"dur": 2, "start": 0})
    assert r.status_code == 400
    r = client.post("/api/hook-fav/bad!", json={"dur": 999, "start": 0})
    assert r.status_code == 400


def test_smoke_e2e_flow(client, tmp_path, monkeypatch):
    # fake heavy processing
    def fake_process(src, outdir, fmt, n, tmin, tmax, crop, cb, variants=None, blur=False, wm=None):
        outdir.mkdir(parents=True, exist_ok=True)
        # create fake clip
        clip_path = outdir / "clip_01_9x16.mp4"
        _tiny_mp4(clip_path)
        if not clip_path.exists():
            clip_path.write_bytes(b"mp4")
        clips = [{"id": 1, "file": "clip_01_9x16.mp4", "files": [{"file": "clip_01_9x16.mp4", "fmt": "9:16", "blur": False}], "start": 0.0, "end": 1.0, "title": "Clip 1"}]
        (outdir / "clips.json").write_text(json.dumps(clips), encoding="utf-8")
        if cb: cb(1.0, "Fatto!")
        return clips

    monkeypatch.setattr(server.core, "process", fake_process)
    monkeypatch.setattr(server.core, "render_hook", lambda src, out_name, text="", bw=False, dur=2.0, start=0.0, outdir=None: shutil.copy2(src, Path(outdir) / out_name))

    video = tmp_path / "in.mp4"
    _tiny_mp4(video)
    with video.open("rb") as f:
        r = client.post("/api/start", data={
            "opts": json.dumps({"fmt": "9:16", "n": 1, "tmin": 1, "tmax": 2, "variants": ["9:16"], "blur": False, "wm": {"on": False, "pos": "br", "text": ""}}),
            "video": (f, "in.mp4"),
        })
    assert r.status_code == 200
    jid = r.get_json()["id"]

    # poll job
    for _ in range(50):
        jr = client.get(f"/api/job/{jid}")
        j = jr.get_json()
        if j.get("done"):
            break
        time.sleep(0.05)
    assert j.get("done") is True
    assert j.get("err") is None
    assert j.get("clips")

    # export/download
    clip_file = j["clips"][0]["file"]
    dl = client.get(f"/clips/{jid}/{clip_file}")
    assert dl.status_code == 200

    # hook
    hr = client.post(f"/api/hook/{jid}/1", json={"dur": 1.0, "start": 0.0, "bw": True, "file": clip_file})
    assert hr.status_code == 200
    hdata = hr.get_json()
    assert "url" in hdata

    # favorites
    fr = client.post("/api/fav", json={"jid": jid, "file": clip_file, "title": "Clip 1"})
    assert fr.status_code == 200
    fav = fr.get_json()
    lr = client.get("/api/favs")
    assert lr.status_code == 200
    assert any(x.get("id") == fav.get("id") for x in lr.get_json())

    # hook from favorite
    hf = client.post(f"/api/hook-fav/{fav['id']}", json={"dur": 1.0, "start": 0.0, "bw": False})
    assert hf.status_code == 200
