"""No checkout state may determine how a file-level change merges."""

import unittest

import test_transfer as fx

# isort: split
import engine as e
import file_merge as m


def pkg(text):
    return {"SKILL.md": (False, text.encode())}


class Merge(unittest.TestCase):
    def test_separate_changes_and_conflict(self):

        a, b, c = pkg("a\nb\nc\n"), pkg("A\nb\nc\n"), pkg("a\nb\nC\n")
        self.assertEqual(m.reconcile(a, b, c), (pkg("A\nb\nC\n"), []))
        self.assertEqual(m.reconcile(a, b, pkg("other\nb\nc\n")), (b, ["SKILL.md"]))
        self.assertEqual(m.reconcile(None, b, c), (b, ["SKILL.md"]))

    def test_ambiguous_repeated_lines_never_duplicate_a_replacement(self):
        base = pkg("A\nA\nA\n")
        local, peer = pkg("X\nA\nA\n"), pkg("A\nY\nA\n")
        for here, there in ((local, peer), (peer, local)):
            with self.subTest(here=here):
                self.assertEqual(m.reconcile(base, here, there), (here, ["SKILL.md"]))

    def test_shifted_matches_cannot_move_or_mask_a_conflict(self):
        for original, local, peer in (
            ("ABACAC", "ABABAC", "ABAYAC"),
            ("AABAB", "AAAAB", "AACAB"),
            ("ABCD", "BCAD", "AXCD"),
            ("ABCD", "BCAED", "AXCD"),
        ):
            base, left, right = [
                pkg("\n".join(s) + "\n") for s in (original, local, peer)
            ]
            for here, there in ((left, right), (right, left)):
                with self.subTest(base=base, here=here):
                    self.assertEqual(
                        m.reconcile(base, here, there), (here, ["SKILL.md"])
                    )

    def test_disjoint_line_edits_preserve_repeated_context(self):
        base = pkg("a\nb\na\nc\nd\n")
        peer = pkg("a\nb\na\nc\nD\n")
        for change in ("B\n", "x\nb\n", "", "x\ny\n"):
            local = pkg("a\n" + change + "a\nc\nd\n")
            expected = pkg("a\n" + change + "a\nc\nD\n")
            for here, there in ((local, peer), (peer, local)):
                with self.subTest(here=here):
                    self.assertEqual(m.reconcile(base, here, there), (expected, []))

    def test_known_deletion_and_local_only_retention(self):
        a = pkg("same")
        added = {"references/file.md": (False, b"attachment")}
        self.assertEqual(m.reconcile(a | added, a | added, a), (a, []))
        self.assertEqual(m.reconcile(None, a | added, a), (a | added, []))
        self.assertEqual(
            m.reconcile(a | added, a, a | {"references/file.md": (False, b"changed")}),
            (a, ["references/file.md"]),
        )
        self.assertEqual(m.reconcile(a, a | added, a), (a | added, []))
        self.assertEqual(
            m.reconcile(a, pkg("1\nsame"), pkg("2\nsame"))[1], ["SKILL.md"]
        )

    def test_baseline_bound_and_protected(self):
        f = fx.Transfer()
        f.setUp()
        self.addCleanup(f.doCleanups)
        state = f.base / "receipts"
        state.mkdir(mode=0o700)
        a = pkg("test")
        ident = e.digest(b"id")
        m.save(state, ident, a)
        self.assertEqual(m.load(state, ident), a)
        self.assertIsNone(m.load(state, e.digest(b"other source")))
        item = next(state.iterdir())
        self.assertEqual(item.stat().st_mode & 0o077, 0)
        item.write_text("{}")
        with self.assertRaises(e.Stop):
            m.load(state, ident)
        item.unlink()
        item.symlink_to(f.base / "missing")
        with self.assertRaises(e.Stop):
            m.load(state, ident)
