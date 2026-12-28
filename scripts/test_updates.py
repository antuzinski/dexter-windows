import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import updates as u


class Checks(unittest.TestCase):
    def setUp(self):
        self.pins = json.loads(u.PINS.read_text(encoding="utf-8-sig"))

    def fake(self, repo, path=""):
        if path:
            return {"sha": "a" * 40}
        name = (
            "dexter_interfaces-9.0.0-py3-none-any.whl" if repo.endswith("/dexter") else "dexterity-9.0.0.zip"
        )
        return dict(
            tag_name="v9.0.0",
            draft=False,
            prerelease=False,
            assets=[dict(name=name, digest="sha256:" + "b" * 64)],
        )

    def test_candidate(self):
        candidate = u.upstream(self.pins, self.fake)
        self.assertEqual(candidate["dexter"]["commit"], "a" * 40)
        self.assertEqual(candidate["dexterity"]["tag"], "v9.0.0")
        self.assertEqual(candidate["release"], self.pins["release"])
        self.assertEqual(candidate, u.upstream(candidate, self.fake))
        candidate["dexter"]["sha256"] = "c" * 64
        with self.assertRaises(ValueError):
            u.upstream(candidate, self.fake)

    def test_versions(self):
        self.assertGreater(u.version("v1.10.0"), u.version("v1.9.9"))
        for bad in ["v2.0.0-rc1", "../file", "v1.2.3;exit"]:
            with self.assertRaises(ValueError):
                u.version(bad)
        with self.assertRaises(ValueError):
            u.stable(dict(tag_name="v2.0.0", draft=False, prerelease=True))

    def test_stage(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            data = {
                "assets": [
                    {
                        "name": "dexter-windows-v2.0.0.zip",
                        "digest": "sha256:" + hashlib.sha256(b"ok").hexdigest(),
                    }
                ]
            }
            with self.assertRaises(ValueError):
                u.stage(data, "v2.0.0", folder, lambda *a, **kw: io.BytesIO(b"bad"))
            self.assertFalse(list(folder.iterdir()))
            target = u.stage(data, "v2.0.0", folder, lambda *a, **kw: io.BytesIO(b"ok"))
            self.assertEqual(target.read_bytes(), b"ok")
            self.assertEqual(u.stage(data, "v2.0.0", folder, None), target)

    def test_no_downgrade(self):
        with patch.object(u, "api", return_value=dict(tag_name="v0.0.1", draft=False, prerelease=False)):
            self.assertNotIn("archive", u.check(self.pins, True))


if __name__ == "__main__":
    unittest.main()
