"""Host-managed updater. Install a reviewed copy in /opt/nailify/admin, never run from the checkout."""
from http.client import HTTPConnection, HTTPException
from pathlib import Path
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

BASE = Path("/opt/nailify")
ADMIN = BASE / "admin"
RELEASES = BASE / "releases"
CURRENT = BASE / "current"
PREVIOUS = BASE / "previous"
SWITCHING = Path("/run/nailify-update/switching")
REMOTE = "https://github.com/peijiewu55/nailify.git"
GIT = ["runuser", "-u", "nailify-update", "--", "env", "GIT_TERMINAL_PROMPT=0",
       "git", "-C", "/var/cache/nailify-update/repo.git"]
SERVICES = ["nailify-gallery.service", "nailify-workbench.service"]


def release(sha):
    if not re.fullmatch("[0-9a-f]{40}", sha):
        raise ValueError("Invalid release ID")
    return RELEASES / sha


def target(link):
    if not link.is_symlink():
        return None
    dest = link.resolve(strict=True)
    if release(dest.name) != dest:
        raise ValueError("Invalid release directory")
    return dest


def point(link, dest):
    tmp = link.with_suffix(".new")
    tmp.unlink(missing_ok=True)
    tmp.symlink_to(dest)
    tmp.replace(link)


def fetch():
    # A small ref advertisement can arrive slowly. Retry stalled transfers without
    # changing global Git settings or installing a stale cache after a failure.
    deadline = time.monotonic() + 900
    for attempt, protocol in enumerate(("HTTP/1.1", "HTTP/2", "HTTP/1.1"), 1):
        command = GIT + ["-c", "http.version=" + protocol, "-c", "http.lowSpeedLimit=1",
                         "-c", "http.lowSpeedTime=30", "fetch", "--no-tags",
                         "--no-recurse-submodules", REMOTE, "refs/heads/main:refs/heads/main"]
        result = subprocess.run(command, timeout=max(1, deadline - time.monotonic()))
        if result.returncode == 0:
            break
        if attempt == 3 or time.monotonic() >= deadline:
            raise SystemExit("Fetch failed, keeping the active release until the next check")
        print(f"Fetch attempt {attempt} failed, retrying", flush=True)
        time.sleep(3 * attempt)
    sha = subprocess.check_output(GIT + ["rev-parse", "--verify", "refs/heads/main^{commit}"],
                                  text=True).strip()
    return release(sha)


def build(dest):
    if dest.exists():
        return
    print("Checking", dest.name, flush=True)
    with tempfile.TemporaryDirectory(dir=RELEASES) as tmp, tempfile.NamedTemporaryFile(
            dir=RELEASES, suffix=".tar") as archive:
        stage = Path(tmp)
        subprocess.run(GIT + ["archive", "--format=tar", dest.name], stdout=archive, check=True)
        os.chmod(archive.name, 0o644)
        (stage / ".revision").write_text(dest.name, encoding="ascii")
        shutil.chown(stage, user="nailify-build")
        stage.chmod(0o755)
        # Only the restricted builder imports repository Python. No network or private data.
        subprocess.run([
            "systemd-run", "--quiet", "--wait", "--pipe", "--collect", "--uid=nailify-build",
            "--working-directory=" + tmp, "-p", "PrivateNetwork=yes", "-p", "PrivateTmp=yes",
            "-p", "ProtectHome=yes", "-p", "ProtectSystem=strict", "-p", "ReadWritePaths=" + tmp,
            "-p", "NoNewPrivileges=yes", "-p", "InaccessiblePaths=/var/lib/nailify",
            "-p", "MemoryMax=570M", "-p", "TasksMax=32", "-p", "RuntimeMaxSec=180",
            "--setenv=PYTHONPATH=/opt/nailify/packages", "--setenv=PYTHONDONTWRITEBYTECODE=1",
            "--setenv=OPENBLAS_NUM_THREADS=1", "--setenv=OMP_NUM_THREADS=1",
            "/usr/bin/python3", str(ADMIN / "prepare.py"), archive.name], check=True)
        stage.rename(dest)


def request(port, path):
    connection = HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        connection.request("GET", path)
        response = connection.getresponse()
        return response.status, response.getheader("X-Nailify-Revision"), response.read()
    finally:
        connection.close()


def restart(dest):
    point(CURRENT, dest)
    subprocess.run(["systemctl", "restart", *SERVICES], check=True, timeout=90)
    deadline = time.monotonic() + 35
    while time.monotonic() < deadline:
        try:
            checks = [(80, "/", 200), (80, "/compare", 200), (80, "/tasks", 403),
                      (5051, "/experiment", 200), (5051, "/tasks", 200)]
            if all(request(port, page)[:2] == (status, dest.name) for port, page, status in checks):
                return
        except (OSError, HTTPException):
            pass
        time.sleep(1)
    raise RuntimeError(f"Health checks failed for {dest.name}")


def activate(dest):
    old = target(CURRENT)
    if old == dest:
        print("Already current", dest.name)
        return
    previous = target(PREVIOUS)
    SWITCHING.parent.mkdir(exist_ok=True)
    SWITCHING.touch()
    try:
        status, _, tasks = request(5051, "/tasks")
        if status != 200 or b'data-active="1"' in tasks:
            print("Workbench busy, deferring update")
            return
        try:
            restart(dest)
        except Exception:
            if old is not None:
                print("Restoring", old.name, flush=True)
                restart(old)
            else:
                CURRENT.unlink(missing_ok=True)
            raise
        if old is not None:
            point(PREVIOUS, old)
        print("Live", dest.name, flush=True)
    finally:
        SWITCHING.unlink(missing_ok=True)
    # Only prune a retired release managed by this updater. Never walk private storage.
    if previous and previous not in (old, dest):
        shutil.rmtree(previous)


if __name__ == "__main__":
    if sys.argv[1:] == ["--rollback"]:
        dest = target(PREVIOUS)
        if not dest:
            raise SystemExit("No previous release")
        activate(dest)
    elif sys.argv[1:] in ([], ["--prepare"]):
        dest = fetch()
        build(dest)
        if not sys.argv[1:]:
            activate(dest)
    else:
        raise SystemExit("Usage: update.py [--prepare|--rollback]")
