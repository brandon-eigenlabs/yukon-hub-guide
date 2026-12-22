#!/usr/bin/env python3
"""Tests for what publish-commands.sh checks before and after it signs (guide issue #15): each file it signs
is the one the build listed, its receipts are those of this edition alone, and once the edition is signed the
store holds every file the edition lists. The script runs under bash with a fake `commons` that signs nothing."""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import test_publish_and_incremental as P

T = P.T

# Like commons, the fake keeps the kind and body of a signed draft in its statement file, where the script reads
# the predecessors of an edition statement. After a step whose draft or content path has FAKE_THEN_EDIT_AT in it is
# signed, the fake adds a line to the file that FAKE_THEN_EDIT names: a file changed while the script was running.
FAKE = P.FAKE_COMMONS + r'''
if "--draft" in args:
    draft = json.loads(Path(subject).read_text(encoding="utf-8"))
    (log / statement).write_text(
        json.dumps({"body": draft["body"], "kind": draft["kind"], "seq": number}, separators=(",", ":"), sort_keys=True),
        encoding="utf-8",
    )
at = os.environ.get("FAKE_THEN_EDIT_AT")
if at and at in subject:
    with open(os.environ["FAKE_THEN_EDIT"], "a", encoding="utf-8") as fh:
        fh.write("\nEdited while the script was running.\n")
'''

CHANGED = "error: these files are not the ones the build listed, so nothing was signed:"
CHANGED_ONE = "error: this file is not the one the build listed, so nothing was signed:"
BUILD_AGAIN = (
    "Build again and run the publish-commands.sh that build writes, or put back what the build wrote and run this "
    "script again (docs/05, When Something Goes Wrong)."
)
# Once part of the edition is signed, the script does not advise a new build.
CHANGED_ONE_LEFT = "error: this file is not the one the build listed, so this run signed none of the steps left:"
PUT_BACK = (
    "Put back the bytes the build listed and run this script again to finish this edition; a change you want goes "
    "into the next edition (docs/05, When Something Goes Wrong)."
)
NO_BLOB = "error: the edition is signed, and the store holds no blob for these files it lists:"
NO_BLOB_ONE = "error: the edition is signed, and the store holds no blob for this file it lists:"
NO_BLOB_THEN = (
    "A reader cannot read a file whose blob the store does not hold, and the auditor fails on it. Do not commit. "
    "Bring each blob into this store, a contributed file's with the merge of its pull request, and run this script "
    "again: it signs nothing more (docs/05, When Something Goes Wrong)."
)
# The tools the script runs besides a SHA-256 tool and commons. It does not need cmp.
TOOLS = ("awk", "cat", "cut", "grep", "head", "jq", "ls", "mkdir", "mv", "readlink", "rm", "rmdir")


