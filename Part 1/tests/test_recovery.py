import csv
import json
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from app import zepto


def page(product, position, following=None):
    item = {"position": position, "productResponse": {"product": {"name": product}}}
    return {
        "pageProductCount": 1,
        "hasReachedEnd": following is None,
        "nextPageParams": {"pageNumber": following},
        "layout": [{
            "widgetName": "SEARCHED_PRODUCTS_0",
            "data": {"resolver": {"data": {"items": [item]}}},
        }],
    }


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name) / "run"
        self.capture = Path(temp.name) / "request.txt"
        self.capture.write_text("offline test")
        patches = ExitStack()
        self.addCleanup(patches.close)
        headers = [("store_id", "test-store")]
        patches.enter_context(patch.object(zepto, "load_headers", return_value=headers))
        self.fetch = patches.enter_context(patch.object(zepto, "fetch"))
        patches.enter_context(patch("time.sleep"))

    def invoke(self, *options, keyword="energy drink"):
        argv = ["zepto", "--out", str(self.out), "--capture", str(self.capture),
                "--locality", "Koramangala", "--keyword", keyword, "--retry-429", "0", *options]
        with patch.object(sys, "argv", argv):
            zepto.main()

    def rows(self):
        with (self.out / "results.csv").open(newline="") as output:
            return list(csv.DictReader(output))

    def test_resume_follows_saved_continuation_preserving_prior_placements(self):
        self.fetch.side_effect = [page("First drink", 0, following=3),
                                  RuntimeError("network unavailable")]
        with self.assertRaises(RuntimeError):
            self.invoke()
        saved = self.rows()
        self.assertEqual([row["product"] for row in saved], ["First drink"])

        self.fetch.reset_mock()
        self.fetch.side_effect = [page("Second drink", 17)]
        self.invoke("--resume")
        self.assertEqual([c.args[2] for c in self.fetch.call_args_list], [3])
        rows = self.rows()
        self.assertEqual(rows[:1], saved)
        self.assertEqual([row["position"] for row in rows], ["0", "17"])
        status = json.loads((self.out / "status.json").read_text())
        self.assertTrue(status["complete"])
        self.assertEqual((status["pages"], status["rows"]), (2, 2))

    def test_retry_after_survives_restart_without_another_request(self):
        self.fetch.side_effect = [page("First drink", 0, following=2),
                                  zepto.RateLimited("120")]
        with self.assertRaises(RuntimeError):
            self.invoke()
        saved = self.rows()
        self.fetch.reset_mock()
        with self.assertRaises(RuntimeError):
            self.invoke("--resume")
        self.fetch.assert_not_called()
        self.assertEqual(self.rows(), saved)
        self.assertFalse(json.loads((self.out / "status.json").read_text())["complete"])

    def test_success_after_cooldown_retains_original_429_evidence(self):
        self.fetch.side_effect = [zepto.RateLimited("120", "account"), page("Drink", 0)]
        with patch("time.time", return_value=1000), self.assertRaises(RuntimeError):
            self.invoke()
        with patch("time.time", return_value=1121):
            self.invoke("--resume")
        status = json.loads((self.out / "status.json").read_text())
        self.assertTrue(status["complete"])
        self.assertIsNone(status["throttle"])
        self.assertEqual(status["last_429"]["reported_scope"], "account")
        self.assertEqual(status["last_429"]["retry_after_seconds"], 120)
        self.assertEqual([call.args[2] for call in self.fetch.call_args_list], [0, 0])

    def test_automatic_retry_follows_429_and_preserves_page(self):
        self.fetch.side_effect = [zepto.RateLimited("5"), page("Recovered", 0)]
        with patch("time.time", return_value=1000), patch("time.sleep") as sleep:
            self.invoke("--retry-429", "1")
        self.assertEqual([call.args[2] for call in self.fetch.call_args_list], [0, 0])
        self.assertGreaterEqual(sleep.call_args.args[0], 5)
        self.assertEqual([r["product"] for r in self.rows()], ["Recovered"])
        self.assertTrue(json.loads((self.out / "status.json").read_text())["complete"])

    def test_waf_refresh_retries_same_page_once_without_losing_checkpoint(self):
        self.fetch.side_effect = [page("First", 0, following=3),
                                  zepto.Unauthorized(), page("Second", 1)]
        refreshed = [("store_id", "test-store"), ("Cookie", "aws-waf-token=fresh")]
        with patch.dict("os.environ", {"CAPSOLVER_API_KEY": "test-key"}), \
             patch("app.zepto_capsolver.refresh_waf_cookie", return_value=refreshed) as refresh:
            self.invoke("--refresh-waf")
        self.assertEqual([call.args[2] for call in self.fetch.call_args_list], [0, 3, 3])
        self.assertEqual(self.fetch.call_args_list[-1].args[0], refreshed)
        self.assertEqual([row["product"] for row in self.rows()], ["First", "Second"])
        refresh.assert_called_once()

    def test_second_unauthorized_stops_without_another_paid_task(self):
        self.fetch.side_effect = [zepto.Unauthorized(), zepto.Unauthorized()]
        with patch.dict("os.environ", {"CAPSOLVER_API_KEY": "test-key"}), \
             patch("app.zepto_capsolver.refresh_waf_cookie", return_value=[("store_id", "test-store")]) as refresh:
            with self.assertRaises(zepto.Unauthorized):
                self.invoke("--refresh-waf")
        refresh.assert_called_once()
        self.assertFalse(json.loads((self.out / "status.json").read_text())["complete"])

    def test_rate_limit_does_not_trigger_waf_refresh(self):
        self.fetch.side_effect = zepto.RateLimited("60")
        with patch.dict("os.environ", {"CAPSOLVER_API_KEY": "test-key"}), \
             patch("app.zepto_capsolver.refresh_waf_cookie") as refresh:
            with self.assertRaises(RuntimeError):
                self.invoke("--refresh-waf")
        refresh.assert_not_called()

    def test_cooldown_is_shared_across_keyword_runs(self):
        self.fetch.side_effect = zepto.RateLimited("120")
        with patch("time.time", return_value=1000), self.assertRaises(RuntimeError):
            self.invoke()
        self.out = self.out.parent / "another-search"
        self.fetch.side_effect = [page("Other", 0)]
        with patch("time.time", return_value=1001), patch("time.sleep") as sleep:
            self.invoke(keyword="cold coffee")
        self.assertGreaterEqual(sleep.call_args.args[0], 119)

    def test_resume_rejects_different_keyword_before_fetch(self):
        self.fetch.side_effect = [page("First drink", 0, following=3)]
        with self.assertRaises(RuntimeError):
            self.invoke("--max-pages", "1")
        saved = self.rows()
        self.fetch.reset_mock()
        with self.assertRaises((RuntimeError, ValueError, SystemExit)):
            self.invoke("--resume", keyword="cold coffee")
        self.fetch.assert_not_called()
        self.assertEqual(self.rows(), saved)

    def test_resume_partial_output_from_original_collector(self):
        self.out.mkdir()
        first = page("Archived drink", 0, following=4)
        (self.out / "page-000.json").write_text(json.dumps(first))
        (self.out / "status.json").write_text(json.dumps({
            "complete": False, "pages": 1, "rows": 1,
            "locality": "Koramangala", "keyword": "energy drink",
        }))
        stamp = "2026-12-08T12:00:00+00:00"
        with (self.out / "results.csv").open("w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=zepto.FIELDS)
            writer.writeheader()
            writer.writerows(zepto.extract_page(first, "Koramangala", "energy drink", stamp))
        saved = self.rows()
        self.fetch.side_effect = [page("Next drink", 8)]
        self.invoke("--resume")
        self.assertEqual([c.args[2] for c in self.fetch.call_args_list], [4])
        self.assertEqual(self.rows()[:1], saved)
        self.assertEqual(len(self.rows()), 2)
