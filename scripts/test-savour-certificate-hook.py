#!/usr/bin/env python3
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).with_name('reload-savour-certificate.sh')
class RenewalTests(unittest.TestCase):
    def run_hook(self, domains, containers='abc', syntax='0'):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            docker = path/'docker'
            docker.write_text('#!/bin/sh\necho "$*" >> "$CALLS"\nif [ "$1" = ps ]; then printf "%s" "$CONTAINERS"; fi\nif [ "$4" = -t ]; then exit "$SYNTAX"; fi\n')
            docker.chmod(0o755)
            env = dict(os.environ, PATH=directory+':'+os.environ['PATH'], RENEWED_DOMAINS=domains,
                       CALLS=str(path/'calls'), CONTAINERS=containers, SYNTAX=syntax)
            result = subprocess.run(['sh', str(SCRIPT)], env=env, capture_output=True)
            calls = (path/'calls').read_text() if (path/'calls').exists() else ''
            return result.returncode, calls
    def test_unrelated_certificate_is_noop(self):
        self.assertEqual(self.run_hook('other.makepad.fr'), (0, ''))
    def test_exact_domain_required(self):
        self.assertEqual(self.run_hook('notsavour.makepad.fr'), (0, ''))
    def test_valid_config_is_reloaded(self):
        code, calls = self.run_hook('savour.makepad.fr')
        self.assertEqual(code, 0)
        self.assertIn('exec abc nginx -t\nexec abc nginx -s reload', calls)
    def test_invalid_config_never_reloads(self):
        code, calls = self.run_hook('savour.makepad.fr', syntax='1')
        self.assertNotEqual(code, 0)
        self.assertNotIn('-s reload', calls)
    def test_ambiguous_tasks_never_reload(self):
        for containers in ['', 'abc\ndef']:
            code, calls = self.run_hook('savour.makepad.fr', containers)
            self.assertNotEqual(code, 0)
            self.assertNotIn('exec', calls)
if __name__ == '__main__': unittest.main()
