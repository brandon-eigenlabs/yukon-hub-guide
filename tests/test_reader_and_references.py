#!/usr/bin/env python3
"""Tests for the frontmatter reader and for the page references that the builder refuses or reports.

The fixtures and helpers are the ones in test_scripts.py.
"""

from __future__ import annotations

import json
import random
import re
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any

import test_scripts as T

bes = T.bes

YUKON = "https://w3id.org/research-commons/yukon/rel/"
RC = "https://w3id.org/research-commons/vocab#"
OTHER_LINE_ENDS = "  \u0085\x0b\x0c\x1c\x1d\x1e"


def read(text: str) -> tuple[dict[str, Any], str, list[str]]:
    """A page's metadata, its body, and what the reader could not take as written."""
    meta, body = bes.parse_frontmatter(text)
    return dict(meta), body, meta.problems


def page(*lines: str) -> str:
    """A Markdown page with these frontmatter lines."""
    return "---\n" + "\n".join(lines) + "\n---\n# Other\n"


class BuilderCase(unittest.TestCase):
    """Runs the builder on the linked fixture plus one page, `leads/other.md`."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.count = 0

    def build(self, text: str, path: str = "leads/other.md", **files: str) -> tuple[int, str, Path, Path]:
        self.count += 1
        staging, drafts = self.root / f"staging-{self.count}", self.root / f"drafts-{self.count}"
        T.populate_linked_staging(staging)
        T.write_text(staging / path, text)
        for name, content in files.items():
            T.write_text(staging / name, content)
        rc, err = T.run_builder(staging, drafts)
        return rc, err, staging, drafts

    def refused(self, text: str, *messages: str) -> str:
        """The build stops, says each message, and writes nothing that could be signed."""
        rc, err, staging, drafts = self.build(text)
        self.assertEqual(rc, 1, (text, err))
        for message in messages:
            self.assertIn(message, err, text)
        self.assertFalse((staging / "inventory.json").exists(), text)
        self.assertFalse((drafts / "edition.json").exists(), text)
        self.assertFalse((drafts / "describes").exists(), text)
        return err

    def built(self, text: str) -> tuple[dict[str, Any], dict[str, Any], str]:
        """The build goes through: the page's `describes` body, publish-plan.json and stderr."""
        rc, err, _staging, drafts = self.build(text)
        self.assertEqual(rc, 0, (text, err))
        plan = json.loads((drafts / "publish-plan.json").read_text(encoding="utf-8"))
        return T.read_drafts(drafts)["leads/other.md"], plan, err


