import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import leaks  # noqa: E402

# Joined at run time, so no line here looks like a secret to GitHub or to workshop's own scan.
BODY = "a1B2c3D4e5F6g7H8i9J0" * 4
VALUE = "Zq8v" + "N2rT5kLp9XwB3mHd7s"


class Shapes(unittest.TestCase):
    def test_each_shape_is_matched(self):
        lines = {
            "a GitHub token": ["x = " + "ghp_" + BODY[:36], "gho_" + BODY[:36], "github_" + "pat_" + BODY[:70]],
            "an Anthropic key": ["sk-" + "ant-api03-" + BODY[:40]],
            "an AWS access key": ["AKIA" + "IOSFODNN7EXAMPLE", "id: " + "ASIA" + "IOSFODNN7EXAMPLE"],
            "a Slack token": ["xox" + "b-1234567890-" + BODY[:24]],
            "a Jira token": ["ATA" + "TT3xFfGF0" + BODY[:60]],
            "a private key": ["-----BEGIN " + "PRIVATE KEY-----", "-----BEGIN OPENSSH " + "PRIVATE KEY-----"],
            "a password or token": [f'token = "{VALUE}"', f"secret: {VALUE}", f"password = {VALUE}", f'  "api_key": "{VALUE}",', f"DB_PASSWORD={VALUE}", f'token: str = "{VALUE}"', f'config["client_secret"] = "{VALUE}"'],
        }
        for kind, examples in lines.items():
            for line in examples:
                with self.subTest(line=line):
                    self.assertEqual(leaks.kind_of(line), kind)

    def test_a_value_of_any_length_is_matched(self):
        self.assertEqual(leaks.kind_of("DB_PASSWORD=" + VALUE * 5000), "a password or token")

    def test_what_only_resembles_one_passes(self):
        for line in (
            '"integrity": "sha512-' + BODY + '==",',
            'hash = "sha256:' + "9f86d081884c7d65" * 4 + '"',
            '{ name = "secretstorage", hash = "sha256:' + "9f86d081884c7d65" * 4 + '" }',
            'token = os.environ["GITHUB_TOKEN"]',
            "token = self.tools.agent_token_v2",
            "secret = fetch_oauth2_secret",
            "password_hash = hashlib.sha256(raw).hexdigest()",
            'password = "changeme"',
            'token_url = "https://example.test/oauth2/token"',
            "secret_path = /run/secrets/app1/database",
            "password: ${DATABASE_PASSWORD_2}",
            "max_tokens = 4096",
        ):
            with self.subTest(line=line):
                self.assertEqual(leaks.kind_of(line), "")


if __name__ == "__main__":
    unittest.main()
