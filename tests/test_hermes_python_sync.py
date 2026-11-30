"""テスト用 Python を Hermes の gateway に合わせる同期（BOXP-841）。

期待値は vault `Projects/kohako-hikae/ci-python-sync.md` の決まり Y1〜Y7 と「判断の表」から取る。
docker と gh は PATH に置いた偽物に置き換える（本物の image も GitHub も触らない）。git は本物を、
一時ディレクトリの bare リポジトリを origin にして使う。
"""
import json
import os
import shutil
import stat
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "hermes-python-sync.sh"
IMAGE = "ghcr.io/boxp/arch/hermes-agent:sha-5fcfa73"
DIGEST = "ghcr.io/boxp/arch/hermes-agent@sha256:" + "6a" * 32
SOURCE = textwrap.dedent(f"""\
    kustomize:
      images:
      - ghcr.io/boxp/arch/hermes-agent={IMAGE}
    """)
LAUNCHER = textwrap.dedent("""\
    #!/usr/bin/env bash
    root="$(cd "$(dirname "$self")/.." && pwd)"
    PYTHON="$root"/.venv/bin/python
    SITE="$root"/.venv/lib/python{series}/site-packages
    """)

# 偽の docker: 振る舞いは環境変数で決める。呼ばれた引数は FAKE_LOG に 1 行ずつ残す。
FAKE_DOCKER = r"""#!/usr/bin/env bash
printf 'docker %s\n' "$*" >> "$FAKE_LOG"
case "$1" in
  pull) [ "${FAKE_PULL_FAIL-}" = 1 ] && { echo "pull failed" >&2; exit 1; }; exit 0 ;;
  image) printf '%s\n' "$FAKE_DIGEST"; exit 0 ;;
  run)
    case "$*" in
      *--network\ none*) ;;
      *) echo "fake docker: network must be none" >&2; exit 9 ;;
    esac
    case "$*" in
      *"--entrypoint /opt/hermes/.venv/bin/python"*) printf '%s\n' "$FAKE_PY_OUT"; exit "${FAKE_PY_RC:-0}" ;;
      *"--entrypoint cat"*) printf '%s' "$FAKE_LAUNCHER"; exit 0 ;;
    esac ;;
esac
echo "fake docker: unexpected $*" >&2; exit 9
"""

# 偽の gh: 開いている同期 PR は FAKE_PRS（JSON）。head の commit に実行が有る workflow は FAKE_RUNS（空白区切り）。書き込みの呼び出しは FAKE_LOG に残す。
FAKE_GH = r"""#!/usr/bin/env bash
args="$*"; printf 'gh %s\n' "${args//$'\n'/ }" >> "$FAKE_LOG"
case "$1 $2" in
  "pr list") printf '%s\n' "${FAKE_PRS:-[]}"; exit 0 ;;
  "pr create") [ "${FAKE_CREATE_REFUSED-}" = 1 ] && { echo "GitHub Actions is not permitted to create or approve pull requests" >&2; exit 1; }
               echo "https://github.com/boxp/kohako-hikae/pull/99"; exit 0 ;;
  "pr edit"|"pr close") exit 0 ;;
  "workflow run") [ "${FAKE_DISPATCH_FAIL-}" = 1 ] && { echo "HTTP 500" >&2; exit 1; }; exit 0 ;;
  "run list") wf=""; while [ $# -gt 0 ]; do [ "$1" = --workflow ] && wf=$2; shift; done
              case " ${FAKE_RUNS-} " in *" $wf "*) echo 1 ;; *) echo 0 ;; esac; exit 0 ;;
esac
echo "fake gh: unexpected $*" >&2; exit 9
"""


