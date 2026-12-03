#!/usr/bin/env python3
"""Exercise the candidate route using disposable local containers and a test CA."""
import json
from pathlib import Path
import subprocess
import tempfile
import time
import uuid

ROOT = Path(__file__).resolve().parent.parent
IMAGE = 'nginx:1.31-alpine3.24@sha256:df221db836e1754089190208cee7eeda94f233197056426eda74a43ab1abeac2'

def run(*args, **kwargs):
    return subprocess.check_output(args, **kwargs).decode().strip()

name = 'savour-ingress-test-' + uuid.uuid4().hex[:8]
containers = []
try:
    run('docker', 'network', 'create', name)
    with tempfile.TemporaryDirectory(prefix='savour-ingress-test-') as directory:
        d = Path(directory)
        cert = d/'cert'
        cert.mkdir()
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
                        '-subj', '/CN=savour.makepad.fr', '-addext', 'subjectAltName=DNS:savour.makepad.fr',
                        '-keyout', str(cert/'privkey.pem'), '-out', str(cert/'fullchain.pem')], check=True, capture_output=True)
        conf = d/'conf'
        conf.mkdir()
        (conf/'common.conf').write_text((ROOT/'sites/00-common.conf.template').read_text())
        (conf/'savour.conf').write_text((ROOT/'sites/savour-prod.conf.template').read_text())
        upstream = d/'upstream.conf'
        upstream.write_text('server { listen 4180; client_max_body_size 10m; location / { return 200 "$request_uri|$http_host|$http_x_forwarded_proto|$http_x_forwarded_user"; } }')
        containers.append(run('docker', 'run', '-d', '--network', name, '--network-alias', 'savour-prod-login',
                              '-v', str(upstream)+':/etc/nginx/conf.d/default.conf:ro', IMAGE))
        edge = run('docker', 'run', '-d', '--network', name, '-p', '127.0.0.1::443', '-p', '127.0.0.1::80',
                   '-v', str(conf)+':/etc/nginx/conf.d:ro', '-v', str(cert)+':/etc/letsencrypt/live/savour.makepad.fr:ro', IMAGE)
        containers.append(edge)
        ports = json.loads(run('docker', 'inspect', edge))[0]['NetworkSettings']['Ports']
        tls = ports['443/tcp'][0]['HostPort']
        http = ports['80/tcp'][0]['HostPort']
        base = ['curl', '--noproxy', '*', '--silent', '--show-error', '--max-time', '5', '--cacert', str(cert/'fullchain.pem'),
                '--resolve', f'savour.makepad.fr:{tls}:127.0.0.1']
        def request(path, *args):
            host = [] if any(value.startswith('Host:') for value in args) else ['-H', 'Host: savour.makepad.fr']
            value = run(*base, *host, *args, '-w', '\n%{http_code}', f'https://savour.makepad.fr:{tls}{path}')
            return value.rsplit('\n', 1)
        body, status = "", "unavailable"
        for attempt in range(30):
            try:
                body, status = request('/recipes/example')
                if status == '200': break
            except subprocess.CalledProcessError:
                pass
            time.sleep(.2)
        assert status == '200' and body == '/recipes/example|savour.makepad.fr|https|', (status, body)
        body, status = request('/api/recipes', '-H', 'X-Forwarded-User: forged')
        assert status == '200' and body.endswith('|https|'), (status, body)
        for path in ['/oauth2/callback', '/oauth2/callback?code=invalid-smoke-code',
                     '/oauth2/callback?code=invalid&state=', '/oauth2/callback?error=access_denied',
                     '/oauth2/callback?state=&code=secret-callback-marker',
                     '/oauth2/callback?STATE=&code=secret-callback-marker']:
            assert request(path)[1] == '400', path
        for path in ['/oauth2/callback?code=example&state=opaque-state',
                     '/oauth2/callback?error=access_denied&state=opaque-state']:
            body, status = request(path)
            assert status == '200' and body.startswith(path + '|'), (status, body)
        for path in ['/healthz', '/readyz', '/ping', '/ready']:
            assert request(path)[1] == '404', path
        assert request('/', '-H', 'Host: other.makepad.fr')[1] == '421'
        logs = run('docker', 'logs', edge, stderr=subprocess.STDOUT)
        assert 'secret-callback-marker' not in logs, 'Callback code leaked into access logs'
        capture = d/'large.json'
        capture.write_bytes(b'x' * (8*1024*1024+1))
        assert request('/api/recipes/test', '-X', 'PUT', '--data-binary', '@'+str(capture))[1] == '413'
        headers = run('curl', '--noproxy', '*', '-sS', '-I', '-H', 'Host: savour.makepad.fr', f'http://127.0.0.1:{http}/recipe')
        assert '301' in headers and 'https://savour.makepad.fr/recipe' in headers, headers
        # Bootstrap cannot expose recipes over HTTP.
        (conf/'savour.conf').write_text((ROOT/'sites/savour-acme.conf').read_text())
        run('docker', 'exec', edge, 'nginx', '-t')
        run('docker', 'exec', edge, 'nginx', '-s', 'reload')
        for attempt in range(30):
            status = run('curl', '--noproxy', '*', '-sS', '-o', '/dev/null', '-w', '%{http_code}', '-H', 'Host: savour.makepad.fr', f'http://127.0.0.1:{http}/api/recipes')
            if status == '503': break
            time.sleep(.2)
        assert status == '503', status
        print('PASS: TLS route, deep links, forwarded identity stripping, probe isolation, SNI/Host check, upload limit, redirect and ACME-only bootstrap')
finally:
    for container in reversed(containers):
        subprocess.run(['docker', 'rm', '-f', container], check=False, capture_output=True)
    subprocess.run(['docker', 'network', 'rm', name], check=False, capture_output=True)