class FrontmatterReaderTests(BuilderCase):
    """What the frontmatter reader takes as written, and what it refuses instead of dropping."""

    def test_a_comma_inside_quotes_does_not_split_the_value(self) -> None:
        meta, _body, problems = read(
            page(
                "cites: [\"Smith, J. (2020)\", 'Doe, A. (2021)', plain]",
                "relations:",
                '  - { rel: related, target: "https://example.org/papers/Smith,_J._(2020)" }',
                "  - { rel: 'https://example.org/vocab/a,b#supports', target: concepts/example.md }",
            )
        )
        self.assertEqual(meta["cites"], ["Smith, J. (2020)", "Doe, A. (2021)", "plain"])
        self.assertEqual(
            meta["relations"],
            [
                {"rel": "related", "target": "https://example.org/papers/Smith,_J._(2020)"},
                {"rel": "https://example.org/vocab/a,b#supports", "target": "concepts/example.md"},
            ],
        )
        self.assertEqual(problems, [])
        # A quote in the middle of a value is a character. One at the start of an entry runs to its closing quote,
        # as in YAML, and one never closed holds the rest (the reader refuses such a list before it gets here).
        self.assertEqual(bes.parse_inline_list("[O'Neil 2020, d'Arcy 2021]"), ["O'Neil 2020", "d'Arcy 2021"])
        self.assertEqual(bes.parse_inline_list('["a, b]'), ['"a, b'])
        self.assertEqual(bes.parse_inline_list('["kudzu", "bosco", plain]'), ["kudzu", "bosco", "plain"])
        self.assertEqual(bes.parse_inline_map("{ rel: bounds, target: a.md }"), {"rel": "bounds", "target": "a.md"})

    def test_a_comma_that_cuts_a_value_stops_the_build(self) -> None:
        """A URL or relation URI with a comma used to be signed cut short, without a word."""
        url = "https://example.org/papers/Smith,_J._(2020)"
        for entry, rest in (
            (f"{{ rel: related, target: {url} }}", "`_J._(2020)`"),
            ("{ rel: related, target: https://en.wikipedia.org/w/index.php?title=Lattice&oldid=1,2 }", "`2`"),
            ("{ rel: https://example.org/vocab/a,b#supports, target: concepts/example.md }", "`b#supports`"),
            # A colon with no space after it does not end a key, in YAML as here.
            ("{ rel: related, target: https://example.org/a,b:c }", "`b:c`"),
        ):
            err = self.refused(
                page("relations:", f"  - {entry}"),
                f"validation error: leads/other.md: line 3: relations entry `{entry}` has {rest} after a comma",
                "Put the value in quotes, write a comma inside a value as %2C, or put `rel:` and `target:` on two lines",
            )
            self.assertEqual(err.count("validation error:"), 1, err)
        # A part after the comma that is `key: value` is read as a key, and refused as one.
        self.refused(
            page("relations:", "  - { rel: related, target: https://example.org/a,b: c }"),
            "leads/other.md: relations entry {'rel': 'related', 'target': 'https://example.org/a', 'b': 'c'} has 'b' besides `rel` and `target`",
            "put the value in quotes, write the comma as %2C, or put `rel:` and `target:` on two lines",
        )
        # `rel:cites`, with no space, is to YAML a key with no value, and the entry has no `rel`.
        for entry, glued in (
            ("{ rel:cites, target: papers/Demo2026.md }", "`rel:cites`"),
            ("{ rel: cites, target:papers/Demo2026.md }", "`target:papers/Demo2026.md`"),
        ):
            said = (
                f"line 3: relations entry `{entry}` has {glued}, which YAML reads as a key with no value, for a colon "
                "ends a key only when a space follows it: put a space after the colon"
            )
            self.assertEqual(read(page("relations:", f"  - {entry}"))[2], [said], entry)
            self.refused(page("relations:", f"  - {entry}"), "validation error: leads/other.md: " + said)
        # A key in quotes may be followed by its colon and its value with no space, as in JSON.
        meta, _body, problems = read(page("relations:", '  - {"rel":"cites", "target":"papers/a, b.md"}'))
        self.assertEqual((meta["relations"], problems), ([{"rel": "cites", "target": "papers/a, b.md"}], []))
        # Each of the three remedies signs the whole URL.
        for lines, signed in (
            ((f'  - {{ rel: related, target: "{url}" }}',), url),
            (("  - { rel: related, target: https://example.org/papers/Smith%2C_J._(2020) }",), url.replace(",", "%2C")),
            (("  - rel: related", f"    target: {url}"), url),
        ):
            body, _plan, _err = self.built(page("relations:", *lines))
            self.assertIn({"rel": "related", "url": signed}, body["links"], lines)

    def test_lines_end_at_line_feeds_only(self) -> None:
        for ch in OTHER_LINE_ENDS:
            text = f'---\ntitle: "Sums{ch}and bounds"\ncites: [Demo2026, Knuth{ch}1997]\nstatus: verified\n---\n# Heading\n'
            meta, _body, problems = read(text)
            self.assertEqual(meta, {"title": f"Sums{ch}and bounds", "cites": ["Demo2026", f"Knuth{ch}1997"], "status": "verified"}, repr(ch))
            if ch in bes.OTHER_BREAKS:
                # libyaml and Psych end a line there, and would read `and bounds"` as a line of its own.
                said = (
                    f"holds {bes._char_name(ch)}, which libyaml, Ruby's Psych and other YAML 1.1 readers take for the "
                    "end of a line, and YAML 1.2 readers do not: replace it with a space or a line feed"
                )
                self.assertEqual(problems, [f"line 2 {said}", f"line 3 {said}"], repr(ch))
            else:
                # YAML cannot read a control character written in a value, and the builder takes none.
                said = f"holds the control character U+{ord(ch):04X}, which the builder does not take in a value it reads: remove it"
                self.assertEqual(problems, [
                    f'line 2 (`title: "Sums\\x{ord(ch):02x}and bounds"`): the value of `title` {said}',
                    f"line 3 (`cites: [Demo2026, Knuth\\x{ord(ch):02x}1997]`): the `cites` entry {said}",
                ], repr(ch))
        self.assertEqual(sorted(bes.OTHER_BREAKS), ["\x85", " ", " "])
        self.assertEqual([bes._char_name(ch) for ch in bes.OTHER_BREAKS], [
            "a next line character (U+0085)", "a line separator (U+2028)", "a paragraph separator (U+2029)"])
        # Where libyaml ends the line, it reads a key of its own; in a block of text too.
        for lines in (("title: Sums status: verified",), ("notes: |", "  text status: verified")):
            self.assertIn("which libyaml, Ruby's Psych", read(page(*lines))[2][0], lines)
            self.refused(page(*lines), "validation error: leads/other.md: line ", "which libyaml, Ruby's Psych")
        # A carriage return still ends a line, alone or before a line feed.
        unix = '---\nid: a\ntitle: "T"\ncites: [x, y]\n---\n# H\n\nBody.\n'
        for eol in ("\n", "\r\n", "\r"):
            self.assertEqual(read(unix.replace("\n", eol)), ({"id": "a", "title": "T", "cites": ["x", "y"]}, "# H\n\nBody.", []), repr(eol))

        # Through the builder: a form feed in a title stops the build, and the message shows it.
        err = self.refused(
            '---\ntitle: "Sums\x0cand bounds"\ncites: [Knuth 1997, Demo2026]\n---\n# Other\n',
            'validation error: leads/other.md: line 2 (`title: "Sums\\x0cand bounds"`): the value of `title` holds the '
            "control character U+000C, which the builder does not take in a value it reads: remove it",
        )
        self.assertEqual(err.count("validation error:"), 1, err)

        # A `---` that shares its line with such a character opened or closed the frontmatter before.
        # It no longer does, and the page says so instead of losing its metadata.
        for text, line in (("--- title: x\n---\n# H\n", "line 1"), ("---\ntitle: x\n--- # H\n", "line 3")):
            meta, body, problems = read(text)
            self.assertEqual((meta, body, len(problems)), ({}, text, 1), text)
            self.assertIn(f"{line}: `---` is followed on the same line by a line separator that is not a line feed", problems[0])
        self.refused("---\ntitle: x\n---\u0085# H\n", "leads/other.md: line 3: `---` is followed on the same line")

    def test_the_body_is_handed_on_as_before(self) -> None:
        """For text without the other line separators, lines and body are what str.splitlines() gave."""
        rng = random.Random(1218)
        for _ in range(2000):
            text = "".join(rng.choice("ab-: \t\n\n\r") for _ in range(rng.randrange(0, 40)))
            self.assertEqual(bes.split_lines(text), text.splitlines(), repr(text))
        for text in (
            '---\nid: a\n---\n\n# H\n\nBody.\n\n',
            '---\nid: a\n---',
            '---\nid: a\n---\r\n# H\r\n\r\nBody.',
            "# No frontmatter\n\nBody.\n",
            "\n# Blank first line\n",
            "---\nnever closed\n",
            "",
        ):
            meta, body, problems = read(text)
            lines = text.splitlines()
            closed = lines[:1] == ["---"] and "---" in lines[1:]
            self.assertEqual(body, "\n".join(lines[lines.index("---", 1) + 1 :]) if closed else text, repr(text))
            self.assertEqual((bool(meta), problems), (closed, []), repr(text))
        # A page with one of the other separators in its body only: the builder's readers of the
        # body see the same lines as before.
        text = "---\nid: a\n---\n# Title more\n\x0c\nBody\n"
        self.assertEqual(read(text)[1].splitlines(), "\n".join(text.splitlines()[3:]).splitlines())

    def test_frontmatter_must_start_on_line_one(self) -> None:
        fm = 'title: "Other"\nstatus: verified\n---\n# O\n'
        # A byte order mark before the first `---` is ignored.
        self.assertEqual(read("﻿---\n" + fm), ({"title": "Other", "status": "verified"}, "# O", []))
        body, _plan, _err = self.built("﻿---\n" + fm)
        self.assertEqual((body["note"], "verified" in body["tags"]), ("leads/other.md · Other", True))
        # A page without frontmatter keeps its mark, as before.
        self.assertEqual(read("﻿# Heading\n"), ({}, "﻿# Heading\n", []))

        # A blank line before the first `---` used to lose the whole frontmatter without a word.
        for above, line in (("\n", 2), ("  \n\n", 3), ("﻿\n", 2), ("\r\n", 2)):
            meta, body, problems = read(above + "---\n" + fm)
            self.assertEqual((meta, body), ({}, above + "---\n" + fm), repr(above))
            self.assertEqual(len(problems), 1, repr(above))
            self.assertIn(f"the first `---` is on line {line}", problems[0])
            self.assertIn("frontmatter must start on line 1, so remove the blank line(s) above it", problems[0])
        self.refused("\n---\n" + fm, "validation error: leads/other.md: the first `---` is on line 2", "frontmatter must start on line 1")

        # Two rules with no `key:` line between them are not frontmatter, and neither is a rule
        # that follows other text.
        for text in ("\n---\n\nSome text.\n\n---\n# O\n", "# O\n\n---\ntitle: x\n---\n", "\n---\ntitle: never closed\n"):
            self.assertEqual(read(text), ({}, text, []), repr(text))

    def test_a_key_in_other_capitals_is_refused(self) -> None:
        """`Cites:` or `Status:` used to be passed over, and the page was built as if the line were not there."""
        self.assertEqual(sorted(bes.READ_KEYS), ["cites", "id", "licence", "relations", "role", "status", "submissions", "title"])
        # The list is the keys the builder really reads.
        source = (T.ROOT / "scripts" / "build_edition_staging.py").read_text(encoding="utf-8")
        self.assertEqual(set(re.findall(r'\b(?:(?:fm|meta)(?:\.get\(|\[)|entries\()"(\w+)"', source)), set(bes.READ_KEYS))

        for key in bes.READ_KEYS:
            for written in (key.capitalize(), key.upper(), f"{key[0].upper()}{key[1:]} "):
                meta, _body, problems = read(page("id: a", f"{written}: x"))
                said = f"line 3: the builder does not read the key `{written.strip()}` as `{key}`: write the key as `{key}`, in lower case"
                self.assertEqual(problems, [said], written)
                self.assertNotIn(key, {k for k in meta if k != "id"})
            # In quotes, or with a space before its colon, the key is the same to YAML, and read.
            for written in (f'"{key}"', f"'{key}'", f"{key} ", f"{key}\t"):
                meta, _body, problems = read(page(f"{written}: x"))
                self.assertEqual((meta.get(key), problems), ("x", []), written)
            self.assertEqual(read(page(f"{key}: x"))[2], [], key)
        # A key the builder does not read may be written in any way.
        self.assertEqual(read(page("Tags: [a, b]", "Author: Someone", '"reviewed by": nobody', "License: CC0-1.0"))[2], [])

        self.refused(
            page("Cites: [Demo2026]", "Status: verified"),
            "validation error: leads/other.md: line 2: the builder does not read the key `Cites` as `cites`",
            "write the key as `cites`",
            "validation error: leads/other.md: line 3: the builder does not read the key `Status` as `status`",
            "write the key as `status`",
        )

    def test_a_comment_after_a_value_is_refused(self) -> None:
        """`status: verified   # ...` used to make the comment the status, and a signed tag."""
        said = (
            "the builder does not take a comment after a value, which YAML drops: put the comment on a line of its "
            "own, or quote the value if the # belongs to it"
        )
        self.assertEqual(bes.COMMENT_AFTER_VALUE, said)
        for lines, line in (
            (("status: verified          # verified | active-lead | meta",), 2),
            (("title: Issue #12, revisited",), 2),
            (('status: "verified"   # or "active-lead"',), 2),
            (("title: 'Sums' # and 'bounds'",), 2),
            (("tags: [a, b]  # a key the builder does not read",), 2),
            (("cites:", "  - Demo2026 # the paper"), 3),
            (("relations:", "  - { rel: bounds, target: concepts/example.md }  # why"), 3),
            (("relations:", "  - rel: bounds # why", "    target: concepts/example.md"), 3),
            (("relations:", "  - rel: bounds", "    target: concepts/example.md # why"), 4),
        ):
            problems = read(page(*lines))[2]
            self.assertEqual(problems, [f"line {line} (`{lines[line - 2].strip()}`): {said}"], lines)
        # In brackets or braces the comment holds the closing one, and YAML reads the lines below into the list.
        for lines, line, what in (
            (("cites: [Demo2026, Knuth 1997 # the book]",), 2, "value"),
            (("relations:", "  - { rel: bounds, target: concepts/example.md # why }"), 3, "entry"),
        ):
            said_here = (
                f"the `#` begins a comment, which runs to the end of the line, so the bracket or brace that closes the "
                f"{what} is in the comment and YAML reads the lines below as part of the {what}: put the comment on a "
                "line of its own, or quote the text that holds the # if the # belongs to it"
            )
            self.assertEqual(read(page(*lines))[2], [f"line {line} (`{lines[line - 2].strip()}`): {said_here}"], lines)
        for lines in (
            ('title: "PR #979 and #980"',),
            ("title: 'PR #979'",),
            ("title: C# and F#",),
            ("title: 'it''s PR #12'",),
            ('title: "the \\"Ajtai\\" bound, PR #12"',),
            ('cites: ["Key #1", plain]',),
            ("relations:", "  - { rel: https://example.org/vocab#tests, target: https://example.org/page#part }"),
            ("relations:", '  - { rel: related, target: "notes #1" }'),
            ("# a comment on its own line", "status: verified", "  # and an indented one", "cites:", "  - Demo2026"),
            ("summary: |", "  - first, see PR #12", "  second line #13", "status: verified"),
            # A comment right after the colon is no value, as in YAML: the key has none, or the one on the lines below.
            ("status: # not decided",),
            ("cites: # below", "  - Demo2026"),
            ("notes: # a key the builder does not read",),
        ):
            self.assertEqual(read(page(*lines))[2], [], lines)
        self.assertEqual(read(page("status: # not decided"))[0]["status"], [])
        self.assertEqual(read(page("cites: &c # below", "  - Demo2026"))[0]["cites"], ["Demo2026"])

        err = self.refused(
            page("id: other", "status: verified          # verified | active-lead | meta"),
            f"validation error: leads/other.md: line 3 (`status: verified          # verified | active-lead | meta`): {said}",
        )
        self.assertEqual(err.count("validation error:"), 1, err)
        # With the comment on its own line the status is one word.
        body, _plan, _err = self.built(page("id: other", "# verified | active-lead | meta", "status: verified"))
        self.assertEqual(body["tags"], ["demo", "lead", "verified"])

    def test_status_role_title_id_and_licence_take_one_text_value(self) -> None:
        lead = T.record("leads/question.md", "lead", "a")
        for key in ("status", "role", "title", "id", "licence"):
            self.assertIn(key, bes.TEXT_KEYS)
            for value in (["verified", {"since": "2026-12-01"}], ["one"], {"value": "verified"}, 7):
                refs = bes.resolve_references("example/demo", [lead], {lead["path"]: {key: value}})
                self.assertEqual(
                    refs.errors,
                    [f"leads/question.md: `{key}` is {value!r}, which is not one text value: write `{key}: <value>` on one line, with no list or mapping under it"],
                )
                with self.assertRaises(bes.StagingError):
                    T.both_outputs([lead], {lead["path"]: {key: value}})
            for value in ("verified", "", [], None):
                self.assertEqual(bes.resolve_references("example/demo", [lead], {lead["path"]: {key: value}}).errors, [], (key, value))

        # A list under the key: the tag used to be signed as "['verified', {'since': '2026-12-01'}]".
        self.refused(
            page("status:", "  - verified", "  - { since: 2026-12-01 }"),
            "validation error: leads/other.md: `status` is ['verified', {'since': '2026-12-01'}], which is not one text value",
            "write `status: <value>` on one line",
        )
        self.refused(page("role: [lead]"), "leads/other.md: `role` is ['lead'], which is not one text value")
        # A mapping under the key used to be dropped.
        for lines, said in (
            (("status:", "  value: verified", "  since: 2026-12-01"), "line 3 (`value: verified`) is indented under `status` and is not read: write `status: <value>` on one line"),
            (("id: other", "    alias: another"), "line 3 (`alias: another`) is indented under `id` and is not read: write `id: <value>` on one line"),
        ):
            self.assertEqual(read(page(*lines))[2], [said], lines)
            err = self.refused(page(*lines), "validation error: leads/other.md: " + said)
            self.assertEqual(err.count("validation error:"), 1, err)
        # A value that YAML does not read as the text written used to be signed as that text: braces and all,
        # with the anchor or the tag in front of it, or as `>` alone.
        for line, key, what in (
            ("status: { value: verified }", "status", "is a mapping, not text"),
            ("title: &t Lattice sieving", "title", "names an anchor, which is not part of the text"),
            ("title: *t", "title", "is an alias of a value written elsewhere, not text"),
            ("status: !!str verified", "status", "has a tag, which is not part of the text"),
            ("role: |", "role", "is a block of text on the lines below"),
            ("licence: >-", "licence", "is a block of text on the lines below"),
        ):
            first = line.split(": ", 1)[1][0]
            said = (
                f"line 2 (`{line}`): to YAML a value that begins with `{first}` {what}, and `{key}` takes "
                f"one text value: write `{key}: <value>` on one line, in quotes if the `{first}` belongs to it"
            )
            self.assertEqual(read(page(line))[2], [said], line)
            err = self.refused(page(line), "validation error: leads/other.md: " + said)
            self.assertEqual(err.count("validation error:"), 1, err)
        # A list or a mapping with more after it on the line is no YAML.
        for line, begins in (("title: {Lattice} sieving", "{Lattice}"), ("title: [WIP] Lattice sieving", "[WIP]")):
            said = (
                f"line 2 (`{line}`): YAML cannot read a value that begins with `{begins}` and goes on after it: put the "
                "value of `title` in quotes"
            )
            self.assertEqual(read(page(line))[2], [said], line)
        # A block of text below `licence: >` is named once, on the key's line.
        self.assertEqual(len(read(page("licence: >", "  CC-BY-4.0", "  and more"))[2]), 1)
        meta, _body, problems = read(page('title: "{n}-gram sieving"', "tags: { a: b }", "author: &a Someone"))
        self.assertEqual((meta["title"], problems), ("{n}-gram sieving", []))
        # The same under a key the builder does not read is none of its business.
        self.assertEqual(read(page("summary: >", "  Two lines", "  of text.", "meta:", "  status: draft"))[2], [])
        # A key with nothing after the colon has no value: the page builds, with no status tag.
        body, _plan, _err = self.built(page("id: other", "status:", "title:", "licence:"))
        self.assertEqual((body["tags"], body["note"]), (["demo", "lead"], "leads/other.md · Other"))

    def test_a_bare_dash_under_a_text_key_is_refused(self) -> None:
        """An indented `-` below `licence: CC0-1.0` used to empty the key: the page was signed under the default licence."""
        for key, value in (("licence", "CC0-1.0"), ("role", "paper-note"), ("status", "verified"), ("id", "other"), ("title", "Other")):
            for lines, said in (
                # YAML reads the `-` as more of the value: `CC0-1.0 -`.
                (
                    (f"{key}: {value}", "  -"),
                    f"line 3 (`-`) is indented further than line 2, so YAML reads it as more of the value of `{key}` "
                    f"on that line: write `{key}: <value>` on one line",
                ),
                ((f"{key}:", "  -"), f"line 3 (`-`) is indented under `{key}` and is not read: write `{key}: <value>` on one line"),
            ):
                self.assertEqual(read(page(*lines))[2], [said], lines)
                err = self.refused(page(*lines), "validation error: leads/other.md: " + said)
                self.assertEqual(err.count("validation error:"), 1, err)
        # Under a list key a bare `-` is an empty entry, as before; at the start of a line it is passed over.
        meta, _body, problems = read(page("cites:", "  -", "  - Demo2026", "licence: CC0-1.0", "-"))
        self.assertEqual((meta["cites"], meta["licence"], problems), (["Demo2026"], "CC0-1.0", []))
        # Right below a text key with nothing after its colon, YAML reads a bare `-` as a list: the key's value.
        for key in bes.TEXT_KEYS:
            said = f"line 3 (`-`) is under `{key}` and is not read: write `{key}: <value>` on one line"
            self.assertEqual(read(page(f"{key}:", "-", "-"))[2], [said], key)
            self.refused(page(f"{key}:", "-"), "validation error: leads/other.md: " + said)

    def test_a_list_entry_that_is_not_text_to_yaml_is_refused(self) -> None:
        """`cites: [[a], b]` was read as the citation keys `[a]` and `b`; to YAML the first is a list."""
        for lines, line, key, first, what in (
            (("cites: [[a], b]",), 2, "cites", "[", "is a list, not text"),
            (("submissions: [12345678, {id: x}]",), 2, "submissions", "{", "is a mapping, not text"),
            (("cites:", "  - [Demo2026]"), 3, "cites", "[", "is a list, not text"),
            (("cites:", "  - &a Demo2026"), 3, "cites", "&", "names an anchor, which is not part of the text"),
            (("cites:", "  - *a"), 3, "cites", "*", "is an alias of a value written elsewhere, not text"),
            (("submissions:", "  - !!str 12345678"), 3, "submissions", "!", "has a tag, which is not part of the text"),
            (("cites:", "  - |", "    Demo2026"), 3, "cites", "|", "is a block of text on the lines below"),
            (("cites: [? Demo2026]",), 2, "cites", "?", "is a mapping, not text"),
            (("cites:", "  - ? Demo2026"), 3, "cites", "?", "is a mapping, not text"),
        ):
            said = (
                f"line {line} (`{lines[line - 2].strip()}`): to YAML a `{key}` entry that begins with `{first}` {what}: "
                f"write the entry as text, in quotes if the `{first}` belongs to it"
            )
            self.assertEqual(read(page(*lines))[2], [said], lines)
            self.refused(page(*lines), "validation error: leads/other.md: " + said)
        # In quotes they are text.
        meta, _body, problems = read(page("cites: [\"[a]\", '&b']", "submissions:", "  - '*c'"))
        self.assertEqual((meta["cites"], meta["submissions"], problems), (["[a]", "&b"], ["*c"], []))

    def test_an_indented_key_before_any_key_is_refused(self) -> None:
        """`  cites: [Demo2026]` as the first line used to be dropped as an indented line under no key."""
        for first, key in (
            ("  cites: [Demo2026]", "cites"),
            ("\tcites: [Demo2026]", "cites"),
            ("  Status: verified", "status"),
            ("  'cites': [Demo2026]", "cites"),
        ):
            said = (
                f"line 2 (`{first.strip()}`) is indented and comes before any key, so `{key}` is not read: "
                "write the key at the start of the line"
            )
            self.assertEqual(read(page(first, "role: lead"))[2], [said], first)
            self.refused(page(first, "role: lead"), "validation error: leads/other.md: " + said)
        # A key the builder does not read, or a list entry, before any key is passed over as before.
        for first in ("  tags: [x]", "  - cites: [Demo2026]", "- item"):
            self.assertEqual(read(page(first, "role: lead"))[2], [], first)

    def test_an_indented_key_below_a_value_is_refused(self) -> None:
        """Below a key the builder does not read that has its value on its line, an indented key it reads was dropped."""
        for lines, line, key, below in (
            (("id: other", "tags: [lattice]", " cites: [Demo2026]"), 4, "cites", "tags"),
            (("author: Someone", "  cites: [Demo2026]"), 3, "cites", "author"),
            (("author: Someone", "\tStatus: verified"), 3, "status", "author"),
            (("author: Someone", '  "cites": [Demo2026]'), 3, "cites", "author"),
            (('summary: "done"', "  cites: [Demo2026]"), 3, "cites", "summary"),
            (('summary: "two', 'lines"', "  cites: [Demo2026]"), 4, "cites", "summary"),
        ):
            said = (
                f"line {line} (`{lines[-1].strip()}`) is indented below `{below}:`, which already has a value, so "
                f"`{key}` is not read: write the key at the start of the line"
            )
            self.assertEqual(read(page(*lines))[2], [said], lines)
            err = self.refused(page(*lines), "validation error: leads/other.md: " + said)
            self.assertEqual(err.count("validation error:"), 1, err)
        # A mapping or a block of text under a key the builder does not read is YAML, and none of its business;
        # so is the rest of a value in quotes or brackets, and an indented key that the builder does not read.
        for lines in (
            ("author:", "  cites: [Demo2026]"),
            ("notes: |", "  cites: [Demo2026]"),
            ('summary: "two', '  status: lines"'),
            ("tags: [a,", "  cites: b]"),
            ("author: Someone", "  affiliation: Somewhere"),
            ("summary: The run with", "  id:7 was the best"),
        ):
            meta, _body, problems = read(page(*lines, "role: lead"))
            self.assertEqual((problems, "cites" in meta, "status" in meta), ([], False, False), lines)

    def test_a_line_that_is_not_key_value_is_refused(self) -> None:
        """`status verified` without its colon was dropped, and the rest of a title on a line of its own was lost."""
        for lines, line in (
            (("title: Sums and", "bounds"), 3),
            (("title: Other", "status verified", "cites: [Demo2026]"), 3),
            (("status verified", "role: lead"), 2),
            (("author: Someone", "status verified"), 3),
            # A colon is the end of a key only before white space, so these are not `key: value` either.
            (("title: Sums and", "https://example.org/x"), 3),
            (("status:verified", "role: lead"), 2),
            # The rest of a quoted or bracketed value ends at its closing quote or bracket.
            (('summary: "two', 'lines"', "status verified"), 4),
            (("tags: [a,", "b]", "bounds"), 4),
        ):
            said = (
                f"line {line} (`{lines[line - 2]}`) is not `key: value`, so it is not read: write the key and its "
                "colon, and keep a value on one line"
            )
            self.assertEqual(read(page(*lines))[2], [said], lines)
            err = self.refused(page(*lines), "validation error: leads/other.md: " + said)
            self.assertEqual(err.count("validation error:"), 1, err)
        # Lines below one key are named once: the first is enough to find the mistake.
        self.assertEqual(len(read(page("title: Sums and", "bounds", "and more", "role: lead"))[2]), 1)
        # The rest of a value in quotes or brackets, of a key the builder does not read, is YAML and is passed over.
        for lines in (('summary: "two', 'lines"'), ("summary: 'two", "lines'"), ("tags: [a,", "b]"), ("meta: { a: 1,", "b }")):
            self.assertEqual(read(page(*lines, "role: lead"))[2], [], lines)

    def test_a_text_value_that_goes_on_below_is_refused(self) -> None:
        """`title: "Sums and` above `bounds: a survey"` was signed as the title `"Sums and`, opening quote and all."""
        for lines in (
            ('title: "Sums and', 'bounds"'),
            ('title: "Example concept for lattice sieving', 'revisited: a survey"'),
            ("title: 'Sums and", "60:70 with 2^40 memory'"),
            ('title: "A long title', '  that goes on"'),
            ('title: "never closed #12',),
            ("title: 'Tis the season",),
            ("status: [verified,", "draft]"),
            ('id: "other', 'role: lead"'),
        ):
            key = lines[0].split(":", 1)[0]
            quote = lines[0].split(": ", 1)[1][0]
            said = (
                f"line 2 (`{lines[0]}`): the value opens a quote or a bracket that the line does not close, so YAML "
                f"reads the lines below it as part of the value: write `{key}: <value>` on one line"
            ) + (f"; if the `{quote}` is part of the value, put the whole value in quotes of the other kind" if quote in "\"'" else "")
            meta, _body, problems = read(page(*lines))
            self.assertEqual((problems, "role" in meta), ([said], False), lines)
            err = self.refused(page(*lines), "validation error: leads/other.md: " + said)
            self.assertEqual(err.count("validation error:"), 1, err)

    def test_a_value_in_quotes_or_brackets_goes_on_to_its_closing_line(self) -> None:
        """Inside a quoted value of a key the builder does not read, a line that began `status:` was read as the status."""
        said = (
            "line 3 (`status: quo ante for n < 60\"`) is inside the value that line 2 opens with a quote or a "
            "bracket, so `status` is not read: close that value on line 2"
        )
        lines = ('summary: "Sieving finds short vectors;', 'status: quo ante for n < 60"')
        meta, _body, problems = read(page(*lines))
        self.assertEqual((problems, "status" in meta), ([said], False))
        self.refused(page(*lines), "validation error: leads/other.md: " + said)
        # A status below the value is read, and it is not written twice.
        meta, _body, problems = read(page(*lines, "status: verified"))
        self.assertEqual((problems, meta["status"]), ([said], "verified"))
        # Other lines inside the value are part of it, as YAML has them, comments and keys alike.
        for lines in (
            ('summary: "Three results', "follow: the bound, the attack,", 'and the open question."'),
            ("summary: 'one", "# not a comment", "two'"),
            ('summary: "a \\"quoted', 'word\\" and more"'),
            ("tags: [a,", "b] # the second", "status: verified"),
            ("tags: [a,", "# see [b", "c]", "status: verified"),
            ('tags: [a, "b]",', "c]", "status: verified"),
        ):
            meta, _body, problems = read(page(*lines, "role: lead"))
            self.assertEqual((problems, meta["role"]), ([], "lead"), lines)
        for lines in (("tags: [a,", "b] # the second"), ("tags: [a,", "# see [b", "c]"), ('tags: [a, "b]",', "c]")):
            self.assertEqual(read(page(*lines, "status: verified"))[0]["status"], "verified", lines)

    def test_a_colon_ends_a_key_only_before_white_space(self) -> None:
        """As in YAML, `- cryptoeprint:2025/055` is one text entry and `id:7` is no key."""
        meta, _body, problems = read(
            page("cites:", "  - cryptoeprint:2025/055", "  - https://example.org/a", "relations:", "  - rel: related",
                 "    target: https://example.org/b")
        )
        self.assertEqual(problems, [])
        self.assertEqual(meta["cites"], ["cryptoeprint:2025/055", "https://example.org/a"])
        self.assertEqual(meta["relations"], [{"rel": "related", "target": "https://example.org/b"}])
        self.assertEqual(read(page("cites:", "cryptoeprint:2025/055"))[2], [bes._unread_line("cites", "cryptoeprint:2025/055")])
        meta, _body, problems = read(page("title:\tTabbed", "status: verified"))
        self.assertEqual((meta["title"], problems), ("Tabbed", []))

    def test_anchors_tags_and_block_headers_are_read_as_yaml_reads_them(self) -> None:
        """`meta: &m` or `notes: |2-` above an indented key stopped the build, although YAML nests the key."""
        for lines in (
            ("provenance: &prov", "  status: imported"),
            ("meta: !!map", "  cites: [Demo2026]"),
            ("meta: &m !!map", "  cites: [Demo2026]"),
            ("notes: |2-", "  status: drafted in May"),
            ("notes: >1+", "  cites: [Demo2026]"),
            ("notes: | # kept as written", "  cites: [Demo2026]"),
        ):
            meta, _body, problems = read(page(*lines, "role: lead"))
            self.assertEqual((problems, "cites" in meta, "status" in meta, meta["role"]), ([], False, False, "lead"), lines)

    def test_quoted_values_are_read_as_yaml_reads_them(self) -> None:
        """`title: 'Shor''s algorithm: a survey'`, as PyYAML writes it, was signed with both quotes."""
        for line, title in (
            ("title: 'Shor''s algorithm: a survey'", "Shor's algorithm: a survey"),
            ('title: "Fix \\"#12\\" and C:\\\\new"', 'Fix "#12" and C:\\new'),
            ('title: "caf\\u00e9 \\x41\\tB"', "café A\tB"),
            ('title: "\\q and \\ud800 are kept as written"', "\\q and \\ud800 are kept as written"),
        ):
            meta, _body, problems = read(page(line))
            self.assertEqual((meta["title"], problems), (title, []), line)
        self.assertEqual(read(page("cites: ['it''s', \"a\\\\b\"]"))[0]["cites"], ["it's", "a\\b"])
        body, _plan, _err = self.built(page("title: 'Shor''s algorithm: a survey'"))
        self.assertEqual(body["note"], "leads/other.md · Shor's algorithm: a survey")

    def test_the_frontmatter_markers_start_their_lines(self) -> None:
        """An indented `---` in a block of text ended the frontmatter there, and every key below it was dropped."""
        meta, _body, problems = read(
            page("summary: |", "  Part one", "  ---", "  Part two", "status: verified", "cites: [Demo2026]")
        )
        self.assertEqual((problems, meta["status"], meta["cites"]), ([], "verified", ["Demo2026"]))
        meta, _body, problems = read("--- \ntitle: A\n---  \n# A\n")
        self.assertEqual((meta["title"], problems), ("A", []))
        # A `---` in a block of text at any depth, or in a value broken over lines, is part of that value.
        for lines in (
            ("params:", "  description: >-", "    Long", "    ---", "    on"),
            ("notes:", "  - |", "    text", "    ---", "  - other"),
            ("notes:", "  - note: |", "      text", "      ---", "    other: y"),
            ("summary: Part one", "  ---", "  Part two"),
            ("meta:", "  ---"),
        ):
            meta, _body, problems = read(page(*lines, "status: verified", "cites: [Demo2026]"))
            self.assertEqual((problems, meta["status"], meta["cites"]), ([], "verified", ["Demo2026"]), lines)
        # Under a key the builder reads, or above every key, it is not part of a value the builder reads.
        moved = (
            "is indented, so it does not end the frontmatter: if the frontmatter ends there, write the `---` at the "
            "start of its line; if not, remove it"
        )
        for lines, line in (
            (("title: A", " ---", "status: verified"), 3),
            (("cites:", "  - Demo2026", "  ---", "status: verified"), 4),
            ((" ---", "title: A"), 2),
        ):
            self.assertEqual(read(page(*lines))[2], [f"line {line} (`---`) {moved}"], lines)
            self.refused(page(*lines), f"validation error: leads/other.md: line {line} (`---`) {moved}")
        for text, said in (
            ("---\ntitle: A\n ---\n# A\n", "line 3 (`---`) is indented, so it does not end the frontmatter, and the "
             "page's frontmatter is not read: write the `---` that ends it at the start of its line"),
            ("---\ntitle: A\n ---\n# A\n---\nmore\n", f"line 3 (`---`) {moved}"),
            ("  ---\ntitle: A\n---\n# A\n", "the first `---` is on line 1, and is indented, so the frontmatter (lines 1 "
             "to 3) is not read and the page has no id, title, role, status or references: frontmatter must start on "
             "line 1, so write the `---` at the start of its line"),
            ("\n  ---\ntitle: A\n---\n# A\n", "the first `---` is on line 2, after 1 blank line(s), and is indented, so "
             "the frontmatter (lines 2 to 4) is not read and the page has no id, title, role, status or references: "
             "frontmatter must start on line 1, so remove the blank line(s) above it and write the `---` at the start "
             "of its line"),
        ):
            self.assertEqual(read(text)[2], [said], text)
            self.refused(text, "validation error: leads/other.md: " + said)

    def test_frontmatter_that_no_line_dashes_ends_is_named(self) -> None:
        """Frontmatter ended with `...`, or not at all, was passed over: the page lost its id, title and references."""
        never = (
            "the frontmatter that line 1 opens is never closed, so it is not read and the page has no id, title, "
            "role, status or references: end it with a line `---`"
        )
        dots = (
            "line 3 (`...`) ends frontmatter in some YAML tools but not here, and no line `---` ends it, so the "
            "page's frontmatter is not read: write `---` in its place"
        )
        for text, said in (
            ("---\ntitle: A\nstatus: verified\n\n# A\n\nText.\n", never),
            ("---\ntitle: A\n...\n# A\n", dots),
            ("---\nTitle: A\n", never),
            # The indented `---` is a line of the block of text.
            ("---\nnotes: |\n  ---\ntitle: A\n", never),
        ):
            self.assertEqual(read(text), ({}, text, [said]), text)
            self.refused(text, "validation error: leads/other.md: " + said)
        # A page that opens with a rule, with no line below it that begins with a key the builder reads, is
        # left alone: it has no frontmatter to lose.
        for text in (
            "---\n\nSome text.\n",
            "---\nauthor: x\n\n# A\n",
            " ---\nNote: draft.\n ---\n# A\n",
            "---\n\nAbstract: x\n\nNote: y\n",
            "---\nSome text.\n\ntitle: x\n",
        ):
            self.assertEqual(read(text), ({}, text, []), text)
        # Closed further down, a line `...` is named where it is.
        text = "---\ntitle: A\n...\n# A\n\n---\n\nmore\n"
        said = (
            "line 3 (`...`) ends frontmatter in some YAML tools but not here: if the frontmatter ends there, write "
            "`---` in its place; if not, remove it"
        )
        self.assertEqual(read(text)[2], [said])
        self.refused(text, "validation error: leads/other.md: " + said)
        # Frontmatter written as one mapping on one line, which YAML reads key by key.
        for lines, what in (
            (("{title: A, status: verified}",), "a mapping on one line"),
            (("[a, b]",), "a list on one line"),
            (("{title: A,", "status: verified}"), "a mapping in braces"),
            (("[a,", "b]"), "a list in brackets"),
            # Indented, with an anchor or a tag in front of it, it is the same to YAML.
            ((" {title: A,", "status: verified}"), "a mapping in braces"),
            (("&f {title: A, status: verified}",), "a mapping on one line"),
        ):
            said = f"line 2 (`{lines[0].strip()}`) is {what}, which the builder does not read: write one `key: value` to a line"
            self.assertEqual(read(page(*lines))[:3:2], ({}, [said]), lines)
            self.refused(page(*lines), "validation error: leads/other.md: " + said)
        # A key in brackets or braces, before its colon, is a key: none the builder reads.
        self.assertEqual(read(page("[a, b]: c", "{a: b}: c", "role: lead"))[2], [])
        # An indented `---` followed by a separator other than a line feed is no marker, cut short or not.
        self.assertFalse(bes._marker_cut_short(" --- x"))
        self.assertTrue(bes._marker_cut_short("--- x"))

    def test_white_space_yaml_keeps_is_refused(self) -> None:
        """str.strip() took a no-break space or U+3000 off a key or a value, which YAML keeps as part of it."""
        for lines, said in (
            (("status: verified ",), "line 2 (`status: verified `): the value of `status` ends with a no-break space (U+00A0), which YAML does not take for a space and keeps as part of the value: remove it"),
            (("title: 　Lattice",), "line 2 (`title: 　Lattice`): the value of `title` begins with an ideographic space (U+3000), which YAML does not take for a space and keeps as part of the value: remove it"),
            (("cites: [a, b]",), "line 2 (`cites: [a, b]`): the `cites` entry `b` begins with a narrow no-break space (U+202F), which YAML does not take for a space and keeps as part of the entry: remove it"),
            (("cites:", "  - Demo2026 "), "line 3 (`- Demo2026 `): the `cites` entry `Demo2026` ends with a no-break space (U+00A0), which YAML does not take for a space and keeps as part of the entry: remove it"),
            (("title : x",), "line 2: the builder does not read the key `title ` as `title`: it holds a no-break space (U+00A0), which YAML reads as part of the key: write the key as `title`"),
            ((" cites: [a]",), "line 2: the builder does not read the key ` cites` as `cites`: it holds a no-break space (U+00A0), which YAML reads as part of the key: write the key as `cites`"),
        ):
            self.assertEqual(read(page(*lines))[2], [said], lines)
            self.refused(page(*lines), "validation error: leads/other.md: " + said)
        # In the middle of a value it is part of the text, as in YAML.
        meta, _body, problems = read(page("title: Sums and bounds", "cites: [Knuth 1997]"))
        self.assertEqual((meta["title"], meta["cites"], problems), ("Sums and bounds", ["Knuth 1997"], []))

    def test_a_value_yaml_cannot_read_as_text_is_refused(self) -> None:
        """`title: Note: see below` or `title: [WIP] Sieving` was signed as written, though YAML reads no such title."""
        for line, what in (
            ("title: Note: see below", "has a colon followed by a space in it"),
            ("title: Open question:", "ends with a colon"),
            ("title: Open question: # why", "ends with a colon"),
            ("title: @home", "begins with `@`"),
            ("title: `code` and more", "begins with `` ` ``"),
            ("status: - verified", "begins with `-` and a space"),
            ("status: -", "is `-` alone"),
            ("role: ? lead", "begins with `?` and a space"),
            ("role: :", "is `:` alone"),
            ("licence: %CC0", "begins with `%`"),
            ("id: ,x", "begins with `,`"),
            ("id: ]x", "begins with `]`"),
        ):
            key = line.split(":", 1)[0]
            said = f"line 2 (`{line}`): YAML cannot read a value that {what}: put the value of `{key}` in quotes"
            self.assertEqual(read(page(line))[2], [said], line)
            self.refused(page(line), "validation error: leads/other.md: " + said)
        said = (
            "line 2 (`title: \"Sieving\" revisited`): YAML cannot read a value that goes on after its closing quote: "
            "put the value of `title` in single quotes, with each `'` in it written `''`, as in `'\"Sieving\" revisited'`"
        )
        self.assertEqual(read(page('title: "Sieving" revisited'))[2], [said])
        self.refused(page('title: "Sieving" revisited'), "validation error: leads/other.md: " + said)
        # A comment right after a closing quote is a comment to YAML, as one after a space.
        self.assertEqual(read(page('title: "Sums"#draft'))[2], [f"line 2 (`title: \"Sums\"#draft`): {bes.COMMENT_AFTER_VALUE}"])
        # These YAML reads as the text written.
        for line, value in (
            ("title: -x and -y", "-x and -y"),
            ("title: ?x", "?x"),
            ("title: :x", ":x"),
            ("title: x] and x}", "x] and x}"),
            ("title: 10:30 meeting", "10:30 meeting"),
            ("title: https://example.org/a", "https://example.org/a"),
            ('title: "a\\U0001F512b\\_c\\/d"', "a\U0001f512b\u00a0c/d"),
            ('title: "Sums"  ', "Sums"),
        ):
            meta, _body, problems = read(page(line))
            self.assertEqual((meta["title"], problems), (value, []), line)

    def test_an_entry_yaml_reads_as_a_mapping_is_refused(self) -> None:
        """`cites: [cryptoeprint: 2025/055]` was read as the key `cryptoeprint: 2025/055`, which links nothing."""
        for lines, said in (
            # In brackets the advice is quotes: out of quotes, readers built on libyaml before 0.2.2 cannot read the colon.
            (("cites: [cryptoeprint: 2025/055]",), "to YAML the `cites` entry `cryptoeprint: 2025/055` is a mapping, not text, for its colon is followed by a space: put the entry in quotes, as in `'cryptoeprint:2025/055'`, and keep the space only if it belongs to the entry"),
            (("cites: [Demo2026, Knuth 1997: TAOCP]",), "to YAML the `cites` entry `Knuth 1997: TAOCP` is a mapping, not text, for its colon is followed by a space: put the entry in quotes, as in `'Knuth 1997:TAOCP'`, and keep the space only if it belongs to the entry"),
            (("submissions: [12345678:]",), "YAML cannot read the `submissions` entry `12345678:`, which ends with a colon: put the entry in quotes"),
            (("cites: ['a': b]",), "to YAML the `cites` entry `'a': b` is a mapping, not text: put the whole entry in quotes"),
            (("cites: [@a]",), "YAML cannot read a `cites` entry that begins with `@`: put the entry in quotes"),
            (("cites: [- a]",), "YAML cannot read a `cites` entry that begins with `-`: put the entry in quotes"),
            (("cites:", "  - - a"), "to YAML a `cites` entry that begins with `-` and a space is a list, not text: write the entry as text, in quotes if the `-` belongs to it"),
            (("cites: [`a`]",), "YAML cannot read a `cites` entry that begins with `` ` ``: put the entry in quotes"),
            (("cites:", "  - ,a"), "YAML cannot read a `cites` entry that begins with `,`: put the entry in quotes"),
            (("cites:", '  - "Demo2026" and more'), "YAML cannot read the `cites` entry `\"Demo2026\" and more`, which goes on after its closing quote: put the entry in single quotes, with each `'` in it written `''`, as in `'\"Demo2026\" and more'`"),
        ):
            line = len(lines) + 1
            full = f"line {line} (`{lines[-1].strip()}`): {said}"
            self.assertEqual(read(page(*lines))[2], [full], lines)
            self.refused(page(*lines), "validation error: leads/other.md: " + full)
        # `- : a` and `- a: b` are mappings, which resolve_references refuses.
        self.refused(page("cites:", "  - : a"), "validation error: leads/other.md: cites entry {'': 'a'} is a mapping to YAML, not text")
        # These are text to YAML, and read as written.
        meta, _body, problems = read(page("cites: [cryptoeprint:2025/055, -x, a#b, \"Key #1\"]", "submissions:", "  - ?x", "  - :x"))
        self.assertEqual((meta["cites"], meta["submissions"], problems), (["cryptoeprint:2025/055", "-x", "a#b", "Key #1"], ["?x", ":x"], []))
        # A quote in a one-line list closes where YAML closes it: `''` and `\\"` do not close it.
        meta, _body, problems = read(page("cites: [Demo2026, 'O''Neil, 2020', \"a\\\", b\"]"))
        self.assertEqual((meta["cites"], problems), (["Demo2026", "O'Neil, 2020", 'a", b'], []))

    def test_a_value_that_goes_on_below_is_followed_at_any_depth(self) -> None:
        """Inside a quoted entry or a quoted key under another key, a line that began `status:` was read as the status."""
        for lines, opener in (
            (("aliases:", '  - "first', 'status: draft"'), 3),
            (("meta:", '  note: "a', 'status: b"'), 3),
            (("aliases:", "  - [a,", "status: b]"), 3),
            (("tags: [a,#b]", "status: x]"), 2),
            (('meta: { a: "x},', 'status: y" }'), 2),
            (("relations_old:", "  - rel: cites", '    target: "x', 'status: y"'), 4),
        ):
            said = (
                f"line {len(lines) + 1} (`{lines[-1]}`) is inside the value that line {opener} opens with a quote or a "
                f"bracket, so `status` is not read: close that value on line {opener}"
            )
            meta, _body, problems = read(page(*lines))
            self.assertEqual((problems, "status" in meta), ([said], False), lines)
            self.refused(page(*lines), "validation error: leads/other.md: " + said)
        # Under a key the builder reads, the entry or the value is refused, once.
        for lines, said in (
            (("cites:", '  - "Knuth', "  1997\"", "status: verified"), "line 3 (`- \"Knuth`): the entry opens a quote or a bracket that the line does not close, so YAML reads the lines below it as part of the entry: write `cites: [first, second]`"),
            (("relations:", "  - { rel: cites,", "      target: papers/Demo2026.md }"), "line 3 (`- { rel: cites,`): the entry opens a quote or a bracket that the line does not close, so YAML reads the lines below it as part of the entry: write `relations:` on a line of its own"),
            (("relations:", "  - rel: cites", '    target: "x', 'status: y"'), "line 4 (`target: \"x`): the value opens a quote or a bracket that the line does not close, so YAML reads the lines below it as part of the value: write `relations:` on a line of its own"),
            (("relations:", "  - rel: cites", "    target: |", "      papers/Demo2026.md"), "line 4 (`target: |`): to YAML a value that begins with `|` is a block of text on the lines below: write `relations:` on a line of its own"),
            (("cites: |", "  Demo2026"), "line 2 (`cites: |`): to YAML a value that begins with `|` is a block of text on the lines below, and `cites` takes a list: write `cites: [first, second]`"),
        ):
            problems = read(page(*lines))[2]
            self.assertEqual(len(problems), 1, (lines, problems))
            self.assertTrue(problems[0].startswith(said), (lines, problems))
            self.refused(page(*lines), "validation error: leads/other.md: " + said)
        # A `#` inside a quote that its line leaves open is part of the value, not a comment.
        for lines in (("summary: 'Fix #12 and", "  more'"), ('summary: "PR #979', '  and #980"'), ("tags: [a, # b", "  c]")):
            meta, _body, problems = read(page(*lines, "status: verified"))
            self.assertEqual((problems, meta["status"]), ([], "verified"), lines)
        # A one-line list closes on its line when its `#` follows no space: `b#c` is an entry.
        self.assertEqual(read(page("tags: [a, b#c]", "status: verified"))[:3:2], ({"tags": ["a", "b#c"], "status": "verified"}, []))
        # A colon in a quoted key is part of the key.
        self.assertEqual(read(page('"status: draft": y', "role: lead"))[:3:2], ({"status: draft": "y", "role": "lead"}, []))
        # An entry's own line that is not `key: value` is refused, as YAML reads it into the value above it.
        self.assertEqual(
            read(page("relations:", "  - rel: cites", "    target:https://example.org/x"))[2],
            [bes._unread_line("relations", "target:https://example.org/x")],
        )

    def test_a_value_left_open_is_read_line_by_line(self) -> None:
        """A value open for thousands of lines was read again from its start at each line: 20,000 took minutes."""
        rng = random.Random(7)
        pieces = ['"', "'", "\\", "[", "]", "{", "}", ",", ":", "#", " ", "\t", "a", "''", '\\"', ": ", " #"]
        checked = 0
        while checked < 3000:
            first = (rng.choice(['"', "'", "[", "{"]) + "".join(rng.choice(pieces) for _ in range(rng.randint(0, 8)))).strip(" \t")
            if not bes._goes_on_below(first):
                continue
            scan, joined = bes._OpenValue(first), first
            for _ in range(rng.randint(1, 5)):
                line = "".join(rng.choice(pieces) for _ in range(rng.randint(0, 8)))
                joined += "\n" + line
                closed = scan.feed("\n" + line)
                self.assertEqual(closed, not bes._goes_on_below(joined.strip(" \t")), joined)
                checked += 1
                if closed:
                    break
        for opener in ('summary: "start', "summary: 'start", "tags: [a,", "meta: {a: b,"):
            lines = [opener] + ["  more, text: here # and"] * 20000 + ["  end\"'}]", "status: verified"]
            started = time.perf_counter()
            meta, _body, problems = read(page(*lines))
            self.assertLess(time.perf_counter() - started, 10, opener)
            self.assertEqual((meta["status"], problems), ("verified", []), opener)

    def test_a_merge_key_is_refused(self) -> None:
        """Psych merges `<<: *base` into the frontmatter, and libyaml's base loader does not: refused, not guessed."""
        lines = ("base: &b", "  status: verified", "<<: *b", "title: A")
        said = (
            "line 4 (`<<: *b`): YAML 1.1 readers such as Ruby's Psych merge the keys of the mapping named here into "
            "the frontmatter, and the builder does not: write the keys out"
        )
        self.assertEqual(read(page(*lines))[2], [said])
        self.refused(page(*lines), "validation error: leads/other.md: " + said)
        # An anchor or a tag in front of an entry is not part of it.
        meta, _body, problems = read(page("relations:", "  - &r { rel: cites, target: papers/a.md }", "  - !!map { rel: bounds, target: b }", "  - &s rel: cites", "    target: c"))
        self.assertEqual(
            (meta["relations"], problems),
            ([{"rel": "cites", "target": "papers/a.md"}, {"rel": "bounds", "target": "b"}, {"rel": "cites", "target": "c"}], []),
        )
        # An anchor holds no bracket: `&a[x]` is no anchor in front of a list, and YAML cannot read it.
        self.assertEqual(bes._without_properties("&a[x]"), "&a[x]")
        self.assertEqual(bes._without_properties("!<tag:yaml.org,2002:seq> [x]"), "[x]")
        self.refused(page("cites: &a[x]"), "validation error: leads/other.md: cites is '&a[x]', which is not a list")
        # An anchor or a tag in front of a key the builder reads is named.
        self.assertEqual(
            read(page("&a title: A"))[2],
            ["line 2: the builder does not read the key `&a title` as `title`: write the key as `title`, without the anchor or tag in front of it"],
        )

    def test_a_page_takes_a_page_role_and_no_data_role(self) -> None:
        """`role: inventory` on a page used to give the edition two inventory members, which no reader accepts."""
        self.assertEqual(bes.PAGE_ROLES | bes.DATA_ROLES, bes.CONTROLLED_ROLES)
        for role in sorted(bes.DATA_ROLES):
            self.assertEqual(bes.classify_path("leads/other.md", {"role": role})[0], "lead", role)
            self.refused(
                page(f"role: {role}"),
                f"validation error: leads/other.md: `role: {role}` is the role of a data file, not of a page: use one "
                "of concept, contract, guide, lead, negative-result, overview, paper-note, report, submission-note, "
                "or leave `role:` out",
            )
        # A page role is taken as written; a role that is no controlled role gives way to the directory's.
        for role, taken in (("concept", "concept"), ("guide", "guide"), ("report", "report"), ("whatever", "lead")):
            self.assertEqual(self.built(page(f"role: {role}"))[0]["tags"], sorted(["demo", taken]), role)

    def test_a_key_written_more_than_once_is_named_once(self) -> None:
        """The last one written is read, and one sentence says so, however many times the key is written."""
        list_fix = "write all its entries under one `cites:`"
        for lines, said, key, value in (
            (("title: a", "title: b"), "`title:` appears twice, so only the second is read; keep one", "title", "b"),
            (("title: a", "title: b", "title: c"), "`title:` appears 3 times, so only the last is read; keep one", "title", "c"),
            (("cites: [A]", "cites: [B]", "status: verified", "cites: [C]"), f"`cites:` appears 3 times, so only the last is read; {list_fix}", "cites", ["C"]),
            (("licence: CC0-1.0", "licence: CC-BY-4.0"), "`licence:` appears twice, so only the second is read; keep one", "licence", "CC-BY-4.0"),
        ):
            meta, _body, problems = read(page(*lines))
            self.assertEqual((problems, meta[key]), ([said], value), lines)
            err = self.refused(page(*lines), "validation error: leads/other.md: " + said)
            self.assertEqual(err.count("validation error:"), 1, err)
        # A key the builder does not read may be written as often as the page likes.
        self.assertEqual(read(page("tags: [a]", "tags: [b]", "tags: [c]"))[2], [])