def digest_of(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def differs(path: Path, built: str) -> str:
    return f"  {path}: its SHA-256 is {digest_of(path)}, and the build listed {built}"


def missing(path: Path, built: str) -> str:
    return f"  {path}: missing, or not a file this script can read (the build listed {built})"


def changed_while(step: str) -> str:
    return f"error: a file changed while this script was running, so {step} and the steps after it were not signed:"


def signed_before(steps: int, of: int) -> str:
    return f"The steps before it are signed, {steps} of the edition's {of}. {PUT_BACK}"


def signed_earlier(steps: int, of: int, receipts: Path) -> str:
    return f"Earlier runs signed {steps} of the edition's {of} steps, and their receipts are in {receipts}. {PUT_BACK}"


def another_build(receipt: Path, statement: str) -> str:
    return (
        f"error: {receipt} is the receipt of another build of this edition, so nothing was signed. The edition "
        f"statement it names, {statement}, has the same predecessor as this edition and is signed: do not sign this "
        "one. Publish any change this build makes as the next edition (docs/05, When Something Goes Wrong)."
    )


def another_edition(receipt: Path, statement: str, drafts: Path) -> str:
    return (
        f"error: {receipt} is the receipt of another edition, so nothing was signed: the edition statement it names, "
        f"{statement}, has another predecessor than this edition. Each edition keeps its receipts in a folder of its "
        f"own: run this script again with RECEIPTS set to a new folder, or unset for {drafts / 'receipts'} "
        "(docs/05, When Something Goes Wrong)."
    )


def cannot_tell(receipt: Path, drafts: Path) -> str:
    return (
        f"error: {receipt} is the receipt of another edition statement, so nothing was signed. This script cannot "
        "read that statement from this store, so it cannot tell whether it is another build of this edition, which "
        "must not be signed twice, or another edition. Pull the store branch into this checkout and run this script "
        "again: it then says which. If the store branch does not hold that statement, the receipt is from another "
        f"store: run this script again with RECEIPTS set to a new folder, or unset for {drafts / 'receipts'} "
        "(docs/05, When Something Goes Wrong)."
    )


def approval_in(receipt: Path) -> str:
    return json.loads(receipt.read_text(encoding="utf-8"))["statements"][0]["statement"]


def step_names(drafts: Path) -> list[str]:
    script = (drafts / "publish-commands.sh").read_text(encoding="utf-8")
    return [line.split()[1] for line in script.splitlines() if line.startswith("run_step ")]


class Hub:
    """A staged tree, a store and a fake `commons`, in one directory."""

    def __init__(self, test: unittest.TestCase, bash: str, root: Path) -> None:
        self.test, self.bash, self.root = test, bash, root
        self.staging, self.store = root / "staging", root / "store"
        T.populate_minimal_staging(self.staging)
        T.write_text(self.store / "rc-store", '{"layout":"rc-store/1"}\n')
        T.write_text(root / "fake_commons.py", FAKE)
        fake = root / "fake-commons"
        fake.write_text(
            f'#!/bin/sh\nexec {shlex.quote(sys.executable)} {shlex.quote(str(root / "fake_commons.py"))} "$@"\n',
            encoding="utf-8",
        )
        os.chmod(fake, 0o755)
        self.env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "COMMONS": str(fake), "COMMONS_KEY": "the-fake-reads-no-key"}

    def build(self, drafts: Path, *extra: str, tag: str = "edition-001") -> dict:
        rc, _out, err = P.build(self.staging, drafts, *extra, tag=tag)
        self.test.assertEqual(rc, 0, err)
        return P.read_plan(drafts)

    def publish(self, drafts: Path, **env: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [self.bash, str(drafts / "publish-commands.sh")],
            cwd=self.store, env={**self.env, **env}, capture_output=True, text=True,
        )

    def calls(self) -> list[str]:
        calls = self.store / "fake-commons.calls"
        return calls.read_text(encoding="utf-8").splitlines() if calls.exists() else []

    def signed(self) -> int:
        log = self.store / "statements" / "ed25519-fake"
        return len(list(log.iterdir())) if log.exists() else 0


