#!/usr/bin/env python3
"""Tests for the gate in templates/hub-control-plane/.github/workflows/hub-check.yml and for `hub_gate`, the same
gate run by hand (guide issues #37 and #26).

The gate is the run block of the workflow's last step, taken from the template as it stands and run the way GitHub
runs a `run:` step that names no shell: `bash -e <file>`. A stand-in for `commons` prints a saved report. The reports
in REPORTS are real: `commons hub check --base <rev> --json` printed them at research-commons 9acf988, in a scratch
hub made from templates/hub-control-plane/. Only `hub`, the checkout's absolute path, is replaced.

- clean push: the hub key's genesis, an identity's inception and the identity's grant to the hub key.
- eligible actor: the hub key's act for the identity under that grant.
- unknown actor: a contributor's act for the identity under a grant the hub does not hold.
- denied actor: the same act, after the identity's root cut that grant with --last-good none.
- unreferenced blob, forked log, detached line: a blob no statement names, two lines of one key at one seq, and a
  line whose predecessor the hub does not hold.

The failure paths use a report jq cannot read (BROKEN_REPORTS), a PATH without jq, and a stand-in whose first or second
run fails.

`hub_gate` is taken from the docs that define it and run the same way, with bash and, where it is installed, zsh.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / "templates" / "hub-control-plane" / ".github" / "workflows" / "hub-check.yml"
CI = ROOT / ".github" / "workflows" / "ci.yml"
GATE_STEP = "run commons hub check (fail-closed base + strict curated label gate)"
DEFINED_IN = ["docs/03-hub-standard.md", "docs/06-collaborator-workflow.md"]
TOOLS = ("bash", "git", "jq")

# Every action the two workflows use, at a commit whose action.yml says `runs: using: node24` (read with
# `gh api repos/<action>/contents/action.yml?ref=<commit>`). Check that again before you pin another commit here.
NODE24_PINS = {
    "actions/checkout": ("fbc6f3992d24b796d5a048ff273f7fcc4a7b6c09", "v5.1.0"),
    "actions/setup-go": ("924ae3a1cded613372ab5595356fb5720e22ba16", "v6.5.0"),
    "actions/setup-python": ("ece7cb06caefa5fff74198d8649806c4678c61a1", "v6.3.0"),
}

STAND_IN = """#!/bin/sh
# Stands in for commons: `hub check --base <rev> [--json]` prints a saved report.
if [ "$#" -lt 4 ] || [ "$1" != hub ] || [ "$2" != check ] || [ "$3" != --base ] || [ "$4" != "$FAKE_BASE" ]; then
  echo "stand-in commons: unexpected arguments: $*" >&2
  exit 99
fi
if [ "$5" = --json ]; then
  cat "$FAKE_REPORT"
  exit "${FAKE_JSON_EXIT:-0}"
