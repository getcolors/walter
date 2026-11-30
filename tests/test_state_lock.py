"""Walter wiring of PocketDeploy's state-lock: vault lease (lease behavior is tested upstream)."""
import asyncio
from contextlib import contextmanager
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, Mock, patch

from pocketdeploy.common import DeployError
from walter import cli, controller
from walter.config import load

BASE = 'profile: test-gcp\ngoogle-project: synthetic-project\ngoogle-zone: europe-west4-b\ngoogle-machine-type: e2-small\n'
LOCKED = BASE + 'vault-id: syntheticvault1\nstate-lock: vault\nstate-lock-ttl: 600\nstate-lock-label: alice@laptop\n'


class StateLockTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.path = self.root / 'colors.yml'
        self.path.write_text(LOCKED)
        self.calls = []
        self.lease = Mock(final_save=True, failure=None)

    def execute(self, *args):
        return cli.execute(cli.parser().parse_args([*args, '-f', str(self.path)]), Mock())

    @contextmanager
    def fake_session(self, deployment, **kwargs):
        self.calls.append((deployment, kwargs))
        yield Mock(state=Mock(), cloud=Mock(), host=Mock(),
                   lease=None if kwargs['read_only'] else self.lease)

    def test_configuration_passes_lock_settings_to_pocketdeploy(self):
        _, deployment = load(self.path)
        self.assertEqual(('vault', 600, 'alice@laptop'),
                         (deployment['state-lock'], deployment['state-lock-ttl'], deployment['state-lock-label']))
        self.path.write_text(BASE + 'state-lock: vault\n')
        with self.assertRaisesRegex(DeployError, 'requires vault-id'):
            load(self.path)

    def test_session_receives_holder_and_lock_options(self):
        with patch.object(cli, 'session', self.fake_session), \
                patch.object(cli.controller, 'converge', Mock(return_value=None)) as converge, \
                patch.object(cli.asyncio, 'run', lambda coroutine: {'ok': True}), \
                patch.object(cli, 'recorded_operation') as recorded:
            recorded.return_value.__enter__.return_value = 'operation'
            self.execute('converge', '--restore', '--label', 'bob@imac')
        _, kwargs = self.calls[0]
        self.assertEqual(('converge', True, 'bob@imac', None, False),
                         (kwargs['command'], kwargs['restore'], kwargs['label'], kwargs['force'], kwargs['read_only']))
        self.assertIs(self.lease, converge.call_args.kwargs['lease'])

    def test_vault_save_is_the_fenced_lease_checkpoint(self):
        self.lease.checkpoint.return_value = {'state_document': 'doc'}
        with patch.object(cli, 'session', self.fake_session), patch.object(cli.vault, 'save') as unfenced:
            self.assertEqual({'state_document': 'doc'}, self.execute('vault-save'))
        self.lease.checkpoint.assert_called_once()
        self.assertFalse(self.lease.final_save)
        unfenced.assert_not_called()

    def test_ssh_plan_and_status_never_hold_the_lease(self):
        with patch.object(cli, 'session', self.fake_session), \
                patch.object(cli.controller, 'remote', return_value={}), \
                patch.object(cli.state_lock, 'status', return_value={'vault_lock': {'state': 'free'}}):
            self.execute('ssh')
            self.execute('plan')
            result = self.execute('status')
        self.assertTrue(all(kwargs['read_only'] for _, kwargs in self.calls))
        self.assertEqual({'state': 'free'}, result['vault_lock'])

    def test_lock_commands_need_no_provider_or_session(self):
        with patch.object(cli, 'session') as session, \
                patch.object(cli.state_lock, 'status', return_value={'vault_lock': {}}) as status, \
                patch.object(cli.state_lock, 'lock_break', return_value={'broken': True}) as broken:
            self.assertEqual({'profile': 'test-gcp', 'vault_lock': {}}, self.execute('lock-status'))
            self.execute('lock-break', '--observed-generation', '3', '--reason', 'crashed', '--yes')
        session.assert_not_called()
        status.assert_called_once()
        self.assertEqual((3, 'crashed', True), broken.call_args.args[1:])

    def test_option_rules(self):
        for arguments, message in [(('plan', '--restore'), 'only to commands that take'),
                                   (('converge', '--dry-run', '--label', 'x'), 'only to commands that take'),
                                   (('ssh', '--force-lock'), 'only to commands that take'),
                                   (('converge', '--yes'), 'only to lock-break'),
                                   (('lock-status', '--reason', 'x'), 'only to lock-break')]:
            with self.subTest(arguments=arguments), self.assertRaisesRegex(DeployError, message):
                self.execute(*arguments)
        self.path.write_text(BASE + 'vault-id: syntheticvault1\n')
        with self.assertRaisesRegex(DeployError, 'require state-lock: vault'):
            self.execute('converge', '--restore')
        self.path.write_text(BASE)
        with self.assertRaisesRegex(DeployError, 'Vault is not configured'):
            self.execute('lock-status')

    def test_converge_proves_the_lease_before_each_stage(self):
        lost = DeployError('Vault lease could not be proven valid.', code='vault_lease_lost')
        lease = Mock(failure=None)
        stages = []

        def check():
            stages.append(lease.progress)
            if len(stages) == 2:
                raise lost
        lease.check.side_effect = check
        cloud, host, state = Mock(), Mock(), Mock()
        state.get_resource.return_value = None
        state.db.total_changes = 0
        with patch.object(controller, 'private_payload', return_value={}), \
                patch.object(controller, 'initialize') as initialize:
            with self.assertRaises(DeployError) as raised:
                asyncio.run(controller.converge({'users': [], 'profile': 'test'}, {'_root': str(self.root)},
                                                state, cloud, host, 'operation', MagicMock(), lease=lease))
        self.assertIs(lost, raised.exception)
        initialize.assert_not_called()  # Stopped at the stage boundary after preflight.
        cloud.converge.assert_not_called()


if __name__ == '__main__':
    unittest.main()
