"""Run the published shell examples against stubs. No network or Git operations."""
import re
import shutil
import subprocess
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STUBS = """
git() {
  echo "git $*" >&2
  case "$1" in
    cat-file) [ "$fail" != workflow ] ;;
    rev-parse) echo fixture ;;
    *) return 0 ;;
  esac
}
calls=0
hub_gate() {
  calls=$((calls + 1))
  echo "gate $calls" >&2
  [ "$fail" != "$calls" ]
}
sleep() { :; }
gh() {
  case "$2" in
    list)
      echo "poll $tries" >&2
      if [ "$fail" = list ]; then return 4; fi
      if [ "$tries" -gt 1 ]; then echo 42; fi
      ;;
    watch) [ "$3" = 42 ] && [ "$fail" != remote ] ;;
  esac
}
wait_for_check() { [ "$fail" != remote ]; }
"""


class PublicationSequence(unittest.TestCase):
    def test_first_failure_stops_the_documented_chain(self):
        docs = (ROOT / "docs/05-translation-pipeline.md").read_text().split("## Step 6 —", 1)[1]
        skill = (ROOT / "skills/yukon-commons-hub/SKILL.md").read_text().split("6. **Commit,", 1)[1]
        def blocks(text):
            return [textwrap.dedent(b) for b in re.findall(r"```bash\n(.*?)```", text, re.S)]

        commit, _, push = blocks(docs)[:3]
        for snippet in (commit, push, blocks(skill)[0]):
            self.assertNotIn("#", snippet)
            stages = ["workflow"]
            if "hub_gate" in snippet:
                stages += ["1", "2"]
            if "git push" in snippet:
                stages.append("remote")
            if "gh run list" in snippet:
                stages.append("list")
            for shell in ("bash", "zsh"):
                if not shutil.which(shell):
                    continue
                for fail in stages + ["none"]:
                    with self.subTest(shell=shell, fail=fail, snippet=snippet[:25]):
                        cmd = [shell, "-c", STUBS + '\nfail="$1"\n' + snippet, "example", fail]
                        result = subprocess.run(cmd, text=True, capture_output=True, timeout=5)
                        self.assertEqual(result.returncode, 4 if fail == "list" else int(fail != "none"), result.stderr)
                        log = result.stderr
                        if fail in ("workflow", "1"):
                            self.assertNotIn("git add blobs", log)
                        if fail == "workflow":
                            self.assertNotIn("git add README", log)
                        if fail == "list":
                            self.assertEqual(log.count("poll "), 1, log)
                        if fail == "none" and "gh run list" in snippet:
                            self.assertEqual(re.findall(r"poll (\d+)", log), ["1", "2", "1", "2"])
                        expected = 1 if fail in ("remote", "list") else 2 if fail == "none" and "git push" in snippet else 0
                        self.assertEqual(log.count("git push"), expected, log)