def write_exec(path, body):
    path.write_text(body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        write_exec(self.bin / "docker", FAKE_DOCKER)
        write_exec(self.bin / "gh", FAKE_GH)
        self.log = self.tmp / "log"
        self.log.write_text("")
        self.source = self.tmp / "argocd-source.yaml"
        self.source.write_text(SOURCE)
        self.env = dict(os.environ)
        self.env.update({
            "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            "FAKE_LOG": str(self.log),
            "FAKE_DIGEST": DIGEST,
            "FAKE_PY_OUT": "3.14.9",
            "FAKE_LAUNCHER": LAUNCHER.format(series="3.14"),
            "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
        })

    def sh(self, *args, cwd=None, **env):
        e = dict(self.env)
        e.update(env)
        return subprocess.run(["bash", str(SCRIPT), *args], cwd=cwd or self.tmp, env=e,
                              capture_output=True, text=True)

    def calls(self, prefix):
        return [l for l in self.log.read_text().splitlines() if l.startswith(prefix)]


class Decide(Base):
    """判断の表（D, M, S）→ すること。表の行をそのまま並べる。"""

    TABLE = [
        ("", "3.14", "none", "error"),          # 決まらない
        ("", "3.14", "3.15", "error"),
        ("3.14", "3.14", "none", "noop"),
        ("3.14", "3.14", "3.15", "close"),      # 古くなった PR を閉じる
        ("3.15", "3.14", "none", "create"),
        ("3.15", "3.14", "3.15", "noop"),       # 同じ出来事のやり直し
        ("3.16", "3.14", "3.15", "update"),
    ]

    def test_table(self):
        for d, m, s, want in self.TABLE:
            with self.subTest(d=d, m=m, s=s):
                r = self.sh("decide", d, m, s)
                if want == "error":
                    self.assertNotEqual(r.returncode, 0)
                    self.assertEqual(r.stdout, "")
                else:
                    self.assertEqual(r.returncode, 0, r.stderr)
                    self.assertEqual(r.stdout.strip(), want)

    def test_series_must_be_major_minor(self):
        for bad in ("3.14.9", "3", "py3.14", "3.14 "):
            with self.subTest(bad=bad):
                self.assertNotEqual(self.sh("decide", bad, "3.14", "none").returncode, 0)


class ImageRef(Base):
    """Y3/Y4 (a): lolice の書き戻しから配備済みの image を 1 つだけ読む。"""

    def test_reads_the_deployed_image(self):
        r = self.sh("image-ref", str(self.source))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), IMAGE)

    def test_missing_or_ambiguous_is_undetermined(self):
        cases = {
            "none": "kustomize:\n  images: []\n",
            "two": SOURCE + "  - ghcr.io/boxp/arch/hermes-agent=ghcr.io/boxp/arch/hermes-agent:sha-0000000\n",
            "other-image": "kustomize:\n  images:\n  - ghcr.io/boxp/arch/hermes-agent=docker.io/evil/hermes:1\n",
            "moving-tag": "kustomize:\n  images:\n  - ghcr.io/boxp/arch/hermes-agent=ghcr.io/boxp/arch/hermes-agent:latest\n",
        }
        for name, body in cases.items():
            with self.subTest(name=name):
                self.source.write_text(body)
                r = self.sh("image-ref", str(self.source))
                self.assertNotEqual(r.returncode, 0)
                self.assertEqual(r.stdout, "")


class Measure(Base):
    """Y3/Y4 (b)(c)(d): gateway の起動役が使う Python を、ネットワークを切って実際に動かす。"""

    def test_measures_version_series_and_digest(self):
        r = self.sh("measure", IMAGE)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines(), [
            "version=3.14.9", "series=3.14", f"digest={DIGEST}"])
        runs = self.calls("docker run")
        self.assertTrue(runs and all("--network none" in c for c in runs))

    def test_patch_change_keeps_the_series(self):
        r = self.sh("measure", IMAGE, FAKE_PY_OUT="3.14.10")
        self.assertIn("series=3.14", r.stdout.splitlines())

    def test_undetermined_cases_print_nothing(self):
        cases = {
            "pull-fails": {"FAKE_PULL_FAIL": "1"},
            "python-fails": {"FAKE_PY_RC": "1"},
            "garbage-version": {"FAKE_PY_OUT": "Python 3.14.9"},
            "empty-version": {"FAKE_PY_OUT": ""},
            "launcher-disagrees": {"FAKE_LAUNCHER": LAUNCHER.format(series="3.13")},
            "launcher-without-site": {"FAKE_LAUNCHER": "#!/bin/sh\nexec python\n"},
        }
        for name, env in cases.items():
            with self.subTest(name=name):
                r = self.sh("measure", IMAGE, **env)
                self.assertNotEqual(r.returncode, 0)
                self.assertEqual(r.stdout, "")


