from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from update_k3s_monitoring_image_digests import (
    image_reference,
    update_container_image,
    validate_digest,
)


class MonitoringImageDigestTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.path = Path(self.temp_dir.name) / "monitoring.yaml"
        self.path.write_text(
            "spec:\n"
            "  template:\n"
            "    spec:\n"
            "      containers:\n"
            "        - name: prometheus\n"
            "          image: prom/prometheus:v3.17.0@sha256:" + "a" * 64 + "\n"
            "        - name: sidecar\n"
            "          image: example/sidecar:v1@sha256:" + "b" * 64 + "\n",
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_digest_requires_full_sha256(self) -> None:
        self.assertEqual(validate_digest("sha256:" + "a" * 64), "sha256:" + "a" * 64)
        with self.assertRaises(ValueError):
            validate_digest("sha256:short")

    def test_builds_pinned_multiarch_ghcr_reference(self) -> None:
        reference = image_reference("Ramsses-Tining", "prometheus", "sha256:" + "a" * 64)
        self.assertEqual(
            reference,
            "ghcr.io/ramsses-tining/petite-maison-epouvante-prometheus:develop@sha256:"
            + "a" * 64,
        )

    def test_updates_only_the_selected_container_image(self) -> None:
        new_image = "ghcr.io/example/pme-prometheus:develop@sha256:" + "c" * 64
        changed = update_container_image(self.path, "prometheus", new_image)
        content = self.path.read_text(encoding="utf-8")
        self.assertTrue(changed)
        self.assertIn(f"image: {new_image}", content)
        self.assertIn("image: example/sidecar:v1@sha256:" + "b" * 64, content)

    def test_noop_when_image_is_already_pinned(self) -> None:
        new_image = "ghcr.io/example/pme-prometheus:develop@sha256:" + "c" * 64
        update_container_image(self.path, "prometheus", new_image)
        self.assertFalse(update_container_image(self.path, "prometheus", new_image))

    def test_fails_when_container_is_missing(self) -> None:
        with self.assertRaises(ValueError):
            update_container_image(self.path, "missing", "example/image:tag")

    def test_fails_when_container_has_two_image_fields(self) -> None:
        self.path.write_text(
            "spec:\\n"
            "  template:\\n"
            "    spec:\\n"
            "      containers:\\n"
            "        - name: prometheus\\n"
            "          image: first:v1\\n"
            "          image: second:v1\\n"
            "        - name: sidecar\\n"
            "          image: sidecar:v1\\n",
            encoding="utf-8",
        )
        with self.assertRaises(ValueError):
            update_container_image(
                self.path,
                "prometheus",
                "ghcr.io/example/pme-prometheus:develop@sha256:" + "c" * 64,
            )


if __name__ == "__main__":
    unittest.main()
