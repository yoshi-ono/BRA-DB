import os
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]
INSTALLER = ROOT / "api_deploy/install.sh"


class ApiInstallerTests(unittest.TestCase):
    def bash(self, script, *args):
        return subprocess.run(
            ["bash", "-c", f'source "$1"; shift; {script}', "bash", INSTALLER, *args],
            cwd=ROOT,
            env={"PATH": os.defpath},
            capture_output=True,
            text=True,
        )

    def test_install_path_rejects_links_and_world_writable_paths(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "target"
            path.mkdir(mode=0o777)
            path.chmod(0o777)
            linker = path.with_name("link")
            linker.symlink_to(path, target_is_directory=True)

            self.assertNotEqual(self.bash('trusted_path "$1" d', path).returncode, 0)
            result = self.bash('trusted_path "$1" d', linker)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("ファイル種別", result.stderr)

    def test_bootstrap_does_not_proxy_api_and_tls_site_only_proxies_https(self):
        with TemporaryDirectory() as directory:
            site = Path(directory) / "site"
            for mode in ("acme", "tls"):
                with self.subTest(mode=mode):
                    result = self.bash(
                        'SRC_DIR=$PWD; SITE=$1; site_tmp=$1.tmp; DOMAIN=db.example.org; PORT=8123; write_site "$2"',
                        site,
                        mode,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    http, ssl, https = site.read_text().partition("listen 443 ssl;")
                    self.assertIn("location ^~ /.well-known/acme-challenge/", http)
                    self.assertNotIn("proxy_pass", http)
                    if mode == "acme":
                        self.assertIn("return 404", http)
                        self.assertFalse(ssl)
                    else:
                        self.assertIn("return 308 https://db.example.org$request_uri", http)
                        self.assertIn("proxy_pass http://127.0.0.1:8123", https)

    def test_failed_update_restores_previous_configs(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "site.previous").write_text("previous site")
            (root / "unit.previous").write_text("previous unit")
            (root / "site").write_text("replacement site")
            (root / "unit").write_text("replacement unit")
            result = self.bash(
                """
                release=$1; SITE=$1/site; UNIT=$1/unit
                env_tmp=""; site_tmp=$1/site.tmp; unit_tmp=$1/unit.tmp
                site_changed=1; unit_changed=1
                nginx() { [[ "$1" == -t ]]; }
                systemctl() { printf '%s\\n' "$*" >> "$release/systemctl"; }
                trap finish_install EXIT
                exit 1
                """,
                root,
            )
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertEqual((root / "site").read_text(), "previous site")
            self.assertEqual((root / "unit").read_text(), "previous unit")
            self.assertEqual(
                (root / "systemctl").read_text().splitlines(),
                ["reload nginx", "daemon-reload", "restart bra-db-api"],
            )