fi
echo "gate: hub check (the report a person reads)"
exit "${FAKE_EXIT:-0}"
"""

REPORTS: dict[str, str] = {
    "clean push": """
{
  "base": "4cacc57a63db49407d5e76d71b6e90ffd677c011",
  "counts": {"admitted": 3, "admitted_and_labelled": 0, "could_not_check": 0, "not_applied": 0, "refused": 0},
  "evaluator": {
    "commit": "9acf9885ec22147fa160745b83bc6400daf23ac4",
    "time_verifier": "research-commons btctime/1",
    "tool": "1.0.0-rc.1"
  },
  "gate": "hub check",
  "head": "f116b53e61260142c9f607cdefee6e35c50b3b0e",
  "hub": "hub",
  "merge_base": "4cacc57a63db49407d5e76d71b6e90ffd677c011",
  "objects": [],
  "policy": {
    "digest": "sha256:29f4ef9bb53b83fba98a4b8b1f1cd0fc41ee27f14726d71731fb86920b1c1275",
    "name": "hub-policy.json at 4cacc57a63db49407d5e76d71b6e90ffd677c011",
    "revision": "4cacc57a63db49407d5e76d71b6e90ffd677c011",
    "source": "hub-policy.json at the policy revision"
  },
  "side_effects": "no registry change; no fetch; no cache"
}
""",
    "eligible actor": """
{
  "base": "f116b53e61260142c9f607cdefee6e35c50b3b0e",
  "counts": {"admitted": 2, "admitted_and_labelled": 1, "could_not_check": 0, "not_applied": 0, "refused": 0},
  "evaluator": {
    "commit": "9acf9885ec22147fa160745b83bc6400daf23ac4",
    "time_verifier": "research-commons btctime/1",
    "tool": "1.0.0-rc.1"
  },
  "gate": "hub check",
  "head": "9788a51965b097fd4f3207ef3bca7bc7723f3d27",
  "hub": "hub",
  "merge_base": "f116b53e61260142c9f607cdefee6e35c50b3b0e",
  "objects": [
    {
      "actor": {
        "freshness": "not_established",
        "freshness_note": "relative to held evidence; no claim that no cut exists",
        "grant": "c489bd09d4deee18c985ec108dd752d241d6a747c482429908ba3c5c67b06b3b",
        "identity": "c0ad1e3cb79dd939989c9c9d73fbbdde7cbba4ed47001f225fa7a85a0383ebb7",
        "state": "eligible"
      },
      "id": "e1a6a81fea9eebe574878a202820d935daed3de6477dd187c9dac50fc1782573",
      "labels": ["actor: eligible"],
      "path": "statements/ed25519-e1c14ea3dc33bc0d9a54ab99f5373cccf20c793df28bcf1c1e2618f3bd07d4f6/e1a6a81fea9eebe574878a202820d935daed3de6477dd187c9dac50fc1782573",
      "verdict": "admitted and labelled"
    }
  ],
  "policy": {
    "digest": "sha256:29f4ef9bb53b83fba98a4b8b1f1cd0fc41ee27f14726d71731fb86920b1c1275",
    "name": "hub-policy.json at f116b53e61260142c9f607cdefee6e35c50b3b0e",
    "revision": "f116b53e61260142c9f607cdefee6e35c50b3b0e",
    "source": "hub-policy.json at the policy revision"
  },
  "side_effects": "no registry change; no fetch; no cache"
}
""",
    "unknown actor": """
{
  "base": "9788a51965b097fd4f3207ef3bca7bc7723f3d27",
  "counts": {"admitted": 5, "admitted_and_labelled": 1, "could_not_check": 0, "not_applied": 0, "refused": 0},
  "evaluator": {
    "commit": "9acf9885ec22147fa160745b83bc6400daf23ac4",
    "time_verifier": "research-commons btctime/1",
    "tool": "1.0.0-rc.1"
  },
  "gate": "hub check",
  "head": "f25c670d2335fbaa29a3870c844df5cd3835a083",
  "hub": "hub",
  "merge_base": "9788a51965b097fd4f3207ef3bca7bc7723f3d27",
  "objects": [
    {
      "actor": {
        "freshness": "not_established",
        "freshness_note": "relative to held evidence; no claim that no cut exists",
        "grant": "1331b1c1f6de2b45fae6d721a96597a5a70a0abf408305b5831f7b968e761b23",
        "identity": "c0ad1e3cb79dd939989c9c9d73fbbdde7cbba4ed47001f225fa7a85a0383ebb7",
        "reasons": [
          "missing_evidence: grant",
          "no issuer-authenticated binding of this signer to identity c0ad1e3cb79d",
          "binds to no identity"
        ],
        "state": "unknown"
      },
      "id": "6cc7f18393358c6c4d631734adb1c3464e1583a87ebe691c8e486ea4b545c056",
      "label_details": [
        "missing_evidence: grant; no issuer-authenticated binding of this signer to identity c0ad1e3cb79d; binds to no identity"
      ],
      "labels": ["actor: unknown"],
      "path": "statements/ed25519-6107a90ef80031298d3a057e81d3feda7e4079e0735e95ffae1b9248bc6b5a58/6cc7f18393358c6c4d631734adb1c3464e1583a87ebe691c8e486ea4b545c056",
      "verdict": "admitted and labelled"
    }
  ],
  "policy": {
    "digest": "sha256:29f4ef9bb53b83fba98a4b8b1f1cd0fc41ee27f14726d71731fb86920b1c1275",
    "name": "hub-policy.json at 9788a51965b097fd4f3207ef3bca7bc7723f3d27",
    "revision": "9788a51965b097fd4f3207ef3bca7bc7723f3d27",
    "source": "hub-policy.json at the policy revision"
  },
  "side_effects": "no registry change; no fetch; no cache"
}
""",
    "denied actor": """
{
  "base": "93f2642e24b2affda2fd8c24453ddc27caab91ca",
  "counts": {"admitted": 5, "admitted_and_labelled": 1, "could_not_check": 0, "not_applied": 0, "refused": 0},
  "evaluator": {
    "commit": "9acf9885ec22147fa160745b83bc6400daf23ac4",
    "time_verifier": "research-commons btctime/1",
    "tool": "1.0.0-rc.1"
  },
  "gate": "hub check",
  "head": "6419de1d9040fdbcbdc85cee3bc05ce1e0d1ecc3",
  "hub": "hub",
  "merge_base": "93f2642e24b2affda2fd8c24453ddc27caab91ca",
  "objects": [
    {
      "actor": {
        "freshness": "not_established",
        "freshness_note": "relative to held evidence; no claim that no cut exists",
        "grant": "1331b1c1f6de2b45fae6d721a96597a5a70a0abf408305b5831f7b968e761b23",
        "identity": "c0ad1e3cb79dd939989c9c9d73fbbdde7cbba4ed47001f225fa7a85a0383ebb7",
        "reasons": ["cut_excluded: explicit null preserves nothing"],
        "state": "denied"
      },
      "id": "6cc7f18393358c6c4d631734adb1c3464e1583a87ebe691c8e486ea4b545c056",
      "label_details": ["cut_excluded: explicit null preserves nothing"],
      "labels": ["actor: denied"],
      "path": "statements/ed25519-6107a90ef80031298d3a057e81d3feda7e4079e0735e95ffae1b9248bc6b5a58/6cc7f18393358c6c4d631734adb1c3464e1583a87ebe691c8e486ea4b545c056",
      "verdict": "admitted and labelled"
    }
  ],
  "policy": {
    "digest": "sha256:29f4ef9bb53b83fba98a4b8b1f1cd0fc41ee27f14726d71731fb86920b1c1275",
    "name": "hub-policy.json at 93f2642e24b2affda2fd8c24453ddc27caab91ca",
    "revision": "93f2642e24b2affda2fd8c24453ddc27caab91ca",
    "source": "hub-policy.json at the policy revision"
  },
  "side_effects": "no registry change; no fetch; no cache"
}
""",
    "unreferenced blob": """
{
  "base": "93f2642e24b2affda2fd8c24453ddc27caab91ca",
  "counts": {"admitted": 0, "admitted_and_labelled": 1, "could_not_check": 0, "not_applied": 0, "refused": 0},
  "evaluator": {
    "commit": "9acf9885ec22147fa160745b83bc6400daf23ac4",
    "time_verifier": "research-commons btctime/1",
    "tool": "1.0.0-rc.1"
  },
  "gate": "hub check",
  "head": "1d51aef082151d1423eb464c31a545986ace3c78",
  "hub": "hub",
  "merge_base": "93f2642e24b2affda2fd8c24453ddc27caab91ca",
  "objects": [
    {
      "id": "sha256:07e8f4b421d3002274b88dc9d9d49a0bb19d4eebad096113a02bc6709388675a",
      "label_details": ["no statement in the evaluated set names it"],
      "labels": ["unreferenced"],
      "path": "blobs/sha256/07e8f4b421d3002274b88dc9d9d49a0bb19d4eebad096113a02bc6709388675a",
      "verdict": "admitted and labelled"
    }
  ],
  "policy": {
    "digest": "sha256:29f4ef9bb53b83fba98a4b8b1f1cd0fc41ee27f14726d71731fb86920b1c1275",
    "name": "hub-policy.json at 93f2642e24b2affda2fd8c24453ddc27caab91ca",
    "revision": "93f2642e24b2affda2fd8c24453ddc27caab91ca",
    "source": "hub-policy.json at the policy revision"
  },
  "side_effects": "no registry change; no fetch; no cache"
}
""",
    "forked log": """
{
  "base": "93f2642e24b2affda2fd8c24453ddc27caab91ca",
  "counts": {"admitted": 0, "admitted_and_labelled": 3, "could_not_check": 0, "not_applied": 0, "refused": 0},
  "evaluator": {
    "commit": "9acf9885ec22147fa160745b83bc6400daf23ac4",
    "time_verifier": "research-commons btctime/1",
    "tool": "1.0.0-rc.1"
  },
  "gate": "hub check",
  "head": "32b50577db0b59e5952baf4741b6ca92d9eeb3e7",
  "hub": "hub",
  "merge_base": "93f2642e24b2affda2fd8c24453ddc27caab91ca",
  "objects": [
    {
      "id": "3a00ced8af3cf239a2dc956df82c8dd05ef3a769ec8e7e1482ec3792215dd806",
      "label_details": [
        "at f069804876a5",
        "not held locally: sha256:07e8f4b421d3002274b88dc9d9d49a0bb19d4eebad096113a02bc6709388675a"
      ],
      "labels": ["FORK", "unavailable"],
      "path": "statements/ed25519-0a600d6c5cedba93152505c2b13acde2dbaf35f3734f06fa03f1ff6e19d18e8a/3a00ced8af3cf239a2dc956df82c8dd05ef3a769ec8e7e1482ec3792215dd806",
      "verdict": "admitted and labelled"
    },
    {
      "id": "6fbe8b103b8642ea2f54548193d0934adb9124ef92a4c2dce1610d09ff8a8d55",
      "label_details": [
        "at f069804876a5",
        "not held locally: sha256:07e8f4b421d3002274b88dc9d9d49a0bb19d4eebad096113a02bc6709388675a"
      ],
      "labels": ["FORK", "unavailable"],
      "path": "statements/ed25519-0a600d6c5cedba93152505c2b13acde2dbaf35f3734f06fa03f1ff6e19d18e8a/6fbe8b103b8642ea2f54548193d0934adb9124ef92a4c2dce1610d09ff8a8d55",
      "verdict": "admitted and labelled"
    },
    {
      "id": "f069804876a5170446290973d1486d007e4e6969969652e4e5920f0ab4c50de9",
      "label_details": ["not held locally: sha256:07e8f4b421d3002274b88dc9d9d49a0bb19d4eebad096113a02bc6709388675a"],
      "labels": ["unavailable"],
      "path": "statements/ed25519-0a600d6c5cedba93152505c2b13acde2dbaf35f3734f06fa03f1ff6e19d18e8a/f069804876a5170446290973d1486d007e4e6969969652e4e5920f0ab4c50de9",
      "verdict": "admitted and labelled"
    }
  ],
  "policy": {
    "digest": "sha256:29f4ef9bb53b83fba98a4b8b1f1cd0fc41ee27f14726d71731fb86920b1c1275",
    "name": "hub-policy.json at 93f2642e24b2affda2fd8c24453ddc27caab91ca",
    "revision": "93f2642e24b2affda2fd8c24453ddc27caab91ca",
    "source": "hub-policy.json at the policy revision"
  },
  "side_effects": "no registry change; no fetch; no cache"
}
""",
    "detached line": """
{
  "base": "93f2642e24b2affda2fd8c24453ddc27caab91ca",
  "counts": {"admitted": 0, "admitted_and_labelled": 1, "could_not_check": 0, "not_applied": 0, "refused": 0},
  "evaluator": {
    "commit": "9acf9885ec22147fa160745b83bc6400daf23ac4",
    "time_verifier": "research-commons btctime/1",
    "tool": "1.0.0-rc.1"
  },
  "gate": "hub check",
  "head": "8b5ca09cbeb91712cdc33f24ae71a7e8472b3c2e",
  "hub": "hub",
  "merge_base": "93f2642e24b2affda2fd8c24453ddc27caab91ca",
  "objects": [
    {
      "id": "3a00ced8af3cf239a2dc956df82c8dd05ef3a769ec8e7e1482ec3792215dd806",
      "label_details": [
        "waiting for seq 0..0",
        "not held locally: sha256:07e8f4b421d3002274b88dc9d9d49a0bb19d4eebad096113a02bc6709388675a"
      ],
      "labels": ["detached", "unavailable"],
      "path": "statements/ed25519-0a600d6c5cedba93152505c2b13acde2dbaf35f3734f06fa03f1ff6e19d18e8a/3a00ced8af3cf239a2dc956df82c8dd05ef3a769ec8e7e1482ec3792215dd806",
      "verdict": "admitted and labelled"
    }
  ],
  "policy": {
    "digest": "sha256:29f4ef9bb53b83fba98a4b8b1f1cd0fc41ee27f14726d71731fb86920b1c1275",
    "name": "hub-policy.json at 93f2642e24b2affda2fd8c24453ddc27caab91ca",
    "revision": "93f2642e24b2affda2fd8c24453ddc27caab91ca",
    "source": "hub-policy.json at the policy revision"
  },
  "side_effects": "no registry change; no fetch; no cache"
}
""",
}

# Not a report commons printed: jq cannot read it.
BROKEN_REPORTS: dict[str, str] = {"not JSON": "gate: hub check (the report a person reads)\n"}


def workflow_lines() -> list[str]:
    return WORKFLOW.read_text(encoding="utf-8").splitlines()


def step_script(name: str = GATE_STEP) -> str:
    """The run block of the workflow step called `name`, as GitHub hands it to the shell."""
    lines = workflow_lines()
    start = lines.index(f"      - name: {name}")
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("      - ")), len(lines))
    run = next(i for i in range(start + 1, end) if lines[i].strip() == "run: |")
    key = len(lines[run]) - len(lines[run].lstrip())
    body: list[str] = []
    for line in lines[run + 1 : end]:
        if line.strip() and len(line) - len(line.lstrip()) <= key:
            break
        body.append(line)
    while body and not body[-1].strip():
        body.pop()
    indent = min(len(line) - len(line.lstrip()) for line in body if line.strip())
    return "".join(line[indent:] + "\n" for line in body)


def strict_fail_labels() -> str:
    """The template's STRICT_FAIL_LABELS."""
    [labels] = [m.group(1) for line in workflow_lines() if (m := re.fullmatch(r'\s+STRICT_FAIL_LABELS: "([^"]*)"', line))]
    return labels