class Run(Base):
    """Y5〜Y7: 全体の流れ。origin は一時ディレクトリの bare リポジトリ。"""

    BRANCH = "hermes-python-sync"

    def setUp(self):
        super().setUp()
        self.origin = self.tmp / "origin.git"
        git(self.tmp, "init", "-q", "--bare", "-b", "main", str(self.origin))
        self.work = self.tmp / "work"
        git(self.tmp, "clone", "-q", str(self.origin), str(self.work))
        git(self.work, "checkout", "-q", "-b", "main")
        (self.work / ".python-version").write_text("3.14\n")
        (self.work / "README.md").write_text("x\n")
        git(self.work, "add", ".")
        git(self.work, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "init")
        git(self.work, "push", "-q", "origin", "main")

    def run_sync(self, mode="apply", **env):
        return self.sh("run", cwd=self.work, MODE=mode, LOLICE_SOURCE_FILE=str(self.source),
                       GITHUB_REPOSITORY="boxp/kohako-hikae", **env)

    def origin_file(self, ref):
        r = subprocess.run(["git", "show", f"{ref}:.python-version"], cwd=self.origin,
                           capture_output=True, text=True)
        return r.stdout.strip() if r.returncode == 0 else None

    def push_sync_branch(self, series):
        git(self.work, "checkout", "-q", "-B", self.BRANCH, "origin/main")
        (self.work / ".python-version").write_text(series + "\n")
        git(self.work, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-am", "sync")
        git(self.work, "push", "-q", "-f", "origin", self.BRANCH)
        git(self.work, "checkout", "-q", "main")

    def test_same_series_does_nothing(self):
        r = self.run_sync()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("action=noop", r.stdout)
        self.assertEqual(self.calls("gh pr create") + self.calls("gh pr edit") + self.calls("gh pr close"), [])
        self.assertIsNone(self.origin_file(self.BRANCH))

    def test_patch_update_does_nothing(self):
        r = self.run_sync(FAKE_PY_OUT="3.14.10")
        self.assertIn("action=noop", r.stdout)
        self.assertIsNone(self.origin_file(self.BRANCH))

    def test_new_series_creates_one_pr_and_starts_ci(self):
        r = self.run_sync(FAKE_PY_OUT="3.15.2", FAKE_LAUNCHER=LAUNCHER.format(series="3.15"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("action=create", r.stdout)
        self.assertEqual(self.origin_file(self.BRANCH), "3.15")
        self.assertEqual(self.origin_file("main"), "3.14")  # main には書かない
        diff = git(self.origin, "diff", "--name-only", "main", self.BRANCH).split()
        self.assertEqual(diff, [".python-version"])  # Y5: 変えるのは 1 行だけ
        creates = self.calls("gh pr create")
        self.assertEqual(len(creates), 1)
        self.assertIn("3.15.2", creates[0])
        self.assertIn(DIGEST, creates[0])
        self.assertNotIn("--auto", " ".join(self.calls("gh")))  # 自動 merge しない
        self.assertEqual(sorted(c.split()[3] for c in self.calls("gh workflow run")), ["gitleaks.yml", "test.yml"])

    def test_retry_of_the_same_event_does_not_add_a_pr(self):
        self.push_sync_branch("3.15")
        prs = json.dumps([{"number": 99, "headRefName": self.BRANCH}])
        r = self.run_sync(FAKE_PY_OUT="3.15.2", FAKE_LAUNCHER=LAUNCHER.format(series="3.15"), FAKE_PRS=prs,
                          FAKE_RUNS="test.yml gitleaks.yml")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("action=noop", r.stdout)
        self.assertEqual(self.calls("gh pr create") + self.calls("gh pr edit"), [])
        self.assertEqual(self.calls("gh workflow run"), [])  # Y8: 検査が既に有れば起動しない

    def test_failed_dispatch_is_retried_on_the_next_run(self):
        """Y8: 作成の直後に検査の起動が失敗しても、次の実行（D=S で何もしない）が起動し直す。"""
        new = dict(FAKE_PY_OUT="3.15.2", FAKE_LAUNCHER=LAUNCHER.format(series="3.15"))
        r = self.run_sync(FAKE_DISPATCH_FAIL="1", **new)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("action=create", r.stdout)
        self.assertEqual(len(self.calls("gh pr create")), 1)
        head = git(self.origin, "rev-parse", self.BRANCH).strip()

        self.log.write_text("")
        prs = json.dumps([{"number": 99, "headRefName": self.BRANCH}])
        r = self.run_sync(FAKE_PRS=prs, **new)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("action=noop", r.stdout)
        self.assertEqual(self.calls("gh pr create") + self.calls("gh pr edit"), [])
        self.assertEqual(git(self.origin, "rev-parse", self.BRANCH).strip(), head)  # branch は書き換えない
        lists = self.calls("gh run list")
        self.assertEqual(len(lists), 2)
        for c in lists:
            self.assertIn(f"--commit {head}", c)
        dispatches = self.calls("gh workflow run")
        self.assertEqual(sorted(c.split()[3] for c in dispatches), ["gitleaks.yml", "test.yml"])
        for c in dispatches:
            self.assertIn(f"--ref {self.BRANCH}", c)

        self.log.write_text("")
        r = self.run_sync(FAKE_PRS=prs, FAKE_RUNS="test.yml gitleaks.yml", **new)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.calls("gh workflow run"), [])

    def test_only_missing_checks_are_started(self):
        self.push_sync_branch("3.15")
        prs = json.dumps([{"number": 99, "headRefName": self.BRANCH}])
        r = self.run_sync(FAKE_PY_OUT="3.15.2", FAKE_LAUNCHER=LAUNCHER.format(series="3.15"), FAKE_PRS=prs,
                          FAKE_RUNS="test.yml")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([c.split()[3] for c in self.calls("gh workflow run")], ["gitleaks.yml"])

    def test_failed_dispatch_on_retry_fails_the_job(self):
        self.push_sync_branch("3.15")
        prs = json.dumps([{"number": 99, "headRefName": self.BRANCH}])
        r = self.run_sync(FAKE_PY_OUT="3.15.2", FAKE_LAUNCHER=LAUNCHER.format(series="3.15"), FAKE_PRS=prs,
                          FAKE_DISPATCH_FAIL="1")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("action=noop", r.stdout)
        self.assertEqual(self.calls("gh pr create") + self.calls("gh pr edit") + self.calls("gh pr close"), [])

    def test_dry_run_does_not_start_checks(self):
        self.push_sync_branch("3.15")
        prs = json.dumps([{"number": 99, "headRefName": self.BRANCH}])
        r = self.run_sync(mode="dry-run", FAKE_PY_OUT="3.15.2", FAKE_LAUNCHER=LAUNCHER.format(series="3.15"),
                          FAKE_PRS=prs)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.calls("gh workflow"), [])

    def test_newer_series_updates_the_same_pr(self):
        self.push_sync_branch("3.15")
        prs = json.dumps([{"number": 99, "headRefName": self.BRANCH}])
        r = self.run_sync(FAKE_PY_OUT="3.16.0", FAKE_LAUNCHER=LAUNCHER.format(series="3.16"), FAKE_PRS=prs)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("action=update", r.stdout)
        self.assertEqual(self.origin_file(self.BRANCH), "3.16")
        self.assertEqual(self.calls("gh pr create"), [])
        edits = self.calls("gh pr edit")
        self.assertEqual(len(edits), 1)
        self.assertIn("99", edits[0].split())

    def test_stale_pr_is_closed_when_hermes_returns_to_main_series(self):
        self.push_sync_branch("3.15")
        prs = json.dumps([{"number": 99, "headRefName": self.BRANCH}])
        r = self.run_sync(FAKE_PRS=prs)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("action=close", r.stdout)
        self.assertEqual(len(self.calls("gh pr close")), 1)

    def test_undetermined_writes_nothing(self):
        for name, env in {"pull": {"FAKE_PULL_FAIL": "1"}, "garbage": {"FAKE_PY_OUT": "?"}}.items():
            with self.subTest(name=name):
                self.log.write_text("")
                r = self.run_sync(**env)
                self.assertNotEqual(r.returncode, 0)
                self.assertEqual(self.calls("gh pr create") + self.calls("gh pr edit") + self.calls("gh pr close"), [])
                self.assertIsNone(self.origin_file(self.BRANCH))

    def test_two_open_sync_prs_is_an_error(self):
        prs = json.dumps([{"number": 98, "headRefName": self.BRANCH}, {"number": 99, "headRefName": self.BRANCH}])
        r = self.run_sync(FAKE_PY_OUT="3.15.2", FAKE_LAUNCHER=LAUNCHER.format(series="3.15"), FAKE_PRS=prs)
        self.assertNotEqual(r.returncode, 0)
        self.assertIsNone(self.origin_file(self.BRANCH))

    def test_dry_run_writes_nothing(self):
        r = self.run_sync(mode="dry-run", FAKE_PY_OUT="3.15.2", FAKE_LAUNCHER=LAUNCHER.format(series="3.15"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("action=create", r.stdout)
        self.assertIn("dry-run", r.stdout)
        self.assertEqual(self.calls("gh pr create") + self.calls("gh workflow"), [])
        self.assertIsNone(self.origin_file(self.BRANCH))

    def test_refused_pr_creation_keeps_the_branch_and_fails(self):
        """Y7: Actions に PR を作らせない設定の間は、branch まで push して失敗で知らせる。"""
        r = self.run_sync(FAKE_PY_OUT="3.15.2", FAKE_LAUNCHER=LAUNCHER.format(series="3.15"), FAKE_CREATE_REFUSED="1")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.origin_file(self.BRANCH), "3.15")
        self.assertIn("compare/main...hermes-python-sync", r.stderr)
        self.assertEqual(self.calls("gh workflow run"), [])


class Config(unittest.TestCase):
    """Y1/Y2: 系列は .python-version だけに書き、Renovate はそこの python だけ止める。"""

    def test_workflows_read_python_version_file(self):
        assert (ROOT / ".python-version").read_text().strip().count(".") == 1
        for name in ("test.yml", "release.yml"):
            with self.subTest(name=name):
                text = (ROOT / ".github" / "workflows" / name).read_text()
                self.assertIn("python-version-file: .python-version", text)
                self.assertNotIn("python-version:", text)

    def test_renovate_disables_only_python_version_file(self):
        cfg = json.loads((ROOT / "renovate.json").read_text())
        rules = [r for r in cfg["packageRules"] if r.get("enabled") is False]
        self.assertEqual(len(rules), 1)
        self.assertEqual(rules[0].get("matchManagers"), ["pyenv"])
        self.assertEqual(rules[0].get("matchFileNames"), [".python-version"])
        self.assertEqual(rules[0].get("matchDepNames"), ["python"])
        self.assertTrue(cfg.get("automerge"))  # ほかの更新の自動 merge はそのまま


if __name__ == "__main__":
    unittest.main()
