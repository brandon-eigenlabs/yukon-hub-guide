import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import check_store_readme as readme


class StoreReadme(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Path(folder.name)
        self.approval = "a" * 64
        self.inv = "sha256:" + "d" * 64
        self.report = {
            "statement": self.approval, "kind": "edition", "status": "valid",
            "resource_view": {"current": "e" * 64, "resource": "c" * 64,
                              "membership": {"count": 75, "members": []}},
            "pinned_edition": {"state": "edition", "edition": "b" * 64,
                               "approvals": [{"statement": self.approval, "counted": "counted"}]},
            "body": {"resource": "c" * 64, "contents": {"members": [
                {"content": self.inv, "role": "inventory"},
                *[{"content": f"sha256:{i:064x}", "role": "overview"} for i in range(62)]
            ]}},
        }
        self.values = readme.expected(self.report, self.approval, "011")
        text = (ROOT / "templates/hub-control-plane/README.md.tmpl").read_text()
        for field, value in dict(OWNER="owner", REPO_NAME="demo", EDITION_NUM="011",
                                 COLLECTION_ID="c"*64, EDITION_ID="b"*64, APPROVAL_ID=self.approval,
                                 INVENTORY_HEX="d"*64, MEMBER_COUNT="63").items():
            text = text.replace("{{" + field + "}}", value)
        row = next(line for line in text.splitlines() if line.startswith("| [`edition-011"))
        self.text = text.replace(row, "\n".join([row] + [
            row.replace("011", n).replace("b"*64, "1"*64).replace("a"*64, "2"*64)
            for n in ("010", "009")]))

    def check(self, text):
        return readme.Check(self.store, self.values).run(text)

    def test_historical_members(self):
        self.assertEqual(self.values["members"], "63")
        self.assertEqual(self.check(self.text), [])
        for n in ("62", "75"):
            self.assertEqual(self.check(self.text.replace("| 63 |", f"| {n} |"))[0]["field"], "members")
        del self.report["body"]
        with self.assertRaisesRegex(readme.InventoryError, "approval"):
            readme.expected(self.report, self.approval, "011")

    def test_changes(self):
        for old, new, field in [
            ("commons verify " + self.approval, "commons verify " + "2"*64, "verify"),
            ("--pin " + self.approval, "--pin " + "2"*64, "--pin"),
            ("commons show " + "c"*64, "commons show " + "b"*64, "show"),
            ("--wiki-git-ref wiki-011", "--wiki-git-ref wiki-012", "--wiki-git-ref"),
            ("--branch edition-011", "--branch edition-009", "clone"),
            ("tags/wiki-011:", "tags/wiki-012:", "fetch source"),
            (":refs/tags/wiki-011", ":refs/tags/wiki-012", "fetch destination"),
            ("../demo-edition-011", "../demo-edition-009", "archive"),
            (self.inv, "sha256:" + "e"*64, "inventory"),
            ("wiki tag: `wiki-011`", "wiki tag: `wiki-010`", "wiki"),
            ("/tree/wiki-011)", "/tree/wiki-009)", "wiki link"),
            ("`b" + "b"*63 + "` |", "`" + "e"*64 + "` |", "edition"),
            ("`" + self.inv + "`", "`" + self.inv + "` (62 curated members)", "members"),
        ]:
            with self.subTest(field=field):
                self.assertIn(old, self.text)
                findings = self.check(self.text.replace(old, new, 1))
                self.assertIn(field, [f["field"] for f in findings])

    def test_variants(self):
        text = self.text.replace("## ", "### ").replace("Offline Verification", "Verify the snapshot")
        text = text.replace("| Wiki Tag |", "| Reader Tag | Wiki Tag |").replace(
            "|---|---|", "|---|---|---|", 1)
        for n in ("011", "010", "009"):
            text = text.replace(f"| [`wiki-{n}`](https://github.com/owner/demo/tree/wiki-{n})",
                                f"| reader-{n} | wiki-{n}")
        text = text.replace("--pin ", "--pin=").replace("--branch ", "--single-branch -b ")
        text = text.replace("commons fsck", "commons verify " + "b"*64 + "\ncommons verify " + self.inv)
        self.assertEqual(self.check(text), [])

    def test_unresolved_and_missing(self):
        got = self.check(self.text.replace("Members |", "Choose |").replace(
            "--pin " + self.approval, "--pin $APPROVAL").replace(
            "commons verify " + self.approval, "echo skipped"))
        self.assertTrue({"unsupported", "unresolved", "missing"} <= {row["result"] for row in got})
        got = self.check(self.text.replace("--pin " + self.approval, "--pin '\x1b[31m'"))
        self.assertIn("\\u001b", json.dumps(got))

    def test_snapshot_heading_tag(self):
        updated = self.text.replace("## Current Snapshot", "## Current Snapshot (`edition-011`)")
        self.assertEqual(self.check(updated), [])
        stale = updated.replace("Snapshot (`edition-011`)", "Snapshot (`edition-010`)")
        self.assertEqual(self.check(stale), [
            dict(section="snapshot", field="heading tag", result="mismatch",
                 expected="edition-011", observed="edition-010")
        ])

    def test_four_digit_number(self):
        script = ROOT / "scripts/check_store_readme.py"
        args = [sys.executable, script, "--store", self.store, "--approval", self.approval,
                "--commons-bin", self.store / "absent-commons", "--number"]
        result = subprocess.run([*args, "1000"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("absent-commons", json.loads(result.stdout)["error"])
        short = subprocess.run([*args, "10"], capture_output=True, text=True)
        self.assertEqual(short.returncode, 2)
        self.assertIn("three or more digits", short.stderr)

    def test_local_tags(self):
        def git(*args):
            subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.org",
                            "-c", "commit.gpgsign=false", *args], cwd=self.store, check=True, capture_output=True)
        git("init")
        git("commit", "--allow-empty", "-m", "first")
        git("tag", "-a", "edition-011", "-m", "release")
        text = self.text.replace("--branch edition-011", "--branch v0.11.0")
        self.assertEqual(self.check(text)[0]["result"], "unverified")
        git("tag", "-a", "v0.11.0", "-m", "alias")
        self.assertEqual(self.check(text)[0]["result"], "alias")
        git("commit", "--allow-empty", "-m", "second")
        git("tag", "other")
        self.assertEqual(self.check(text.replace("v0.11.0", "other"))[0]["result"], "mismatch")
