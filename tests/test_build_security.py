import hashlib
import re
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

import build_appimage


class AppImageToolSecurityTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="mbl_build_security_")
        self.root = Path(self.temporary.name)
        self.tool = self.root / "appimagetool-x86_64.AppImage"

    def tearDown(self):
        self.temporary.cleanup()

    def tool_paths(self, expected):
        return patch.multiple(
            build_appimage,
            BUILD_TOOLS_DIR=self.root,
            APPIMAGETOOL_PATH=self.tool,
            APPIMAGETOOL_SHA256=expected,
            create=True,
        )

    def test_versioned_url_and_published_digest(self):
        self.assertIn("/1.9.1/", build_appimage.APPIMAGETOOL_URL)
        self.assertNotIn("/continuous/", build_appimage.APPIMAGETOOL_URL)
        self.assertEqual(
            build_appimage.APPIMAGETOOL_SHA256,
            "ed4ce84f0d9caff66f50bcca6ff6f35aae54ce8135408b3fa33abfc3cb384eb0",
        )

    def test_checksum_mismatch_is_rejected_and_removed(self):
        expected = hashlib.sha256(b"expected").hexdigest()

        def download(url, filename):
            Path(filename).write_bytes(b"actual")

        with self.tool_paths(expected), patch.object(build_appimage.urllib.request, "urlretrieve", side_effect=download):
            with self.assertRaises(RuntimeError):
                build_appimage.ensure_appimagetool()
        self.assertFalse(self.tool.exists())
        self.assertEqual(list(self.root.iterdir()), [])

    def test_valid_download_is_executable(self):
        expected = hashlib.sha256(b"tool").hexdigest()

        def download(url, filename):
            Path(filename).write_bytes(b"tool")

        with self.tool_paths(expected), patch.object(build_appimage.urllib.request, "urlretrieve", side_effect=download):
            result = build_appimage.ensure_appimagetool()
        self.assertEqual(result, self.tool)
        self.assertEqual(self.tool.read_bytes(), b"tool")
        if sys.platform != "win32":  # Windows has no execute permission bit
            self.assertTrue(self.tool.stat().st_mode & stat.S_IEXEC)

    def test_valid_cached_tool_is_not_downloaded_again(self):
        self.tool.write_bytes(b"cached")
        self.tool.chmod(0o644)
        expected = hashlib.sha256(b"cached").hexdigest()
        with self.tool_paths(expected), patch.object(build_appimage.urllib.request, "urlretrieve") as download:
            result = build_appimage.ensure_appimagetool()
        download.assert_not_called()
        self.assertEqual(result, self.tool)
        if sys.platform != "win32":  # Windows has no execute permission bit
            self.assertTrue(self.tool.stat().st_mode & stat.S_IEXEC)

    def test_invalid_cached_tool_is_replaced(self):
        self.tool.write_bytes(b"old")
        expected = hashlib.sha256(b"new").hexdigest()

        def download(url, filename):
            Path(filename).write_bytes(b"new")

        with self.tool_paths(expected), patch.object(build_appimage.urllib.request, "urlretrieve", side_effect=download) as download_mock:
            result = build_appimage.ensure_appimagetool()
        download_mock.assert_called_once()
        self.assertEqual(result, self.tool)
        self.assertEqual(self.tool.read_bytes(), b"new")


_PINNED_USE = re.compile(r"^\s*(?:-\s*)?uses:\s*([\w.-]+/[\w./-]+)@([0-9a-f]{40})\b", re.MULTILINE)


def _assert_actions_pinned(test, content, required):
    """Every `uses:` line must point at a full commit SHA, and the actions we rely on must be present."""
    uses_lines = [line for line in content.splitlines() if line.strip().lstrip("- ").startswith("uses:")]
    pinned = {match.group(1) for match in _PINNED_USE.finditer(content)}
    test.assertEqual(len(uses_lines), len(_PINNED_USE.findall(content)), "an action is not pinned to a commit SHA")
    for action in required:
        test.assertIn(action, pinned)


class WorkflowSecurityTests(unittest.TestCase):
    def test_build_workflow_has_least_privilege_and_pinned_actions(self):
        content = (_ROOT / ".github" / "workflows" / "build.yml").read_text(encoding="utf-8")
        self.assertIn("permissions:\n  contents: read", content)
        _assert_actions_pinned(self, content, ("actions/checkout", "actions/setup-python", "actions/upload-artifact"))
        self.assertIn("pip==26.3.1", content)
        self.assertIn("Pillow==12.2.0", content)

    def test_dependency_update_and_audit_automation_exists(self):
        dependabot = (_ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8")
        self.assertIn("package-ecosystem: pip", dependabot)
        self.assertIn("package-ecosystem: github-actions", dependabot)
        audit = (_ROOT / ".github" / "workflows" / "security-audit.yml").read_text(encoding="utf-8")
        self.assertIn("pip-audit==2.10.1", audit)
        self.assertIn("schedule:", audit)
        self.assertIn("permissions:\n  contents: read", audit)
        _assert_actions_pinned(self, audit, ("actions/checkout", "actions/setup-python"))
        self.assertIn("python -m pip_audit -r requirements.txt", audit)


if __name__ == "__main__":
    unittest.main()
