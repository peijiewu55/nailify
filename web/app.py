"""Loopback-only Flask application for Nailify experiments."""
import ast
import csv
import json
import math
from io import BytesIO
from time import time
from itertools import islice
import os
import re
import secrets
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
if (ROOT / ".nailify-deps").is_dir():
    sys.path.insert(0, str(ROOT / ".nailify-deps"))
from flask import Flask, abort, flash, redirect, render_template, request, send_file, session, url_for
from PIL import Image, ImageOps
import numpy as np
import workbench as wb
from web.demo import presentation

app = Flask(__name__)
app.config.update(SECRET_KEY=secrets.token_hex(32), MAX_CONTENT_LENGTH=64 * 1024 ** 2,
                  TRUSTED_HOSTS=["127.0.0.1", "localhost"])
worker = ThreadPoolExecutor(max_workers=1)
jobs = {}
COMPARE_LIMIT = 5


@app.before_request
def validate_request():
    session.setdefault("token", secrets.token_urlsafe(24))
    if request.method == "POST" and not secrets.compare_digest(request.form.get("token", "").encode(), session["token"].encode()):
        abort(403)


PAGES = {"home": "实验总览", "gallery": "实验画廊", "experiment": "新建实验",
         "compare": "算法对比", "analytics": "性能分析", "assets": "素材管理",
         "algorithms": "算法管理", "queue": "任务中心"}


def catalog(kind):
    items = {}
    for name, path in wb.assets(kind).items():
        with Image.open(path) as image:
            items[name] = dict(url=url_for("media", name=path.relative_to(wb.DATA).as_posix()),
                               width=image.width, height=image.height, frames=getattr(image, "n_frames", 1),
                               format=image.format)
    return items


def experiments():
    records = []
    featured = wb.read(wb.DATA / "featured.json") if (wb.DATA / "featured.json").exists() else []
    for key, run in wb.runs().items():
        directory = wb.DATA / key
        metrics = directory / "metrics.json"
        records.append(dict(run, key=key, id=directory.name.split("__")[-1],
                            metrics=wb.read(metrics) if metrics.is_file() else {},
                            saved=(directory / "assignments.npy").is_file(),
                            featured=key in featured))
    records.sort(key=lambda r: r["created"], reverse=True)
    return records, [r for key in featured for r in records if r["key"] == key]


def read_summary(filename):
    path = wb.DATA / "summaries" / filename
    if not path.is_file():
        return []
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def analysis_data():
    averages = read_summary("averages.csv")
    cases = read_summary("per_case.csv")
    reference = wb.DATA / "summaries" / "photo-suite.json"
    if reference.exists():
        suite = wb.read(reference)
        averages.extend(suite["averages"])
        cases.extend(suite["cases"])
    return averages, cases


@app.get("/", defaults={"page": "home"})
@app.get("/<page>")
def index(page):
    if page not in PAGES:
        abort(404)
    records, featured = experiments()
    sources, targets = catalog("sources"), catalog("targets")
    solvers, animations = wb.plugins("solvers"), wb.plugins("animations")
    descriptions = {}
    if page == "algorithms":
        for kind, paths in (("solvers", solvers), ("animations", animations)):
            for name, path in paths.items():
                try:
                    doc = ast.get_docstring(ast.parse(path.read_text(encoding="utf-8-sig")))
                except (SyntaxError, UnicodeError):
                    doc = "文件格式异常，请检查源代码。"
                descriptions[kind, name] = doc or "暂无算法说明"
    selected = request.args.getlist("id")
    choices = [r for r in records if r.get("output")]
    comparison = [r for uid in selected[:COMPARE_LIMIT] for r in choices if r["id"] == uid]
    if not selected:
        comparison = ([r for r in featured if r.get("output")] or choices)[:COMPARE_LIMIT]
    averages, cases = analysis_data() if page == "analytics" else ([], [])
    return render_template(page + ".html", pages=PAGES, page=page, records=records,
                           featured=featured, sources=sources, targets=targets,
                           solvers=solvers, animations=animations, descriptions=descriptions,
                           choices=choices, comparison=comparison, compare_limit=COMPARE_LIMIT,
                           averages=averages, cases=cases,
                           jobs=list(jobs.items())[::-1], now=time())


@app.get("/demo")
def demo():
    return render_template("demo.html", manifest=presentation()[0], offline=False)


@app.get("/demo/files/<name>")
def demo_file(name):
    data = presentation()[1].get(name)
    if data is None:
        abort(404)
    return send_file(BytesIO(data), download_name=name, etag=name.split(".")[0], conditional=True)


@app.get("/code/<kind>/<name>")
def code(kind, name):
    if kind not in ("solvers", "animations") or name not in wb.plugins(kind):
        abort(404)
    return render_template("viewer.html", name=kind + "/" + name + ".py",
                           document=wb.plugins(kind)[name].read_text(encoding="utf-8-sig"))