class ReferenceFormTests(BuilderCase):
    """An entry that is not written as a list or a mapping is refused, not passed over (§4.1)."""

    def test_a_reference_key_that_is_not_a_list_stops_the_build(self) -> None:
        uid = "abcdef12-0000-4000-8000-000000000003"
        cites = "Write it in brackets, as in `cites: [first, second]`"
        submissions = "Write it in brackets, as in `submissions: [first, second]`"
        relations = "Write one `- { rel: <relation>, target: <path, id or URL> }` line per relation below `relations:`"
        dash = "begin each entry with `- `"
        for lines, messages in (
            # One bare value.
            (("cites: Demo2026",), ("leads/other.md: cites is 'Demo2026', which is not a list, so it is not read", cites)),
            ((f"submissions: {uid}",), (f"leads/other.md: submissions is '{uid}', which is not a list, so it is not read", submissions)),
            # A bracketed list with a comment after it, and one that is never closed.
            (
                ("cites: [Demo2026]   # the paper",),
                ("leads/other.md: cites is '[Demo2026]   # the paper', which is not a list, so it is not read", "A comment goes on a line of its own"),
            ),
            (
                ("submissions: [",),
                (
                    "leads/other.md: line 2 (`submissions: [`): the value opens a quote or a bracket that the line does "
                    "not close, so YAML reads the lines below it as part of the value: write `submissions: [first, "
                    "second]` on one line",
                ),
            ),
            # A list over two lines, which the reader took for text and then for nothing.
            (
                ("cites: [Demo2026,", "  Knuth 1997]"),
                (
                    "leads/other.md: line 2 (`cites: [Demo2026,`): the value opens a quote or a bracket that the line "
                    "does not close, so YAML reads the lines below it as part of the value: write `cites: [first, "
                    "second]` on one line with nothing after the closing bracket, or `cites:` on a line of its own and "
                    "one `  - entry` to a line under it",
                ),
            ),
            # The same for a quote in a list, which took the next key into the list.
            (
                ('cites: [Demo2026, "Knuth 1997]', 'submissions: [x"]'),
                ("leads/other.md: line 2 (`cites: [Demo2026, \"Knuth 1997]`): the value opens a quote or a bracket",),
            ),
            (
                ("submissions:", f"  {uid}"),
                (f"leads/other.md: the line '{uid}' under `submissions:` is not a list item", dash),
            ),
            # A value on the key's line and entries under it: the value used to be dropped. Brackets on the key's
            # line and entries below are no YAML either.
            (
                ("cites: Demo2026", "  - Knuth 1997"),
                (
                    "leads/other.md: `cites:` has the value 'Demo2026' on its own line and more lines below it, so "
                    "that value is not read; write every entry as a `- ` item below the key, or all of them in "
                    "brackets on the key's line",
                ),
            ),
            (
                ("cites: [Demo2026]", "- Knuth 1997"),
                ("leads/other.md: `cites:` has the value '[Demo2026]' on its own line and more lines below it",),
            ),
            # One mapping where a list of mappings belongs.
            (
                ("relations: { rel: bounds, target: concepts/example.md }",),
                (
                    "leads/other.md: relations is '{ rel: bounds, target: concepts/example.md }', which is not a list",
                    relations,
                ),
            ),
            (
                ("relations:", "  rel: bounds", "  target: concepts/example.md"),
                ("leads/other.md: the line 'rel: bounds' under `relations:` is not a list item", dash),
            ),
        ):
            self.refused(page(*lines), *messages)

        # The same for a frontmatter mapping that did not come from the reader.
        lead = T.record("leads/question.md", "lead", "a")
        for key in ("cites", "submissions", "relations"):
            self.assertIn(key, bes.LIST_KEYS)
            for value in ("one", {"rel": "bounds", "target": "x"}, 7):
                refs = bes.resolve_references("example/demo", [lead], {lead["path"]: {key: value}})
                self.assertEqual(len(refs.errors), 1, (key, value))
                self.assertIn(f"leads/question.md: {key} is {value!r}, which is not a list, so it is not read", refs.errors[0])
                self.assertEqual((refs.links, refs.unresolved), ({}, []))
        # An anchor or a tag in front of a list is not part of it, as in YAML.
        for lines in (("cites: &c", "  - a", "  - b"), ("cites: !!seq", "  - a", "  - b"), ("cites: &c [a, b]",)):
            self.assertEqual(read(page(*lines))[:3:2], ({"cites": ["a", "b"]}, []), lines)
        # An empty list is a list.
        for lines in (("cites: []", "submissions: []", "relations: []"), ("cites:", "submissions:", "relations:")):
            body, plan, err = self.built(page(*lines))
            self.assertEqual([lnk["rel"] for lnk in body["links"]], ["collection", "describedby", "describedby"])
            self.assertNotIn("other.md", err)

    def test_a_comment_after_a_reference_value_is_one_error(self) -> None:
        """The value is not a list, and the one error says what to do about the comment as well."""
        for line, value in (
            ("cites: Demo2026  # main source", "'Demo2026  # main source'"),
            ("cites: [Demo2026]   # the paper", "'[Demo2026]   # the paper'"),
            ("submissions: 12345678  # the run", "'12345678  # the run'"),
            ("relations: concepts/example.md  # why", "'concepts/example.md  # why'"),
        ):
            self.assertEqual(read(page(line))[2], [], line)
            name = line.split(":", 1)[0]
            err = self.refused(
                page(line),
                f"validation error: leads/other.md: {name} is {value}, which is not a list, so it is not read",
                "A comment goes on a line of its own",
            )
            self.assertEqual(err.count("validation error:"), 1, err)

    def test_a_relation_that_is_not_rel_and_target_stops_the_build(self) -> None:
        mapping = "Write it as `- { rel: <relation>, target: <path, id or URL> }`"
        for lines, messages in (
            # An entry that is not a mapping.
            (("relations:", "  - concepts/example.md"), ("leads/other.md: relations entry 'concepts/example.md' is not written as a relation, so it is not read", mapping)),
            (
                ("relations: [concepts/example.md, papers/Demo2026.md]",),
                ("relations entry 'concepts/example.md' is not written as a relation", "relations entry 'papers/Demo2026.md' is not written as a relation"),
            ),
            (
                ("relations: [{ rel: bounds, target: concepts/example.md }]",),
                ("leads/other.md: relations entry '{ rel: bounds, target: concepts/example.md }' is not written as a relation", mapping),
            ),
            # A key other than `rel` and `target`.
            (
                ("relations:", "  - { rel: bounds, path: concepts/example.md }"),
                ("leads/other.md: relations entry {'rel': 'bounds', 'path': 'concepts/example.md'} has 'path' besides `rel` and `target`",),
            ),
            (
                ("relations:", "  - { Rel: refutes, target: concepts/example.md }"),
                ("has 'Rel' besides `rel` and `target`, the only keys that are read (in lower case)",),
            ),
            (("relations:", "  - { type: refutes, target: concepts/example.md }"), ("has 'type' besides `rel` and `target`",)),
            (
                ("relations:", "  - rel: bounds", "    target: concepts/example.md", "    note: because"),
                ("has 'note' besides `rel` and `target`",),
            ),
            # `rel` or `target` twice: libyaml and Psych read the last, and the first was dropped without a word.
            (
                ("relations:", "  - { rel: cites, rel: refutes, target: concepts/example.md }"),
                (
                    "leads/other.md: line 3 (`- { rel: cites, rel: refutes, target: concepts/example.md }`): `rel` "
                    "is written again in this relations entry, so only the last is read; keep one",
                ),
            ),
            (
                ("relations:", '  - { rel: cites, target: papers/Demo2026.md, "target": concepts/example.md }'),
                ("`target` is written again in this relations entry",),
            ),
            (
                ("relations:", "  - rel: cites", "    rel: refutes", "    target: concepts/example.md"),
                ("leads/other.md: line 4 (`rel: refutes`): `rel` is written again in this relations entry, so "
                 "only the last is read; keep one",),
            ),
            (
                ("relations:", "  - target: papers/Demo2026.md", "    rel: cites", "    target: concepts/example.md"),
                ("line 5 (`target: concepts/example.md`): `target` is written again in this relations entry",),
            ),
            (
                ("relations:", "  - { rel: bounds, target: concepts/example.md } and why"),
                (
                    "leads/other.md: line 3 (`- { rel: bounds, target: concepts/example.md } and why`): YAML cannot "
                    "read an entry that goes on after its closing brace: write `relations:` on a line of its own",
                ),
            ),
            (
                ("relations:", "  - { rel: bounds, target: concepts/example.md }: why"),
                ("is not read as `{ rel: ..., target: ... }`, because something follows its closing brace: put nothing after the `}`",),
            ),
            # No target.
            (
                ("relations:", "  - { rel: bounds }"),
                (
                    "leads/other.md: relations entry {'rel': 'bounds'} has no target, so it is not read",
                    "Give it one, as in `- { rel: <relation>, target: <path, id or URL> }`, or remove it",
                ),
            ),
            (("relations:", "  - { rel: bounds, target: }"), ("relations entry {'rel': 'bounds', 'target': ''} has no target",)),
            (("relations:", "  - {}"), ("leads/other.md: relations entry {} has no target",)),
            # The relation is checked before the target, so both are reported.
            (
                ("relations:", "  - { rel: nosuchrel }"),
                (
                    "leads/other.md: relation 'nosuchrel' is not one of the typed relations",
                    "leads/other.md: relations entry {'rel': 'nosuchrel'} has no target",
                ),
            ),
        ):
            self.refused(page(*lines), *messages)

        # `Rel:` or `type:` used to weaken a typed relation to `related`, without a word.
        lead = T.record("leads/question.md", "lead", "a")
        concept = T.record("concepts/a.md", "concept", "b")
        for entry in ({"Rel": "refutes", "target": "concepts/a.md"}, {"type": "refutes", "target": "concepts/a.md"}):
            refs = bes.resolve_references("example/demo", [lead, concept], {lead["path"]: {"relations": [entry]}})
            self.assertEqual((len(refs.errors), refs.links), (1, {}), entry)
        refs = bes.resolve_references("example/demo", [lead, concept], {lead["path"]: {"relations": [{"rel": "nosuchrel"}, "concepts/a.md"]}})
        self.assertEqual([e.split(": ", 1)[1][:22] for e in refs.errors], ["relation 'nosuchrel' i", "relations entry {'rel'", "relations entry 'conce"])