def jq_call(script: str) -> tuple[str, list[str]]:
    """The labels argument and the program, line by line, of the one `jq -r --arg labels` call in a script."""
    [(labels, program)] = re.findall(r"""jq -r --arg labels "([^"]*)" '([^']*)'""", script)
    return labels, [line.strip() for line in program.splitlines() if line.strip()]


def guide_texts() -> list[Path]:
    """The guide's Markdown and templates: every file that can tell a maintainer or a contributor what to run."""
    paths = [ROOT / "AGENTS.md", ROOT / "README.md", *(ROOT / "docs").rglob("*"), *(ROOT / "skills").rglob("*"), *(ROOT / "templates").rglob("*")]
    return sorted(path for path in paths if path.is_file() and path.suffix in (".md", ".tmpl", ".yml"))


def definitions() -> dict[str, list[str]]:
    """Every definition of `hub_gate` in the guide's Markdown and templates, by file, without its indentation."""
    found: dict[str, list[str]] = {}
    for path in guide_texts():
        lines = path.read_text(encoding="utf-8").splitlines()
        for i, line in enumerate(lines):
            if line.strip() == "hub_gate() {":
                indent = line[: len(line) - len(line.lstrip())]
                end = next(j for j in range(i + 1, len(lines)) if lines[j] == indent + "}")
                text = "".join(row[len(indent) :] + "\n" for row in lines[i : end + 1])
                found.setdefault(path.relative_to(ROOT).as_posix(), []).append(text)
    return found


