import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import call, patch

import publish

SHA = "a" * 40
OLD_SHA = "b" * 40


class PublishTests(unittest.TestCase):
    def test_head_validates_branch_and_sha(self):
        with patch.object(publish.subprocess, "check_output", return_value=f"{SHA}\trefs/heads/main\n"):
            self.assertEqual(publish.head(), SHA)
        with patch.object(publish.subprocess, "check_output", return_value="not-a-sha\trefs/heads/main\n"):
            with self.assertRaises(ValueError):
                publish.head()
        with patch.object(publish.subprocess, "check_output", return_value=f"{SHA}\trefs/heads/other\n"):
            with self.assertRaises(ValueError):
                publish.head()

    def test_approved_requires_successful_push_and_checks_job(self):
        run = dict(
            head_sha=SHA,
            head_branch="main",
            event="push",
            id=42,
            path=".github/workflows/checks.yml",
            conclusion="success",
        )
        cases = [
            ({}, "success", True),
            ({"event": "pull_request"}, "success", False),
            ({"head_sha": OLD_SHA}, "success", False),
            ({"head_branch": "dev"}, "success", False),
            ({"conclusion": None}, "success", False),
            ({"path": ".github/workflows/other.yml"}, "success", False),
            ({}, "skipped", False),
            ({}, "failure", False),
        ]
        for change, job_state, expected in cases:
            with patch.object(
                publish,
                "fetch",
                side_effect=[
                    json.dumps({"workflow_runs": [dict(run, **change)]}).encode(),
                    json.dumps({"jobs": [{"name": "checks", "conclusion": job_state}]}).encode(),
                ],
            ):
                self.assertEqual(publish.approved(SHA), expected, msg=(change, job_state))

    def test_review_attr_is_preserved_across_releases(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            old_web = root / "old" / "web"
            new_web = root / "new" / "web"
            old_web.mkdir(parents=True)
            new_web.mkdir(parents=True)

            (old_web / "index.html").write_text("<html><body data-review-enabled>ok</body></html>", encoding="utf-8")
            (old_web / "markets.html").write_text("<html><body>plain</body></html>", encoding="utf-8")
            (new_web / "index.html").write_text("<html><body>fresh</body></html>", encoding="utf-8")
            (new_web / "markets.html").write_text("<html><body>fresh</body></html>", encoding="utf-8")

            pages = publish.review_enabled_pages(root / "old")
            self.assertEqual(pages, {"index.html"})

            publish.apply_review_attr(root / "new", pages)
            self.assertIn("data-review-enabled", (new_web / "index.html").read_text(encoding="utf-8"))
            self.assertNotIn("data-review-enabled", (new_web / "markets.html").read_text(encoding="utf-8"))

    def test_export_runtime_copies_app_and_excludes_dev_files(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            checkout = root / "checkout"
            target = root / "release"
            (checkout / "web").mkdir(parents=True)
            (checkout / "schemas").mkdir()
            (checkout / "trading" / "node_modules").mkdir(parents=True)
            (checkout / "tests").mkdir()
            (checkout / ".git").mkdir()

            (checkout / "server.py").write_text("# server\n", encoding="utf-8")
            (checkout / "review_server.py").write_text("# review\n", encoding="utf-8")
            (checkout / "web" / "index.html").write_text("<body></body>", encoding="utf-8")
            (checkout / "schemas" / "review_schema.json").write_text("{}", encoding="utf-8")
            (checkout / "trading" / "THIRD_PARTY_LICENSES.txt").write_text("MIT", encoding="utf-8")
            (checkout / "trading" / "node_modules" / "pkg.js").write_text("// dev", encoding="utf-8")
            (checkout / "tests" / "test_server.py").write_text("# test", encoding="utf-8")

            publish.export_runtime(checkout, target)

            self.assertTrue((target / "server.py").is_file())
            self.assertTrue((target / "review_server.py").is_file())
            self.assertTrue((target / "web" / "index.html").is_file())
            self.assertTrue((target / "schemas" / "review_schema.json").is_file())
            self.assertTrue((target / "trading" / "THIRD_PARTY_LICENSES.txt").is_file())
            self.assertFalse((target / "trading" / "node_modules").exists())
            self.assertFalse((target / "tests").exists())
            self.assertFalse((target / ".git").exists())

    def test_activate_success_swaps_symlink_and_restarts(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            prev_dir = root / OLD_SHA
            new_dir = root / SHA
            live = root / "current"
            prev_dir.mkdir()
            new_dir.mkdir()
            live.symlink_to(prev_dir)

            with (
                patch.object(publish, "LIVE", live),
                patch.object(publish, "restart_services") as restart,
                patch.object(publish, "wait_for") as wait,
            ):
                publish.activate(new_dir, prev_dir, expect_review_attr=True)

            self.assertEqual(live.resolve(), new_dir.resolve())
            restart.assert_called_once()
            wait.assert_called_once_with(expect_review_attr=True)
            self.assertEqual((new_dir / "previous-release").read_text(encoding="utf-8").strip(), str(prev_dir))
            self.assertFalse((new_dir / "FAILED").exists())

    def test_activate_rolls_back_and_marks_failed_on_health_error(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            prev_dir = root / OLD_SHA
            new_dir = root / SHA
            live = root / "current"
            prev_dir.mkdir()
            new_dir.mkdir()
            live.symlink_to(prev_dir)

            with (
                patch.object(publish, "LIVE", live),
                patch.object(publish, "restart_services") as restart,
                patch.object(publish, "wait_for", side_effect=[RuntimeError("unhealthy"), None]) as wait,
            ):
                with self.assertRaises(RuntimeError):
                    publish.activate(new_dir, prev_dir, expect_review_attr=False)

            self.assertEqual(live.resolve(), prev_dir.resolve())
            self.assertEqual(restart.call_count, 2)
            self.assertEqual(wait.call_args_list, [call(expect_review_attr=False), call(expect_review_attr=False)])
            self.assertTrue((new_dir / "FAILED").exists())

    def test_healthy_checks_dashboard_and_review_worker(self):
        with (
            patch.object(publish, "REVIEW_SERVICE", "polymarket-review.service"),
            patch.object(publish, "service_active", return_value=True),
            patch.object(
                publish,
                "fetch",
                side_effect=[
                    b'<body data-review-enabled><main class="portfolio-page"></main></body>',
                    b'<div id="catalog-suggestion-list"></div>',
                ],
            ),
            patch.object(
                publish,
                "fetch_status",
                return_value=(401, b'{"error": "Enter your private review access key."}'),
            ),
            patch.object(publish, "PUBLIC_URL", ""),
        ):
            self.assertTrue(publish.healthy(expect_review_attr=True))

    def test_healthy_dashboard_only_when_review_service_disabled(self):
        with (
            patch.object(publish, "REVIEW_SERVICE", ""),
            patch.object(publish, "service_active", return_value=True),
            patch.object(
                publish,
                "fetch",
                side_effect=[
                    b'<body><main class="portfolio-page"></main></body>',
                    b'<div id="catalog-suggestion-list"></div>',
                ],
            ),
            patch.object(publish, "PUBLIC_URL", ""),
        ):
            self.assertTrue(publish.healthy(expect_review_attr=False))

    def test_prune_releases_keeps_recent_and_protected(self):
        with tempfile.TemporaryDirectory() as d:
            releases = Path(d)
            shas = [f"{i:040x}" for i in range(6)]
            for idx, sha in enumerate(shas):
                folder = releases / sha
                folder.mkdir()
                ts = 1_700_000_000 + idx * 10
                publish.os.utime(folder, (ts, ts))

            with patch.object(publish, "RELEASES", releases), patch.object(publish, "RETAIN_RELEASES", 4):
                publish.prune_releases({shas[5], shas[0]})

            remaining = {p.name for p in releases.iterdir()}
            # Top 4 newest (2,3,4,5) plus protected shas[0] remain; only shas[1] is pruned.
            self.assertEqual(remaining, {shas[0], shas[2], shas[3], shas[4], shas[5]})


if __name__ == "__main__":
    unittest.main()