class YamlAgreementTests(BuilderCase):
    """Pages that the reader once read otherwise than YAML does, or refused for a reason that was not true.

    Each input is one that a review of the reader found. What libyaml and Ruby's Psych read is in
    the comment beside it; the reader reads the same, or stops the build with the sentence given.
    """

    def reads(self, lines: tuple[str, ...], expected: dict[str, Any]) -> None:
        meta, _body, problems = read(page(*lines))
        self.assertEqual(({k: v for k, v in meta.items() if k in bes.READ_KEYS}, problems), (expected, []), lines)

    def says(self, lines: tuple[str, ...], *said: str) -> None:
        self.assertEqual(read(page(*lines))[2], list(said), lines)

    def test_a_relation_value_that_yaml_reads_as_no_text_is_refused(self) -> None:
        """`target: [a.md]` or `target: &t a.md` was signed as the text written."""
        for lines, line, key, first, what in (
            # YAML: target ['concepts/example.md', 'papers/Demo2026.md']
            (("relations:", "  - rel: bounds", "    target: [concepts/example.md, papers/Demo2026.md]"), 4, "target", "[", "is a list, not text"),
            # YAML: target 'concepts/example.md'
            (("relations:", "  - rel: bounds", "    target: &t concepts/example.md"), 4, "target", "&", "names an anchor, which is not part of the text"),
            (("relations:", "  - { rel: bounds, target: !!str concepts/example.md }"), 3, "target", "!", "has a tag, which is not part of the text"),
            (("paths: &ex concepts/example.md", "relations:", "  - rel: bounds", "    target: *ex"), 5, "target", "*", "is an alias of a value written elsewhere, not text"),
            # YAML: target {'path': 'a.md'}, and ['a.md', 'b.md'] in braces
            (("relations:", "  - { rel: bounds, target: {path: a.md} }"), 3, "target", "{", "is a mapping, not text"),
            (("relations:", "  - { rel: bounds, target: [a.md, b.md] }"), 3, "target", "[", "is a list, not text"),
            (("relations:", "  - rel: &r bounds", "    target: a.md"), 3, "rel", "&", "names an anchor, which is not part of the text"),
            # YAML: target '' (a tag or an anchor alone is no text)
            (("relations:", "  - rel: cites", "    target: !"), 4, "target", "!", "has a tag, which is not part of the text"),
            (("relations:", "  - rel: &r", "    target: a.md"), 3, "rel", "&", "names an anchor, which is not part of the text"),
        ):
            said = (
                f"line {line} (`{lines[line - 2].strip()}`): to YAML a `{key}` that begins with `{first}` {what}, and a "
                f"relation's `{key}` is one text value: write it as text, in quotes if the `{first}` belongs to it"
            )
            meta, _body, problems = read(page(*lines))
            self.assertEqual((meta["relations"], problems), ([], [said]), lines)
        # One sentence for the whole build: the relation is not passed on to be refused again.
        err = self.refused(page("relations:", "  - rel: bounds", "    target: [concepts/example.md]"), "validation error: leads/other.md: line 4")
        self.assertEqual(err.count("validation error:"), 1, err)
        # In quotes, the text is the value.
        self.reads(("relations:", '  - { rel: bounds, target: "[a.md, b.md]" }'), {"relations": [{"rel": "bounds", "target": "[a.md, b.md]"}]})

    def test_a_line_indented_further_goes_on_the_plain_value_above_it(self) -> None:
        """`    - Other2020` below `  - Demo2026` was read as an entry; YAML reads one entry `Demo2026 - Other2020`."""
        entry = (
            "is indented further than the `-` on line 3, so YAML reads it as more of the `{key}` entry on that line: "
            "write the entry on one line, or, if this line is an entry of its own, put its `-` as far in as the one on line 3"
        )
        for lines, said in (
            (("cites:", "  - Demo2026", "    - Other2020"), "line 4 (`- Other2020`) " + entry.format(key="cites")),
            (("submissions:", "  - aaaaaaaa", "    - bbbbbbbb"), "line 4 (`- bbbbbbbb`) " + entry.format(key="submissions")),
            (("cites:", "- Demo2026", " -"), "line 4 (`-`) " + entry.format(key="cites")),
            # YAML: title 'Sieving - a survey'
            (
                ("title: Sieving", "  - a survey"),
                "line 3 (`- a survey`) is indented further than line 2, so YAML reads it as more of the value of `title` on "
                "that line: write `title: <value>` on one line",
            ),
            # YAML: target 'concepts/example.md - papers/Demo2026.md'
            (
                ("relations:", "  - rel: bounds", "    target: concepts/example.md", "      - papers/Demo2026.md"),
                "line 5 (`- papers/Demo2026.md`) is indented further than the key `target` on line 4, so YAML reads it as "
                "more of the value of `target` on that line: write `target: <value>` on one line",
            ),
            (
                ("relations:", "  - rel: cites", "    target: a", '      - {"rel":"refutes","target":"concepts/example.md"}'),
                'line 5 (`- {"rel":"refutes","target":"concepts/example.md"}`) is indented further than the key `target` on '
                "line 4, so YAML reads it as more of the value of `target` on that line: write `target: <value>` on one line",
            ),
            # YAML: cites 'Demo2026 - Knuth 1997', and 'x - %x' (no `%` sentence: the `%` is text there)
            (
                ("cites: Demo2026", "  - Knuth 1997"),
                "`cites:` has the value 'Demo2026' on its own line and more lines below it, so that value is not read; "
                "write every entry as a `- ` item below the key, or all of them in brackets on the key's line",
            ),
            (
                ("submissions: x", "  - %x"),
                "`submissions:` has the value 'x' on its own line and more lines below it, so that value is not read; "
                "write every entry as a `- ` item below the key, or all of them in brackets on the key's line",
            ),
        ):
            self.says(lines, said)
        self.assertEqual(read(page("relations:", "  - rel: bounds", "    target: a.md", "      - b.md"))[0]["relations"], [])
        # Under a key the builder does not read, such a line is passed over, and a key below it is read as YAML
        # reads it.
        for lines, expected in (
            (("tags:", "  - lattice", '    - "sieving', "status: draft"), {"status": "draft"}),  # tags ['lattice - "sieving']
            (("author: Someone", '  - "open', "title: y"), {"title": "y"}),  # author 'Someone - "open'
            (("author: Someone", "  - [open", "status: draft"), {"status": "draft"}),
            (("author: Someone", '  - - "open', "title: y"), {"title": "y"}),
            (("notes: |", "  a", "", '  - "x', "title: y"), {"title": "y"}),  # notes 'a\n\n- "x\n'
            (("author: [a # c]", "  , b]"), {}),  # author ['a', 'b']
            (("notes:", "  - {rel:cites}"), {}),  # notes [{'rel:cites': ''}]
            (("notes: |-", "  title: x"), {}),  # notes 'title: x'
            (("notes: >+2", "  title: x"), {}),
        ):
            self.reads(lines, expected)

    def test_a_value_below_its_key_or_its_dash_is_refused(self) -> None:
        """`-` with `Knuth1997` on the line below was an empty entry; YAML reads the entry `Knuth1997`."""
        below_dash = "the entry is on the line(s) below its `-`, which the builder does not read: write the entry on the line of its `-`"
        for lines, said in (
            (("cites:", "  -", "    Knuth1997"), f"line 3 (`-`): {below_dash}"),  # ['Knuth1997']
            (("cites:", "  -", "    - Knuth1997"), f"line 3 (`-`): {below_dash}"),  # [['Knuth1997']]
            (("submissions:", "-", "  - x"), f"line 3 (`-`): {below_dash}"),
            (("relations:", "  -", "    - rel: bounds", "      target: a.md"), f"line 3 (`-`): {below_dash}"),
            (("relations:", "  -", "    - { rel: cites, target: concepts/example.md }"), f"line 3 (`-`): {below_dash}"),
            # YAML: target 'a.md', and the mapping {'target': ...} under `target:`
            (
                ("relations:", "  - rel: bounds", "    target:", "      a.md"),
                "line 4 (`target:`): the value of `target` is on the line(s) below it, which the builder does not read: "
                "write `target: <value>` on one line",
            ),
            (
                ("relations:", "  - rel: cites", "    target:", "      target: concepts/example.md"),
                "line 4 (`target:`): the value of `target` is on the line(s) below it, which the builder does not read: "
                "write `target: <value>` on one line",
            ),
            (
                ("relations:", "- rel:", "   target: concepts/example.md"),
                "line 3 (`- rel:`): the value of `rel` is on the line(s) below it, which the builder does not read: write "
                "`rel: <value>` on one line",
            ),
            (
                ("relations:", "  - rel: cites", "    target: # c", "      a.md"),
                "line 4 (`target: # c`): the value of `target` is on the line(s) below it, which the builder does not "
                "read: write `target: <value>` on one line",
            ),
            # YAML: title 'Real'
            (
                ("title:", "  Real"),
                "line 3 (`Real`): the value of `title` is on the line below it, which the builder does not read: write "
                "`title: <value>` on one line",
            ),
        ):
            self.says(lines, said)
        self.assertEqual(read(page("relations:", "  - rel: bounds", "    target:", "      a.md"))[0]["relations"], [])
        # A quote or a bracket opened on the line below a key runs on to where it closes, as in YAML.
        inside = "is inside the value that line {at} opens with a quote or a bracket, so `{key}` is not read: close that value on line {at}"
        for lines, line, at, key in (
            (("title: Other", "summary:", '  "Notes on sieving.', 'status: draft"'), 5, 4, "status"),
            (("tags:", "  [lattice, sieving,", "title: Sieving]"), 4, 3, "title"),
            (("authors:", "  - name:", '      "Jane', 'status: draft"'), 5, 4, "status"),
            (("notes:", "  -", "    'a", "title: Fake'"), 5, 4, "title"),
            (("notes:", "  ? x", "  :", '    "a', 'title: Fake"'), 6, 5, "title"),
            (("notes: &m", '  "a', 'title: Fake"'), 4, 3, "title"),
            ((' "', 'title: Fake"'), 3, 2, "title"),
            # After a block of text in an entry: notes [{'a': 'x\n', 'b': 'open title: y'}], and no title
            (("notes:", "  - a: |", "      x", '    b: "open', 'title: y"'), 6, 5, "title"),
            (("notes:", "  -   a: |", "        x", '      b: "open', 'title: y"'), 6, 5, "title"),
            (("notes:", "  - - |", "      text", '    - "open', 'title: x"'), 6, 5, "title"),
        ):
            self.says(lines, f"line {line} (`{lines[line - 2].strip()}`) " + inside.format(at=at, key=key))
        # A `-` with nothing below it, or only a comment or an anchor after it, is an empty entry.
        for lines in (("cites:", "  -", "  - Demo2026"), ("cites:", "  - # c", "  - Demo2026"), ("cites:", "  - &a", "  - Demo2026")):
            self.reads(lines, {"cites": ["Demo2026"]})

    def test_flow_values_are_read_as_yaml_reads_them(self) -> None:
        """Quotes, commas and comments in brackets and braces, where libyaml's rules are not those of a line."""
        for lines, expected in (
            (("relations:", '  - { rel: related, target:\t"a, b" }'), {"relations": [{"rel": "related", "target": "a, b"}]}),
            (("relations:", "  - { rel: related, target: x, }"), {"relations": [{"rel": "related", "target": "x"}]}),
            (
                ("relations:", '  - {"rel":"related","target":"https://example.org/a}b"}'),
                {"relations": [{"rel": "related", "target": "https://example.org/a}b"}]},
            ),
            (("relations:", '  - { rel: related, target: a"b }'), {"relations": [{"rel": "related", "target": 'a"b'}]}),
            (("relations:", '  - { "rel" :related, target: x }'), {"relations": [{"rel": "related", "target": "x"}]}),
            (('cites: ["a", b#c]',), {"cites": ["a", "b#c"]}),
            (('notes: ["a"#c]', "  ]"), {}),  # notes ['a']
            (("relations:", "  - rel: related", "", "    target: x"), {"relations": [{"rel": "related", "target": "x"}]}),
            (("relations:", "  - rel: related", "    # c", "    target: x"), {"relations": [{"rel": "related", "target": "x"}]}),
        ):
            self.reads(lines, expected)
        hidden = (
            "the `#` begins a comment, which runs to the end of the line, so the bracket or brace that closes the value "
            "is in the comment and YAML reads the lines below as part of the value: put the comment on a line of its "
            "own, or quote the text that holds the # if the # belongs to it"
        )
        for lines, said in (
            # notes {'a': 'x}y', 'b': 'c', 'title': 'z'}, and no title
            (('notes: {"a":"x}y",', "  b: c,", "title: z}"), "line 4 (`title: z}`) is inside the value that line 2 opens with a quote or a bracket, so `title` is not read: close that value on line 2"),
            (("cites: [[a]#c]", "  ]"), f"line 2 (`cites: [[a]#c]`): {hidden}"),
            (("cites: [a,#b]",), f"line 2 (`cites: [a,#b]`): {hidden}"),
            (("cites: [?a]",), "line 2 (`cites: [?a]`): to YAML a `cites` entry that begins with `?` is a mapping, not text: write the entry as text, in quotes if the `?` belongs to it"),
            (("cites: [:a]",), "line 2 (`cites: [:a]`): YAML cannot read a `cites` entry that begins with `:`: put the entry in quotes"),
            (('cites: [[a]"b]", c]',), 'line 2 (`cites: [[a]"b]", c]`): YAML cannot read a `cites` entry that begins with `[a]` and goes on after it: put the entry in quotes'),
            (("cites: [x: ]",), "line 2 (`cites: [x: ]`): to YAML the `cites` entry `x:` is a mapping, not text, for its colon is followed by a space: put the entry in quotes, as in `'x:'`, and keep the space only if it belongs to the entry"),
            (("cites:", "  - {Knuth1997}"), "line 3 (`- {Knuth1997}`): to YAML a `cites` entry that begins with `{` is a mapping, not text: write the entry as text, in quotes if the `{` belongs to it"),
            (
                ("relations:", "  - { REL:cites, target: x }"),
                "line 3: relations entry `{ REL:cites, target: x }` has `REL:cites`, which YAML reads as a key with no "
                "value, for a colon ends a key only when a space follows it: put a space after the colon",
            ),
        ):
            self.says(lines, said)
        # The comma after a quote that closes is the end of the entry; one in quotes is not.
        self.assertEqual(bes.split_commas(' "a, b", c '), [' "a, b"', " c "])
        self.assertEqual(bes.split_commas("a, {b: [c, d]}, 'e, f'"), ["a", " {b: [c, d]}", " 'e, f'"])

    def test_keys_are_read_as_yaml_reads_them(self) -> None:
        """A key in quotes is the key; a key written as an alias, or frontmatter in braces, is refused."""
        for lines, expected in (
            (('"title": Other',), {"title": "Other"}),
            (("'title': Other",), {"title": "Other"}),
            (('"cites": [a, b]',), {"cites": ["a", "b"]}),
            (("title : Other",), {"title": "Other"}),
            (("cites: # entries below", "  - Demo2026"), {"cites": ["Demo2026"]}),
            (("cites: &a # c", "  - Demo2026"), {"cites": ["Demo2026"]}),
            (("\ufefftitle: Real title",), {"title": "Real title"}),
            (("title: Real", "\ufeff", "status: draft"), {"title": "Real", "status": "draft"}),
            (("title: Real", "\ufeff  # c", "status: draft"), {"title": "Real", "status": "draft"}),
            (("cites:", "  - a", "\ufeff", "  - b"), {"cites": ["a", "b"]}),
        ):
            self.reads(lines, expected)
        for lines, said in (
            (("notes: &k title", "*k: Real title"), "line 3 (`*k: Real title`): the key is an alias, which YAML reads as the value it names, and the builder does not: write the key itself"),
            (("notes: &k cites", "*k : [Demo2026]"), "line 3 (`*k : [Demo2026]`): the key is an alias, which YAML reads as the value it names, and the builder does not: write the key itself"),
            (("--- {title: Real}",), "line 2 (`--- {title: Real}`) begins with `---`, which YAML reads as the start of another document: write one `key: value` to a line, without the `---`"),
            (("  {title: Real, cites: [Demo2026]}",), "line 2 (`{title: Real, cites: [Demo2026]}`) is a mapping on one line, which the builder does not read: write one `key: value` to a line"),
            (("!!map {title: Real}",), "line 2 (`!!map {title: Real}`) is a mapping on one line, which the builder does not read: write one `key: value` to a line"),
            (("!t, title: Real",), "line 2: the builder does not read the key `!t, title` as `title`: write the key as `title`, without the anchor or tag in front of it"),
            (("title: Real", "\ufeffstatus: draft"), "line 3 begins with a byte order mark (U+FEFF), which YAML reads there as one more column of indentation, or as part of a value that goes on from the line above: remove it"),
            # Indented, it is text: YAML reads the title `Real \ufeff`.
            (("title: Real", "  \ufeff"), "line 3 (`\ufeff`) is indented further than line 2, so YAML reads it as more of the value of `title` on that line: write `title: <value>` on one line"),
        ):
            self.says(lines, said)

    def test_a_control_character_in_a_value_that_is_read_stops_the_build(self) -> None:
        """A U+0000 in a title, written out or as `\\0` in double quotes, went into publish-commands.sh, and bash drops it
        from the description it passes."""
        for lines, said in (
            (
                ('title: "a\\0b"',),
                'line 2 (`title: "a\\0b"`): the value of `title` holds the control character U+0000, which the builder does '
                "not take in a value it reads: remove it (in double quotes a backslash begins an escape, as `\\0` for U+0000: "
                "write `\\\\` for a backslash, or use single quotes)",
            ),
            (
                ("cites:", '  - "a\\eb"'),
                'line 3 (`- "a\\eb"`): the `cites` entry `"a\\eb"` holds the control character U+001B, which the builder does '
                "not take in a value it reads: remove it (in double quotes a backslash begins an escape, as `\\0` for U+0000: "
                "write `\\\\` for a backslash, or use single quotes)",
            ),
            (
                ("relations:", '  - { rel: cites, target: "a\\x07" }'),
                'line 3 (`- { rel: cites, target: "a\\x07" }`): the `target` holds the control character U+0007, which the '
                "builder does not take in a value it reads: remove it (in double quotes a backslash begins an escape, as "
                "`\\0` for U+0000: write `\\\\` for a backslash, or use single quotes)",
            ),
            # Written out, it is shown escaped.
            (("title: a\x1bb",), "line 2 (`title: a\\x1bb`): the value of `title` holds the control character U+001B, which the builder does not take in a value it reads: remove it"),
            (('title: "a\\Nb"',), 'line 2 (`title: "a\\Nb"`): the value of `title` holds the control character U+0085, which the builder does not take in a value it reads: remove it (in double quotes a backslash begins an escape, as `\\0` for U+0000: write `\\\\` for a backslash, or use single quotes)'),
        ):
            self.says(lines, said)
        self.assertEqual(read(page("relations:", '  - { rel: cites, target: "a\\x07" }'))[0]["relations"], [])
        # A tab is no control character here, written out or as an escape; and a key not read may hold any.
        self.reads(('title: "a\\\tb"', "role: x\ty", 'notes: "\\0"'), {"title": "a\tb", "role": "x\ty"})
        err = self.refused(page('title: "a\\0b"'), "validation error: leads/other.md: line 2 (`title: \"a\\0b\"`): the value of `title` holds the control character U+0000")
        self.assertEqual(err.count("validation error:"), 1, err)

    def test_comments_quotes_and_markers_at_the_edges(self) -> None:
        """Inputs at which a change of one condition in the reader went unseen by every other test."""
        comment = f"the builder does not take a comment after a value, which YAML drops: put the comment on a line of its own, or quote the value if the # belongs to it"
        for lines, said in (
            (("title: x\t# c",), f"line 2 (`title: x\t# c`): {comment}"),  # title 'x'
            (("cites:", "  - a\t# c"), f"line 3 (`- a\t# c`): {comment}"),  # ['a']
            (("title: 'a\\' # c'",), f"line 2 (`title: 'a\\' # c'`): {comment}"),  # 'a\\'
            (("cites:", "  - 'c' # comment"), f"line 3 (`- 'c' # comment`): {comment}"),  # ['c'], and one sentence
            (
                ("cites:", '  - &a "x', '    y"'),
                "line 3 (`- &a \"x`): the entry opens a quote or a bracket that the line does not close, so YAML reads the "
                "lines below it as part of the entry: write `cites: [first, second]` on one line with nothing after the "
                "closing bracket, or `cites:` on a line of its own and one `  - entry` to a line under it",
            ),
            (
                ("relations:", "  - rel: related", "    target: &t |", "      x"),
                "line 4 (`target: &t |`): to YAML a value that begins with `|` is a block of text on the lines below: write "
                "`relations:` on a line of its own and, under it, one `  - { rel: <relation>, target: <path, id or URL> }` "
                "to a line",
            ),
            (("role: ?\tx",), "line 2 (`role: ?\tx`): YAML cannot read a value that begins with `?` and a space: put the value of `role` in quotes"),
            (("cites:", "  - %x"), "line 3 (`- %x`): YAML cannot read a `cites` entry that begins with `%`: put the entry in quotes"),
        ):
            self.says(lines, said)
        self.reads(('title: "a\\\tb"',), {"title": "a\tb"})
        self.reads(("title: 'C:\\'",), {"title": "C:\\"})
        # Frontmatter that is never closed, also when its last lines are a comment, a bare `-` or a block of text
        # that holds `---`.
        never = (
            "the frontmatter that line 1 opens is never closed, so it is not read and the page has no id, title, role, "
            "status or references: end it with a line `---`"
        )
        for text in ("---\nnotes:\n-\ntitle: x\n", "---\n# c\ntitle: x\n", "---\ntitle: x\nnotes: &n |\n  ---\n"):
            self.assertEqual(read(text)[::2], ({}, [never]), text)
        self.assertEqual(
            read("---\ntitle: x\nnotes:\n  - a: |\n      x\n    ---\n")[2],
            ["line 6 (`---`) is indented, so it does not end the frontmatter, and the page's frontmatter is not read: write the `---` that ends it at the start of its line"],
        )
        # An indented key after a blank first line is no frontmatter (docs/03 §4: a key starts a line).
        self.assertEqual(read("\n---\n  title: x\n---\n")[::2], ({}, []))
        # `---` cut short by U+2028: two sentences, one for the marker and one for the line.
        self.assertEqual(len(read("---\ntitle: x\n---\u2028x\n---\n")[2]), 2)

    def test_large_pages_are_read_in_time_that_grows_with_their_size(self) -> None:
        """A line of 300,000 `- `, one of 100,000 quoted entries, or 40,000 entries took seconds to minutes."""
        for text in (
            "---\ncites:\n" + "- " * 300_000 + "a\n---\n",
            "---\n" + "- " * 300_000 + "a\n---\n",
            "---\ncites: [" + '"a",' * 100_000 + "]\n---\n",
            "---\nrelations:\n  - {" + '"a": "b",' * 50_000 + "}\n---\n",
        ):
            started = time.perf_counter()
            bes.parse_frontmatter(text)
            self.assertLess(time.perf_counter() - started, 5, text[:40])
        text = "---\ncites:\n" + "".join(f"  - key{i}\n" for i in range(40_000)) + "---\n# Other\n"
        started = time.perf_counter()
        rc, err, _staging, _drafts = self.build(text)
        self.assertEqual(rc, 0, err[-500:])
        self.assertLess(time.perf_counter() - started, 20)


