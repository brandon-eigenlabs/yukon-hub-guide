"""The first build must produce a tree the reader can use."""
import json
import tempfile
import unittest
from pathlib import Path

import test_scripts as T


class StagingParity(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.staging = Path(temp.name) / "staging"
        self.out = self.staging.parent / "drafts"

    def refused(self, message):
        rc, err = T.run_builder(self.staging, self.out)
        self.assertEqual(rc, 1, err)
        self.assertIn(message, err)
        for name in T.bes.GENERATED_PATHS:
            self.assertFalse((self.staging / name).exists())
        self.assertFalse(self.out.exists())

    def test_hidden_target_and_generated_directory(self):
        T.write_text(self.staging / ".notes.md", "private")
        for path in (".notes.md", "%2Enotes.md"):
            T.write_text(self.staging / "README.md", f"[Notes]({path}#heading)")
            self.refused("broken relative link")
        T.write_text(self.staging / "README.md", "[Data](data/) [Inventory](inventory.json)")
        self.assertEqual(T.run_builder(self.staging, self.out), (0, ""))

    def test_reference_links_and_html_use_the_final_tree(self):
        T.write_text(self.staging / ".hidden.md", "omitted")
        for link in ('[see][ref]\n\n[ref]: .hidden.md "title"', '[ref]:\n  <%2Ehidden.md>',
                     '<A HREF=".hidden.md">note</A>', "<img src='.hidden.md'>"):
            with self.subTest(link=link):
                T.write_text(self.staging / "README.md", link)
                self.refused("broken relative link")
        T.write_text(self.staging / "README.md", '<a href="../parent">bad</a>')
        self.refused("escapes staging root")
        T.write_text(self.staging / "README.md",
                     '[index][i]\n\n[i]: <inventory.json> "index"\n<a href="data/">Data</a>')
        self.assertEqual(T.run_builder(self.staging, self.out), (0, ""))

    def test_example_links_and_commented_headers_are_not_content(self):
        T.write_text(self.staging / "README.md", """<!--
---
licence: MIT
---
[example](nope.md)
-->
~~~~markdown
~~~
[ref]: nope.md
~~~~

`<a href="nope.md">example</a>`

    [example](nope.md)
""")
        self.assertEqual(T.run_builder(self.staging, self.out), (0, ""))

    def test_inline_examples_do_not_hide_later_links(self):
        for example in ("A stray <!--", "Use `<!--` to start a comment.", "``a ` <!--``",
                        "A `line\n<!--` next.", "<!-- ` -->", "`<!--` <!-- ` -->"):
            with self.subTest(example=example):
                text = example + "\n[missing](nope.md)\n[hidden](.hidden.md)"
                errors = []
                T.bes.validate_markdown_links(set(), "README.md", text, errors)
                self.assertEqual(len(errors), 2, errors)
        self.assertEqual(T.bes.markdown_targets("`<!--`\r\n<a href='hidden.md'>bad</a>"), ["hidden.md"])
        self.assertEqual(T.bes.markdown_targets(
            "<!-- ` [comment](hidden.md)\n```\n-->\n`[example](gone.md)` [live](ok.md)"
        ), ["ok.md"])

    def test_indented_references_and_embedded_media(self):
        for link in ("[ref]:\n\t.hidden.md", "[ref]:\n    <.hidden.md>", "![alt](.hidden.md)",
                     '<video poster=".hidden.md">', '<audio src=".hidden.md">',
                     '<area href=".hidden.md">', '<source src=".hidden.md">',
                     '<img srcset="data:image/png;base64,AA== 1x, .hidden.md 2x">',
                     '<source srcset="inventory.json, .hidden.md 2x">'):
            with self.subTest(link=link):
                T.write_text(self.staging / "README.md", link)
                self.refused("broken relative link")
        T.write_text(self.staging / "README.md", '<img src="data:image/svg+xml;utf8,<svg/>" '
                     'srcset="data:image/png;base64,AA== 1x, inventory.json 2x">')
        self.assertEqual(T.run_builder(self.staging, self.out), (0, ""))

    def test_generated_directory_collides(self):
        T.write_text(self.staging / "Data/guide.md", "# Guide")
        self.refused("Data, data")

    def test_generated_graph_checked_before_write(self):
        T.write_text(self.staging / "concepts/example.md", """---
role: concept
relations:
  - { rel: related, target: https://github.com/example/demo/blob/wiki/README.md }
---
# Example
""")
        self.refused("mutable GitHub wiki URL")

    def test_role_determines_type(self):
        for path in ("study.md", "experiments/control.md"):
            T.write_text(self.staging / path, "---\nrole: report\n---\n# " + path)
        T.write_text(self.staging / "experiments/other.md", "---\nrole: concept\n---\n# Concept")
        self.assertEqual(T.run_builder(self.staging, self.out), (0, ""))
        rows = json.loads((self.out / "publish-plan.json").read_text())["publish_blobs"]
        self.assertEqual({r["path"]: r["type"] for r in rows if r["path"].endswith(".md")},
                         {"study.md": "report", "experiments/control.md": "report",
                          "experiments/other.md": "synthesis"})

    def test_frontmatter_boundaries_and_spelling(self):
        for opening in ("Draft\n---", "<!-- banner -->\n---", "----", "\u200b---", "---\ufeff"):
            T.write_text(self.staging / "README.md", opening + "\nstatus: verified\n----\n# A")
            self.refused("frontmatter must start on line 1")
        for other in ("", "licence: NOASSERTION\n"):
            T.write_text(self.staging / "README.md", "---\nlicense: MIT\n" + other + "---\n")
            self.refused("use `licence:`")
        T.write_text(self.staging / "README.md", "```yaml\n---\nlicense: MIT\n---\n```")
        self.assertEqual(T.run_builder(self.staging, self.out), (0, ""))
