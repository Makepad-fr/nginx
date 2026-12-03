#!/usr/bin/env python3
import base64
import importlib.util
import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch
spec = importlib.util.spec_from_file_location('ingress', Path(__file__).with_name('deploy-savour-ingress.py'))
ingress = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ingress)

class ConfigContentTests(unittest.TestCase):
    def config(self, content):
        return json.dumps([{'ID': 'verified-id', 'Spec': {'Data': base64.b64encode(content.encode()).decode()}}])
    def test_matching_existing_config_is_reused_without_mutation(self):
        with patch.object(ingress.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, self.config('route').encode())), patch.object(ingress, 'run') as run:
            self.assertEqual(ingress.verified_config('name', 'route'), 'verified-id')
            run.assert_not_called()
    def test_name_collision_refuses_different_content_without_mutation(self):
        with patch.object(ingress.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, self.config('wrong').encode())), patch.object(ingress, 'run') as run:
            with self.assertRaisesRegex(RuntimeError, 'differs'):
                ingress.verified_config('name', 'route')
            run.assert_not_called()
    def test_new_config_is_checked_after_creation(self):
        with patch.object(ingress.subprocess, 'run', return_value=subprocess.CompletedProcess([], 1)), patch.object(ingress, 'run', side_effect=['verified-id', self.config('route')]) as run:
            self.assertEqual(ingress.verified_config('name', 'route'), 'verified-id')
            self.assertEqual(run.call_args_list[0].kwargs['input'], b'route')
            self.assertEqual(run.call_args_list[1].args, ('docker', 'config', 'inspect', 'name'))
    def test_creation_race_cannot_install_other_content(self):
        with patch.object(ingress.subprocess, 'run', return_value=subprocess.CompletedProcess([], 1)), patch.object(ingress, 'run', side_effect=['verified-id', self.config('other')]):
            with self.assertRaisesRegex(RuntimeError, 'differs'):
                ingress.verified_config('name', 'route')

class VersionedUpdateTests(unittest.TestCase):
    def setUp(self):
        self.before = {'ID': 'edgeid', 'Version': {'Index': 42}, 'Spec': {
            'Name': ingress.SERVICE, 'UpdateConfig': {'FailureAction': 'rollback'},
            'Labels': {'unrelated': 'preserve'}, 'TaskTemplate': {
                'Networks': [{'Target': 'existing', 'Aliases': ['edge']}],
                'ContainerSpec': {'Image': 'pinned', 'Env': ['A=B'], 'Mounts': [{'Target': '/certs'}],
                    'Configs': [{'ConfigID': 'other', 'File': {'Name': '/other.conf'}},
                                {'ConfigID': 'old', 'File': {'Name': '/etc/nginx/templates/savour-prod.conf.template'}}]}}}}
        self.config = {'ConfigID': 'new', 'File': {'Name': '/etc/nginx/templates/savour-prod.conf.template'}}

    def test_exact_validated_version_and_unrelated_spec_are_preserved(self):
        original = json.dumps(self.before, sort_keys=True)
        after = {**self.before, 'Version': {'Index': 43}, 'UpdateStatus': {'State': 'completed'}}
        with patch.object(ingress, 'LocalEngine') as engine, patch.object(ingress, 'inspect', return_value=after):
            connection = engine.return_value
            connection.getresponse.return_value.status = 200
            connection.getresponse.return_value.read.return_value = b'{}'
            self.assertEqual(ingress.apply_versioned(self.before, [self.config], {'newnet'}), after)
            args, kwargs = connection.request.call_args
            self.assertEqual(args, ('POST', '/services/edgeid/update?version=42'))
            sent = json.loads(kwargs['body'])
            self.assertEqual(sent['Labels'], {'unrelated': 'preserve'})
            self.assertEqual(sent['UpdateConfig'], self.before['Spec']['UpdateConfig'])
            expected = self.before['Spec']['TaskTemplate']['ContainerSpec'].copy()
            expected['Configs'] = [expected['Configs'][0], self.config]
            self.assertEqual(sent['TaskTemplate']['ContainerSpec'], expected)
            self.assertEqual(sent['TaskTemplate']['Networks'], [{'Target': 'existing', 'Aliases': ['edge']}, {'Target': 'newnet'}])
            connection.close.assert_called_once()
        self.assertEqual(json.dumps(self.before, sort_keys=True), original)

    def test_concurrent_update_rejection_never_retries_or_rolls_back(self):
        with patch.object(ingress, 'LocalEngine') as engine, patch.object(ingress, 'inspect') as inspect:
            connection = engine.return_value
            connection.getresponse.return_value.status = 409
            connection.getresponse.return_value.read.return_value = b'{}'
            with self.assertRaisesRegex(RuntimeError, 'rejected'):
                ingress.apply_versioned(self.before, [self.config], {'newnet'})
            connection.request.assert_called_once()
            inspect.assert_not_called()
            connection.close.assert_called_once()

    def test_ambiguous_response_never_retries(self):
        with patch.object(ingress, 'LocalEngine') as engine, patch.object(ingress, 'inspect') as inspect:
            connection = engine.return_value
            connection.getresponse.side_effect = TimeoutError('no acknowledgement')
            with self.assertRaises(TimeoutError):
                ingress.apply_versioned(self.before, [self.config], {'newnet'})
            connection.request.assert_called_once()
            inspect.assert_not_called()
            connection.close.assert_called_once()

    def test_automatic_rollback_is_reported_as_failure(self):
        with patch.object(ingress, 'LocalEngine') as engine, patch.object(ingress, 'inspect', return_value={
                'UpdateStatus': {'State': 'rollback_completed'}}):
            connection = engine.return_value
            connection.getresponse.return_value.status = 200
            connection.getresponse.return_value.read.return_value = b'{}'
            with self.assertRaisesRegex(RuntimeError, 'rolled back'):
                ingress.apply_versioned(self.before, [self.config], {'newnet'})
            connection.request.assert_called_once()

if __name__ == '__main__': unittest.main()
