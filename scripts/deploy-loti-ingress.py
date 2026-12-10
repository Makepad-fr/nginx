#!/usr/bin/env python3
"""Validate and atomically add Loti to the live bind-mounted shared Nginx config."""
import argparse
import fcntl
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parent.parent
SERVICE = 'makepad-edge_nginx'
FILENAME = 'loti-prod.conf'
LOCK_PATH = Path('/run/makepad-loti-ingress.lock')

def run(*args, **kwargs):
    return subprocess.check_output(args, **kwargs)

def inspect():
    return json.loads(run('docker', 'service', 'inspect', SERVICE))[0]

def hashes(directory):
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in directory.iterdir() if p.is_file() and p.name != FILENAME}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--bootstrap', action='store_true')
    args = parser.parse_args()
    content = (ROOT/'sites'/('loti-acme.conf' if args.bootstrap else 'loti-prod.conf.template')).read_bytes()
    with LOCK_PATH.open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        before = inspect()
        spec = before['Spec']['TaskTemplate']['ContainerSpec']
        mounts = [m for m in spec.get('Mounts', []) if m['Target'] == '/etc/nginx/conf.d']
        if len(mounts) != 1 or mounts[0]['Type'] != 'bind' or not mounts[0]['ReadOnly']:
            raise RuntimeError('Expected the current read-only bind-mounted shared configuration')
        hostdir = mounts[0]['Source']
        ids = run('docker', 'ps', '-q', '--filter', 'label=com.docker.swarm.service.name='+SERVICE).decode().split()
        if len(ids) != 1:
            raise RuntimeError('Expected one healthy local proxy')
        current = ids[0]
        state = json.loads(run('docker','inspect',current))[0]['State']
        if state.get('Health', {}).get('Status') != 'healthy':
            raise RuntimeError('Existing proxy is not healthy')
        with tempfile.TemporaryDirectory(prefix='loti-ingress-') as tmp:
            candidate = Path(tmp)/'conf'; candidate.mkdir()
            run('docker','cp',current+':/etc/nginx/conf.d/.',str(candidate))
            preserved = hashes(candidate)
            target = candidate/FILENAME
            old = target.read_bytes() if target.exists() else None
            target.unlink(missing_ok=True)
            target.write_bytes(content)
            run('docker','run','--rm','--network','container:'+current,'--volumes-from',current+':ro',
                '--mount','type=bind,src='+str(candidate)+',dst=/etc/nginx/conf.d,readonly',
                '--entrypoint','nginx',spec['Image'],'-t',stderr=subprocess.STDOUT)
            live = Path(tmp)/'live'; live.mkdir()
            run('docker','cp',current+':/etc/nginx/conf.d/.',str(live))
            liveold = (live/FILENAME).read_bytes() if (live/FILENAME).exists() else None
            if inspect()['Version']['Index'] != before['Version']['Index'] or hashes(live) != preserved or liveold != old:
                raise RuntimeError('Shared proxy changed during validation')
            if args.check:
                print('Full live configuration and candidate passed validation; no changes made.')
                return
            def write(value):
                if value is None:
                    run('docker','run','--rm','--mount','type=bind,src='+hostdir+',dst=/target',
                        '--entrypoint','sh',spec['Image'],'-c','rm -f /target/loti-prod.conf')
                else:
                    run('docker','run','--rm','-i','--mount','type=bind,src='+hostdir+',dst=/target',
                        '--entrypoint','sh',spec['Image'],'-c',
                        'set -eu; umask 022; cat > /target/.loti-prod.conf.pending; chmod 444 /target/.loti-prod.conf.pending; mv /target/.loti-prod.conf.pending /target/loti-prod.conf',input=value)
            write(content)
            try:
                run('docker','exec',current,'nginx','-t',stderr=subprocess.STDOUT)
                run('docker','exec',current,'nginx','-s','reload',stderr=subprocess.STDOUT)
            except BaseException:
                write(old)
                run('docker','exec',current,'nginx','-t',stderr=subprocess.STDOUT)
                run('docker','exec',current,'nginx','-s','reload',stderr=subprocess.STDOUT)
                raise
            afterdir = Path(tmp)/'after'; afterdir.mkdir()
            run('docker','cp',current+':/etc/nginx/conf.d/.',str(afterdir))
            if hashes(afterdir) != preserved or (afterdir/FILENAME).read_bytes() != content:
                raise RuntimeError('Unexpected configuration changes after reload')
            if inspect()['Spec'] != before['Spec']:
                raise RuntimeError('Unexpected service specification change')
            print('Loti route installed and Nginx reloaded; all other config files and service settings preserved.')

if __name__ == '__main__':
    main()