def flagged(output: str, header: str) -> list[str]:
    """The lines a gate printed after its header."""
    lines = output.splitlines()
    return lines[lines.index(header) + 1 :]


WORKFLOW_HEADER = "::error::Curated hub strict label gate tripped:"
BY_HAND_HEADER = "hub_gate: these objects fail the gate:"


class Runner:
    """A scratch runner: RUNNER_TEMP and a bin directory, each with the stand-in commons, a hub checkout whose one
    commit is the base, and `no_jq`, a PATH with git and cat but no jq."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.temp, self.bin, self.hub = root / "runner-temp", root / "bin", root / "hub"
        self.no_jq = root / "no-jq"
        for folder in (self.temp, self.bin, self.hub, self.no_jq):
            folder.mkdir()
        for stand_in in (self.temp / "commons", self.bin / "commons"):
            stand_in.write_text(STAND_IN, encoding="utf-8")
            stand_in.chmod(0o755)
        for tool in ("git", "cat"):
            (self.no_jq / tool).symlink_to(str(shutil.which(tool)))
        self.git_env = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
        settings = ["-c", "user.name=Test", "-c", "user.email=", "-c", "commit.gpgsign=false"]

        def git(*args: str) -> str:
            env = {**os.environ, **self.git_env}
            return subprocess.run(["git", "-C", str(self.hub), *settings, *args], check=True, capture_output=True, text=True, env=env).stdout.strip()

        git("init", "-q")
        git("commit", "-q", "--allow-empty", "-m", "base")
        self.base = git("rev-parse", "HEAD")
        self.step = root / "step.sh"
        self.step.write_text(step_script(), encoding="utf-8")

    def env(self, report: str, base: str, **more: str) -> dict[str, str]:
        path = self.root / "report.json"
        path.write_text({**REPORTS, **BROKEN_REPORTS}[report], encoding="utf-8")
        return {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), **self.git_env, "FAKE_BASE": base, "FAKE_REPORT": str(path), **more}

    def run_step(self, report: str, labels: str | None, event: str = "push", base: str | None = None, **more: str) -> subprocess.CompletedProcess:
        """The workflow's last step, as GitHub runs it, with the job's and the step's environment. With `labels` None,
        STRICT_FAIL_LABELS is unset."""
        base = self.base if base is None else base
        env = self.env(report, base, RUNNER_TEMP=str(self.temp), EVENT=event, BASE=base, CREATED="false", **more)
        if labels is not None:
            env["STRICT_FAIL_LABELS"] = labels
        return subprocess.run([str(shutil.which("bash")), "-e", str(self.step)], cwd=self.hub, env=env, capture_output=True, text=True)

    def run_by_hand(self, shell: str, report: str, *labels: str, **more: str) -> subprocess.CompletedProcess:
        """`hub_gate origin/next [labels]`, defined as the docs define it, in a shell started without its startup files."""
        script = self.root / f"hub-gate.{shell}"
        script.write_text(definitions()[DEFINED_IN[0]][0] + 'hub_gate "$@"\n', encoding="utf-8")
        env = self.env(report, "origin/next", **more)
        env["PATH"] = str(self.bin) + os.pathsep + env["PATH"]
        start = [str(shutil.which(shell)), "--norc", "--noprofile"] if shell == "bash" else [str(shutil.which(shell)), "-f"]
        return subprocess.run([*start, str(script), "origin/next", *labels], cwd=self.hub, env=env, capture_output=True, text=True)


class RunnerCase(unittest.TestCase):
    def setUp(self) -> None:
        missing = [tool for tool in TOOLS if not shutil.which(tool)]
        if missing:
            self.skipTest(f"needs {', '.join(missing)}")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.runner = Runner(Path(tmp.name).resolve())
        self.labels = strict_fail_labels()


class WorkflowGateTests(RunnerCase):
    """The workflow's gate, run as GitHub runs it, on real reports."""

    def test_the_step_is_run_as_written(self) -> None:
        # A run block that names no shell, in a workflow with no `defaults`, runs as `bash -e {0}`; GitHub expands any
        # ${{ }} in it first, and this block has none.
        self.assertNotRegex(WORKFLOW.read_text(encoding="utf-8"), r"(?m)^\s*(shell|defaults):")
        self.assertNotIn("${{", step_script())
        self.assertEqual(self.labels, "unreferenced,FORK,detached")

    def test_a_clean_push_passes(self) -> None:
        for report in ("clean push", "eligible actor"):
            for labels in (self.labels, "", ",", ",unreferenced,,FORK,detached,"):
                with self.subTest(report=report, labels=labels):
                    done = self.runner.run_step(report, labels)
                    self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                    self.assertNotIn("::error::", done.stdout)

    def test_a_denied_or_unknown_actor_fails_whatever_the_labels(self) -> None:
        # `commons hub check` admits such an act and exits 0. An empty STRICT_FAIL_LABELS used to turn this gate off (#37).
        for report, state in (("unknown actor", "unknown"), ("denied actor", "denied")):
            [row] = json.loads(REPORTS[report])["objects"]
            for labels in (self.labels, "", ",", ",unreferenced,,FORK,detached,"):
                for event in ("push", "pull_request_target"):
                    with self.subTest(report=report, labels=labels, event=event):
                        done = self.runner.run_step(report, labels, event=event)
                        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
                        self.assertEqual(flagged(done.stdout, WORKFLOW_HEADER), [f'{row["path"]}: labels=["actor: {state}"] actor={state}'])

    def test_strict_fail_labels_sets_the_label_gate(self) -> None:
        for report, count in (("unreferenced blob", 1), ("forked log", 2), ("detached line", 1)):
            with self.subTest(report=report):
                done = self.runner.run_step(report, self.labels)
                self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
                self.assertEqual(len(flagged(done.stdout, WORKFLOW_HEADER)), count)
                # Empty entries are ignored, wherever they are.
                self.assertEqual(self.runner.run_step(report, ",unreferenced,,FORK,detached,").returncode, 1)
                # Empty, or holding only empty entries, the label gate is off.
                for labels in ("", ",", ",,"):
                    self.assertEqual(self.runner.run_step(report, labels).returncode, 0, labels)
        # A label is matched whole.
        self.assertEqual(self.runner.run_step("forked log", "unreferenced,detached").returncode, 0)
        self.assertEqual(self.runner.run_step("forked log", "FORK").returncode, 1)
        self.assertEqual(self.runner.run_step("detached line", "unavailable").returncode, 1)
        self.assertEqual(self.runner.run_step("detached line", "detach").returncode, 0)

    def test_exit_statuses_are_unchanged(self) -> None:
        # commons refuses (1) or cannot decide (3): the step exits with its status before the gate.
        for status in ("1", "3"):
            done = self.runner.run_step("unknown actor", self.labels, FAKE_EXIT=status, FAKE_JSON_EXIT=status)
            self.assertEqual(done.returncode, int(status))
            self.assertIn(f"::error::commons hub check failed (human exit={status}, json exit={status}).", done.stdout)
            self.assertNotIn(WORKFLOW_HEADER, done.stdout)
        # Only the second run fails.
        self.assertEqual(self.runner.run_step("clean push", self.labels, FAKE_JSON_EXIT="2").returncode, 2)
        # Only the first run fails, the one a person reads: its report passes the gate, and the step fails all the same.
        for status in ("1", "3"):
            done = self.runner.run_step("clean push", self.labels, FAKE_EXIT=status)
            self.assertEqual(done.returncode, int(status), done.stdout + done.stderr)
            self.assertIn(f"::error::commons hub check failed (human exit={status}, json exit=0).", done.stdout)
            self.assertNotIn(WORKFLOW_HEADER, done.stdout)
        # A push base the checkout does not hold, or a pull request without a base, is refused before commons runs.
        done = self.runner.run_step("clean push", self.labels, base="1" * 40)
        self.assertEqual(done.returncode, 2)
        self.assertIn("is unreachable (possible force-push)", done.stdout)
        done = self.runner.run_step("clean push", self.labels, event="pull_request_target", base="")
        self.assertEqual(done.returncode, 2)
        self.assertIn("refusing to evaluate PR under its own hub-policy.json", done.stdout)

    def test_an_unset_label_list_fails_the_step(self) -> None:
        # The step runs under `set -u`: a hub that deletes the STRICT_FAIL_LABELS line fails every run.
        for report in ("clean push", "denied actor"):
            with self.subTest(report=report):
                done = self.runner.run_step(report, None)
                self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
                self.assertIn("STRICT_FAIL_LABELS: unbound variable", done.stderr)
                self.assertNotIn(WORKFLOW_HEADER, done.stdout)

    def test_a_label_is_matched_whole_spaces_included(self) -> None:
        spaced = "unreferenced, FORK, detached"
        # Only the first entry has no space, so only it gates.
        self.assertEqual(self.runner.run_step("unreferenced blob", spaced).returncode, 1)
        for report in ("forked log", "detached line"):
            self.assertEqual(self.runner.run_step(report, spaced).returncode, 0, report)
        # The actor gate does not read the list.
        for report in ("unknown actor", "denied actor"):
            for labels in (spaced, " "):
                with self.subTest(report=report, labels=labels):
                    self.assertEqual(self.runner.run_step(report, labels).returncode, 1)

    def test_a_report_jq_cannot_read_fails_the_step(self) -> None:
        done = self.runner.run_step("not JSON", self.labels)
        self.assertNotEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertNotIn(WORKFLOW_HEADER, done.stdout)
        # Without jq on PATH.
        done = self.runner.run_step("clean push", self.labels, PATH=str(self.runner.no_jq))
        self.assertEqual(done.returncode, 127, done.stdout + done.stderr)

    def test_the_workflow_is_ascii(self) -> None:
        # Hubs copy it by hand.
        self.assertTrue(WORKFLOW.read_bytes().isascii())


