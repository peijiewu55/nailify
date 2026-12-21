"""Build the projector view from the five bundled runs. No uploads or private directories."""
import base64
from functools import lru_cache
import hashlib
from io import BytesIO
import json
import math
from pathlib import Path

from flask import Flask, render_template
from PIL import Image, ImageChops, ImageOps

WEB = Path(__file__).resolve().parent
ROOT = WEB.parent
DATA = ROOT / "data"
SOLVERS = ("multiscale", "tiled", "joint_tiles", "stoa", "palette")
METRICS = ("ssim", "rgb_mse", "objective", "cumulative_mean_move_pixels", "solve_seconds")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def sheet(path):
    """Same sheet format as /frames. Fall back to RGB if palettes vary by frame."""
    with Image.open(path) as gif:
        w, h = gif.size
        columns = math.ceil(math.sqrt(gif.n_frames * h / w))
        image = Image.new("RGB", (columns * w, math.ceil(gif.n_frames / columns) * h))
        delays = []
        for i in range(gif.n_frames):
            gif.seek(i)
            frame = gif.convert("RGB")
            if not i:
                image.paste(frame.getpixel((0, 0)), (0, 0, *image.size))
            image.paste(frame, (i % columns * w, i // columns * h))
            delays.append(gif.info.get("duration") or 50)
    indexed = image.quantize(colors=256, dither=Image.Dither.NONE)
    if not ImageChops.difference(indexed.convert("RGB"), image).getbbox():
        image = indexed
    buffer = BytesIO()
    image.save(buffer, "PNG", compress_level=5)
    return buffer.getvalue(), [columns, w, h, delays]


def scores(record):
    return {key: record[key] for key in METRICS}


@lru_cache(maxsize=1)
def presentation():
    assets, files, runs = {}, {}, {}
    cache = ROOT / "sheets"
    built = read(cache / "frames.json") if (cache / "frames.json").is_file() else {}

    def add(name, content, timeline=None):
        suffix = "png" if timeline else "jpg"
        filename = hashlib.sha256(content).hexdigest() + "." + suffix
        assets[name] = dict(file=filename, size=len(content), timeline=timeline)
        files[filename] = content

    add("source", (DATA / "sources/sunflower/original.jpg").read_bytes())
    add("target", *sheet(DATA / "targets/nailong-laugh/original.gif"))
    for key in read(DATA / "featured.json"):
        folder = (DATA / key).resolve()
        if not folder.is_relative_to((DATA / "sources/sunflower").resolve()):
            continue
        record = read(folder / "run.json")
        c = record["config"]
        name = c["solver"]
        if name not in SOLVERS or c["animation"] != "soft" or c["target"] != "nailong-laugh":
            continue
        if (record["width"], record["height"], c["frames"]) != (108, 144, 86) or name in runs:
            continue
        metrics = read(folder / "metrics.json")
        if not metrics["pixel_conservation"]:
            raise ValueError(f"Invalid demo assignment: {key}")
        runs[name] = scores(dict(metrics, solve_seconds=record["solve_seconds"]))
        gif = key + "/roundtrip.gif"
        if gif in built:
            png, timeline = built[gif]
            add(name, (cache / png).read_bytes(), timeline)
        else:
            add(name, *sheet(folder / "roundtrip.gif"))
        if sum(assets[name]["timeline"][3]) != 8950:
            raise ValueError(f"Unexpected soft animation timing: {key}")
    if set(runs) != set(SOLVERS) or sum(assets["target"]["timeline"][3]) != 4300:
        raise ValueError("The five full sunflower runs and original target are required")
    suite = read(DATA / "summaries/photo-suite.json")
    cases = {}
    for row in suite["cases"]:
        if row["solver"] in SOLVERS:
            cases.setdefault(row["source"], {})[row["solver"]] = scores(row)
    for source in cases:
        with Image.open(DATA / "sources" / source / "original.jpg") as photo:
            thumb = BytesIO()
            ImageOps.fit(photo.convert("RGB"), (72, 72)).save(thumb, "JPEG", quality=83)
            add("thumb-" + source, thumb.getvalue())
    averages = {row["solver"]: scores(row) for row in suite["averages"] if row["solver"] in SOLVERS}
    return dict(solvers=SOLVERS, assets=assets, runs=runs, averages=averages, cases=cases,
                benchmark=suite["benchmark"][:7]), files


def export(destination):
    manifest, files = presentation()
    app = Flask(__name__, template_folder=str(WEB / "templates"))
    with app.app_context():
        page = render_template("demo.html", manifest=manifest, offline=True,
                               css=(WEB / "static/demo.css").read_text(encoding="utf-8"),
                               js=(WEB / "static/demo.js").read_text(encoding="utf-8"),
                               embedded={k: base64.b64encode(v).decode("ascii") for k, v in files.items()})
    destination.parent.mkdir(exist_ok=True, parents=True)
    destination.write_text(page, encoding="utf-8")
    print(f"{destination} · {destination.stat().st_size / 1e6:.2f} MB")


if __name__ == "__main__":
    export(ROOT / "results/Nailify-演示版.html")
