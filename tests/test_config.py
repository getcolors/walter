import json
from pathlib import Path
import tempfile
import unittest
from pocketdeploy.common import DeployError
from walter.config import load


class ConfigTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'colors.yml'
        self.base = {'profile': 'test-gcp', 'google-project': 'synthetic-project',
                     'google-zone': 'europe-west4-b', 'google-machine-type': 'e2-small'}

    def load(self, overrides=None, env=None):
        self.path.write_text(json.dumps({**self.base, **(overrides or {})}))
        return load(self.path, {} if env is None else env)

    def test_minimal_google_mapping_and_no_credentials(self):
        c, d = self.load({'users': ['seat']}, {'COLORS_PAR_ATUIN_PASSWORD': 'PRIVATE', 'COLORS_PAR_GITHUB_TOKEN': 'PRIVATE'})
        self.assertEqual('gcp', d['provider-compute'])
        self.assertEqual('synthetic-project', d['gcp-project'])
        self.assertEqual([], d['compute-http-sources'])
        self.assertEqual(['seat'], c['users'])
        self.assertNotIn('PRIVATE', json.dumps([c, d]))
        _, ordinary = self.load({'users': ['seat']})
        self.assertEqual(ordinary['_desired_hash'], d['_desired_hash'])

    def test_hetzner_mapping_and_secret_exclusion(self):
        self.base = {'profile': 'test-hetzner', 'provider-compute': 'hcloud',
                     'hcloud-server-type': 'cx23', 'hcloud-location': 'nbg1',
                     'hcloud-image': 'ubuntu-24.04'}
        c, d = self.load({'nix-packages': ['eternal-terminal']},
                         {'COLORS_PAR_HCLOUD_TOKEN': 'PRIVATE'})
        self.assertEqual('hcloud', d['provider-compute'])
        self.assertEqual('cx23', d['hcloud-server-type'])
        self.assertEqual('nbg1', d['hcloud-location'])
        self.assertEqual(['22', '2022'], d['compute-ssh-ports'])
        self.assertEqual([], d['compute-http-sources'])
        self.assertNotIn('PRIVATE', json.dumps([c, d]))
        for invalid in ({'google-project': 'foreign'}, {'oci-region': 'foreign'},
                        {'local-ssd-scratch': True}):
            with self.subTest(invalid=invalid), self.assertRaises(DeployError):
                self.load(invalid)

    def test_swap_defaults_to_eight_gib_and_validates_range(self):
        c, _ = self.load()
        self.assertEqual(8, c['swap-gb'])
        self.assertEqual(0, self.load({'swap-gb': 0})[0]['swap-gb'])
        for invalid in (-1, 65, 2.5, '8', True):
            with self.subTest(invalid=invalid), self.assertRaises(DeployError):
                self.load({'swap-gb': invalid})

    def test_atuin_capture_requires_explicit_boolean_opt_in(self):
        c, _ = self.load()
        self.assertIs(False, c['atuin-sync-capture'])
        c, _ = self.load(env={'COLORS_PAR_ATUIN_SYNC_CAPTURE': 'true'})
        self.assertIs(True, c['atuin-sync-capture'])
        for value in ('yes', 1, None, []):
            with self.subTest(value=value), self.assertRaises(DeployError):
                self.load({'atuin-sync-capture': value})

    def test_atuin_cannot_be_reintroduced_through_nix(self):
        with self.assertRaises(DeployError):
            self.load({'nix-packages': ['atuin']})

    def test_emacs_config_repo_rejects_a_second_emacs(self):
        repo = {'emacs-config-repo': 'https://example.com/emacs.git', 'github-account': 'synthetic', 'git-email': 'synthetic@example.com'}
        for package in ('emacs', 'emacs-nox', 'emacs30', 'emacs-pgtk'):
            with self.subTest(package=package), self.assertRaisesRegex(DeployError, 'remove Emacs variants'):
                self.load({**repo, 'nix-packages': [package]})
        self.load({**repo, 'nix-packages': ['emacs-lsp-booster', 'tmux']})
        self.load({'nix-packages': ['emacs-nox']})

    def test_gws_requires_boolean_and_node_runtime(self):
        c, _ = self.load()
        self.assertIs(c['gws'], False)
        for value in (True, 'yes', 1, None):
            with self.subTest(value=value), self.assertRaises(DeployError):
                self.load({'gws': value})
        c, _ = self.load({'gws': True, 'asdf-tools': [
            {'name': 'nodejs', 'version': 'latest', 'plugin': 'https://github.com/asdf-vm/asdf-nodejs.git'}]})
        self.assertIs(c['gws'], True)

    def test_uv_requires_boolean_and_excludes_asdf_uv(self):
        c, _ = self.load()
        self.assertIs(c['uv'], False)
        for value in ('yes', 1, None):
            with self.subTest(value=value), self.assertRaises(DeployError):
                self.load({'uv': value})
        self.assertIs(self.load({'uv': True})[0]['uv'], True)
        with self.assertRaisesRegex(DeployError, 'not both'):
            self.load({'uv': True, 'asdf-tools': [
                {'name': 'uv', 'version': 'latest', 'plugin': 'https://github.com/asdf-community/asdf-uv.git'}]})

    def test_go_version_requires_pinned_release(self):
        c, _ = self.load()
        self.assertEqual('1.27.2', c['go-version'])
        for value in ['latest', '1.27.3', 1272, None, ['1.27.2']]:
            with self.subTest(value=value), self.assertRaises(DeployError):
                self.load({'go-version': value})

    def test_rejects_retired_configuration(self):
        for values, env in [({'compute-api-version': 2}, {}), ({'provider-backend': 'r2'}, {})]:
            with self.assertRaises(DeployError):
                self.load(values, env)

    def test_shared_environment_override_maps_to_state_identity(self):
        c, d = self.load(env={'COLORS_PAR_PROFILE': 'other-profile'})
        self.assertEqual('other-profile', c['profile'])
        self.assertEqual('other-profile', d['profile'])

    def test_rejects_unsafe_users(self):
        for values in [{'users': ['root']}, {'users': ['ubuntu']}, {'users': ['seat', 'seat']}, {'users': ['bad\nuser']}, {'ssh-user': '-option'}]:
            with self.subTest(values=values), self.assertRaises(DeployError):
                self.load(values)

    def test_rejects_invalid_tool_types_and_urls(self):
        for tool in [{'name': 'nodejs', 'version': 22, 'plugin': 'https://example.com/plugin'},
                     {'name': 'nodejs', 'version': 'latest', 'plugin': 'https://secret@example.com/plugin'},
                     {'name': 'nodejs', 'version': 'latest', 'plugin': 'https://example.com/\nplugin'}]:
            with self.subTest(tool=tool), self.assertRaises(DeployError):
                self.load({'asdf-tools': [tool]})

    def test_requires_github_and_safe_home_paths(self):
        with self.assertRaises(DeployError):
            self.load({'clone-repos': ['example/repo']})
        with self.assertRaises(DeployError):
            self.load({'emacs-config-repo': 'https://example.com/emacs.git', 'emacs-config-dest': '~/../outside',
                       'github-account': 'example', 'git-email': 'a@example.com'})

    def test_dotfiles_boolean_without_github(self):
        self.assertFalse(self.load()[0]['dotfiles'])
        self.assertTrue(self.load({'dotfiles': True})[0]['dotfiles'])
        for value in ['yes', 1, '~/code/dotfiles']:
            with self.subTest(value=value), self.assertRaisesRegex(DeployError, 'dotfiles must be boolean'):
                self.load({'dotfiles': value})

    def test_retired_dotfiles_checkout_names_replacement(self):
        with self.assertRaisesRegex(DeployError, 'dotfiles-checkout is retired; use dotfiles: true'):
            self.load({'dotfiles-checkout': '~/code/getcolors/dotfiles', 'github-account': 'example',
                       'git-email': 'a@example.com'})

    def test_private_assignment_names_without_evaluation_or_secret_errors(self):
        private = self.path.parent / '.envrc.private'
        for text in ['export COLORS_PAR_TOKEN="secret ; @ $ value"\n',
                     '# IGNORED=comment\nCOLORS_PAR_TOKEN=abc\n',
                     'export COLORS_PAR_TOKEN="value OTHER_NAME=inside-value"\n']:
            private.write_text(text)
            self.load()
        for text in ['BAD_NAME=PRIVATE\n', 'export BAD_NAME="PRIVATE"\n',
                     'export COLORS_PAR_OK=abc; BAD_NAME=PRIVATE\n', 'BAD_NAME+=PRIVATE\n']:
            private.write_text(text)
            with self.assertRaises(DeployError) as raised:
                self.load()
            self.assertNotIn('PRIVATE', str(raised.exception))
            self.assertNotIn('BAD_NAME', str(raised.exception))
        marker = self.path.parent / 'must-not-exist'
        private.write_text('COLORS_PAR_TOKEN=$(touch ' + str(marker) + ')\n')
        self.load()
        self.assertFalse(marker.exists())