@app.get("/crop/<source>/<target>")
def crop(source, target):
    if source not in wb.assets("sources") or target not in wb.assets("targets"):
        abort(404)
    with Image.open(wb.assets("targets")[target]) as gif:
        size = gif.size if request.args.get("native") == "1" else (1, 1)
    scale = 320 / max(size)
    with Image.open(wb.assets("sources")[source]) as original:
        preview = ImageOps.fit(ImageOps.exif_transpose(original),
                               tuple(max(1, round(n * scale)) for n in size))
        file = BytesIO()
        preview.save(file, format="PNG")
    file.seek(0)
    return send_file(file, mimetype="image/png")


@app.get("/files/<path:name>")
def media(name):
    path = (wb.DATA / name).resolve()
    if not path.is_relative_to(wb.DATA.resolve()) or not path.is_file() or path.suffix.lower() not in {
            ".gif", ".jpg", ".jpeg", ".png", ".webp", ".json", ".csv", ".npy"}:
        abort(404)
    return send_file(path, conditional=True)


@app.get("/frames/<path:name>")
def frames(name):
    """Decode once into a bounded contact sheet for frame-accurate canvas playback."""
    path = (wb.DATA / name).resolve()
    if (not path.is_relative_to(wb.DATA.resolve()) or not path.is_file()
            or path.name not in {"laugh.gif", "roundtrip.gif"}):
        abort(404)
    with Image.open(path) as image:
        count = image.n_frames
        columns = math.ceil(math.sqrt(count * image.height / image.width))
        columns = min(count, columns)
        rows = math.ceil(count / columns)
        ratio = min(1, 3600 / max(columns * image.width, rows * image.height))
        width, height = max(1, int(image.width * ratio)), max(1, int(image.height * ratio))
        sheet = Image.new("RGB", (width * columns, height * rows))
        delays = []
        for i in range(count):
            image.seek(i)
            delays.append(image.info.get("duration") or 50)
            frame = image.convert("RGB")
            if ratio < 1:
                frame = frame.resize((width, height))
            sheet.paste(frame, (i % columns * width, i // columns * height))
    file = BytesIO()
    sheet.save(file, format="PNG", compress_level=1)
    file.seek(0)
    response = send_file(file, mimetype="image/png")
    response.headers["X-Timeline"] = json.dumps([columns, width, height, delays])
    return response


@app.get("/view/<path:name>")
def viewer(name):
    path = (wb.DATA / name).resolve()
    if not path.is_relative_to(wb.DATA.resolve()) or not path.is_file():
        abort(404)
    page = max(1, request.args.get("page", 1, type=int))
    frame = max(1, request.args.get("frame", 1, type=int))
    size = 50
    info = dict(name=name, page=page, frame=frame, more=False)
    if path.suffix == ".json":
        info["document"] = json.dumps(wb.read(path), indent=2, ensure_ascii=False)
    elif path.suffix == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.reader(handle)
            info["columns"] = next(reader, [])
            rows = list(islice(reader, (page-1)*size, page*size+1))
            info.update(rows=rows[:size], more=len(rows)>size)
    elif path.suffix == ".npy":
        arr = np.load(path, mmap_mode="r", allow_pickle=False)
        if arr.ndim != 2 or frame > len(arr) or (page-1)*size >= arr.shape[1]:
            abort(404)
        offset = (page-1)*size
        info.update(shape=arr.shape, dtype=str(arr.dtype), more=page*size<arr.shape[1],
                    columns=["目标位置编号", "对应原图像素编号"],
                    rows=enumerate(arr[frame-1, offset:offset+size], offset))
    else:
        abort(404)
    return render_template("viewer.html", **info)


@app.get("/tasks")
def task_panel():
    return render_template("tasks.html", jobs=list(jobs.items())[::-1], now=time())


def validate_code(path, kind):
    text = path.read_text(encoding="utf-8-sig")
    tree = ast.parse(text)
    compile(tree, str(path), "exec")
    if not ast.get_docstring(tree):
        raise ValueError("文件头部需要用模块文档字符串说明算法思路")
    function, names = ("solve", ["source", "targets", "config"]) if kind == "solvers" else (
        "render", ["source", "assignments", "durations"])
    definitions = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == function]
    if len(definitions) != 1:
        raise ValueError("缺少唯一入口 " + function)
    args = definitions[0].args
    if ([a.arg for a in args.args] != names or args.posonlyargs or args.kwonlyargs or args.vararg or args.kwarg):
        raise ValueError(f"入口格式应为 {function}({', '.join(names)})")
    forbidden = {"solvers", "animations", "nailify_solver", "nailify_preview", "workbench"}
    for n in ast.walk(tree):
        imports = [a.name for a in n.names] if isinstance(n, ast.Import) else []
        if isinstance(n, ast.ImportFrom):
            if n.level:
                raise ValueError("算法应由单个 Python 文件实现")
            imports = [n.module or ""]
        if any(i.split(".")[0] in forbidden for i in imports):
            raise ValueError("请将算法实现完整放在上传的单个文件中")


@app.post("/upload/<kind>")
def upload(kind):
    if kind not in {"sources", "targets", "solvers", "animations"}:
        abort(404)
    try:
        file = request.files["file"]
        name = request.form["name"].strip()
        if not re.fullmatch(r"[a-z][a-z0-9_-]{0,47}", name) or name in {"con", "prn", "aux", "nul", *["com"+str(i) for i in range(1,10)], *["lpt"+str(i) for i in range(1,10)]}:
            raise ValueError("标识须以小写字母开头，最多 48 位，可含数字、下划线和连字符，请避开系统保留名")
        code = kind in ("solvers", "animations")
        if code and name in wb.plugins(kind):
            raise FileExistsError(name)
        base = wb.UPLOADS / kind if code else wb.DATA / kind
        with TemporaryDirectory(dir=base) as tmp:
            path = Path(tmp) / "upload"
            file.save(path)
            if code:
                if Path(file.filename).suffix.lower() != ".py" or request.form.get("trusted") != "yes":
                    raise ValueError("请上传可信的 .py 文件并确认来源")
                validate_code(path, kind)
                dest = base / (name + ".py")
                with dest.open("xb") as f:
                    f.write(path.read_bytes())
            else:
                with Image.open(path) as img:
                    if wb.STATE != wb.ROOT and img.width * img.height > 32_000_000:
                        raise ValueError("服务器单张图片或 GIF 单帧上限为 3200 万像素")
                    ext = {"PNG": ".png", "JPEG": ".jpg", "WEBP": ".webp", "GIF": ".gif"}.get(img.format)
                    if not ext or (kind == "targets" and (img.format != "GIF" or img.n_frames < 2)):
                        raise ValueError("目标需要动态 GIF，原图支持 PNG/JPEG/WebP/GIF")
                    if kind == "sources" and getattr(img, "n_frames", 1) != 1:
                        raise ValueError("原图需要单帧图片")
                    for i in range(getattr(img, "n_frames", 1)):
                        img.seek(i)
                        img.load()
                staged = Path(tmp) / "asset"
                staged.mkdir()
                path.rename(staged / ("original" + ext))
                dest = base / name
                if dest.exists():
                    raise FileExistsError(name)
                staged.rename(dest)
        flash("已添加 " + name)
    except FileExistsError:
        flash("标识已存在，请使用新名称")
    except (ValueError, OSError, SyntaxError, KeyError) as exc:
        flash("上传失败 · " + str(exc))
    return redirect(url_for("index", page="algorithms" if kind in ("solvers", "animations") else "assets"))


@app.post("/run")
def start():
    action = request.form["action"]
    if action not in {"solve", "render", "evaluate", "all"}:
        abort(400)
    try:
        config = {k: type(v)(request.form.get(k, v)) for k, v in wb.DEFAULT.items()}
        config["close_loop"] = request.form.get("close_loop") == "on"
        parent = request.form.get("parent") if action in ("render", "evaluate") else None
        if action in ("render", "evaluate") and parent not in wb.runs():
            raise ValueError("请先选择一份已保存的排列")
        if wb.STATE != wb.ROOT:
            if sum("ended" not in job for job in jobs.values()) >= 6:
                raise ValueError("服务器队列已满，请等待当前实验完成")
            if not parent:
                c = config
                with Image.open(wb.assets("targets")[c["target"]]) as gif:
                    area = c["side"] ** 2 if c["side"] else gif.width * gif.height
                    if not 1 <= c["frames"] <= gif.n_frames:
                        raise ValueError("请选择有效的目标帧数")
                if area > 65536 or area * c["frames"] > 2_000_000 or c["sweeps"] > 64:
                    raise ValueError("服务器每帧最多 65536 像素，总计最多 200 万像素，最多 64 轮。请降低规格或在本机运行。")
    except ValueError as exc:
        flash(str(exc))
        return redirect(url_for("index", page="experiment"))
    task = uuid4().hex[:10]
    phases = {"all": ["求解", "渲染", "导出", "评测"], "solve": ["求解"],
              "render": ["渲染", "导出"], "evaluate": ["评测"]}
    display = wb.runs()[parent]["config"].copy() if parent else config
    if action == "render":
        display["animation"] = config["animation"]
    jobs[task] = dict(config=display, started=time(), steps=["排队", "准备素材", *phases[action], "完成"], current="排队", error="", result="")
    def advance(stage, **details):
        jobs[task] = jobs[task] | {"current": stage} | details
    def run():
        try:
            advance("准备素材")
            key = wb.execute(config, action, parent, advance)
            advance("完成", result=key, ended=time())
        except Exception as exc:
            advance(jobs[task]["current"], error=str(exc) or type(exc).__name__, ended=time())
    worker.submit(run)
    return redirect(url_for("index", page="queue"))


if __name__ == "__main__":
    wb.summarize()
    app.run(host="127.0.0.1", port=int(os.environ.get("NAILIFY_PORT", 5051)), debug=False)

