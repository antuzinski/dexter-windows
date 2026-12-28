import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / "work"
PINS = json.loads((ROOT / "versions.json").read_text(encoding="utf-8-sig"))
DEXTER = PINS["dexter"]["tag"][1:]
DEXTERITY = PINS["dexterity"]["tag"][1:]