def test_relative_google_image_normalizes_without_editing_yaml(tmp_path):
    from walter.config import load
    config = tmp_path / 'colors.yml'
    config.write_text('profile: example\ngoogle-project: example\ngoogle-zone: europe-west4-b\ngoogle-image-id: projects/ubuntu-os-cloud/global/images/example\n')
    _, deployment = load(config, env={})
    assert deployment['gcp-image'] == 'https://compute.googleapis.com/compute/v1/projects/ubuntu-os-cloud/global/images/example'


OCI_BASE = {'profile': 'test-oci', 'provider-compute': 'oci', 'oci-config-file-profile': 'DEFAULT',
            'oci-compartment-id': 'ocid1.compartment.oc1..synthetic',
            'oci-subnet-id': 'ocid1.subnet.oc1.synthetic', 'oci-availability-domain': 'AD-1',
            'oci-ocpus': 2, 'oci-memory-in-gbs': 12, 'oci-boot-volume-size-in-gbs': 100,
            'oci-boot-volume-vpus-per-gb': 30}


def test_oci_fields_pass_through_without_google_defaults(tmp_path):
    config = tmp_path / 'colors.yml'
    config.write_text(json.dumps({**OCI_BASE, 'nix-packages': ['eternal-terminal']}))
    c, d = load(config, env={})
    assert d['provider-compute'] == 'oci'
    assert (d['oci-ocpus'], d['oci-memory-in-gbs'], d['oci-boot-volume-vpus-per-gb']) == (2, 12, 30)
    assert d['compute-ssh-ports'] == ['22', '2022']
    assert not any(k.startswith(('google-', 'gcp-')) for k in [*c, *d])


