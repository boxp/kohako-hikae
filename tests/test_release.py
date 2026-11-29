"""仕様「公開と配布」P2・P3 の例（BOXP-798）。期待値は仕様の表から取る。

scripts/release.sh TAG OUT_DIR を、リポジトリの写し（plugin.yaml の version だけ変えたものを含む）に流す。
"""
import hashlib
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BODY = ["plugin.yaml", "__init__.py", "core.py"]
SHIPPED = sorted(f"kohako-hikae/{n}" for n in BODY + ["LICENSE"])


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class Release(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.src = self.tmp / "src"
        self.src.mkdir()
        for name in BODY + ["LICENSE"]:
            shutil.copy2(ROOT / name, self.src / name)
        (self.src / "scripts").mkdir()
        shutil.copy2(ROOT / "scripts" / "release.sh", self.src / "scripts" / "release.sh")

    def run_release(self, tag, out):
        return subprocess.run(["bash", str(self.src / "scripts" / "release.sh"), tag, str(out)],
                              capture_output=True, text=True)

    def version(self):
        for line in (self.src / "plugin.yaml").read_text(encoding="utf-8").splitlines():
            if line.startswith("version:"):
                return line.split(":", 1)[1].strip().strip('"')
        self.fail("plugin.yaml に version が無い")

    def test_matching_tag_makes_tar_of_four_files_and_sums(self):
        v = self.version()
        out = self.tmp / "out"
        r = self.run_release(f"v{v}", out)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["SHA256SUMS", f"kohako-hikae-{v}.tar.gz"])
        tar = out / f"kohako-hikae-{v}.tar.gz"
        with tarfile.open(tar) as t:
            members = t.getmembers()
            self.assertEqual(sorted(m.name for m in members), SHIPPED)
            for m in members:
                self.assertTrue(m.isfile(), m.name)
                self.assertEqual(t.extractfile(m).read(), (ROOT / Path(m.name).name).read_bytes(), m.name)
        sums = dict(reversed(line.split("  ", 1)) for line in (out / "SHA256SUMS").read_text().splitlines())
        self.assertEqual(sorted(sums), sorted(BODY + [tar.name]))
        self.assertEqual(sums[tar.name], sha(tar))
        for name in BODY:
            self.assertEqual(sums[name], sha(ROOT / name), name)

    def test_same_commit_gives_same_bytes(self):
        v = self.version()
        a, b = self.tmp / "a", self.tmp / "b"
        self.assertEqual(self.run_release(f"v{v}", a).returncode, 0)
        for name in BODY + ["LICENSE"]:  # 時刻が違っても同じ byte になること
            (self.src / name).touch()
        self.assertEqual(self.run_release(f"v{v}", b).returncode, 0)
        self.assertEqual(sha(a / f"kohako-hikae-{v}.tar.gz"), sha(b / f"kohako-hikae-{v}.tar.gz"))
        self.assertEqual((a / "SHA256SUMS").read_bytes(), (b / "SHA256SUMS").read_bytes())

    def test_tag_that_differs_from_plugin_version_fails_and_makes_nothing(self):
        text = (self.src / "plugin.yaml").read_text(encoding="utf-8")
        (self.src / "plugin.yaml").write_text(text.replace(f'version: "{self.version()}"', 'version: "0.1.0"'), encoding="utf-8")
        out = self.tmp / "out"
        r = self.run_release("v0.2.0", out)
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(out.exists() and any(out.iterdir()))

    def test_malformed_tags_fail_and_make_nothing(self):
        v = self.version()
        for tag in [v, "v0.1", f"v{v}-rc1", f"V{v}", "", f"v{v} "]:
            out = self.tmp / f"out-{abs(hash(tag))}"
            r = self.run_release(tag, out)
            self.assertNotEqual(r.returncode, 0, repr(tag))
            self.assertFalse(out.exists() and any(out.iterdir()), repr(tag))

    def test_missing_body_file_fails_and_makes_nothing(self):
        (self.src / "LICENSE").unlink()
        out = self.tmp / "out"
        r = self.run_release(f"v{self.version()}", out)
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(out.exists() and any(out.iterdir()))


if __name__ == "__main__":
    unittest.main()
