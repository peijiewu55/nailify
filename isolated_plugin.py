"""Run a server-uploaded plugin in Bubblewrap, exchanging only bounded raw arrays."""
import contextlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory, TemporaryFile

import numpy as np
from PIL import Image

LIMIT = 192 * 1024 * 1024
TIMEOUT = 900


def worker(kind):
    import importlib.util
    import resource

    resource.setrlimit(resource.RLIMIT_FSIZE, (LIMIT, LIMIT))
    resource.setrlimit(resource.RLIMIT_AS, (680 * 1024 ** 2,) * 2)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    source = np.load("/job/source.npy", allow_pickle=False)
    other = np.load("/job/other.npy", allow_pickle=False)
    config = json.loads(Path("/job/config.json").read_text())
    output = sys.stdout.buffer
    with contextlib.redirect_stdout(sys.stderr):
        spec = importlib.util.spec_from_file_location("uploaded", "/job/plugin.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        if kind == "solve":
            result = np.asarray(module.solve(source, other, config))
            if result.dtype.kind not in "iu" or result.shape != (len(other), source.size // 3):
                raise ValueError("Invalid assignment shape or type")
            output.write(result.astype("<i8", copy=False).tobytes())
        else:
            clips = module.render(source, other, config)
            for name in ("laugh", "roundtrip"):
                frames, delays = clips[name]
                if not frames or len(frames) != len(delays):
                    raise ValueError("Invalid frame count")
                output.write(json.dumps([int(d) for d in delays]).encode() + b"\n")
                for frame in frames:
                    if frame.size != source.shape[1::-1] or frame.mode != "RGB":
                        raise ValueError("Invalid RGB frame")
                    output.write(frame.tobytes())


def unpack(stream, kind, source, count):
    """Never unpickle or execute output from an uploaded Python file."""
    size = source.size
    if kind == "solve":
        expected = count * (size // 3) * 8
        payload = stream.read(expected + 1)
        if len(payload) != expected:
            raise ValueError("求解结果大小不符")
        return np.frombuffer(payload, dtype="<i8").reshape(count, -1).copy()
    clips = {}
    for name in ("laugh", "roundtrip"):
        delays = json.loads(stream.readline(65536))
        if (not isinstance(delays, list) or not 1 <= len(delays) <= 4096
                or any(type(d) is not int or not 1 <= d <= 655350 for d in delays)
                or len(delays) * size > LIMIT):
            raise ValueError("动画帧数或时长无效")
        frames = [Image.frombytes("RGB", source.shape[1::-1], stream.read(size)) for _ in delays]
        clips[name] = frames, delays
    if stream.read(1):
        raise ValueError("动画输出含额外数据")
    return clips


class Uploaded:
    def __init__(self, path):
        self.path = path

    def solve(self, source, targets, config):
        return self._invoke("solve", source, targets, config)

    def render(self, source, assignments, durations):
        return self._invoke("render", source, assignments, list(map(int, durations)))

    def _invoke(self, kind, source, other, config):
        with TemporaryDirectory() as tmp, TemporaryFile() as output, TemporaryFile() as errors:
            job = Path(tmp)
            shutil.copyfile(self.path, job / "plugin.py")
            np.save(job / "source.npy", source, allow_pickle=False)
            np.save(job / "other.npy", other, allow_pickle=False)
            (job / "config.json").write_text(json.dumps(config, allow_nan=False))
            command = [
                "/usr/bin/bwrap", "--unshare-all", "--unshare-user", "--die-with-parent",
                "--new-session", "--cap-drop", "ALL", "--clearenv", "--dev", "/dev",
                "--ro-bind", "/usr/bin", "/usr/bin", "--ro-bind", "/usr/lib", "/usr/lib",
                "--ro-bind", "/usr/lib64", "/usr/lib64", "--symlink", "usr/lib", "/lib",
                "--symlink", "usr/lib64", "/lib64", "--tmpfs", "/tmp", "--ro-bind", tmp, "/job",
                "--ro-bind", os.path.realpath(__file__), "/worker.py",
                "--ro-bind", "/opt/nailify/packages", "/packages", "--setenv", "PYTHONPATH", "/packages",
                "--setenv", "OPENBLAS_NUM_THREADS", "1", "--setenv", "OMP_NUM_THREADS", "1",
                "--chdir", "/job", "--", "/usr/bin/python3", "-B", "/worker.py", kind,
            ]
            try:
                result = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=output,
                                        stderr=errors, timeout=TIMEOUT)
            except subprocess.TimeoutExpired as exc:
                raise ValueError("上传算法运行超过 15 分钟") from exc
            if result.returncode:
                errors.seek(max(0, errors.tell() - 512))
                raise ValueError("上传算法运行失败 · " + errors.read(512).decode("utf-8", "replace"))
            output.seek(0)
            return unpack(output, kind, source, len(other))


if __name__ == "__main__":
    worker(sys.argv[1])