def test_oci_rejects_google_fields_and_scratch(tmp_path):
    config = tmp_path / 'colors.yml'
    for extra in ({'google-zone': 'europe-west4-b'}, {'local-ssd-scratch': True}):
        config.write_text(json.dumps({**OCI_BASE, **extra}))
        try:
            load(config, env={})
        except DeployError:
            continue
        raise AssertionError(extra)


def test_google_rejects_oci_fields(tmp_path):
    config = tmp_path / 'colors.yml'
    config.write_text('profile: example\ngoogle-project: example\ngoogle-zone: europe-west4-b\noci-ocpus: 2\n')
    try:
        load(config, env={})
    except DeployError:
        return
    raise AssertionError('oci field accepted')


AWS_BASE = {'profile': 'test-aws', 'provider-compute': 'aws', 'aws-profile': 'synthetic',
            'aws-region': 'eu-central-1', 'aws-subnet-id': 'subnet-0123456789abcdef0',
            'aws-instance-type': 'm8i.xlarge', 'aws-root-volume-size-gb': 100,
            'aws-nested-virtualization': True, 'aws-threads-per-core': 1}


def test_aws_fields_pass_through_without_google_defaults(tmp_path):
    config = tmp_path / 'colors.yml'
    config.write_text(json.dumps({**AWS_BASE, 'nix-packages': ['eternal-terminal'],
                                  'walter-ssh-sources': ['192.0.2.1/32']}))
    c, d = load(config, env={'COLORS_PAR_AWS_SECRET_ACCESS_KEY': 'PRIVATE'})
    assert d['provider-compute'] == 'aws'
    assert {k: d[k] for k in AWS_BASE if k.startswith('aws-')} == {k: v for k, v in AWS_BASE.items() if k.startswith('aws-')}
    assert d['aws-root-volume-type'] == 'gp3'
    assert d['compute-ssh-ports'] == ['22', '2022']
    assert d['compute-ssh-sources'] == ['192.0.2.1/32']
    assert d['compute-http-sources'] == []
    assert not any(k.startswith(('google-', 'gcp-', 'oci-', 'hcloud-')) for k in [*c, *d])
    assert 'PRIVATE' not in json.dumps([c, d])


def test_aws_rejects_foreign_fields_scratch_and_invalid_values(tmp_path):
    config = tmp_path / 'colors.yml'
    for extra in ({'google-zone': 'europe-west4-b'}, {'oci-ocpus': 2}, {'hcloud-location': 'nbg1'},
                  {'local-ssd-scratch': True}, {'aws-threads-per-core': 3},
                  {'aws-nested-virtualization': 'yes'}, {'aws-subnet-id': 'synthetic'},
                  {'aws-unknown': 1}):
        config.write_text(json.dumps({**AWS_BASE, **extra}))
        try:
            load(config, env={})
        except DeployError:
            continue
        raise AssertionError(extra)


def test_google_rejects_aws_fields(tmp_path):
    config = tmp_path / 'colors.yml'
    config.write_text('profile: example\ngoogle-project: example\ngoogle-zone: europe-west4-b\naws-region: eu-central-1\n')
    try:
        load(config, env={})
    except DeployError:
        return
    raise AssertionError('aws field accepted')
