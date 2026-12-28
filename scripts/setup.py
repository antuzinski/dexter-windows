"""Install the pinned runtime into this checkout, keeping browser state outside Git."""

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "work"
RUNTIME = WORK / "runtime"
BRIDGE = ROOT / "windows/mcp/bridge"
PINS = json.loads((ROOT / "versions.json").read_text(encoding="utf-8-sig"))
BROWSER_MODEL = "dexter-tcq3-v2.bin"
MODEL_HASH = "bff861655154cd05ce25fca114bb241a93ee7e334de3ab94256af7a2a943f88b"


def checked(path, expected):
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
            raise ValueError(f"SHA-256 mismatch for {path.name}")


def download(url, name, digest):
    target = RUNTIME / name
    if not target.exists():
        part = target.with_suffix(target.suffix + ".part")
        with urllib.request.urlopen(url, timeout=120) as resp, part.open("wb") as stream:
            shutil.copyfileobj(resp, stream, 1024 * 1024)
        checked(part, digest)
        part.replace(target)
    checked(target, digest)
    return target


def run(*args):
    subprocess.run(args, check=True, cwd=ROOT)


def client():
    RUNTIME.mkdir(exist_ok=True, parents=True)
    tag = PINS["dexter"]["tag"]
    wheel = f"dexter_interfaces-{tag[1:]}-py3-none-any.whl"
    sdk = download(
        f"https://github.com/Steelman-Labs/dexter/releases/download/{tag}/{wheel}",
        wheel,
        PINS["dexter"]["sha256"],
    )
    run(
        sys.executable,
        "-m",
        "pip",
        "install",
        "--no-deps",
        "--no-index",
        "--upgrade",
        "--target",
        RUNTIME / "lib",
        sdk,
    )
    tag = PINS["dexterity"]["tag"]
    name = f"dexterity-{tag[1:]}.zip"
    bundle = download(
        f"https://github.com/iamwavecut/Dexterity/releases/download/{tag}/{name}",
        name,
        PINS["dexterity"]["sha256"],
    )
    download(
        f"https://huggingface.co/WaveCut/Dexterity/resolve/main/{BROWSER_MODEL}", BROWSER_MODEL, MODEL_HASH
    )
    dest = WORK / "dexterity-extension"
    if (dest / "local.json").exists():
        raise RuntimeError("Close the Dexterity session before installing")
    with zipfile.ZipFile(bundle) as archive:
        if json.loads(archive.read("manifest.json"))["version"] != tag[1:]:
            raise ValueError("Unexpected Dexterity manifest")
        archive.extractall(dest)
    for file in ("local.js", "local.html"):
        shutil.copyfile(BRIDGE / file, dest / file)
    with (dest / "background.js").open("a", encoding="utf8") as worker:
        worker.write("\n" + (BRIDGE / "worker.js").read_text(encoding="utf8"))
    print("Dexterity bridge installed")


def checkout(path, repo, commit):
    if not path.exists():
        run("git", "init", "-q", path)
    if subprocess.check_output(["git", "-C", path, "status", "--porcelain"]).strip():
        raise RuntimeError(f"Local changes in {path}")
    run("git", "-C", path, "fetch", "--depth=1", f"https://github.com/{repo}.git", commit)
    run("git", "-C", path, "checkout", "--detach", commit)


def server():
    checkout(RUNTIME / "src", "Steelman-Labs/dexter", PINS["dexter"]["commit"])
    checkout(
        WORK / "dexter-community", "Pirog17000/dexter-windows", "9bb49333fa2be8f089859dabdd3e549161187e53"
    )
    env = WORK / "dexter-env"
    run(sys.executable, "-m", "venv", env)
    src = RUNTIME / "src/src"
    run(env / "Scripts/python.exe", "-m", "pip", "install", src / "interfaces", src / "server")
    run(
        env / "Scripts/hf.exe",
        "download",
        "SteelmanLabs/Dexter-1-0.8B",
        "--revision",
        "af3ca1d275c6dbde87c8848fa14e76214d22e91e",
        "--local-dir",
        WORK / "dexter-model",
    )
    checked(
        WORK / "dexter-model/pretrained_model/model.safetensors",
        "55ba0e092d13f1369c4c2966d5d9c35be05011b38d0451a3bd19b5839fa13639",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--with-server", action="store_true")
    args = parser.parse_args()
    client()
    if args.with_server:
        server()