class PublishIntegrityTests(unittest.TestCase):
    """publish-commands.sh signs each file as the build wrote it, with receipts of its own edition (guide issue #15)."""

    def setUp(self) -> None:
        bash = shutil.which("bash")
        if not bash:
            self.skipTest("bash is not installed")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.bash = bash
        self.hub = Hub(self, bash, self.root)

    def test_a_whole_run_signs_each_file_as_it_was_built(self) -> None:
        hub, drafts = self.hub, self.root / "drafts"
        plan = hub.build(drafts)
        # An `authored` step is named by its file's digest, a `describes` step and the edition step by their draft's.
        steps = step_names(drafts)
        self.assertEqual(
            steps,
            [f"authored-{i:04d}-{item['content'][7:19]}" for i, item in enumerate(plan["publish_blobs"], start=1)]
            + [f"describes-{Path(d).name[:3]}-{digest_of(drafts / d)[7:19]}" for d in plan["describes_drafts"]]
            + [f"edition-{digest_of(drafts / 'edition.json')[7:19]}"],
        )
        done = hub.publish(drafts)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        lines = done.stdout.splitlines()
        self.assertEqual(lines[0], "preflight ok: the edition statement is 1255 of 65536 signed bytes")
        self.assertEqual(lines[1:-1], [f"done {step}" for step in steps])
        self.assertEqual(
            [call.split(" ", 1)[1] for call in hub.calls() if call.startswith("publish ")],
            [str(hub.staging / item["path"]) for item in plan["publish_blobs"]]
            + [str(drafts / d) for d in plan["describes_drafts"]]
            + [str(drafts / "edition.json")],
        )
        # The edition's receipt is kept at edition.json as well, where docs/05 reads the approval ID.
        receipts = drafts / "receipts"
        self.assertEqual((receipts / "edition.json").read_bytes(), (receipts / f"{steps[-1]}.json").read_bytes())
        approval = json.loads((receipts / "edition.json").read_text(encoding="utf-8"))["statements"][0]["statement"]
        self.assertEqual(lines[-1], f"approval statement: {approval}")
        # The store holds every file the edition lists, the inventory included.
        inventory = json.loads((hub.staging / "inventory.json").read_text(encoding="utf-8"))
        self.assertEqual(
            {p.name for p in (hub.store / "blobs" / "sha256").iterdir()},
            {row["content"][7:] for row in inventory["files"]} | {plan["inventory_digest"][7:]},
        )

        # A second run has nothing to do, and the copy of this edition's receipt is no other edition's.
        calls = hub.calls()
        done = hub.publish(drafts)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        self.assertEqual(done.stdout.splitlines(), [f"skip {step} (already published)" for step in steps] + [lines[-1]])
        self.assertEqual(hub.calls(), calls)

    def test_a_file_changed_or_missing_since_the_build_stops_the_script_before_anything_is_signed(self) -> None:
        hub, drafts = self.hub, self.root / "drafts"
        plan = hub.build(drafts)
        built = {
            path: digest_of(path)
            for path in [
                *(hub.staging / item["path"] for item in plan["publish_blobs"]),
                *(drafts / d for d in plan["describes_drafts"]),
                drafts / "edition.json",
            ]
        }
        kept = {path: path.read_bytes() for path in built}
        page, gone = hub.staging / "concepts/example.md", hub.staging / "papers/Demo2026.md"
        draft, edition = drafts / plan["describes_drafts"][1], drafts / "edition.json"
        # A page edited after the build, a page that went away, a describes draft and the edition draft edited.
        T.write_text(page, kept[page].decode("utf-8") + "\nEdited after the build.\n")
        gone.unlink()
        for path in (draft, edition):
            path.write_bytes(kept[path] + b" ")
        said = [CHANGED, differs(page, built[page]), missing(gone, built[gone]), differs(draft, built[draft]), differs(edition, built[edition]), BUILD_AGAIN]
        done = hub.publish(drafts)
        self.assertEqual((done.returncode, done.stdout, done.stderr.splitlines()), (1, "", said))
        # commons was not run, not even for the dry run of the edition, and the script left no receipt.
        self.assertEqual((hub.calls(), hub.signed()), ([], 0))
        self.assertEqual(list((drafts / "receipts").iterdir()), [])

        # A folder where a staged file was is no file either.
        gone.mkdir()
        done = hub.publish(drafts)
        self.assertEqual((done.returncode, done.stdout, done.stderr.splitlines()), (1, "", said))
        self.assertEqual(hub.calls(), [])
        gone.rmdir()

        # Each file put back as it was built: the script signs them all.
        for path, data in kept.items():
            path.write_bytes(data)
        done = hub.publish(drafts)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        self.assertEqual(done.stdout.splitlines()[1:-1], [f"done {step}" for step in step_names(drafts)])

    def test_a_file_changed_between_two_steps_stops_the_script_at_its_step(self) -> None:
        hub, drafts = self.hub, self.root / "drafts"
        plan = hub.build(drafts)
        steps = step_names(drafts)
        second, sixth = plan["publish_blobs"][1], plan["publish_blobs"][5]
        target = hub.staging / sixth["path"]
        kept = target.read_bytes()
        # The sixth file is edited once the second is signed: the script stops before the sixth step. It says that
        # the five steps before it are signed, and does not advise a new build.
        done = hub.publish(drafts, FAKE_THEN_EDIT_AT=str(hub.staging / second["path"]), FAKE_THEN_EDIT=str(target))
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertEqual(done.stdout.splitlines()[1:], [f"done {step}" for step in steps[:5]])
        self.assertEqual(
            done.stderr.splitlines(),
            [changed_while(steps[5]), differs(target, sixth["content"]), signed_before(5, len(steps))],
        )
        self.assertEqual(hub.signed(), 5)
        self.assertNotIn(f"publish {target}", hub.calls())

        # Run again as it is: the script stops before it signs anything more, and says what earlier runs signed.
        done = hub.publish(drafts)
        self.assertEqual(
            (done.returncode, done.stdout, done.stderr.splitlines()),
            (1, "", [CHANGED_ONE_LEFT, differs(target, sixth["content"]), signed_earlier(5, len(steps), drafts / "receipts")]),
        )
        self.assertEqual(hub.signed(), 5)

        # The file put back as it was built: the script goes on from its step.
        target.write_bytes(kept)
        done = hub.publish(drafts)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        self.assertEqual(
            done.stdout.splitlines()[1:-1],
            [f"skip {step} (already published)" for step in steps[:5]] + [f"done {step}" for step in steps[5:]],
        )
        self.assertEqual(hub.signed(), len(steps))

    def test_a_file_changed_before_the_first_step_leaves_nothing_signed(self) -> None:
        hub, drafts = self.hub, self.root / "drafts"
        plan = hub.build(drafts)
        steps = step_names(drafts)
        first = plan["publish_blobs"][0]
        target = hub.staging / first["path"]
        # commons edits the first step's file during the dry run, after the script checked every file.
        wrapper = self.root / "edit-at-dry-run"
        wrapper.write_text(
            f'#!/bin/sh\n{shlex.quote(hub.env["COMMONS"])} "$@"; rc=$?\n'
            f'case " $* " in *" --dry-run "*) printf "Edited at the dry run.\\n" >> {shlex.quote(str(target))} ;; esac\n'
            'exit "$rc"\n',
            encoding="utf-8",
        )
        os.chmod(wrapper, 0o755)
        done = hub.publish(drafts, COMMONS=str(wrapper))
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertEqual(done.stdout.splitlines()[1:], [])
        self.assertEqual(
            done.stderr.splitlines(),
            [changed_while(steps[0]), differs(target, first["content"]), f"No step of this edition is signed. {BUILD_AGAIN}"],
        )
        self.assertEqual(hub.signed(), 0)

    def test_a_run_that_stopped_resumes_with_the_same_drafts_and_receipts(self) -> None:
        hub, drafts, receipts = self.hub, self.root / "drafts", self.root / "kept"
        plan = hub.build(drafts)
        steps = step_names(drafts)
        # commons refuses the fourth describes step. The receipts are kept outside the drafts directory.
        at = steps.index(next(step for step in steps if step.startswith("describes-004-")))
        done = hub.publish(drafts, RECEIPTS=str(receipts), FAKE_REFUSE=plan["describes_drafts"][3])
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertEqual(done.stdout.splitlines()[1:], [f"done {step}" for step in steps[:at]])
        # The step before it is left as a run stopped after commons had finished it and before its receipt was in place.
        (receipts / f"{steps[at - 1]}.json").rename(receipts / f"{steps[at - 1]}.partial")
        # A file whose step is done is not looked at again: it is not signed again, and the edition lists it as
        # it was signed.
        T.write_text(hub.staging / plan["publish_blobs"][0]["path"], "# Edited once its step was signed\n")

        done = hub.publish(drafts, RECEIPTS=str(receipts))
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        lines = done.stdout.splitlines()
        self.assertEqual(
            lines[1:-1],
            [f"skip {step} (already published)" for step in steps[: at - 1]]
            + [f"skip {steps[at - 1]} (finished in an earlier run; its receipt was put in place)"]
            + [f"done {step}" for step in steps[at:]],
        )
        self.assertEqual(hub.signed(), len(steps))
        approval = json.loads((receipts / "edition.json").read_text(encoding="utf-8"))["statements"][0]["statement"]
        self.assertEqual(lines[-1], f"approval statement: {approval}")

        # Once more: every step is skipped, commons is not run, and the approval is the same.
        calls = hub.calls()
        done = hub.publish(drafts, RECEIPTS=str(receipts))
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        self.assertEqual(done.stdout.splitlines(), [f"skip {step} (already published)" for step in steps] + [lines[-1]])
        self.assertEqual(hub.calls(), calls)

    def test_a_rebuild_with_receipts_kept_elsewhere_stops_before_anything_is_signed(self) -> None:
        hub, drafts, receipts = self.hub, self.root / "drafts", self.root / "kept"
        hub.build(drafts)
        done = hub.publish(drafts, RECEIPTS=str(receipts))
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        approval = done.stdout.splitlines()[-1]
        first = {p.name: p.read_bytes() for p in receipts.iterdir()}
        steps = step_names(drafts)

        # The same tree built again gives the same drafts, whose steps are done.
        hub.build(drafts)
        self.assertEqual(step_names(drafts), steps)
        done = hub.publish(drafts, RECEIPTS=str(receipts))
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        self.assertEqual(done.stdout.splitlines(), [f"skip {step} (already published)" for step in steps] + [approval])

        # A page corrected after the edition was signed, and built again into the same directory. The builder does
        # not see receipts kept elsewhere; the script stops before it signs anything. The edition statement that
        # the receipt names has the same predecessor as the new draft: it is another build of this edition.
        page = hub.staging / "concepts/example.md"
        T.write_text(page, page.read_text(encoding="utf-8") + "\nCorrected after the edition was signed.\n")
        hub.build(drafts)
        self.assertNotEqual(step_names(drafts)[-1], steps[-1])
        calls, signed = hub.calls(), hub.signed()
        sid = approval_in(receipts / "edition.json")
        done = hub.publish(drafts, RECEIPTS=str(receipts))
        self.assertEqual(
            (done.returncode, done.stdout, done.stderr.splitlines()), (1, "", [another_build(receipts / "edition.json", sid)])
        )
        # Without the copy at edition.json, the receipt of the edition step itself stops it.
        (receipts / "edition.json").unlink()
        done = hub.publish(drafts, RECEIPTS=str(receipts))
        self.assertEqual(
            (done.returncode, done.stdout, done.stderr.splitlines()), (1, "", [another_build(receipts / f"{steps[-1]}.json", sid)])
        )
        self.assertEqual((hub.calls(), hub.signed()), (calls, signed))
        self.assertEqual({p.name: p.read_bytes() for p in receipts.iterdir()}, {k: v for k, v in first.items() if k != "edition.json"})

    def test_bad_success_receipt_stops_and_cannot_be_replayed(self):
        hub, drafts = self.hub, self.root / "interrupted"
        hub.build(drafts)
        first = hub.publish(drafts, FAKE_TRUNCATE="1")
        self.assertEqual(first.returncode, 1, first.stderr)
        self.assertEqual(hub.signed(), 1)
        calls = hub.calls()
        receipt = drafts / "receipts" / (step_names(drafts)[0] + ".partial")
        self.assertEqual(receipt.read_text(), "{\n")
        for data in ("{", "{}", '{"committed":true,"statements":[1]}',
                     '{"committed":true,"statements":[{}]}', '{}\n{"committed":false}'):
            receipt.write_text(data)
            retry = hub.publish(drafts)
            self.assertEqual(retry.returncode, 1, retry.stderr)
            self.assertIn(str(receipt), retry.stderr)
            self.assertEqual((hub.calls(), hub.signed()), (calls, 1))
            self.assertEqual(receipt.read_text(), data)

    def test_uncertain_result_survives_restart(self):
        for at in ("content", "edition"):
            for damage in ("empty", "false", "warnings", "lost"):
                with self.subTest(at=at, damage=damage), tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    hub, drafts = Hub(self, shutil.which("bash"), root), root / "drafts"
                    hub.build(drafts)
                    first = hub.publish(drafts, FAKE_DAMAGE_AT=at, FAKE_DAMAGE=damage)
                    self.assertEqual(first.returncode, 3 if damage == "lost" else 1, first.stderr)
                    steps = step_names(drafts)
                    self.assertEqual(hub.signed(), 1 if at == "content" else len(steps))
                    step = steps[0] if at == "content" else steps[-1]
                    partial = drafts / "receipts" / (step + ".partial")
                    evidence = partial.read_bytes(), hub.calls(), hub.signed()
                    retry = hub.publish(drafts)
                    self.assertEqual(retry.returncode, 1, retry.stderr)
                    for result in (first, retry):
                        self.assertIn(str(partial), result.stderr)
                        self.assertIn("Recover a stopped publish", result.stderr)
                        if damage == "warnings":
                            self.assertIn("warnings must be an array", result.stderr)
                    self.assertEqual((partial.read_bytes(), hub.calls(), hub.signed()), evidence)
                    if at == "content":
                        self.assertEqual(P.build(root / "staging", drafts)[0], 2)
                        self.assertEqual(partial.read_bytes(), evidence[0])

    def test_size_pair_cannot_be_split_or_overridden(self) -> None:
        hub, drafts = self.hub, self.root / "sizes"
        hub.build(drafts)
        for shape in ("sized", "top-level", "partial", "split", "bad-type", "conflicting"):
            with self.subTest(shape):
                done = hub.publish(drafts, FAKE_DRY_RUN=shape, FAKE_SIGNED_BYTES="65535")
                self.assertEqual(done.returncode, 1, done.stderr)
                reason = "too close" if shape in ("sized", "top-level") else "invalid edition dry-run receipt"
                self.assertIn(reason, done.stderr)
                self.assertEqual(hub.signed(), 0)

    def test_unreadable_edition_receipt_stops_before_publishing(self) -> None:
        hub, drafts = self.hub, self.root / "damaged"
        hub.build(drafts)
        receipts = drafts / "receipts"
        receipts.mkdir(exist_ok=True)
        for name in ("edition-000000000000.partial", "edition.json", step_names(drafts)[-1] + ".partial"):
            for text in ('{"committed":true,', '{"committed":true}\n{"committed":false}', '{}'):
                with self.subTest(name=name, text=text):
                    path = receipts / name
                    path.write_text(text)
                    done = hub.publish(drafts)
                    self.assertEqual(done.returncode, 1, done.stderr)
                    self.assertIn(str(path), done.stderr)
                    self.assertEqual(hub.calls(), [])
                    self.assertEqual(hub.signed(), 0)
                    path.unlink()

        for suffix in (".json", ".partial"):
            path = receipts / (step_names(drafts)[-1] + suffix)
            path.write_text('{"committed":true,"statements":[{}]}')
            done = hub.publish(drafts)
            self.assertEqual(done.returncode, 1, done.stderr)
            self.assertIn(str(path), done.stderr)
            self.assertEqual(hub.calls(), [])
            path.unlink()

    def test_pretty_json_preserves_size_margin_and_resume(self) -> None:
        hub, drafts = self.hub, self.root / "spaced"
        hub.build(drafts)
        fake = self.root / "fake_commons.py"
        fake.write_text(fake.read_text().replace('separators=(",", ":")', 'indent=2'))
        self.assertEqual(hub.publish(drafts, FAKE_SIGNED_BYTES="65521").returncode, 1)
        self.assertEqual(hub.signed(), 0)
        first = hub.publish(drafts)
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertIn(approval_in(drafts / "receipts/edition.json"), first.stdout)
        before = hub.calls()
        replay = hub.publish(drafts)
        self.assertEqual(replay.returncode, 0, replay.stderr)
        self.assertEqual(before, hub.calls())

    def test_the_next_edition_with_the_receipts_folder_of_the_last_stops_before_anything_is_signed(self) -> None:
        hub, receipts = self.hub, self.root / "kept"
        d1, d2 = self.root / "drafts-001", self.root / "drafts-002"
        hub.build(d1)
        done = hub.publish(d1, RECEIPTS=str(receipts))
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        first = done.stdout.splitlines()[-1]

        # The next edition follows the first: its draft names another predecessor than the first edition's.
        prev_inventory = self.root / "prev-inventory.json"
        shutil.copyfile(hub.staging / "inventory.json", prev_inventory)
        page = hub.staging / "concepts/example.md"
        T.write_text(page, page.read_text(encoding="utf-8") + "\nNew in the next edition.\n")
        hub.build(d2, "--prev-edition", P.OTHER_EDITION, "--prev-inventory", str(prev_inventory), tag="edition-002")
        calls, signed = hub.calls(), hub.signed()
        sid = approval_in(receipts / "edition.json")
        done = hub.publish(d2, RECEIPTS=str(receipts))
        self.assertEqual(
            (done.returncode, done.stdout, done.stderr.splitlines()), (1, "", [another_edition(receipts / "edition.json", sid, d2)])
        )
        self.assertEqual((hub.calls(), hub.signed()), (calls, signed))

        # The receipt that a publish-commands.sh from before this check kept at edition.json counts the same.
        older = self.root / "older"
        older.mkdir()
        shutil.copyfile(receipts / "edition.json", older / "edition.json")
        done = hub.publish(d2, RECEIPTS=str(older))
        self.assertEqual(
            (done.returncode, done.stdout, done.stderr.splitlines()), (1, "", [another_edition(older / "edition.json", sid, d2)])
        )
        self.assertEqual((hub.calls(), hub.signed()), (calls, signed))

        # The receipt of an edition statement that this store does not hold, such as one from a rehearsal in
        # another store: the script cannot tell whose it is, and says what to do in either case.
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        T.write_text(
            elsewhere / f"edition-{'b' * 12}.json",
            '{"committed":true,"statements":[{"kind":"edition","statement":"' + "c" * 64 + '"}]}\n',
        )
        done = hub.publish(d2, RECEIPTS=str(elsewhere))
        self.assertEqual(
            (done.returncode, done.stdout, done.stderr.splitlines()), (1, "", [cannot_tell(elsewhere / f"edition-{'b' * 12}.json", d2)])
        )
        self.assertEqual((hub.calls(), hub.signed()), (calls, signed))

        # In a folder of its own the next edition is signed. The output of an edition step that commons refused
        # there was archived as a confirmed refusal.
        T.write_text(
            d2 / "receipts" / f"edition-{'a' * 12}.refused",
            '{"class":"reader policy","committed":false,"exit":2,"title":"refused: fake"}\n',
        )
        done = hub.publish(d2, FAKE_CURRENT=P.OTHER_EDITION, FAKE_INVENTORY=digest_of(prev_inventory))
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        lines = done.stdout.splitlines()
        self.assertIn(f"done {step_names(d2)[-1]}", lines)
        self.assertNotEqual(lines[-1], first)

    def test_offline_plan_rejects_wrong_inventory_for_current_edition(self):
        self.hub.build(self.root / "first")
        previous = shutil.copyfile(self.hub.staging / "inventory.json", self.root / "prev.json")
        drafts = self.root / "next"
        self.hub.build(drafts, "--prev-edition", P.OTHER_EDITION, "--prev-inventory", str(previous), tag="edition-002")
        wrong = "sha256:" + "9" * 64
        result = self.hub.publish(drafts, FAKE_CURRENT=P.OTHER_EDITION, FAKE_INVENTORY=wrong)
        self.assertEqual((result.returncode, self.hub.signed()), (1, 0), result.stderr)
        self.assertIn(digest_of(previous), result.stderr)
        self.assertIn(wrong, result.stderr)

    def test_failed_verify_reports_the_cause_without_the_member_list(self):
        drafts = self.root / "drafts"
        self.hub.build(drafts)
        for report, reason in (
            ({"causes": [{"state": "FORK"}], "resource_view": {"membership": "omit-me"}}, "FORK"),
            ({"status": "no statement held"}, "no statement held"),
            ({"title": "Cannot verify", "detail": "missing store"}, "missing store"),
            (None, "exited 3"),
        ):
            with self.subTest(reason=reason):
                result = self.hub.publish(drafts, FAKE_VERIFY_EXIT="3", FAKE_VERIFY_REPORT=json.dumps(report))
                self.assertEqual((result.returncode, self.hub.signed()), (1, 0), result.stderr)
                self.assertIn(reason, result.stderr)
                self.assertNotIn("omit-me", result.stderr)

    def test_check_predecessor_before_signing_and_again_before_approval(self):
        drafts = self.root / "drafts"
        plan = self.hub.build(drafts)
        self.assertFalse(plan["predecessor_checked"])
        # Even a well-formed report cannot override a failed verification.
        failed = self.hub.publish(drafts, FAKE_VERIFY_EXIT="3")
        self.assertEqual((failed.returncode, self.hub.signed()), (1, 0), failed.stderr)
        self.assertIn("could not verify collection", failed.stderr)

        current = "f" * 64
        result = self.hub.publish(drafts, FAKE_ADVANCE=current)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn(current, result.stderr)
        self.assertIn(T.COLLECTION_ID, result.stderr)
        self.assertEqual(self.hub.signed(), len(step_names(drafts)) - 1)
        self.assertFalse((drafts / "receipts/edition.json").exists())
        # On a retry, matching inventory alone cannot serve as an approval receipt.
        retry = self.hub.publish(drafts, FAKE_CURRENT=current, FAKE_INVENTORY=plan["inventory_digest"])
        self.assertEqual(retry.returncode, 1, retry.stderr)
        self.assertIn("already selected", retry.stderr)
        self.assertEqual(self.hub.signed(), len(step_names(drafts)) - 1)

    def test_fresh_receipts_cannot_publish_against_a_superseded_genesis(self):
        for name, options in (("first", ()), ("refresh", ("--prev-edition", P.OTHER_EDITION))):
            with self.subTest(name=name):
                drafts = self.root / name
                self.hub.build(drafts, *options)
                done = self.hub.publish(drafts, FAKE_CURRENT="f" * 64, COMMONS_ALLOW_WARNINGS="1")
                self.assertEqual(done.returncode, 1, done.stderr)
                self.assertIn("resource_view.current", done.stderr)
                self.assertEqual(self.hub.signed(), 0)

    def test_the_script_stops_when_the_store_holds_no_blob_for_a_file_the_edition_lists(self) -> None:
        hub, drafts = self.hub, self.root / "drafts"
        plan = hub.build(drafts)
        done = hub.publish(drafts)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        approval = done.stdout.splitlines()[-1]
        page = next(item for item in plan["publish_blobs"] if item["path"] == "concepts/example.md")
        blobs = hub.store / "blobs" / "sha256"
        gone = {digest: (blobs / digest[7:]).read_bytes() for digest in (plan["inventory_digest"], page["content"])}
        (blobs / page["content"][7:]).unlink()
        done = hub.publish(drafts)
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertEqual(done.stdout.splitlines()[-1], approval)
        self.assertEqual(done.stderr.splitlines(), [NO_BLOB_ONE, f"  concepts/example.md ({page['content']})", NO_BLOB_THEN])
        # The inventory is one of the files it lists.
        (blobs / plan["inventory_digest"][7:]).unlink()
        done = hub.publish(drafts)
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertEqual(
            done.stderr.splitlines(),
            [NO_BLOB, f"  inventory.json ({plan['inventory_digest']})", f"  concepts/example.md ({page['content']})", NO_BLOB_THEN],
        )
        # Once the store holds them, a run signs nothing and passes.
        for digest, data in gone.items():
            (blobs / digest[7:]).write_bytes(data)
        calls = hub.calls()
        done = hub.publish(drafts)
        self.assertEqual((done.returncode, done.stderr, done.stdout.splitlines()[-1]), (0, "", approval))
        self.assertEqual(hub.calls(), calls)

    def test_the_script_hashes_with_sha256sum_or_shasum_and_stops_without_either(self) -> None:
        tools = {tool: shutil.which(tool) for tool in TOOLS}
        if not all(tools.values()):
            self.skipTest("a tool the script runs is not installed: " + ", ".join(t for t, p in tools.items() if not p))

        def path_with(*hashers: str) -> str:
            """A PATH with the tools the script runs and these SHA-256 tools only."""
            folder = self.root / ("bin-" + ("-".join(hashers) or "none"))
            folder.mkdir()
            for tool, found in [*tools.items(), *((h, shutil.which(h)) for h in hashers)]:
                (folder / tool).symlink_to(found)
            return str(folder)

        hub, drafts = self.hub, self.root / "drafts"
        hub.build(drafts)
        done = hub.publish(drafts, PATH=path_with())
        self.assertEqual(
            (done.returncode, done.stdout, done.stderr.splitlines()),
            (1, "", ["error: neither sha256sum nor shasum is installed, so this script cannot check that each file it "
                     "signs is the one the build listed. Nothing was signed. Install either one and run this script again."]),
        )
        self.assertEqual(hub.calls(), [])

        hashers = [hasher for hasher in ("sha256sum", "shasum") if shutil.which(hasher)]
        if not hashers:
            self.skipTest("neither sha256sum nor shasum is installed")
        for hasher in hashers:
            with self.subTest(hasher=hasher):
                other = Hub(self, self.bash, self.root / hasher)
                drafts = self.root / hasher / "drafts"
                plan = other.build(drafts)
                page = other.staging / "concepts/example.md"
                built = next(item["content"] for item in plan["publish_blobs"] if item["path"] == "concepts/example.md")
                kept = page.read_bytes()
                only = path_with(hasher)
                # Each tool finds the file that changed, and gives its digest as the build would.
                page.write_bytes(kept + b"\nEdited after the build.\n")
                done = other.publish(drafts, PATH=only)
                self.assertEqual(
                    (done.returncode, done.stdout, done.stderr.splitlines()), (1, "", [CHANGED_ONE, differs(page, built), BUILD_AGAIN])
                )
                page.write_bytes(kept)
                done = other.publish(drafts, PATH=only)
                self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
                self.assertEqual(done.stdout.splitlines()[1:-1], [f"done {step}" for step in step_names(drafts)])
                # Run again on the same PATH, which has no cmp: the copy at edition.json is this edition's own
                # receipt, and every step is skipped.
                approval = done.stdout.splitlines()[-1]
                done = other.publish(drafts, PATH=only)
                self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
                self.assertEqual(
                    done.stdout.splitlines(), [f"skip {step} (already published)" for step in step_names(drafts)] + [approval]
                )


if __name__ == "__main__":
    unittest.main()
