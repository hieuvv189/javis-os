"""Deployment-specific source targeting; all GitHub operations are mocked."""
from _paths import ROOT, SERVER  # noqa: F401
import asyncio
import importlib.util
import os
import tempfile
import types
import unittest
from unittest.mock import patch

os.environ["JAVIS_STATE_DIR"] = tempfile.mkdtemp(prefix="javis-source-repo-")
import self_upgrade as SU
import github_repos as GH
from github_api import GitHubError

FORK = "hieuvv189/javis-os"


class SourceRepoTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {"JAVIS_IMAGE_SOURCE": "", "JAVIS_SOURCE_REPO": ""})
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_default_and_official_mirror(self):
        for image in ("", "git.javisos.com/javis-os", "git.javisos.com/javis-os:latest"):
            with self.subTest(image=image):
                os.environ["JAVIS_IMAGE_SOURCE"] = image
                self.assertEqual(SU.source_repo(), SU.SOURCE_REPO)

    def test_ghcr_fork_with_tag_or_digest(self):
        for suffix in ("", ":latest", ":0.698.1", "@sha256:" + "a" * 64):
            with self.subTest(suffix=suffix):
                os.environ["JAVIS_IMAGE_SOURCE"] = "ghcr.io/" + FORK + suffix
                self.assertEqual(SU.source_repo(), FORK)

    def test_explicit_repo_overrides_image(self):
        os.environ.update(JAVIS_SOURCE_REPO="other/custom", JAVIS_IMAGE_SOURCE="registry.example/custom")
        self.assertEqual(SU.source_repo(), "other/custom")

    def test_invalid_config_never_falls_back_or_calls_github(self):
        cases = [("JAVIS_SOURCE_REPO", x) for x in
                 ("https://github.com/a/b", "a/b/extra", "../b", "a/..", "a/b?query", "a/b\nx/y")]
        cases += [("JAVIS_IMAGE_SOURCE", x) for x in
                  ("ghcr.io/a", "ghcr.io/a/b/extra", "ghcr.io/a/b@sha256:bad", "ghcr.io/a/b:",
                   "ghcr.io/a/b:latest@sha256:" + "a" * 64, "other.example/a/b", "https://ghcr.io/a/b")]
        with patch.object(GH, "client") as client, patch.object(GH, "attach") as attach:
            for key, value in cases:
                with self.subTest(key=key, value=value), patch.dict(os.environ, {key: value}):
                    with self.assertRaises(SU.ImproveError):
                        SU.attach_source("session", "/brain")
            client.assert_not_called()
            attach.assert_not_called()

    def test_attach_checks_fork_and_preserves_other_repositories(self):
        os.environ["JAVIS_IMAGE_SOURCE"] = "ghcr.io/" + FORK
        rows = [{"full_name": SU.SOURCE_REPO}, {"full_name": "acme/shop"}]
        def attach_impl(sid, brain, root, names):
            rows[:] = [{"full_name": n} for n in names]
        with patch.object(GH, "status", return_value={"connected": True, "has_git": True}), \
             patch.object(GH, "client") as client, \
             patch.object(GH, "session_repos", side_effect=lambda *a: rows), \
             patch.object(GH, "attach", side_effect=attach_impl) as attach:
            client.return_value.repo.return_value = {"permissions": {"push": True}}
            result = SU.attach_source("session", "/brain")
            self.assertEqual(result["repo"], FORK)
            self.assertEqual(result["attached"]["full_name"], FORK)
            client.return_value.repo.assert_called_once_with(FORK)
            attach.assert_called_once_with("session", "/brain", "/brain", [SU.SOURCE_REPO, "acme/shop", FORK])
            SU.attach_source("session", "/brain")
            self.assertEqual(attach.call_count, 1)
            self.assertTrue(all(c.args == (FORK,) for c in client.return_value.repo.call_args_list))

    def test_denied_or_missing_push_never_attaches(self):
        os.environ["JAVIS_IMAGE_SOURCE"] = "ghcr.io/" + FORK
        with patch.object(GH, "status", return_value={"connected": True}), \
             patch.object(GH, "client") as client, patch.object(GH, "attach") as attach:
            for meta in ({}, {"permissions": {"push": False}}, {"permissions": {"push": "true"}}):
                client.return_value.repo.return_value = meta
                result = SU.attach_source("session", "/brain")
                self.assertEqual(result, {"repo": FORK, "report": True, "attached": None})
            for code in (401, 403, 404):
                client.return_value.repo.side_effect = GitHubError(code, "denied")
                self.assertTrue(SU.attach_source("session", "/brain")["report"])
            attach.assert_not_called()
            self.assertTrue(all(c.args == (FORK,) for c in client.return_value.repo.call_args_list))

    def test_disconnected_install_does_not_query_or_attach(self):
        os.environ["JAVIS_SOURCE_REPO"] = FORK
        with patch.object(GH, "status", return_value={"connected": False}), \
             patch.object(GH, "client") as client, patch.object(GH, "attach") as attach:
            self.assertTrue(SU.attach_source("session", "/brain")["report"])
            client.assert_not_called()
            attach.assert_not_called()

    def test_network_error_does_not_switch_to_upstream(self):
        os.environ["JAVIS_SOURCE_REPO"] = FORK
        with patch.object(GH, "status", return_value={"connected": True}), \
             patch.object(GH, "client") as client, patch.object(GH, "attach") as attach:
            client.return_value.repo.side_effect = TimeoutError()
            with self.assertRaises(SU.ImproveError):
                SU.attach_source("session", "/brain")
            client.return_value.repo.assert_called_once_with(FORK)
            attach.assert_not_called()

    def test_status_ignores_upstream_attachment_for_fork(self):
        os.environ["JAVIS_SOURCE_REPO"] = FORK
        with patch.object(GH, "status", return_value={"connected": True}), \
             patch.object(GH, "client") as client, \
             patch.object(GH, "session_repos", return_value=[{"full_name": SU.SOURCE_REPO}]):
            client.return_value.repo.return_value = {"permissions": {"push": False}}
            result = SU.source_status("session", "/brain")
            self.assertEqual(result["repo"], FORK)
            self.assertIsNone(result["attached"])
            self.assertFalse(result["can_write"])
            client.return_value.repo.assert_called_once_with(FORK)

    def test_issue_report_still_targets_upstream(self):
        os.environ["JAVIS_SOURCE_REPO"] = FORK
        self.assertTrue(SU.report_url("bug", "details").startswith("https://github.com/" + SU.SOURCE_REPO + "/"))

    def load_plugin(self):
        spec = importlib.util.spec_from_file_location("improve_plugin_target", ROOT / "system/plugins/javis-improve/plugin.py")
        plugin = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(plugin)
        return plugin

    def test_plugin_source_displays_resolved_repo(self):
        plugin = self.load_plugin()
        for outcome in ({"repo": FORK, "report": True, "attached": None},
                        {"repo": FORK, "attached": {"worktree": "/test", "branch": "fix/test"}}):
            with patch.object(plugin, "_turn", return_value={"la_chu": True, "session_id": "session"}), \
                 patch.object(SU, "attach_source", return_value=outcome):
                result = asyncio.run(plugin._run({"op": "source"}, types.SimpleNamespace(vault_root="")))
                self.assertIn(FORK, result)
                self.assertNotIn(SU.SOURCE_REPO, result)

    def test_plugin_still_rejects_non_owner(self):
        plugin = self.load_plugin()
        with patch.object(plugin, "_turn", return_value={"kenh": "customer"}), \
             patch.object(SU, "attach_source") as attach:
            result = asyncio.run(plugin._run({"op": "source"}, types.SimpleNamespace(vault_root="")))
            self.assertTrue(result.startswith("ERROR"))
            attach.assert_not_called()

    def test_plugin_status_explains_invalid_config(self):
        os.environ["JAVIS_SOURCE_REPO"] = "invalid"
        result = asyncio.run(self.load_plugin()._status({}, types.SimpleNamespace(vault_root=""), {}))
        self.assertIn("JAVIS_SOURCE_REPO", result)
        self.assertIn("ERROR", result)

    def test_plugin_status_displays_resolved_repo(self):
        spec = importlib.util.spec_from_file_location("improve_plugin_target", ROOT / "system/plugins/javis-improve/plugin.py")
        plugin = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(plugin)
        for connected, writable in ((False, False), (True, False), (True, True)):
            with patch.object(SU, "source_status", return_value={"repo": FORK, "connected": connected,
                              "attached": None, "can_write": writable}):
                result = asyncio.run(plugin._status({}, types.SimpleNamespace(vault_root=""), {}))
                self.assertIn(FORK, result)
                self.assertNotIn(SU.SOURCE_REPO, result)


if __name__ == "__main__":
    unittest.main()
