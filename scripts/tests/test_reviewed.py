"""Exact safe attribute declarations, historical and baseline checks."""

import json
import unittest

import test_transfer as fx  # adds the trusted scripts directory to sys.path

# isort: split
import engine as e
import policy


class Review(unittest.TestCase):
    def setUp(self):
        self.fx = fx.Transfer()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)

    def test_binary_not_filters(self):
        path = "assets/vendor/example.js"

        def check(line):
            policy.inspect_files(
                {".gitattributes": (False, line), path: (False, b"fixture")}
            )

        check((path + " binary\n").encode())
        for bad in [
            "* filter=identity",
            path + " binary merge=custom",
            "[attr]binary filter=z",
            "../file binary",
            "*.js binary",
            "x diff=external",
            "x working-tree-encoding=UTF-8",
            "x binary\n* filter=lfs",
        ]:
            with self.subTest(bad=bad), self.assertRaises(e.Stop):
                check(bad.encode())

    def test_slashless_binary_also_matches_nested_names(self):
        files = {
            ".gitattributes": (False, b"asset.js binary\n"),
            "asset.js": (False, b"root"),
            "nested/asset.js": (False, b"nested"),
        }
        with self.assertRaisesRegex(e.Stop, "unsupported attribute"):
            policy.inspect_files(files)

    def test_sensitive_names_not_in_plan(self):
        src = self.fx.make(git_repo=False)
        name = "ghp_" + "x" * 32 + ".pem"
        (src / name).write_text("fixture")
        plan = self.fx.plan("sample")
        self.assertIn("sensitive file", plan["rows"]["sample"]["reason"])
        self.assertNotIn(name, json.dumps(plan))

    def test_credential_shaped_basename_is_not_a_package_asset(self):
        with self.assertRaisesRegex(e.Stop, "sensitive file"):
            policy.inspect_files({"assets/ghp_" + "x" * 32 + ".txt": (False, b"ok")})

    def test_deleted_match_name_not_in_plan(self):
        src = self.fx.make()
        path = src / "withheld-example.txt"
        path.write_text("-----BEGIN " + "PRIVATE KEY-----")
        fx.commit(src)
        path.unlink()
        fx.commit(src)
        plan = self.fx.plan("sample")
        self.assertEqual(
            plan["rows"]["sample"]["action"], "INSTALL"
        )  # deleted history is not received
        self.assertNotIn(path.name, json.dumps(plan))

    def test_exact_receipts_only(self):
        from unittest.mock import patch

        a = self.fx.make()
        sample = ("-----BEGIN " + "PRIVATE KEY-----").encode()
        name = "tests/example.py"
        (a / "tests").mkdir()
        (a / name).write_bytes(sample)
        tip = fx.commit(a)
        payload = e.tree_files(a, tip)
        with self.assertRaises(e.Stop):
            policy.inspect_files(payload)
        with self.assertRaises(e.Stop):
            policy.history(a, tip)
        with patch.object(
            policy,
            "local_receipts",
            return_value={("sample", name): (e.digest(sample), "embedded_private_key")},
        ):
            approved = policy.reviewed("sample", payload, payload)
            policy.history(a, tip, approved)
            policy.inspect_files(payload, approved)
            row = {}
            policy.assess(payload, "sample", self.fx.base, row, True, approved)
            self.assertEqual(row["scan"], "dangerous")
            self.assertNotEqual(row["introduced_scan"], "dangerous")
            with self.assertRaises(e.Stop):
                policy.assess(payload, "sample", self.fx.base, {}, False, approved)
            for changed in ((True, sample), (False, sample + b"\nmore")):
                with self.assertRaises(e.Stop):
                    policy.inspect_files({name: changed}, approved)
            with self.assertRaises(e.Stop):
                policy.inspect_files({"tests/other.py": (False, sample)}, approved)
            self.assertFalse(policy.reviewed("different", payload, payload))
            self.assertFalse(policy.reviewed("sample", {}, payload))
            other = self.fx.make("other")
            wrong = {**payload, "SKILL.md": (False, (other / "SKILL.md").read_bytes())}
            self.assertFalse(policy.reviewed("sample", wrong, payload))
            self.assertFalse(policy.reviewed("sample", {name: payload[name]}, payload))
            (a / name).write_bytes(sample + b"\nmore")
            fx.commit(a)
            (a / name).write_bytes(sample)
            end = fx.commit(a)
            with self.assertRaisesRegex(e.Stop, "sensitive historical"):
                policy.history(a, end, approved)
