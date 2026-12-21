import errno
import importlib.util
import os
import pty
import select
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import build

spec = importlib.util.spec_from_file_location('provider_base', ROOT / 'src/codex/provider_base.py')
provider_base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(provider_base)


class CodexBaseTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='linspace-base-test-')
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.config_dir = self.root / 'client settings'
        self.script = build.render('src/codex/base.sh.in', {'DOMAIN': 'base.example.test'})
        self.env = dict(os.environ, CODEX_HOME=str(self.config_dir), HOME=str(self.root),
                        XDG_CACHE_HOME=str(self.root / 'cache'), NO_COLOR='1')
        self.env['PATH'] = str(Path(sys.executable).parent) + os.pathsep + self.env['PATH']
        self.env.pop('BASH_ENV', None)
        self.env.pop('ENV', None)

    def write_preset(self):
        self.config_dir.mkdir(mode=0o700)
        config = self.config_dir / 'config.toml'
        config.write_bytes((ROOT / 'config/codex/config.toml').read_bytes())
        return config

    def run_script(self, *args, script=None, **env):
        return subprocess.run(['bash', '-s', '--', *args], input=self.script if script is None else script,
                              env={**self.env, **env}, text=True, capture_output=True,
                              start_new_session=True, timeout=10, cwd=self.root)

    def test_updates_only_selected_provider_and_preserves_formatting(self):
        self.config_dir.mkdir(mode=0o700)
        config = self.config_dir / 'config.toml'
        original = ("model_provider = 'chosen'\r\n"
                    "[model_providers.other]\r\nbase_url = 'https://old.example/v1'\r\n"
                    "[model_providers.'chosen']\r\nbase_url = 'https://old.example/v1' # keep this\r\n"
                    "wire_api = 'responses'\r\n")
        config.write_bytes(original.encode())
        url = 'https://relay.example/v1'
        for _ in range(2):
            result = self.run_script('-u', url)
            self.assertEqual(result.returncode, 0, result.stderr)
        expected = original.replace("base_url = 'https://old.example/v1' # keep this", 'base_url = "https://relay.example/v1" # keep this')
        self.assertEqual(config.read_bytes(), expected.encode())
        self.assertEqual(config.stat().st_mode & 0o777, 0o600)
        self.assertEqual(list(self.config_dir.glob('*.backup.*')), [])
        self.assertFalse(list(self.config_dir.glob('.codex-*')))
        result = self.run_script('https://second.example/v1')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b'base_url = "https://second.example/v1" # keep this', config.read_bytes())

    def test_invalid_url_or_config_is_preserved_byte_for_byte(self):
        config = self.write_preset()
        preset = config.read_bytes()
        for url in ('not-a-url', 'ftp://relay.example/v1', 'https://', 'https://user:pass@relay.example/v1',
                    'https://relay.example/v1#fragment', 'https://relay.example:wrong/v1', 'https://relay.example/a b'):
            with self.subTest(url=url):
                result = self.run_script('-u', url)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(config.read_bytes(), preset)
        for data in (None, b'invalid TOML [', b'model_provider="missing"\n', b'model_provider="x"\n[model_providers.x]\nbase_url = ["not", "a", "string"]\n'):
            with self.subTest(config=data):
                if data is None:
                    config.unlink()
                else:
                    config.write_bytes(data)
                result = self.run_script('https://relay.example/v1')
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(config.read_bytes() if config.exists() else None, data)
        self.assertFalse(list(self.config_dir.glob('.codex-*')))

    def test_invalid_arguments_paths_and_symlinks_leave_files_untouched(self):
        config = self.write_preset()
        preset = config.read_bytes()
        for args in (('-u',), ('-u', ''), ('-u', 'https://one.example/v1', '-u', 'https://two.example/v1'),
                     ('https://one.example/v1', 'https://two.example/v1'), ('--unexpected',)):
            with self.subTest(args=args):
                result = self.run_script(*args)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(config.read_bytes(), preset)
        result = self.run_script('https://relay.example/v1', CODEX_HOME='relative-settings')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('absolute path', result.stderr)
        self.assertFalse((self.root / 'relative-settings').exists())
        missing = self.root / 'absent-dir'
        result = self.run_script('https://relay.example/v1', CODEX_HOME=str(missing))
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(missing.exists())
        outside = self.root / 'outside.toml'
        outside.write_bytes(preset)
        config.unlink()
        config.symlink_to(outside)
        result = self.run_script('https://relay.example/v1')
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(config.is_symlink())
        self.assertEqual(outside.read_bytes(), preset)

    def test_default_location_uses_client_home_and_help_does_not_write(self):
        client_home = self.root / 'client home'
        (client_home / '.codex').mkdir(parents=True)
        target = client_home / '.codex/config.toml'
        target.write_bytes((ROOT / 'config/codex/config.toml').read_bytes())
        result = self.run_script('https://relay.example/v1', CODEX_HOME='', HOME=str(client_home))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("base_url = \"https://relay.example/v1\"", target.read_text())
        result = self.run_script('--help')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('https://base.example.test/codex/base', result.stdout)
        result = self.run_script('https://relay.example/v1', script=self.script.split('# Parse the complete function')[0])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.config_dir.exists())

    def test_interactive_prompt_keeps_or_updates_the_url(self):
        config = self.write_preset()
        preset = config.read_bytes()
        script = self.root / 'interactive.sh'
        script.write_text(self.script)
        for answer, changed in (('', False), ('https://interactive.example/v1', True)):
            master, slave = pty.openpty()
            setup = ('import fcntl, os, sys, termios; '
                     'fcntl.ioctl(1, termios.TIOCSCTTY, 0); '
                     'os.execvp("bash", ["bash", "-s", "--"])')
            process = None
            output = bytearray()
            try:
                with script.open('rb') as source:
                    process = subprocess.Popen([sys.executable, '-c', setup], stdin=source, stdout=slave, stderr=slave,
                                               start_new_session=True, cwd=self.root, env=self.env)
                os.close(slave)
                slave = None
                deadline = time.monotonic() + 10
                while b'Codex base_url' not in output:
                    if time.monotonic() > deadline or not select.select([master], [], [], 1)[0]:
                        self.fail('Interactive prompt did not appear')
                    try:
                        output.extend(os.read(master, 65536))
                    except OSError as error:
                        if error.errno != errno.EIO:
                            raise
                os.write(master, answer.encode() + b'\n')
                while True:
                    if not select.select([master], [], [], 5)[0]:
                        break
                    try:
                        data = os.read(master, 65536)
                    except OSError as error:
                        if error.errno != errno.EIO:
                            raise
                        break
                    if not data:
                        break
                    output.extend(data)
                self.assertEqual(process.wait(timeout=5), 0, output.decode(errors='replace'))
            finally:
                if process is not None and process.poll() is None:
                    process.kill()
                    process.wait(timeout=2)
                os.close(master)
                if slave is not None:
                    os.close(slave)
            if changed:
                self.assertIn(b'base_url = "https://interactive.example/v1"', config.read_bytes())
            else:
                self.assertEqual(config.read_bytes(), preset)

    def test_failed_replace_preserves_config_and_cleans_temporary_file(self):
        config = self.write_preset()
        preset = config.read_bytes()
        with patch.object(provider_base.os, 'replace', side_effect=OSError('injected replace failure')):
            with self.assertRaises(OSError):
                provider_base.save_base_url(self.config_dir, 'https://relay.example/v1')
        self.assertEqual(config.read_bytes(), preset)
        self.assertFalse(list(self.config_dir.glob('.codex-*')))
        self.assertEqual(list(self.config_dir.iterdir()), [config])


if __name__ == '__main__':
    unittest.main()
