"""Tests unitaires du scénario de trafic Prometheus."""

import unittest

from load_observability_demo_data import availability_path, metric_total


class ObservabilityDemoDataTests(unittest.TestCase):
    def test_metric_total_sums_all_series(self):
        payload = {
            "status": "success",
            "data": {
                "result": [
                    {"value": [0, "4"]},
                    {"value": [0, "7.5"]},
                ]
            },
        }
        self.assertEqual(metric_total(payload), 11.5)

    def test_metric_total_accepts_an_empty_vector(self):
        self.assertEqual(
            metric_total({"status": "success", "data": {"result": []}}),
            0.0,
        )

    def test_metric_total_rejects_prometheus_errors(self):
        with self.assertRaises(RuntimeError):
            metric_total({"status": "error", "error": "bad query"})

    def test_availability_path_quotes_identifiers(self):
        self.assertEqual(
            availability_path("store/one", "product two"),
            "/stores/store%2Fone/products/product%20two/availability",
        )


if __name__ == "__main__":
    unittest.main()