class SubmissionIdTests(unittest.TestCase):
    """Shortened and whole submission IDs, in pages and in the frontier and lineage data (§4.1)."""

    LISTING = ["data/frontier.json"]

    def test_a_listed_short_id_is_the_cited_submission(self) -> None:
        """The data lists eight characters and a page cites the whole UUID: one submission, and it is listed."""
        uid = "abcdef12-0000-4000-8000-000000000003"
        study = T.record("leads/question.md", "lead", "a")
        fm = {study["path"]: {"submissions": [uid]}}
        for ledger, listed in (
            ({"abcdef12": self.LISTING}, self.LISTING),
            ({"abcdef12-0000": ["data/submissions.json"], "abcdef": self.LISTING}, ["data/frontier.json", "data/submissions.json"]),
            ({uid: self.LISTING}, self.LISTING),
            ({"abcde": self.LISTING}, []),  # shorter than six characters means nothing
            ({"abcdef13": self.LISTING, uid[:-1] + "4": self.LISTING}, []),
        ):
            refs = bes.resolve_references("example/demo", [study], fm, ledger=ledger)
            self.assertEqual([row["in_ledger"] for row in refs.unresolved], [listed], ledger)
            report = "\n".join(bes.reference_report(refs))
            self.assertEqual("listed in the frontier or lineage data: 1, not listed: 0" in report, bool(listed), ledger)
            self.assertEqual("is not in the frontier or lineage data" in report, not listed, ledger)
        # The other way round: the page cites eight characters and the data lists the whole UUID.
        for entry, ledger, listed in (
            ("abcdef12", {uid: self.LISTING}, self.LISTING),
            ("ABCDEF12", {uid: self.LISTING}, self.LISTING),
            ("abcdef12", {"abcdef12": self.LISTING}, self.LISTING),
            ("abc", {"abc": self.LISTING}, self.LISTING),
            ("abcdef12", {"abcdef13-0000-4000-8000-000000000003": self.LISTING}, []),
            ("baseline-aec5ec43", {"baseline-aec5ec43": self.LISTING, "baseline-00000000": self.LISTING}, self.LISTING),
        ):
            refs = bes.resolve_references("example/demo", [study], {study["path"]: {"submissions": [entry]}}, ledger=ledger)
            self.assertEqual([row["in_ledger"] for row in refs.unresolved], [listed], (entry, ledger))

    def test_listed_ids_that_share_eight_characters_are_warned_about(self) -> None:
        page = T.record("leads/question.md", "lead", "a")
        a, b = "12345678-0000-4000-8000-000000000001", "12345678-9999-4000-8000-000000000002"

        def notes(*ids: str) -> list[str]:
            return bes.resolve_references("example/demo", [page], {}, ledger={uid: self.LISTING for uid in ids}).notes

        self.assertEqual(len(notes(a, b)), 1)
        # Two shortened IDs are two submissions as well.
        self.assertEqual(len(notes("12345678-0000", "12345678-9999")), 1)
        self.assertIn("submissions 12345678-0000, 12345678-9999 share the prefix '12345678'", notes("12345678-0000", "12345678-9999")[0])
        self.assertIn(f"submissions {a}, 12345678-9999 share the prefix '12345678'", notes(a, "12345678-9999")[0])
        # A listed ID that is the beginning of another is that submission, written short.
        self.assertEqual(notes("12345678", a), [])
        self.assertEqual(notes("12345678", "12345678-0000", a), [])
        self.assertIn(f"submissions {a}, {b} share", notes("12345678", a, b)[0])
        # IDs that are not the beginning of a UUID are not compared: `baseline` is not a prefix.
        self.assertEqual(notes("baseline-aec5ec43", "baseline-0b0fcca1"), [])
        self.assertEqual(notes("12345678", "87654321"), [])

    def test_both_shared_prefix_messages_say_what_identical_rows_mean(self) -> None:
        """Guide finding refs-2: one submission captured twice is a mistake in the data file, not in the page."""
        said = (
            "If their rows in the frontier or lineage data have the same author, time and commit, they are one "
            "submission captured twice, and the data file is what needs correcting"
        )
        a, b = "5e1f00d2-7c3b-4a10-9d11-000000000001", "5e1f00d2-7c3b-4a10-9d22-000000000002"
        study = T.record("submissions/5e1f00d2.md", "submission-note", "a")
        fm = {study["path"]: {"id": "5e1f00d2", "submissions": [a]}}
        refs = bes.resolve_references("example/demo", [study], fm, ledger={a: self.LISTING, b: self.LISTING})
        self.assertEqual((len(refs.errors), len(refs.notes)), (1, 1))
        self.assertTrue(refs.errors[0].endswith("give the case study its whole UUID as `id:`. " + said), refs.errors[0])
        self.assertTrue(refs.notes[0].endswith("and cite the whole UUID. " + said), refs.notes[0])

    def test_a_case_study_is_about_one_submission(self) -> None:
        """A file named by one whole UUID that declares another used to answer to both."""
        a, c = "aaaaaaaa-1111-4000-8000-000000000001", "cccccccc-2222-4000-8000-000000000002"
        study = T.record(f"submissions/{a}.md", "submission-note", "a")
        one = T.record("leads/one.md", "lead", "b")
        other = T.record("leads/other.md", "lead", "c")
        cited = {one["path"]: {"submissions": [a]}, other["path"]: {"submissions": [c]}}
        refs = bes.resolve_references("example/demo", [study, one, other], cited | {study["path"]: {"id": c.upper()}})
        self.assertEqual(
            refs.errors,
            [f"submissions/{a}.md: the file is named by the submission {a} and declares `id: {c.upper()}`. "
             "A case study is about one submission: rename the file or correct the id, so that the two agree"],
        )
        with self.assertRaises(bes.StagingError):
            T.both_outputs([study, one, other], cited | {study["path"]: {"id": c}})
        # The same UUID twice, in either case, and a short id are one submission.
        for declared in (a, a.upper(), "aaaaaaaa", None):
            fm = cited | ({study["path"]: {"id": declared}} if declared else {})
            refs = bes.resolve_references("example/demo", [study, one, other], fm)
            self.assertEqual(refs.errors, [], declared)
            self.assertEqual(sorted(path for path, links in refs.links.items() if links[0].path), [one["path"]], declared)

    def test_a_shortened_entry_is_the_beginning_of_the_whole_uuid(self) -> None:
        """§4.1: compared with the case study's whole UUID, a shortened ID must be the beginning of it."""
        uid = "abcdef12-0000-4000-8000-000000000003"
        lead = T.record("leads/question.md", "lead", "a")
        declares = T.record("submissions/abcdef12.md", "submission-note", "b")
        named = T.record(f"submissions/{uid}.md", "submission-note", "c")

        def linked(entry: str, study: dict[str, Any], fm: dict[str, Any]) -> bool:
            refs = bes.resolve_references("example/demo", [lead, study], {lead["path"]: {"submissions": [entry]}, study["path"]: fm})
            self.assertEqual(refs.errors, [])
            return [lnk.path for lnk in refs.links[lead["path"]]] == [study["path"]]

        for study, fm in ((declares, {"id": uid}), (named, {})):
            for entry in (uid + "-v2", uid + "1", uid + "-", "abcdef12-0000-4000-8000-0000000000031"):
                self.assertFalse(linked(entry, study, fm), (entry, study["path"]))
            for entry in (uid, uid.upper(), uid[:-1], "abcdef12", "abcdef", "ABCDEF12-0000"):
                self.assertTrue(linked(entry, study, fm), (entry, study["path"]))
            # Six characters or more: five are not enough.
            self.assertFalse(linked("abcde", study, fm))
        # A case study with no whole UUID is compared by its names, in either direction.
        self.assertTrue(linked("abcdef12-0000", declares, {}))
        self.assertTrue(linked("abcdef", declares, {}))
        self.assertFalse(linked("abcde", declares, {}))
        self.assertTrue(linked("abcde", T.record("submissions/abcde.md", "submission-note", "b"), {}))

    def test_a_short_entry_equal_to_the_study_name_is_checked_against_the_ledger(self) -> None:
        """The usual legacy form: `submissions: [12345678]` and `submissions/12345678.md`."""
        a, b = "abcdef12-0000-4000-8000-000000000001", "abcdef12-9999-4000-8000-000000000002"
        lead = T.record("leads/question.md", "lead", "c")
        first = T.record("submissions/abcdef12.md", "submission-note", "a")
        fm = {lead["path"]: {"submissions": ["abcdef12"]}, first["path"]: {"id": "abcdef12"}}
        refs = bes.resolve_references("example/demo", [lead, first], fm, ledger={a: self.LISTING, b: self.LISTING})
        self.assertEqual(len(refs.errors), 1, refs.errors)
        self.assertIn(f"matches submissions/abcdef12.md only by the prefix 'abcdef12', which 2 submissions share ({a}, {b})", refs.errors[0])
        self.assertEqual(refs.links, {})
        for ledger in ({a: self.LISTING}, {a: self.LISTING, "abcdef12": self.LISTING}, None):
            refs = bes.resolve_references("example/demo", [lead, first], fm, ledger=ledger)
            self.assertEqual(refs.errors, [])
            self.assertEqual([lnk.path for lnk in refs.links[lead["path"]]], [first["path"]])

    def test_ids_are_compared_without_regard_to_case(self) -> None:
        uid = "abcdef12-0000-4000-8000-00000000000a"
        lead = T.record("leads/question.md", "lead", "a")
        study = T.record("submissions/abcdef12.md", "submission-note", "b")
        for entry in (uid.upper(), "ABCDEF12", "AbCdEf"):
            refs = bes.resolve_references("example/demo", [lead, study], {lead["path"]: {"submissions": [entry]}, study["path"]: {"id": uid}})
            self.assertEqual([lnk.path for lnk in refs.links[lead["path"]]], [study["path"]], entry)
        # A data file that lists its IDs in upper case lists the same submissions.
        self.assertEqual(
            bes.listed_submissions({"schema": "yukon-commons-submissions/1", "nodes": [{"id": uid.upper()}, {"id": " ABCDEF13 "}]}),
            {uid, "abcdef13"},
        )
        self.assertEqual(
            bes.listed_submissions({"schema": "yukon-commons-frontier/1", "accepted_submissions": [{"submission_id": uid.upper()}]}),
            {uid},
        )
        with tempfile.TemporaryDirectory() as tmp:
            staging = Path(tmp) / "staging"
            T.populate_linked_staging(staging)
            T.write_text(staging / "leads" / "other.md", f"---\nsubmissions: [{uid}]\n---\n# Other\n")
            T.write_text(
                staging / "data" / "submissions.json",
                json.dumps({"schema": "yukon-commons-submissions/1", "nodes": [{"id": uid.upper()}]}) + "\n",
            )
            rc, err = T.run_builder(staging, Path(tmp) / "drafts")
            self.assertEqual(rc, 0, err)
            rows = json.loads((Path(tmp) / "drafts" / "publish-plan.json").read_text(encoding="utf-8"))["references"]["unresolved"]
            self.assertEqual([row["in_ledger"] for row in rows if row["page"] == "leads/other.md"], [["data/submissions.json"]])