class DocumentedGateTests(unittest.TestCase):
    """`hub_gate`, the gate by hand, as the docs define it."""

    def test_the_docs_define_it_once_each_in_the_same_words(self) -> None:
        found = definitions()
        self.assertEqual(sorted(found), DEFINED_IN)
        self.assertEqual([len(found[where]) for where in DEFINED_IN], [1, 1])
        self.assertEqual(found[DEFINED_IN[0]], found[DEFINED_IN[1]])

    def test_its_filter_is_the_workflows(self) -> None:
        labels, program = jq_call(step_script())
        self.assertEqual(labels, "$STRICT_FAIL_LABELS")
        for where, texts in definitions().items():
            for text in texts:
                with self.subTest(where=where):
                    self.assertEqual(jq_call(text), ("${2-" + strict_fail_labels() + "}", program))

    def test_every_by_hand_check_uses_it(self) -> None:
        # Each of these tells a maintainer or a contributor to check a change by hand.
        for where in (
            "AGENTS.md",
            "docs/03-hub-standard.md",
            "docs/05-translation-pipeline.md",
            "docs/06-collaborator-workflow.md",
            "skills/yukon-commons-hub/SKILL.md",
            "templates/collaborator/solver-workplan-snippet.md",
            "templates/hub-control-plane/.github/PULL_REQUEST_TEMPLATE.md",
            "templates/hub-control-plane/.github/workflows/hub-check.yml",
            "templates/hub-control-plane/README.md.tmpl",
            "templates/hub-control-plane/docs/ISSUE-AND-PR-PROCESS.md",
        ):
            with self.subTest(where=where):
                self.assertTrue("hub_gate" in (ROOT / where).read_text(encoding="utf-8"), f"{where} does not name hub_gate")

    def test_no_check_by_hand_runs_commons_hub_check_alone(self) -> None:
        # It exits 0 for a denied or unknown actor: a pull request, or a commit before its push, is checked with hub_gate.
        for path in guide_texts():
            where = path.relative_to(ROOT).as_posix()
            with self.subTest(where=where):
                found = re.findall(r"commons hub check --base (?:origin|upstream|HEAD)\S*", path.read_text(encoding="utf-8"))
                self.assertEqual(found, [], f"{where} runs commons hub check alone")

    def test_a_pull_request_is_checked_against_the_store_branch_as_it_is_now(self) -> None:
        # Against the store branch as a clone last fetched it, an act whose grant has been cut since still passes.
        maintainer = "git fetch origin <store-branch> && git fetch origin pull/<n>/head && git checkout --detach FETCH_HEAD && hub_gate origin/<store-branch>"
        contributor = "git fetch upstream next && hub_gate upstream/next"
        for where, flow in (
            ("docs/03-hub-standard.md", maintainer),
            ("templates/hub-control-plane/.github/workflows/hub-check.yml", maintainer),
            ("docs/06-collaborator-workflow.md", contributor),
            ("templates/hub-control-plane/docs/ISSUE-AND-PR-PROCESS.md", contributor),
            ("templates/hub-control-plane/.github/PULL_REQUEST_TEMPLATE.md", "git fetch upstream <store-branch> && hub_gate upstream/<store-branch>"),
            ("templates/hub-control-plane/.github/PULL_REQUEST_TEMPLATE.md", "git fetch origin <store-branch> && hub_gate origin/<store-branch>"),
        ):
            with self.subTest(where=where, flow=flow):
                # The text with its line breaks, indentation and comment marks taken out.
                text = " ".join(line.strip().lstrip("#") for line in (ROOT / where).read_text(encoding="utf-8").splitlines())
                self.assertTrue(flow in " ".join(text.split()), f"{where} does not fetch the store branch first")


