import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import siteconfig


class ConfigurationTests(unittest.TestCase):
    def test_stash_keys_default_to_published_key_and_allow_independent_authorization(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            key = root / 'key'
            subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-C', 'private-comment', '-f', str(key)], check=True)
            expected = [' '.join(Path(str(key) + '.pub').read_text().split()[:2])]
            for fields, wanted in [({'ssh_public_key_file': 'key.pub'}, expected),
                                   ({'ssh_public_key_file': 'key.pub', 'stash_public_key_files': []}, []),
                                   ({'stash_public_key_files': ['key.pub', str(root / 'key.pub')]}, expected)]:
                with self.subTest(fields=fields):
                    config, published, _, _ = siteconfig.load(self.config(root, **fields), root=root)
                    self.assertEqual(siteconfig.stash_keys(config, published, root), wanted)
            for value in ['key.pub', [None], [''], ['key'], ['missing.pub'], ['key.pub'] * 65]:
                with self.subTest(value=value), self.assertRaises((ValueError, OSError)):
                    siteconfig.load(self.config(root, stash_public_key_files=value), root=root)

    def test_domains_are_normalized(self):
        self.assertEqual(siteconfig.domain_name('Tools.My-Domain.cn'), 'tools.my-domain.cn')
        self.assertEqual(siteconfig.domain_name('例子.cn'), 'xn--fsqu00a.cn')

    def test_domains_reject_shell_caddy_and_url_syntax(self):
        for value in ['https://my-domain.cn', 'host.cn:443', 'host.cn/path', '*.host.cn', 'host.cn\nadmin off', 'a.cn{', '$(id).cn', '127.0.0.1', 'localhost', 'a..cn', 'a.cn.', '-a.cn', 'example.com']:
            with self.subTest(value=value), self.assertRaises(ValueError):
                siteconfig.domain_name(value)

    def test_alias_domains_are_normalized_and_bounded(self):
        self.assertEqual(siteconfig.alias_domains(None, 'my-domain.cn'), [])
        self.assertEqual(siteconfig.alias_domains([], 'my-domain.cn'), [])
        self.assertEqual(siteconfig.alias_domains(['WWW.My-Domain.cn', 'tools.my-domain.cn'], 'my-domain.cn'), ['www.my-domain.cn', 'tools.my-domain.cn'])
        for value in ('www.my-domain.cn', [1], ['my-domain.cn'], ['www.my-domain.cn', 'www.my-domain.cn'], ['https://www.my-domain.cn'], ['a.cn{'], [f'a{i}.cn' for i in range(9)]):
            with self.subTest(value=value), self.assertRaises(ValueError):
                siteconfig.alias_domains(value, 'my-domain.cn')
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config, _, _, _ = siteconfig.load(self.config(root), root=root)
            self.assertEqual(config['alias_domains'], [])
            config, _, _, _ = siteconfig.load(self.config(root, alias_domains=['www.my-domain.cn']), root=root)
            self.assertEqual(config['alias_domains'], ['www.my-domain.cn'])

    def test_page_domain_is_optional_normalized_and_its_own_hostname(self):
        self.assertIsNone(siteconfig.page_domain(None, 'my-domain.cn', []))
        self.assertIsNone(siteconfig.page_domain('', 'my-domain.cn', []))
        self.assertEqual(siteconfig.page_domain('Page.My-Domain.cn', 'my-domain.cn', ['www.my-domain.cn']), 'page.my-domain.cn')
        for value in ('my-domain.cn', 'WWW.my-domain.cn', 'https://page.my-domain.cn', 'page.my-domain.cn/x', ['page.my-domain.cn'], 'page.example.test'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                siteconfig.page_domain(value, 'my-domain.cn', ['www.my-domain.cn'])
        self.assertEqual(siteconfig.page_domain('page.example.test', 'my-domain.cn', [], internal=True), 'page.example.test')
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Profiles written before pages existed keep working with pages disabled.
            config, _, _, _ = siteconfig.load(self.config(root), root=root)
            self.assertIsNone(config['page_domain'])
            config, _, _, _ = siteconfig.load(self.config(root, page_domain='page.my-domain.cn'), root=root)
            self.assertEqual(config['page_domain'], 'page.my-domain.cn')

    def test_reserved_domains_need_internal_flag(self):
        self.assertEqual(siteconfig.domain_name('docs.example.test', True), 'docs.example.test')
        with self.assertRaises(ValueError):
            siteconfig.domain_name('docs.example.test')

    def test_public_key_names_allow_safe_pub_filenames(self):
        for value in ['key.pub', 'team.pub', 'workstation-01.pub', 'id_ed25519.pub', 'Work.Key.pub']:
            with self.subTest(name=value):
                self.assertEqual(siteconfig.public_key_name(value), value)

    def test_public_key_names_reject_paths_and_route_injection(self):
        for value in ['', None, 123, 'team', '.hidden.pub', '../team.pub', '/tmp/team.pub', 'folder/team.pub', 'folder\\team.pub', 'team key.pub', 'team*.pub', 'team.pub?x=1', '%2e%2e.pub', 'team.pub\nheader X-Test yes', 'a' * 125 + '.pub']:
            with self.subTest(name=value), self.assertRaises(ValueError):
                siteconfig.public_key_name(value)

    def config(self, root, **kwargs):
        raw = {'domain': 'my-domain.cn', 'site_name': 'My site', 'icp_number': '京ICP备2026123456号-1', 'ssh_public_key_file': '', 'claude_settings_file': 'settings.json'}
        raw.update(kwargs)
        (root / 'settings.json').write_text('{}')
        default = root / 'config/codex/config.toml'
        default.parent.mkdir(parents=True, exist_ok=True)
        default.write_bytes((ROOT / 'config/codex/config.toml').read_bytes())
        (root / 'config/tmux.conf').write_bytes((ROOT / 'config/tmux.conf').read_bytes())
        path = root / 'site.json'
        path.write_text(json.dumps(raw))
        return path

    def test_filing_and_unknown_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for values in [{'icp_number': ''}, {'icp_number': 'YOUR_ICP_FILING_NUMBER'}, {'icp_number': 'not a filing number'}, {'site_name': ''}, {'unknown_field': True}]:
                with self.subTest(values=values), self.assertRaises(ValueError):
                    siteconfig.load(self.config(root, **values), root=root)
            config, key, settings, codex = siteconfig.load(self.config(root), root=root)
            self.assertIsNone(key)
            self.assertEqual(config['ssh_public_key_name'], 'key.pub')
            self.assertEqual(json.loads(settings), {})
            self.assertEqual(siteconfig.tomllib.loads(codex.decode())['approval_policy'], 'on-request')
            self.assertEqual(config['codex_config_file'], 'config/codex/config.toml')
            self.assertEqual(siteconfig.load(self.config(root, site_name='Fireplace'), root=root)[0]['site_name'], 'Fireplace')

    def test_internal_build_allows_missing_filing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config, _, _, _ = siteconfig.load(self.config(root, icp_number=''), True, root)
            self.assertIn('Internal test', siteconfig.page(config))

    def test_custom_codex_toml_preserves_bytes_and_accepts_relative_and_absolute_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = '# Shared preferences\nmodel_reasoning_effort = "high"\n[features]\nmemories = false\n'.encode()
            custom = root / 'shared.toml'
            custom.write_bytes(data)
            for value in ['shared.toml', str(custom)]:
                with self.subTest(path=value):
                    config = self.config(root, codex_config_file=value)
                    self.assertEqual(siteconfig.load(config, root=root)[3], data)

    def test_codex_settings_validate_context_bounds_and_provider(self):
        valid = siteconfig.tomllib.loads((ROOT / 'config/codex/config.toml').read_text())
        siteconfig.validate_codex_settings(valid)
        siteconfig.validate_codex_settings({})
        for field, value in [('model', ''), ('model_provider', 1), ('model_reasoning_effort', ''), ('model_context_window', 0),
                             ('model_context_window', True), ('model_auto_compact_token_limit', -1), ('model_provider', 'undefined-provider')]:
            settings = dict(valid)
            settings[field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                siteconfig.validate_codex_settings(settings)
        settings = {**valid, 'model_auto_compact_token_limit': 828401}
        with self.assertRaisesRegex(ValueError, 'usable context'):
            siteconfig.validate_codex_settings(settings)
        broken = json.loads(json.dumps(valid))
        broken['model_providers']['openai_next']['env_key'] = ''
        with self.assertRaisesRegex(ValueError, 'env_key'):
            siteconfig.validate_codex_settings(broken)

    def test_codex_rejects_invalid_toml_and_missing_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for value in ['', 123, 'missing.toml']:
                with self.subTest(path=value), self.assertRaises((ValueError, OSError)):
                    siteconfig.load(self.config(root, codex_config_file=value), root=root)
            for data in [b'model = [', b'model = "a"\nmodel = "b"', b'\xff']:
                (root / 'invalid.toml').write_bytes(data)
                with self.subTest(data=data), self.assertRaisesRegex(ValueError, 'valid UTF-8 TOML'):
                    siteconfig.load(self.config(root, codex_config_file='invalid.toml'), root=root)

    def test_tmux_configuration_defaults_to_the_bundled_file_and_must_be_plain_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config, _, _, _ = siteconfig.load(self.config(root), root=root)
            self.assertEqual(config['tmux_config_file'], 'config/tmux.conf')
            self.assertEqual(siteconfig.tmux_config(config, root), (ROOT / 'config/tmux.conf').read_bytes())
            custom = root / 'shared.conf'
            custom.write_bytes(b'# Shared\nset -g mouse on\n')
            for value in ['shared.conf', str(custom)]:
                with self.subTest(path=value):
                    config, _, _, _ = siteconfig.load(self.config(root, tmux_config_file=value), root=root)
                    self.assertEqual(siteconfig.tmux_config(config, root), custom.read_bytes())
            for value in ['', 123, 'missing.conf']:
                with self.subTest(path=value), self.assertRaises((ValueError, OSError)):
                    siteconfig.load(self.config(root, tmux_config_file=value), root=root)
            for data in [b'', b'  \n\n', b'\xff', b'set -g mouse on\r\n', b'set -g mouse on\x00', b'#' * (siteconfig.MAX_TMUX_CONFIG + 1)]:
                custom.write_bytes(data)
                with self.subTest(data=data[:16]), self.assertRaisesRegex(ValueError, 'tmux configuration'):
                    siteconfig.load(self.config(root, tmux_config_file='shared.conf'), root=root)

    def test_saved_user_home_inputs_keep_their_source_after_account_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            account_home = root / 'account with spaces'
            account_home.mkdir()
            (account_home / 'claude.json').write_text('{"language":"English"}')
            (account_home / 'codex.toml').write_text('model_catalog_json = "models-1m.json"\n')
            profile = self.config(root, claude_settings_file='~/claude.json', codex_config_file='~/codex.toml')

            def expand_for_home(path):
                text = str(path)
                return account_home / text[2:] if text.startswith('~/') else path

            with patch.object(Path, 'expanduser', expand_for_home):
                config, _, claude, codex = siteconfig.load(profile, root=root)
            self.assertEqual(config['claude_settings_file'], str(account_home / 'claude.json'))
            self.assertEqual(config['codex_config_file'], str(account_home / 'codex.toml'))
            profile.write_text(json.dumps(config))

            def no_user_expansion(path):
                self.assertFalse(str(path).startswith('~'), 'Saved input still depends on the invoking account')
                return path

            with patch.object(Path, 'expanduser', no_user_expansion):
                _, _, reloaded_claude, reloaded_codex = siteconfig.load(profile, root=root)
            self.assertEqual(reloaded_claude, claude)
            self.assertEqual(reloaded_codex, codex)

    def test_homepage_escapes_user_text(self):
        text = siteconfig.page({'site_name': '<script>alert("x")</script>', 'icp_number': 'ICP " & 号'})
        self.assertNotIn('<script>', text)
        self.assertIn('&lt;script&gt;', text)
        self.assertIn('&amp;', text)

    def test_private_key_is_never_accepted_as_public_key(self):
        for data in [b'-----BEGIN OPENSSH PRIVATE KEY-----\nabc', b'command="whoami" ssh-ed25519 AAAA', b'ssh-ed25519 nonsense']:
            with self.assertRaises(ValueError):
                siteconfig.public_key(data)