class RelationTests(BuilderCase):
    """Relation names and targets: what is refused, what is set aside, and what the default is (§4.1)."""

    def test_a_relation_target_that_fits_two_files_stops(self) -> None:
        lead = T.record("leads/question.md", "lead", "a")
        concept = T.record("concepts/silence.md", "concept", "b")
        paper = T.record("papers/cage1952.md", "paper-note", "c")
        ids = {concept["path"]: {"id": "silence"}, paper["path"]: {"id": "silence"}}
        fm = ids | {lead["path"]: {"relations": [{"rel": "bounds", "target": "silence"}]}}
        refs = bes.resolve_references("example/demo", [lead, concept, paper], fm)
        self.assertEqual(
            refs.errors,
            ["leads/question.md: relation target 'silence' fits 2 files (concepts/silence.md, papers/cage1952.md); name the file by its path"],
        )
        self.assertEqual(refs.links, {})
        with self.assertRaises(bes.StagingError):
            T.both_outputs([lead, concept, paper], fm)
        # A path is taken before an id or a file name.
        other = T.record("leads/silence.md", "lead", "d")
        by_path = ids | {lead["path"]: {"relations": [{"rel": "bounds", "target": "concepts/silence.md"}]}, other["path"]: {"id": "concepts/silence.md"}}
        refs = bes.resolve_references("example/demo", [lead, concept, paper, other], by_path)
        self.assertEqual(refs.errors, [])
        self.assertEqual([lnk.path for lnk in refs.links[lead["path"]]], [concept["path"]])

    def test_a_relation_without_rel_is_related(self) -> None:
        lead = T.record("leads/question.md", "lead", "a")
        concept = T.record("concepts/a.md", "concept", "b")
        for entry in ({"target": "concepts/a.md"}, {"rel": "", "target": "concepts/a.md"}, {"rel": "  ", "target": "concepts/a.md"}):
            fm = {lead["path"]: {"relations": [entry]}}
            nodes, links = T.both_outputs([lead, concept], fm)
            self.assertEqual(nodes[lead["path"]]["dct:relation"], [{"@id": "urn:rc:" + concept["content"]}], entry)
            self.assertEqual(nodes[lead["path"]]["rc:relations"], [{"rel": "related", "target": "urn:rc:" + concept["content"]}])
            self.assertIn({"rel": "related", "content": concept["content"]}, links[lead["path"]])
        body, _plan, _err = self.built(page("relations:", "  - { target: concepts/example.md }"))
        self.assertEqual([lnk["rel"] for lnk in body["links"][3:]], ["related"])

    def test_a_file_the_builder_writes_is_set_aside_and_named(self) -> None:
        """`inventory.json` and the graph cannot be targets: each such entry is a warning, not only a count."""
        body, plan, err = self.built(
            page("relations:", "  - { rel: related, target: inventory.json }", "  - { rel: bounds, target: data/semantic-graph.jsonld }", "  - { rel: extends, target: nowhere }")
        )
        rows = [row for row in plan["references"]["unresolved"] if row["page"] == "leads/other.md"]
        self.assertEqual(
            [(row["reference"], row["problem"], row["logical_id"]) for row in rows],
            [
                ("inventory.json", "generated-file", "urn:rc:yukon:eigenlabs/demo:ref:inventory.json"),
                ("data/semantic-graph.jsonld", "generated-file", "urn:rc:yukon:eigenlabs/demo:ref:data/semantic-graph.jsonld"),
                ("nowhere", "no-such-page", "urn:rc:yukon:eigenlabs/demo:ref:nowhere"),
            ],
        )
        self.assertEqual([lnk["rel"] for lnk in body["links"]], ["collection", "describedby", "describedby"])
        for target in ("inventory.json", "data/semantic-graph.jsonld"):
            line = f"warning: leads/other.md: relations '{target}' is a file this script writes after the graph, so no link can name it"
            self.assertEqual(err.count(line), 1, err)
            self.assertEqual(len([note for note in plan["references"]["notes"] if note.startswith(line[len("warning: ") :])]), 1)
        self.assertIn("note: relation targets that are not a staged file: 4. Each keeps a logical ID.", err)

    def test_an_upper_case_scheme_is_not_a_url(self) -> None:
        """Only `http://` and `https://` in lower case make a target a URL; anything else is looked up as a page."""
        body, plan, err = self.built(page("relations:", "  - { rel: related, target: HTTPS://example.org/x }", "  - { rel: related, target: https://example.org/y }"))
        self.assertEqual([lnk for lnk in body["links"] if "url" in lnk], [{"rel": "related", "url": "https://example.org/y"}])
        self.assertIn(("HTTPS://example.org/x", "no-such-page"), [(row["reference"], row["problem"]) for row in plan["references"]["unresolved"]])
        self.assertIn("warning: leads/other.md: relations 'HTTPS://example.org/x' is not a staged path, id or file name", err)

    def test_a_citation_key_is_looked_up_without_the_space_around_it(self) -> None:
        lead = T.record("leads/question.md", "lead", "a")
        paper = T.record("papers/knuth.md", "paper-note", "b")
        fm = {lead["path"]: {"cites": ["  Knuth 1997 ", " "]}, paper["path"]: {"id": "Knuth 1997"}}
        refs = bes.resolve_references("example/demo", [lead, paper], fm)
        self.assertEqual((refs.errors, refs.unresolved), ([], []))
        self.assertEqual([(lnk.reference, lnk.path) for lnk in refs.links[lead["path"]]], [("Knuth 1997", paper["path"])])
        body, _plan, _err = self.built(page('cites: [" Demo2026 "]'))
        self.assertEqual(len([lnk for lnk in body["links"] if lnk["rel"] == YUKON + "cites"]), 1)

    def test_the_guide_namespace_holds_only_the_typed_relations(self) -> None:
        """`.../yukon/rel/depends-on` used to be signed as a relation of the curator's own, in the guide's namespace."""
        for name in sorted(bes.TYPED_RELATIONS):
            self.assertEqual(bes.relation_names(YUKON + name), (YUKON + name, YUKON + name))
        for refused in (
            YUKON + "depends-on", YUKON + "Bounds", YUKON, YUKON + "bounds/", YUKON + "bounds#x", YUKON.upper() + "bounds",
            "http://w3id.org/research-commons/yukon/rel/bounds", "http://w3id.org/research-commons/yukon/rel/depends-on",
            "https://W3ID.org/research-commons/yukon/rel/bounds",
        ):
            self.assertIsNone(bes.relation_names(refused), refused)
            self.assertTrue(bes.in_yukon_namespace(refused), refused)
        # A hub's own relation has a URI of its own, and that is accepted as before.
        for own in ("https://example.org/rel/depends-on", "https://w3id.org/research-commons/yukon/relations/x", "urn:example:depends-on"):
            self.assertEqual(bes.relation_names(own), (own, own))
            self.assertFalse(bes.in_yukon_namespace(own))
        err = self.refused(
            page("relations:", f"  - {{ rel: {YUKON}depends-on, target: concepts/example.md }}"),
            f"validation error: leads/other.md: relation '{YUKON}depends-on' is a URI under {YUKON}, which holds only the typed relations "
            "(bounds, cites, derives-from, extends, implements, motivates, refutes)",
            "give a relation of your own a URI of your own",
        )
        self.assertEqual(err.count("validation error:"), 1, err)


