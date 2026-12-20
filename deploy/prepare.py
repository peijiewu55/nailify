"""Build and check a candidate in a fresh, offline directory as an unprivileged user."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
from io import BytesIO

import numpy as np
from PIL import Image, ImageChops

ROOT = Path.cwd()


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def unpack(archive):
    with tarfile.open(archive) as tar:
        for member in tar:
            path = Path(member.name)
            if member.isdir():
                continue
            require(member.isfile() and not path.is_absolute() and ".." not in path.parts, member.name)
            if path.parts[0] in {"web", "data", "solvers", "animations", "exporters"} or (
                    len(path.parts) == 1 and (path.suffix == ".py" or path.name == "requirements.txt")):
                require(path.name != "server.py", "Reserved deployment file")
                tar.extract(member, filter="data")
    shutil.copyfile(Path(__file__).with_name("server.py"), "server.py")


def build_sheet(client, name, expected):
    response = client.get("/frames/" + name)
    require(response.status_code == 200, name)
    timeline = json.loads(response.headers["X-Timeline"])
    columns, width, height, delays = timeline
    require(len(delays) == expected["frames"] and sum(delays) == expected["duration_ms"], name)
    # Fill unused cells with a GIF color so a shared 256-color palette still fits.
    with Image.open(BytesIO(response.data)) as image:
        image.load()
        for i in range(len(delays), columns * (image.height // height)):
            x, y = i % columns * width, i // columns * height
            image.paste(image.getpixel((0, 0)), (x, y, x + width, y + height))
        indexed = image.quantize(colors=256, dither=Image.Dither.NONE)
        output = image if ImageChops.difference(indexed.convert("RGB"), image).getbbox() else indexed
        filename = hashlib.sha256(name.encode()).hexdigest() + ".png"
        output.save(ROOT / "sheets" / filename, compress_level=5)
    return filename, timeline


def check():
    from web.app import app, wb, validate_code
    wb.summarize()
    client = app.test_client()
    source, targets, _, _ = wb.load_case(wb.assets("sources")["sunflower"],
                                          wb.assets("targets")["nailong-laugh"], 16, 4)
    ids = np.arange(256)
    identity = np.tile(ids, (4, 1))
    for kind in ("solvers", "animations"):
        for name, path in wb.plugins(kind).items():
            validate_code(path, kind)
            plugin = wb.plugin(kind, name)
            if kind == "solvers":
                config = dict(seed=12345, motion_weight=0.1, sweeps=8, close_loop=False)
                result = np.asarray(plugin.solve(source.copy(), targets.copy(), config))
                require(result.shape == identity.shape and result.dtype.kind in "iu"
                        and np.all(np.sort(result, axis=1) == ids), name)
            else:
                clips = plugin.render(source.copy(), identity.copy(), [50] * 4)
                for clip in ("laugh", "roundtrip"):
                    images, times = clips[clip]
                    require(len(images) == len(times) > 0 and min(times) > 0
                            and all(im.size == (16, 16) and im.mode == "RGB" for im in images), name)
    for page in ("/", "/experiment", "/analytics", "/compare", "/algorithms", "/gallery", "/assets"):
        require(client.get(page).status_code == 200, page)
    runs = wb.runs()
    featured = wb.read(wb.DATA / "featured.json")
    require(featured and len(set(featured)) == len(featured), "Invalid featured list")
    for key in featured:
        record = runs[key]
        folder = wb.DATA / key
        require(record.get("output") and wb.read(folder / "metrics.json")["pixel_conservation"], key)
        require(wb.digest(folder / "assignments.npy") == record["assignment_sha256"], key)
        rows = np.load(folder / "assignments.npy", mmap_mode="r", allow_pickle=False)
        n = record["width"] * record["height"]
        require(rows.shape == (record["config"]["frames"], n) and rows.dtype.kind in "iu"
                and all(np.array_equal(np.sort(row), np.arange(n)) for row in rows), key)
    sheets = {}
    (ROOT / "sheets").mkdir()
    for key, record in runs.items():
        if not record.get("output"):
            continue
        for clip in ("roundtrip", "laugh"):
            name = f"{key}/{clip}.gif"
            sheets[name] = build_sheet(client, name, record["output"][clip])
    wb.save_json(ROOT / "sheets/frames.json", sheets)
    subprocess.run([sys.executable, __file__, "--gallery"], check=True)


def check_gallery():
    os.environ.update(NAILIFY_MODE="gallery", NAILIFY_HOST="localhost")
    import server
    sheets = server.frames
    featured = server.wb.read(ROOT / "data/featured.json")
    public = server.app.test_client()
    for page in ("/", "/gallery", "/compare", "/analytics", "/assets", "/algorithms"):
        response = public.get(page)
        require(response.status_code == 200 and b'/experiment' not in response.data
                and b'/upload/' not in response.data, page)
    require(public.get("/").data.count(b"data-example=") == len(featured), "Missing featured runs")
    for page in ("/experiment", "/queue", "/tasks", "/code/solvers/tiled"):
        require(public.get(page).status_code in (403, 404), page)
    require(public.post("/run").status_code == 403, "Public writes must be blocked")
    for name in sheets:
        response = public.get("/frames/" + name)
        require(response.status_code == 200 and "X-Timeline" in response.headers, name)
        response.close()
    print(f"Validated {len(featured)} featured runs and {len(sheets)} playback sheets")


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    if sys.argv[1] == "--gallery":
        check_gallery()
    else:
        unpack(sys.argv[1])
        check()
