"""The original V1 academic prototype must stay byte-for-byte unchanged.

Hashes were recorded from commit edb1ca5 on ``main``, the last V1 commit.
Changing any of these files needs explicit maintainer approval, and the hash
here is updated in the same reviewed change.
"""

import hashlib
import unittest

from tests._paths import REPO_ROOT

V1_BASELINE_COMMIT = "edb1ca5"

V1_FILES_SHA256: dict[str, str] = {
    "app.py": "4b86265718a042be8ac3baaf1898d1894d4c906e4fb29063630c8810e320b1a6",
    "README.md": "52f3e44b1c00d2a44c183696a3aed14d3d03cf43f20e84164a1c7842cf8a2118",
    "requirements.txt": "b58598b3ef3154981da148e184aae440c7d5b967dfd47730dac311d9db40b8e1",
}


class LegacyPreservationTest(unittest.TestCase):
    def test_gitignore_with_approved_v2_additions(self) -> None:
        # Pin the complete file, including the original V1 rules and the approved suffix.
        actual = hashlib.sha256((REPO_ROOT / ".gitignore").read_bytes()).hexdigest()
        self.assertEqual(actual, "42131efcb72b9780c34114da18c19e66c42c6446521f943f32c2dbe8c944a9a5")

    def test_v1_files_unchanged(self) -> None:
        for name, expected in V1_FILES_SHA256.items():
            with self.subTest(file=name):
                path = REPO_ROOT / name
                self.assertTrue(path.is_file(), f"{name} was removed")
                actual = hashlib.sha256(path.read_bytes()).hexdigest()
                self.assertEqual(actual, expected, f"{name} differs from {V1_BASELINE_COMMIT}")


if __name__ == "__main__":
    unittest.main()
