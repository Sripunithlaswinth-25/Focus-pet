"""Self-update from GitHub Releases.

The exe asks GitHub for the newest release, downloads DesktopPet.exe, checks its
SHA-256, swaps itself for the new file and starts again. Settings live in
%APPDATA%, so they survive every update.
"""
import hashlib
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request

from build_info import REPO, VERSION

ASSET = "DesktopPet.exe"
MAX_BYTES = 200 * 1024 * 1024


def can_update():
    """Only the packaged exe can replace itself, and it needs to know its repo."""
    return bool(REPO) and getattr(sys, "frozen", False)


def version_tuple(text):
    parts = []
    for piece in str(text).strip().lstrip("vV").split("."):
        digits = "".join(ch for ch in piece if ch.isdigit())
        parts.append(int(digits or 0))
    return tuple((parts + [0, 0, 0])[:3])


def _open(url):
    req = urllib.request.Request(url, headers={
        "User-Agent": "DesktopPet-Updater",
        "Accept": "application/vnd.github+json" if "api.github.com" in url else "*/*",
    })
    return urllib.request.urlopen(req, timeout=20)


def latest_release():
    """Return (version, url, sha256) when a newer release exists, else None."""
    try:
        with _open(f"https://api.github.com/repos/{REPO}/releases/latest") as r:
            data = json.load(r)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:          # nothing published yet
            return None
        raise
    tag = data.get("tag_name", "")
    if version_tuple(tag) <= version_tuple(VERSION):
        return None
    assets = {a.get("name"): a for a in data.get("assets", [])}
    exe = assets.get(ASSET)
    if exe is None:
        return None
    digest = str(exe.get("digest") or "")
    sha = digest[7:] if digest.startswith("sha256:") else ""
    if not sha and ASSET + ".sha256" in assets:
        with _open(assets[ASSET + ".sha256"]["browser_download_url"]) as r:
            sha = r.read(200).decode("ascii", "ignore").split()[0]
    url = exe.get("browser_download_url", "")
    if len(sha) != 64 or not url.startswith("https://github.com/"):
        raise ValueError("The release has no usable checksum, so it was not installed.")
    return tag.lstrip("vV"), url, sha.lower()


def download(url, sha256, target=None):
    """Download the new exe next to the running one and verify it."""
    target = target or sys.executable
    new = target + ".new"
    h = hashlib.sha256()
    size = 0
    try:
        with _open(url) as r, open(new, "wb") as f:
            while True:
                chunk = r.read(64 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_BYTES:
                    raise ValueError("The download is unexpectedly large.")
                h.update(chunk)
                f.write(chunk)
        if h.hexdigest() != sha256:
            raise ValueError("The download is damaged (checksum mismatch).")
    except Exception:
        if os.path.exists(new):
            os.remove(new)
        raise
    return new


def swap(new, target):
    """Windows lets a running exe be renamed, though not overwritten."""
    old = target + ".old"
    if os.path.exists(old):
        os.remove(old)
    os.rename(target, old)
    try:
        os.rename(new, target)
    except OSError:
        os.rename(old, target)
        raise


def restart(target=None):
    env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")
    subprocess.Popen([target or sys.executable, "--after-update"], env=env, close_fds=True)


def cleanup():
    """Delete the previous version left behind by the last update."""
    if not getattr(sys, "frozen", False):
        return
    for suffix in (".old", ".new"):
        try:
            os.remove(sys.executable + suffix)
        except OSError:
            pass
