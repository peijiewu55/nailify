"""Regression checks for the public demo. Run python -m unittest discover -s tests."""
import hashlib
from io import BytesIO
from pathlib import Path
import tempfile
import unittest

from PIL import Image, ImageChops

from web.app import app
from web.demo import DATA, export, presentation, read


class DemoTests(unittest.TestCase):
    def test_only_public_samples(self):
        client = app.test_client()
        manifest, files = presentation()
        self.assertEqual(client.get("/demo").status_code, 200)
        self.assertEqual(client.get("/demo/files/run.json").status_code, 404)
        self.assertEqual(len(manifest["cases"]), 6)
        for rows in [manifest["runs"], manifest["averages"], *manifest["cases"].values()]:
            self.assertEqual(set(rows), set(manifest["solvers"]))
        for asset in manifest["assets"].values():
            name = asset["file"]
            response = client.get("/demo/files/" + name)
            self.assertEqual(response.data, files[name])
            self.assertEqual(len(response.data), asset["size"])
            self.assertEqual(hashlib.sha256(response.data).hexdigest(), name.split(".")[0])

    def test_gif_pixels_and_timing(self):
        manifest, files = presentation()
        paths = {"target": DATA / "targets/nailong-laugh/original.gif"}
        for key in read(DATA / "featured.json"):
            folder = DATA / key
            config = read(folder / "run.json")["config"]
            if config["solver"] in manifest["solvers"] and config["animation"] == "soft" and (
                    key.startswith("sources/sunflower/") and config["target"] == "nailong-laugh"
                    and config["frames"] == 86):
                paths.setdefault(config["solver"], folder / "roundtrip.gif")
        for name, path in paths.items():
            with self.subTest(name=name), Image.open(path) as gif:
                asset = manifest["assets"][name]
                cols, w, h, delays = asset["timeline"]
                self.assertEqual(len(delays), gif.n_frames)
                self.assertEqual(sum(delays), 4300 if name == "target" else 8950)
                sheet = Image.open(BytesIO(files[asset["file"]])).convert("RGB")
                for i, delay in enumerate(delays):
                    gif.seek(i)
                    self.assertEqual(delay, gif.info["duration"])
                    x, y = i % cols * w, i // cols * h
                    frame = sheet.crop((x, y, x+w, y+h))
                    self.assertIsNone(ImageChops.difference(gif.convert("RGB"), frame).getbbox(), i)

    def test_standalone_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "demo.html"
            export(dest)
            html = dest.read_text(encoding="utf-8")
            self.assertIn('id="pack"', html)
            self.assertNotIn('src="/static/', html)
            self.assertNotIn('href="/static/', html)
