"""Track upstream stable releases and stage verified Windows bundles without executing them."""

import argparse
import copy
import hashlib
import json
import os
import re
import shutil
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PINS = ROOT / "versions.json"
PROJECT = "antuzinski/dexter-windows"
ORIGINALS = {"dexter": "Steelman-Labs/dexter", "dexterity": "iamwavecut/Dexterity"}
CACHE = ROOT / "work/updates"


def version(tag):
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag):
        raise ValueError(f"Unexpected stable tag {tag!r}")
    return tuple(map(int, tag[1:].split(".")))


def api(repo, path="releases/latest"):
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "dexter-windows-update-check"}
    if os.getenv("GITHUB_ACTIONS") == "true" and os.getenv("GH_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["GH_TOKEN"]
    req = urllib.request.Request(f"https://api.github.com/repos/{repo}/{path}", headers=headers)
    with urllib.request.urlopen(req, timeout=25) as response:
        return json.load(response)


def stable(data):
    if data["draft"] or data["prerelease"]:
        raise ValueError("Expected a published stable release")
    tag = data["tag_name"]
    version(tag)
    return tag


def digest(data, name):
    asset = next((a for a in data["assets"] if a["name"] == name), None)
    if not asset or not re.fullmatch(r"sha256:[a-f0-9]{64}", asset.get("digest") or ""):
        raise ValueError(f"Missing SHA-256 for {name}")
    return asset["digest"][7:]


def upstream(pins, fetch=api):
    updated = copy.deepcopy(pins)
    for key, repo in ORIGINALS.items():
        data = fetch(repo)
        tag = stable(data)
        if version(tag) < version(pins[key]["tag"]):
            raise ValueError(f"{repo} latest release moved backwards")
        if key == "dexter":
            name = f"dexter_interfaces-{tag[1:]}-py3-none-any.whl"
            sha = fetch(repo, "commits/" + tag)["sha"]
            if not re.fullmatch("[0-9a-f]{40}", sha):
                raise ValueError("Invalid source revision")
            updated[key]["commit"] = sha
        else:
            name = f"dexterity-{tag[1:]}.zip"
        updated[key].update(tag=tag, sha256=digest(data, name))
        if tag == pins[key]["tag"] and updated[key] != pins[key]:
            raise ValueError(f"Previously pinned asset or commit changed for {repo}")
    return updated


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf8", delete=False) as out:
        json.dump(value, out, indent=2)
        out.write("\n")
    Path(out.name).replace(path)


def stage(data, tag, folder, opener=urllib.request.urlopen):
    name = f"dexter-windows-{tag}.zip"
    expected = digest(data, name)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / name
    if target.exists():
        with target.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() == expected:
                return target
        raise ValueError("Cached package digest mismatch")
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as out:
        part = Path(out.name)
    try:
        url = f"https://github.com/{PROJECT}/releases/download/{tag}/{name}"
        with opener(url, timeout=60) as stream, part.open("wb") as out:
            shutil.copyfileobj(stream, out)
        with part.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                raise ValueError("Downloaded package digest mismatch")
        part.replace(target)
        return target
    finally:
        part.unlink(missing_ok=True)


def check(pins, download=False, originals=False):
    data = api(PROJECT)
    latest = stable(data)
    result = {
        "installed": pins["release"],
        "latest": latest,
        "url": f"https://github.com/{PROJECT}/releases/tag/{latest}",
    }
    if version(latest) > version(pins["release"]) and download:
        result["archive"] = str(stage(data, latest, CACHE))
    if originals:
        found = upstream(pins)
        result["upstream"] = {k: {"installed": pins[k]["tag"], "latest": found[k]["tag"]} for k in ORIGINALS}
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--candidate", action="store_true", help="Maintainer: update upstream pins in a review checkout"
    )
    parser.add_argument("--originals", action="store_true")
    parser.add_argument(
        "--stage", action="store_true", help="Save the verified ZIP when a newer stable build exists"
    )
    parser.add_argument("--daily", action="store_true")
    args = parser.parse_args()
    pins = json.loads(PINS.read_text(encoding="utf-8-sig"))
    if args.candidate:
        result = upstream(pins)
        if result != pins:
            write_json(PINS, result)
        print(json.dumps(result, indent=2))
        return
    status = CACHE / "status.json"
    if args.daily and (
        (ROOT / "work/updates.disabled").exists()
        or (status.exists() and time.time() - status.stat().st_mtime < 86400)
    ):
        return
    try:
        result = check(pins, args.stage, args.originals)
    except Exception as error:
        write_json(CACHE / "error.json", {"time": int(time.time()), "error": str(error)})
        raise
    write_json(status, dict(result, checked=int(time.time())))
    (CACHE / "error.json").unlink(missing_ok=True)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
