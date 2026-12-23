"""Check the real filename hook against synthetic paths without opening files."""
import re
from pathlib import Path
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[2]


class FilenamePolicyTest(unittest.TestCase):
    def test_protected_filenames(self):
        config = yaml.safe_load((ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8"))
        hook, = (h for repo in config["repos"] for h in repo["hooks"]
                 if h["id"] == "protected-filenames")
        self.assertEqual(hook["language"], "fail")
        pattern = re.compile(hook["files"])
        for path in (".env", "app/.env.local", "nested/.env.example.bak", "keys/release.jks",
                     "signing.keystore", "cert.p12", "CERT.PFX", "key.pem", "app/id_ed25519",
                     "secrets/fixture.json", "app/local.properties", "private.key"):
            with self.subTest(blocked=path):
                self.assertRegex(path, pattern)
        for path in (".env.example", ".env.spring.example", "app/.env.ci.example",
                     "gradle/wrapper/gradle-wrapper.jar", "app/gradle.properties",
                     "docs/secrets.md", "tests/test_api.py"):
            with self.subTest(allowed=path):
                self.assertNotRegex(path, pattern)


if __name__ == "__main__":
    unittest.main()