class GraphPinTests(unittest.TestCase):
    """What data/semantic-graph.jsonld spells out, pinned by its literal text (§6.4)."""

    def test_vocabulary_node_types_and_edge_list(self) -> None:
        self.assertEqual(bes.RC_VOCAB_NS, RC)
        concept = T.record("concepts/a.md", "concept", "a")
        paper = T.record("papers/p.md", "paper-note", "b")
        lead = T.record("leads/l.md", "lead", "c")
        fm = {
            lead["path"]: {
                "cites": ["p", "p", "papers/p"],
                "relations": [
                    {"rel": "related", "target": "concepts/a.md"},
                    {"target": "a"},
                    {"rel": "cites", "target": "papers/p.md"},
                    {"rel": "prev", "target": "concepts/a.md"},
                ],
            },
            paper["path"]: {"id": "p"},
        }
        graph = bes.build_semantic_graph("example/demo", "0" * 64, "edition-001", "2026-12-15T00:00:00Z", [concept, paper, lead], fm)
        context = graph["@context"]
        self.assertEqual(context["rc"], "https://w3id.org/research-commons/vocab#")
        self.assertEqual(context["rel"], {"@id": "https://w3id.org/research-commons/vocab#rel", "@type": "@vocab"})
        self.assertEqual(context["target"], {"@id": "https://w3id.org/research-commons/vocab#target", "@type": "@id"})
        self.assertEqual(context["yukon"], "https://w3id.org/research-commons/yukon/rel/")
        self.assertEqual(context["related"], "http://purl.org/dc/terms/relation")
        nodes = {n["rc:path"]: n for n in graph["@graph"]}
        # A concept page is a skos:Concept; every other file is a document.
        self.assertEqual(
            {path: n["@type"] for path, n in nodes.items()},
            {concept["path"]: "skos:Concept", paper["path"]: "https://schema.org/DigitalDocument", lead["path"]: "https://schema.org/DigitalDocument"},
        )
        types = {q[0]: q[2] for q in T.jsonld_quads(graph) if q[1] == T.RDF_TYPE}
        self.assertEqual(types["urn:rc:" + concept["content"]], "http://www.w3.org/2004/02/skos/core#Concept")
        self.assertEqual(types["urn:rc:" + paper["content"]], "https://schema.org/DigitalDocument")
        # The plain-JSON edge list says `related` for dct:relation and the full predicate URI otherwise.
        a, p = "urn:rc:" + concept["content"], "urn:rc:" + paper["content"]
        self.assertEqual(
            nodes[lead["path"]]["rc:relations"],
            [
                {"rel": "related", "target": a},
                {"rel": "https://w3id.org/research-commons/yukon/rel/cites", "target": p},
                {"rel": "http://www.iana.org/assignments/relation/prev", "target": a},
            ],
        )
        # A target named twice under one predicate is one object, in the node and in the edge list.
        self.assertEqual(nodes[lead["path"]]["yukon:cites"], [{"@id": p}, {"@id": "urn:rc:yukon:example/demo:paper:papers/p"}])
        self.assertEqual(nodes[lead["path"]]["dct:relation"], [{"@id": a}])
        self.assertEqual(nodes[lead["path"]]["http://www.iana.org/assignments/relation/prev"], [{"@id": a}])

    def test_a_logical_id_is_escaped_wherever_an_iri_needs_it(self) -> None:
        for name, escaped in (
            ("Knuth 1997", "Knuth%201997"),
            ('a"b', "a%22b"), ("a\\b", "a%5Cb"), ("a#b", "a%23b"), ("a%20b", "a%2520b"), ("a?b", "a%3Fb"),
            ("a b", "a%C2%A0b"), ("a<b>{c}|^`", "a%3Cb%3E%7Bc%7D%7C%5E%60"), ("naïve", "na%C3%AFve"),
            ("cryptoeprint:2025/055", "cryptoeprint:2025/055"), ("a-b_c.d~e", "a-b_c.d~e"),
        ):
            self.assertEqual(bes.logical_id("example/demo", "paper", name), "urn:rc:yukon:example/demo:paper:" + escaped, name)
        lead = T.record("leads/l.md", "lead", "a")
        fm = {lead["path"]: {"cites": ['Key #1 "draft" 50% done']}}
        graph = bes.build_semantic_graph("example/demo", "0" * 64, "edition-001", "2026-12-15T00:00:00Z", [lead], fm)
        logical = "urn:rc:yukon:example/demo:paper:Key%20%231%20%22draft%22%2050%25%C2%A0done"
        self.assertEqual(graph["@graph"][0]["yukon:cites"], [{"@id": logical}])
        self.assertIn(("urn:rc:" + lead["content"], "https://w3id.org/research-commons/yukon/rel/cites", logical, None), T.jsonld_quads(graph))


