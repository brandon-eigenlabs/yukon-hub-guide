"""Offline integration check for the guide. Run from a clean guide checkout.
All keys, stores, and inputs are disposable. No push, no remotes and no network calls.
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

src = Path(__file__).resolve().parents[2]
assert (src / "scripts/build_edition_staging.py").is_file()
sys.path.insert(0, str(src / "tests"))
from test_hub_check_template import step_script, strict_fail_labels
import test_negatives as negatives

commons = shutil.which("commons")
if commons is None:
    sys.exit("Put the pinned commons executable on PATH (see TOOL_REF in hub-check.yml).")

with tempfile.TemporaryDirectory() as temp:
    root = Path(temp).resolve()
    assert not any((a / ".git").exists() for a in root.parents), (
        "Set TMPDIR to a directory outside any Git repository"
    )
    store, staging = root / "store", root / "staging"
    store.mkdir()
    staging.mkdir()
    key = root / "dummy.key"
    env = dict(PATH=os.environ["PATH"], HOME=str(root), COMMONS_KEY=str(key), LC_ALL="C")

    def run(*cmd):
        result = subprocess.run(cmd, cwd=store, env=env, text=True, capture_output=True)
        if result.returncode:
            raise RuntimeError((cmd[0], result.returncode, result.stderr[-1000:], result.stdout[-500:]))
        return result.stdout

    def load(path):
        return json.loads(path.read_text())

    print("Tier", 2 if "--tier2" in sys.argv else 1)
    run("commons", "init")
    run("git", "init", "-b", "next")
    run("git", "config", "user.name", "Fixture")
    run("git", "config", "user.email", "fixture@example.invalid")
    run("commons", "key", "new", "--out", key)
    signer = next(
        line.split()[1]
        for line in run("commons", "key", "show", key).splitlines()
        if line.startswith("signer:")
    )
    tier2 = "--tier2" in sys.argv
    controllers = [signer]
    if tier2:
        admin, admin_key, recovery = root / "admin", root / "admin.key", root / "cold.key"
        run("commons", "init", admin)
        for fresh in (admin_key, recovery):
            run("commons", "key", "new", "--out", fresh)
        cold = next(
            line.split()[1]
            for line in run("commons", "key", "show", recovery).splitlines()
            if line.startswith("signer:")
        )
        identity = json.loads(
            run("commons", "identity", "new", "--store", admin, "--key", admin_key, "--json")
        )["statements"][0]["statement"]
        controllers = [{"identity": identity}, {"key": cold}]
    draft = root / "genesis.json"
    draft.write_text(
        json.dumps(
            dict(
                kind="genesis",
                body=dict(
                    type="collection",
                    name="Disposable test",
                    controllers=controllers,
                    rule={"any_one": True},
                ),
            )
        )
    )
    # In Tier 2 this is also the worker's seq 0, used as --delegate-inception
    # below (docs/04 §4.3). The cold recovery key is a separate controller.
    collection = json.loads(run("commons", "publish", "--draft", draft, "--json"))["statements"][0][
        "statement"
    ]
    if tier2:
        permissions = [
            dict(kind="authored", targets=dict(any_content=True), amend="own"),
            dict(kind="holds", targets=dict(any_content=True)),
            dict(kind="edition", targets=dict(resources=[collection])),
            dict(kind="withdraw_approval", targets=dict(resources=[collection])),
        ]
        grant = json.loads(
            run(
                "commons",
                "identity",
                "grant",
                "--store",
                admin,
                "--key",
                admin_key,
                "--identity",
                identity,
                "--delegate",
                signer,
                "--delegate-inception",
                collection,
                "--permissions",
                json.dumps(permissions),
                "--json",
            )
        )["statements"][0]["statement"]
        run("commons", "pull", admin)
        env.update(IDENTITY_ID=identity, GRANT_ID=grant)
    template = src / "templates/hub-control-plane"
    for name in [".gitattributes", "hub-policy.json", ".github/workflows/hub-check.yml"]:
        (store / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(template / name, store / name)

    run("git", "add", ".gitattributes", "rc-store", ".github", "hub-policy.json")
    run("git", "commit", "-m", "Initialize store")

    def build(n, prev=None, inv=None, *, offline=False, refusal=None, stage=staging):
        out = root / f"drafts-{n}"
        args = [
            sys.executable,
            src / "scripts/build_edition_staging.py",
            "--staging-dir",
            stage,
            "--collection",
            collection,
            "--challenge",
            "demo/test",
            "--tag",
            f"edition-{n:03d}",
            "--out-drafts",
            out,
            "--licence-data",
            "NOASSERTION",
            "--licence-prose",
            "NOASSERTION",
            "--redistribution",
            "restricted",
        ]
        if not offline:
            args.extend(["--store", store])
        if prev:
            args.extend(["--prev-edition", prev])
        if inv:
            args.extend(["--prev-inventory", inv])
        if refusal:
            result = subprocess.run(args, cwd=store, env=env, text=True, capture_output=True)
            assert result.returncode == 2 and refusal in result.stderr, result
            assert not out.exists()
            return
        run(*args)
        assert load(out / "publish-plan.json")["predecessor_checked"] == (not offline)
        return out

    def refused_publish(out, *expected):
        before = set(store.glob("statements/*/*"))
        result = subprocess.run(
            ["bash", out / "publish-commands.sh"], cwd=store,
            env=dict(env, COMMONS_ALLOW_WARNINGS="1"), capture_output=True, text=True,
        )
        assert before == set(store.glob("statements/*/*")), "stale plan reached signing"
        assert result.returncode == 1, result
        for text in expected:
            assert text in result.stderr, result
        return load(out / "receipts/preflight-edition.json")

    def publish(out):
        output = run("bash", out / "publish-commands.sh")
        size = load(out / "receipts/preflight-edition.json")["statements"][0]
        assert f"{size['signed_bytes']} of {size['signed_bytes_limit']} signed bytes" in output, output
        snapshot = set(store.glob("statements/*/*"))
        run("bash", out / "publish-commands.sh")
        assert snapshot == set(store.glob("statements/*/*"))
        run("commons", "fsck")
        report = json.loads(run("commons", "verify", collection, "--json"))
        view = report["resource_view"]
        digest = next(
            x["member"] for x in view["membership"]["members"] if x.get("member_role") == "inventory"
        )
        assert digest == load(out / "publish-plan.json")["inventory_digest"]
        approval = load(out / "receipts/edition.json")["statements"][0]["statement"]
        run("commons", "verify", approval)
        return view["current"], store / "blobs/sha256" / digest.split(":")[1], approval

    # Exercise the actual template, including the extra actor and strict label checks.
    (root / "commons").symlink_to(Path(commons).resolve())
    gate = step_script()

    def check_changes(approval):
        (store / "README.md").write_text(f"# Fixture\nApproval {approval}\n")
        for paths in (["README.md"], ["blobs", "statements"]):
            run("git", "add", *paths)
            run("git", "commit", "-m", f"Update {paths[0]}")
            base = run("git", "rev-parse", "HEAD~1").strip()
            run("env", f"RUNNER_TEMP={root}", "EVENT=push", "CREATED=false", f"BASE={base}",
                f"STRICT_FAIL_LABELS={strict_fail_labels()}", "bash", "-e", "-c", gate)

    def audit(pin, name):
        wiki = root / name
        run(
            sys.executable,
            src / "scripts/render_wiki_tree.py",
            "--store",
            store,
            "--pin",
            pin,
            "--out",
            wiki,
            "--clean",
        )
        report = json.loads(
            run(
                sys.executable,
                src / "scripts/verify_hub_and_wiki.py",
                "--store",
                store,
                "--pin",
                pin,
                "--wiki-dir",
                wiki,
                "--json",
            )
        )
        assert report["result"] == "pass", report


    readme = staging / "README.md"
    readme.write_text("# First edition\n")
    (staging / "COMMONS.md").write_text("# Test fixture\n")
    first = publish(build(1))
    check_changes(first[2])
    audit(first[2], "first")
    readme.write_text("# Second edition\n")
    # A second first edition cannot be built with --store or signed offline.
    build(10, refusal="resource_view.current")
    refused_publish(build(11, offline=True), collection, first[0])
    # This plan is current at build time. The other approval will advance
    # the collection before we try to publish it with fresh receipts.
    competing = build(12, *first[:2], stage=shutil.copytree(staging, root / "competing"))
    # Introduce the public credit companion on the second edition only. The
    # first edition must still be readable and must not gain the new member.
    fixture = root / "credit-fixture"
    negatives.populate_negatives_staging(fixture)
    credits = negatives.sc.project(negatives.unaccepted(), [negatives.listing()])
    (fixture / negatives.hn.CREDITS_PATH).write_bytes(negatives.rows_per_line(credits))
    for path in fixture.rglob("*"):
        rel = path.relative_to(fixture)
        if not path.is_file() or rel.as_posix() in ("README.md", "COMMONS.md"):
            continue
        (staging / rel).parent.mkdir(parents=True, exist_ok=True)
        (staging / rel).write_bytes(path.read_bytes().replace(b"eigenlabs/demo", b"demo/test")
                                  .replace(b"CC0-1.0", b"NOASSERTION"))
    second = publish(build(2, *first[:2]))
    check_changes(second[2])
    audit(second[2], "current")
    audit(first[2], "previous")
    credit_path = negatives.hn.CREDITS_PATH
    payload = (staging / credit_path).read_bytes()
    assert (root / "current" / credit_path).read_bytes() == payload
    assert not (root / "previous" / credit_path).exists()
    credit_digest = "sha256:" + hashlib.sha256(payload).hexdigest()
    entry, = [r for r in load(second[1])["files"] if r["path"] == credit_path]
    assert entry["role"] == "lineage-data" and entry["content"] == credit_digest
    body, = [
        st["body"] for st in map(load, store.glob("statements/*/*"))
        if st["kind"] == "authored" and st["body"]["content"]["digest"] == credit_digest
    ]
    assert (body["type"], body["content"]["media_type"]) == ("dataset", "application/json")
    assert (body["replication"], body["shelf_life_days"]) == ("protocol", 7)
    assert body["licence"] == "NOASSERTION" and body["availability"]["redistribution"] == "restricted"
    print("Verified signed credit metadata, inventory membership and both pinned renders.")
    refused_publish(competing, first[0], second[0])
    # A full build without a previous inventory still needs a current predecessor.
    refused_publish(build(13, first[0], offline=True), first[0], second[0])

    # Isolate the inventory guard. The predecessor is current, but the supplied
    # inventory belongs to the previous edition of this same collection.
    old_digest, current_digest = ("sha256:" + inv.name for inv in (first[1], second[1]))
    assert old_digest != current_digest
    build(14, second[0], first[1], refusal="--prev-inventory digest")
    stale = build(15, second[0], first[1], offline=True)
    assert not refused_publish(stale, old_digest, current_digest).get("warnings")


    if tier2:
        statements = list(map(load, store.glob("statements/*/*")))
        for kind in ("authored", "holds", "describes", "edition"):
            delegated = kind in ("authored", "edition")
            records = [st for st in statements if st["kind"] == kind]
            assert records, kind
            for st in records:
                assert st["signer"] == signer
                assert st["rc"] == ("rc/2" if delegated else "rc/1")
                if delegated:
                    assert st["x_actor_v1"]["identity"] == identity
                    assert st["x_actor_v1"]["grant"] == grant
                else:
                    assert "x_actor_v1" not in st

    # A dry run succeeds with a warning if an approval is used as predecessor.
    readme.write_text("# Third edition\n")
    out = build(3, second[2], second[1], offline=True)
    before = set(store.glob("statements/*/*"))
    result = subprocess.run(["bash", out / "publish-commands.sh"], cwd=store, env=env,
                            text=True, capture_output=True)
    assert result.returncode == 1, result
    assert load(out / "receipts/preflight-edition.json")["warnings"]
    # A warning override cannot turn an approval ID into a predecessor.
    refused_publish(out, second[2], second[0])
    assert before == set(store.glob("statements/*/*"))
