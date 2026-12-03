#!/usr/bin/env python3
"""Add Savour routes to the existing shared ingress without replacing other projects."""
import argparse
import base64
import copy
import fcntl
import hashlib
import http.client
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parent.parent
SERVICE = 'makepad-edge_nginx'
TARGETS = {'savour-prod.conf.template'}

def run(*args, **kwargs):
    return subprocess.check_output(args, **kwargs).decode()

def inspect():
    return json.loads(run('docker', 'service', 'inspect', SERVICE))[0]

def verify_applied(after, expected_configs, required_networks):
    if after.get('UpdateStatus', {}).get('State') != 'completed':
        raise RuntimeError('Ingress update did not complete; inspect Swarm rollback/update state')
    actual = {c['File']['Name']: c['ConfigID'] for c in after['Spec']['TaskTemplate']['ContainerSpec'].get('Configs', [])}
    if any(actual.get(target) != config_id for target, config_id in expected_configs.items()):
        raise RuntimeError('Expected Savour route was not installed')
    attached = {n['Target'] for n in after['Spec']['TaskTemplate'].get('Networks', [])}
    if not required_networks <= attached:
        raise RuntimeError('Expected Savour network was not attached')

def verified_config(config_name, content):
    existing = subprocess.run(['docker', 'config', 'inspect', config_name], capture_output=True)
    if existing.returncode:
        run('docker', 'config', 'create', '--label', 'com.makepad.owner=Makepad-fr/nginx', config_name, '-', input=content.encode())
        raw = run('docker', 'config', 'inspect', config_name)
    else:
        raw = existing.stdout
    config = json.loads(raw)[0]
    if base64.b64decode(config['Spec']['Data'], validate=True) != content.encode():
        raise RuntimeError('Existing Savour config content differs from the validated route')
    return config['ID']

class LocalEngine(http.client.HTTPConnection):
    def __init__(self):
        super().__init__('localhost', timeout=30)

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect('/var/run/docker.sock')