class GuideExampleTests(unittest.TestCase):
    """The frontmatter the guide itself shows is frontmatter the builder reads as meant."""

    def examples(self) -> list[tuple[str, str]]:
        found: list[tuple[str, str]] = []
        for name in ("docs/03-hub-standard.md", "skills/yukon-commons-hub/SKILL.md"):
            text = (T.ROOT / name).read_text(encoding="utf-8")
            for match in re.finditer(r"^```[a-z]*\n(---\n.*?\n---\n)```$", text, re.M | re.S):
                found.append((f"{name}:{text.count(chr(10), 0, match.start(1)) + 1}", match.group(1)))
        template = "templates/wiki-starter/page-frontmatter.md.tmpl"
        found.append((template, (T.ROOT / template).read_text(encoding="utf-8")))
        return found

    def test_every_frontmatter_example_reads_as_meant(self) -> None:
        examples = self.examples()
        self.assertEqual([where.split(":")[0] for where, _ in examples], ["docs/03-hub-standard.md", "skills/yukon-commons-hub/SKILL.md", "templates/wiki-starter/page-frontmatter.md.tmpl"])
        for where, text in examples:
            meta, _body = bes.parse_frontmatter(text)
            self.assertEqual(meta.problems, [], where)
            self.assertEqual(set(meta), {"id", "title", "role", "status", "cites", "submissions", "relations"}, where)
            self.assertRegex(meta["status"], r"^[a-z][a-z-]*$", where)
            # A page takes a page role: a data role such as `inventory` stops the build (§4.1).
            self.assertIn(meta["role"], bes.PAGE_ROLES, where)
            for key in ("id", "title"):
                self.assertIsInstance(meta[key], str, where)
            for key in ("cites", "submissions"):
                self.assertTrue(meta[key] and all(isinstance(entry, str) for entry in meta[key]), where)
            # The example is one the builder accepts as a page of a hub.
            page = T.record("concepts/example-page.md", "concept", "a")
            refs = bes.resolve_references("example/demo", [page], {page["path"]: meta})
            self.assertEqual(refs.errors, [], where)
            self.assertEqual({row["field"] for row in refs.unresolved}, {"cites", "submissions", "relations"}, where)
        # The skill no longer teaches citing a submission by eight characters (§4.1: cite the whole UUID).
        skill = dict(examples)[next(where for where, _ in examples if "SKILL" in where)]
        self.assertIn("submissions: [whole-submission-uuid]", skill)


if __name__ == "__main__":
    unittest.main()
