"""Gunicorn entry point installed by the operator, outside the Git update path."""
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from flask import abort, request, send_file
from web.app import PAGES, app, wb

ROOT = Path(__file__).resolve().parent
REVISION = (ROOT / ".revision").read_text(encoding="ascii").strip()
app.config["NAILIFY_REVISION"] = REVISION


@app.after_request
def headers(response):
    response.headers["X-Nailify-Revision"] = REVISION
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    )
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


def seed_workspace():
    """Run as the private user. Only the two built-in indexes are replaceable."""
    if wb.DATA == ROOT / "data":
        raise RuntimeError("A separate private workspace is required")
    for kind in ("solvers", "animations"):
        (wb.UPLOADS / kind).mkdir(parents=True, exist_ok=True)
    data = ROOT / "data"
    indexes = ("summaries/photo-suite.json", "featured.json")
    for folder in ("sources", "targets"):
        for path in (data / folder).rglob("*"):
            if not path.is_file():
                continue
            dest = wb.DATA / path.relative_to(data)
            if dest.exists():
                if path.suffix != ".json" and wb.digest(dest) != wb.digest(path):
                    raise RuntimeError(f"Conflicting workspace file: {dest}")
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=dest.parent, delete=False) as stream:
                stream.write(path.read_bytes())
            tmp = Path(stream.name)
            try:
                if os.name == "nt":
                    tmp.rename(dest)  # On Windows rename refuses an existing target.
                else:
                    os.link(tmp, dest)
            finally:
                tmp.unlink(missing_ok=True)
    wb.summarize()
    for name in indexes:
        wb.save_json(wb.DATA / name, wb.read(data / name))


if os.environ["NAILIFY_MODE"] == "private":
    app.config["SESSION_COOKIE_NAME"] = "nailify_private"
    seed_workspace()

    @app.before_request
    def maintenance():
        if request.method == "POST" and Path("/run/nailify-update/switching").exists():
            abort(503)

elif os.environ["NAILIFY_MODE"] == "gallery":
    if wb.DATA != ROOT / "data":
        raise RuntimeError("Public gallery must use bundled data")
    for page in ("experiment", "queue"):
        PAGES.pop(page, None)
    app.config.update(TRUSTED_HOSTS=[os.environ["NAILIFY_HOST"], "127.0.0.1", "localhost"],
                      SESSION_COOKIE_NAME="nailify_gallery")
    sheets = ROOT / "sheets"
    frames = wb.read(sheets / "frames.json")

    def playback(name):
        if name not in frames:
            abort(404)
        filename, timeline = frames[name]
        response = send_file(sheets / filename, mimetype="image/png", max_age=86400)
        response.headers["X-Timeline"] = json.dumps(timeline)
        return response

    app.view_functions["frames"] = playback

    @app.before_request
    def readonly():
        if request.method not in {"GET", "HEAD"} or request.endpoint not in {
                "index", "static", "media", "viewer", "frames", "demo", "demo_file"}:
            abort(403)
        if request.endpoint == "viewer" and request.args.get("page", 1, type=int) > 10000:
            abort(404)

else:
    raise RuntimeError("Unknown deployment mode")