class ByHandGateTests(RunnerCase):
    """`hub_gate` decides as the workflow's gate does."""

    def test_it_decides_as_the_workflow(self) -> None:
        shells = [shell for shell in ("bash", "zsh") if shutil.which(shell)]
        for report in REPORTS:
            for labels in ((), ("",), (",unreferenced,,FORK,detached,",), ("unreferenced, FORK, detached",), (" ",)):
                step = self.runner.run_step(report, labels[0] if labels else self.labels)
                for shell in shells:
                    with self.subTest(report=report, labels=labels, shell=shell):
                        done = self.runner.run_by_hand(shell, report, *labels)
                        self.assertEqual(done.returncode, step.returncode, done.stdout + done.stderr)
                        if step.returncode:
                            self.assertEqual(flagged(done.stderr, BY_HAND_HEADER), flagged(step.stdout, WORKFLOW_HEADER))
                        else:
                            self.assertEqual(done.stderr, "")

    def test_it_returns_what_commons_returns(self) -> None:
        for shell in [shell for shell in ("bash", "zsh") if shutil.which(shell)]:
            for status in ("1", "2", "3"):
                with self.subTest(shell=shell, status=status):
                    done = self.runner.run_by_hand(shell, "unknown actor", FAKE_EXIT=status, FAKE_JSON_EXIT=status)
                    self.assertEqual(done.returncode, int(status))
                    self.assertNotIn(BY_HAND_HEADER, done.stderr)
            # One run fails, on a report the filter passes: hub_gate fails all the same.
            for first, second in (("1", "0"), ("3", "0"), ("0", "2"), ("0", "3")):
                with self.subTest(shell=shell, first=first, second=second):
                    done = self.runner.run_by_hand(shell, "clean push", FAKE_EXIT=first, FAKE_JSON_EXIT=second)
                    self.assertEqual(done.returncode, int(first) or int(second), done.stdout + done.stderr)

    def test_it_fails_when_jq_fails_or_is_missing(self) -> None:
        for shell in [shell for shell in ("bash", "zsh") if shutil.which(shell)]:
            with self.subTest(shell=shell, jq="cannot read the report"):
                done = self.runner.run_by_hand(shell, "not JSON")
                self.assertNotEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertNotIn(BY_HAND_HEADER, done.stderr)
            with self.subTest(shell=shell, jq="not on PATH"):
                done = self.runner.run_by_hand(shell, "clean push", PATH=str(self.runner.no_jq))
                self.assertEqual(done.returncode, 127, done.stdout + done.stderr)


class ActionPinTests(unittest.TestCase):
    """Each action in the hub's workflow and in the guide's own CI is pinned by its full commit SHA, at the release
    NODE24_PINS names for it (#26). The test reads no action.yml: that each of those commits runs on Node 24 was checked
    by hand, with gh api, when the table was written."""

    def test_every_action_is_pinned_as_the_table_says(self) -> None:
        for path in (WORKFLOW, CI):
            uses = re.findall(r"(?m)^\s*(?:- )?uses: ([\w.-]+/[\w.-]+)@(\S+)(.*)$", path.read_text(encoding="utf-8"))
            self.assertTrue(uses, path)
            for action, ref, rest in uses:
                with self.subTest(workflow=path.name, action=action):
                    commit, release = NODE24_PINS[action]
                    self.assertEqual((ref, rest), (commit, f" # {release}"))


if __name__ == "__main__":
    unittest.main()
