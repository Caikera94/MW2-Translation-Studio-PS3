# -*- coding: utf-8 -*-
"""Troca dos vídeos do jogo (legal.bik, intro_credits_load.bik) pelo instalador: instalar, reinstalar e restaurar."""
import hashlib
import json
import os
import re
import sys
import tempfile
import types
import unittest
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from studio_common import bik_problem  # noqa: E402

EN, PT = b"BIKi-original", b"BIKi-traduzido"


def _installer():
    with open(os.path.join(ROOT, "installer_template.py"), encoding="utf-8") as f:
        code = re.sub(r"__(WINDOW_TITLE|WIZARD_HEADER_TITLE|TRANSLATION_VERSION|AUTHOR_NAME|DISCORD_\w+?|DEV_DEFAULT_\w+?)__",
                      "''", f.read())
    mod = types.ModuleType("instalador_teste")
    exec(compile(code, "installer_template.py", "exec"), mod.__dict__)
    inst = mod.MW2ClassicInstaller.__new__(mod.MW2ClassicInstaller)
    inst._append_log = lambda msg: None
    return inst


class TestVideo(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = os.path.join(self.tmp.name, "USRDIR")
        os.makedirs(self.dir)
        self.video = os.path.join(self.dir, "legal.bik")
        self._write(self.video, EN)
        self.payload = os.path.join(self.tmp.name, "p.dat")
        with zipfile.ZipFile(self.payload, "w") as zf:
            zf.writestr("videos/legal.bik", PT)
        self.info = {"name": "legal.bik", "sha1": hashlib.sha1(PT).hexdigest()}
        self.inst = _installer()

    @staticmethod
    def _write(path, data):
        with open(path, "wb") as f:
            f.write(data)

    def _read(self):
        with open(self.video, "rb") as f:
            return f.read()

    def _run(self, mode):
        return self.inst._process_video(mode, self.dir, self.payload, self.info)

    def test_install_reinstall_restore(self):
        self.assertTrue(self._run("install"))
        self.assertEqual(self._read(), PT)
        self.assertTrue(self._run("install"))       # reinstalar não troca a cópia do original pela traduzida
        self.assertTrue(self._run("restore"))
        self.assertEqual(self._read(), EN)
        self.assertEqual([f for _d, _s, fs in os.walk(self.dir) for f in fs], ["legal.bik"])

    def test_missing_video_is_skipped(self):
        os.remove(self.video)
        self.assertFalse(self._run("install"))
        self.assertFalse(os.path.exists(self.video))

    def test_corrupt_payload_keeps_original(self):
        self.info["sha1"] = "0" * 40
        with self.assertRaises(RuntimeError):
            self._run("install")
        self.assertEqual(self._read(), EN)

    def test_space_counts_backup_and_new_file(self):
        with zipfile.ZipFile(self.payload, "a") as zf:
            zf.writestr("manifest.json", json.dumps({"videos": [dict(self.info, size=len(PT)), {"name": "x.bik", "size": 9}]}))
        need = lambda mode: self.inst._video_space_needed(mode, self.dir, self.payload)
        self.assertEqual(need("install"), len(EN) + len(PT) + len(PT) - len(EN))
        self.assertEqual(need("restore"), 0)
        self._run("install")
        self.assertEqual(need("install"), len(PT))      # a cópia do original já existe
        self.assertEqual(need("restore"), len(EN))

    def test_payload_without_the_video_keeps_original(self):
        self.info["name"] = "outro.bik"
        self._write(os.path.join(self.dir, "outro.bik"), EN)
        with self.assertRaises(RuntimeError):
            self._run("install")
        self.assertEqual(sorted(f for _d, _s, fs in os.walk(self.dir) for f in fs), ["legal.bik", "outro.bik"])

    def test_bik_check(self):
        self.assertTrue(bik_problem(self.video))
        self._write(self.video, b"BIKi" + (4).to_bytes(4, "little") + b"1234")
        self.assertEqual(bik_problem(self.video), "")


if __name__ == "__main__":
    unittest.main()