def apply_versioned(before, configs, networks):
    """Reject concurrent updates atomically; never retry an ambiguous response."""
    candidate = copy.deepcopy(before['Spec'])
    container = candidate['TaskTemplate']['ContainerSpec']
    container['Configs'] = [c for c in container.get('Configs', [])
                            if Path(c['File']['Name']).name not in TARGETS] + configs
    attached = candidate['TaskTemplate'].setdefault('Networks', [])
    attached.extend({'Target': n} for n in sorted(networks)
                    if n not in {v['Target'] for v in attached})
    connection = LocalEngine()
    try:
        connection.request('POST', '/services/'+before['ID']+'/update?version='+str(before['Version']['Index']),
                           body=json.dumps(candidate), headers={'Content-Type': 'application/json'})
        response = connection.getresponse()
        payload = response.read(65537)
        if response.status != 200 or len(payload) > 65536:
            raise RuntimeError('Version-bound ingress update rejected; inspect service before retrying')
        if not isinstance(json.loads(payload), dict):
            raise RuntimeError('Invalid ingress update acknowledgement')
    finally:
        connection.close()
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        after = inspect()
        state = after.get('UpdateStatus', {}).get('State')
        if state == 'completed' and after['Version']['Index'] > before['Version']['Index']:
            return after
        if state in ('paused', 'rollback_started', 'rollback_paused', 'rollback_completed'):
            raise RuntimeError('Ingress update failed or rolled back; inspect Swarm state')
        time.sleep(2)
    raise RuntimeError('Ingress convergence timed out; inspect Swarm state before retrying')

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--bootstrap", action="store_true", help="Serve only HTTP ACME while provisioning TLS")
    args = parser.parse_args()
    os.umask(0o077)
    endpoint = run('docker', 'context', 'inspect', '--format', '{{.Endpoints.docker.Host}}').strip()
    if endpoint != 'unix:///var/run/docker.sock' or os.environ.get('DOCKER_HOST', endpoint) != endpoint:
        raise RuntimeError('Run this helper on the ingress host using its local Docker socket')
    with open('/tmp/makepad-savour-ingress.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        before = inspect()
        spec = before['Spec']['TaskTemplate']['ContainerSpec']
        if before['Spec'].get('UpdateConfig', {}).get('FailureAction') != 'rollback':
            raise RuntimeError('Shared ingress must have Swarm automatic rollback configured')
        containers = run('docker', 'ps', '-q', '--filter', 'label=com.docker.swarm.service.name='+SERVICE).split()
        if len(containers) != 1:
            raise RuntimeError('Expected one local shared ingress container')
        current = containers[0]
        source = 'savour-acme.conf' if args.bootstrap else 'savour-prod.conf.template'
        rendered = {'savour-prod.conf.template': (ROOT/'sites'/source).read_text()}
        previous_configs = spec.get('Configs', [])
        networks = ['makepad_savour_prod_app']
        previous_networks = {n['Target'] for n in before['Spec']['TaskTemplate']['Networks']}
        required_networks = set()
        for network in networks:
            value = json.loads(run('docker', 'network', 'inspect', network))[0]
            if value['Driver'] != 'overlay' or not value['Attachable'] or value['Options'].get('encrypted') != 'true':
                raise RuntimeError('Savour requires its encrypted attachable overlays')
            required_networks.add(value['Id'])
        with tempfile.TemporaryDirectory(prefix='savour-ingress-') as directory:
            candidate = Path(directory)/'conf'
            candidate.mkdir()
            run('docker', 'cp', current+':/etc/nginx/conf.d/.', str(candidate))
            for name, content in rendered.items():
                (candidate/name.removesuffix('.template')).write_text(content)
            run('docker', 'run', '--rm', '--network', 'container:'+current,
                '--volumes-from', current+':ro', '--mount', 'type=bind,src='+str(candidate)+',dst=/etc/nginx/conf.d,readonly',
                '--entrypoint', 'nginx', spec['Image'], '-t', stderr=subprocess.STDOUT)
            if inspect()['Version']['Index'] != before['Version']['Index']:
                raise RuntimeError('Shared ingress changed during validation; retry after review')
            if args.check:
                print('Candidate Nginx configuration passed syntax validation with all existing routes.')
                return
            configs = []
            expected_configs = {}
            for name, content in rendered.items():
                digest = hashlib.sha256(content.encode()).hexdigest()[:16]
                config_name = 'savour_'+name.replace('.', '_')+'_'+digest
                expected_configs['/etc/nginx/templates/'+name] = verified_config(config_name, content)
                configs.append({'ConfigID': expected_configs['/etc/nginx/templates/'+name],
                                'ConfigName': config_name, 'File': {'Name': '/etc/nginx/templates/'+name,
                                'UID': '0', 'GID': '0', 'Mode': 0o444}})
            try:
                after = apply_versioned(before, configs, required_networks)
                verify_applied(after, expected_configs, required_networks)
                preserved = {c['ConfigID'] for c in previous_configs if Path(c['File']['Name']).name not in TARGETS}
                actual = {c['ConfigID'] for c in after['Spec']['TaskTemplate']['ContainerSpec']['Configs']}
                if not preserved <= actual or not previous_networks <= {n['Target'] for n in after['Spec']['TaskTemplate']['Networks']}:
                    raise RuntimeError('Shared ingress resources were not preserved')
                after_container = after['Spec']['TaskTemplate']['ContainerSpec']
                normalize_mounts = lambda values: sorted(values, key=lambda mount: mount['Target'])
                if normalize_mounts(after_container.get('Mounts', [])) != normalize_mounts(spec.get('Mounts', [])):
                    raise RuntimeError('Unexpected change to shared mounts')
                if sorted(after_container.get('Env', [])) != sorted(spec.get('Env', [])):
                    raise RuntimeError('Unexpected change to shared environment')
                for key in ('Image', 'Command', 'Args'):
                    if after['Spec']['TaskTemplate']['ContainerSpec'].get(key) != spec.get(key):
                        raise RuntimeError('Unexpected change to '+key)
                active = run('docker', 'ps', '-q', '--filter', 'label=com.docker.swarm.service.name='+SERVICE).split()
                if len(active) != 1:
                    raise RuntimeError('Shared ingress did not converge to one container')
                health = json.loads(run('docker', 'inspect', active[0]))[0].get('State', {}).get('Health', {}).get('Status')
                if health != 'healthy':
                    raise RuntimeError('Shared ingress health check did not converge')
                run('docker', 'exec', active[0], 'nginx', '-t', stderr=subprocess.STDOUT)
                print('Savour ingress deployed; existing routes, image, mounts, environment and networks preserved.')
            except BaseException:
                # Swarm owns health-failure rollback. Do not issue a second rollback:
                # this could undo automatic recovery or an unrelated concurrent update.
                # Any unexpected state is a failed deployment requiring inspection.
                raise

if __name__ == '__main__':
    main()
