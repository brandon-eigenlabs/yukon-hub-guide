"""The publisher keeps the fresh margin and bounds only remaining growth on a resume."""
import shutil
import tempfile
import unittest
from pathlib import Path

from test_publish_integrity import Hub, step_names


@unittest.skipUnless(shutil.which("bash") and shutil.which("jq"), "requires bash and jq")
class ResumeMarginTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.hub = Hub(self, shutil.which("bash"), root)
        self.drafts = root / "drafts"
        self.plan = self.hub.build(self.drafts)

    def run_size(self, size, **kwargs):
        return self.hub.publish(self.drafts, FAKE_SIGNED_BYTES=str(size), **kwargs)

    def test_only_the_edition_remains(self):
        fresh = self.run_size(65521, FAKE_SEQ="11")
        self.assertEqual((fresh.returncode, self.hub.signed()), (1, 0))
        first = self.run_size(65520, FAKE_SEQ="9", FAKE_REFUSE="edition.json")
        self.assertEqual(first.returncode, 2, first.stderr)
        count = len(step_names(self.drafts)) - 1
        self.assertEqual(self.hub.signed(), count)
        large = self.run_size(65537, FAKE_SEQ="32")
        self.assertEqual((large.returncode, self.hub.signed()), (1, count))
        warned = self.run_size(65521, FAKE_DRY_RUN="warned", FAKE_SEQ="32")
        self.assertEqual((warned.returncode, self.hub.signed()), (1, count))
        retry = self.run_size(65521)
        self.assertEqual((retry.returncode, self.hub.signed()), (0, count + 1), retry.stderr)

    def test_remaining_growth_counts_holds_and_describes(self):
        # Stop at the second content step, leaving both kinds of work to sign.
        first = self.run_size(65520, FAKE_REFUSE=self.plan["publish_blobs"][1]["path"])
        self.assertEqual((first.returncode, self.hub.signed()), (2, 1), first.stderr)
        remaining = 2 * (len(self.plan["publish_blobs"]) - 1) + len(self.plan["describes_drafts"])
        # Only counting every automatic holds reaches seq 100.
        seq = str(100 - remaining)
        for raw in (seq, "null", "0", "-1", "1.5", '"99"', "9007199254740991"):
            with self.subTest(seq=raw):
                blocked = self.run_size(65536, FAKE_SEQ=raw)
                self.assertEqual((blocked.returncode, self.hub.signed()), (1, 1), blocked.stderr)
        self.assertIn("sequence", blocked.stderr)
        self.assertEqual(self.run_size(65521).returncode, 1)  # no seq to bound the work
        retry = self.run_size(65535, FAKE_SEQ=seq)
        self.assertEqual(retry.returncode, 0, retry.stderr)
        self.assertEqual(self.hub.signed(), len(step_names(self.drafts)))

    def test_no_digit_transition_can_finish_at_limit(self):
        first = self.run_size(65520, FAKE_REFUSE=self.plan["describes_drafts"][-1])
        self.assertEqual(first.returncode, 2, first.stderr)
        retry = self.run_size(65536, FAKE_SEQ="98")
        self.assertEqual(retry.returncode, 0, retry.stderr)
