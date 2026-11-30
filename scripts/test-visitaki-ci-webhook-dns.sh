#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
fixture=$(mktemp -d)
run_id="visitaki-hook-$(basename "$fixture")"
proxy_name="${run_id}-proxy"
receiver_name="${run_id}-receiver"
network_name="${run_id}-network"
owner_label=io.makepad.visitaki-ci-webhook-test
nginx_image=$(awk '$1 == "image:" { print $2; exit }' compose.yml)
[[ "$nginx_image" == nginx:*@sha256:* ]]

# Unique names exist before Docker create, so cleanup can reconcile a create
# whose response was interrupted. Remove only identities with this run's label.
cleanup() {
    result=$?
    trap - EXIT
    for name in "$receiver_name" "$proxy_name"; do
        if record=$(docker container inspect --format "{{.Id}} {{index .Config.Labels \"${owner_label}\"}}" "$name" 2>"$fixture/cleanup-error"); then
            read -r object_id label <<< "$record"
            if [[ "$label" == "$run_id" && "$object_id" =~ ^[a-f0-9]{64}$ ]]; then
                if [[ "$result" != 0 ]]; then docker logs --tail 100 "$object_id" >&2 || true; fi
                docker rm -f "$object_id" >/dev/null || result=1
            else
                printf 'Refusing foreign container: %s\n' "$name" >&2
                result=1
            fi
        elif ! grep -Eq 'No such (object|container)' "$fixture/cleanup-error"; then
            cat "$fixture/cleanup-error" >&2
            result=1
        fi
    done
    if record=$(docker network inspect --format "{{.Id}} {{index .Labels \"${owner_label}\"}}" "$network_name" 2>"$fixture/cleanup-error"); then
        read -r object_id label <<< "$record"
        if [[ "$label" == "$run_id" && "$object_id" =~ ^[a-f0-9]{64}$ ]]; then
            docker network rm "$object_id" >/dev/null || result=1
        else
            printf 'Refusing foreign network: %s\n' "$network_name" >&2
            result=1
        fi
    elif ! grep -Eq 'No such (object|network)' "$fixture/cleanup-error"; then
        cat "$fixture/cleanup-error" >&2
        result=1
    fi
    rm -rf "$fixture"
    exit "$result"
}
trap cleanup EXIT
mkdir -p "$fixture/etc/letsencrypt/live/visitaki.com"
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj '/CN=visitaki.com' \
    -keyout "$fixture/etc/letsencrypt/live/visitaki.com/privkey.pem" \
    -out "$fixture/etc/letsencrypt/live/visitaki.com/fullchain.pem" >/dev/null 2>&1
python3 - "$fixture" <<'PY'
from pathlib import Path
import sys
root = Path(sys.argv[1])
route = Path('sites/visitaki-preview.conf.template').read_text()
assert 'resolver_timeout 2s;' in route
assert 'http://visitaki-ci-observability-receiver:19418' in route
# Keep the real webhook resolver/alias/URI. Only the ordinary API is a stub.
route = route.replace('http://visitaki-preview-api:8080', 'http://127.0.0.1:8080')
common = Path('sites/00-common.conf.template').read_text()
api = 'server { listen 8080; location = /healthz { return 204; } }'
(root / 'nginx.conf').write_text('events {}\nhttp {\n' + common + api + route + '\n}\n')
(root / 'receiver.conf').write_text('''events {}
http { server { listen 19418;
    location = /github/events {
        return 202 "$request_method|$request_uri|$http_x_hub_signature_256|$http_x_github_delivery";
    }
    location / { return 404; }
} }
''')
PY
docker network create --internal --label "${owner_label}=${run_id}" "$network_name" >/dev/null
proxy_id=$(docker create --name "$proxy_name" --label "${owner_label}=${run_id}" \
    --network "$network_name" --add-host visitaki.com:127.0.0.1 \
    --memory 128m --cpus 0.5 --pids-limit 64 --entrypoint nginx "$nginx_image" \
    -c /tmp/nginx.conf -g 'daemon off;')
docker cp "$fixture/nginx.conf" "$proxy_id:/tmp/nginx.conf" >/dev/null
docker cp "$fixture/etc/letsencrypt" "$proxy_id:/etc/letsencrypt" >/dev/null
docker start "$proxy_id" >/dev/null
python3 - "$proxy_id" <<'PY'
import subprocess, sys, time
proxy = sys.argv[1]
def request(path, post=False):
    args = ['docker', 'exec', proxy, 'wget', '-T', '5', '-S', '-O', '-', '--no-check-certificate']
    if post:
        args += ['--post-data', '{}']
    return subprocess.run(args + ['https://visitaki.com' + path], capture_output=True, text=True, timeout=12)
for _ in range(30):
    if '204 No Content' in request('/healthz').stderr:
        break
    time.sleep(.1)
else:
    raise SystemExit('Proxy must start with no optional receiver')
missing = request('/internal-ci/github/events', True)
assert '502 Bad Gateway' in missing.stderr, missing.stderr
assert '204 No Content' in request('/healthz').stderr, 'Missing receiver must not break the API'
print('Proxy starts without CI receiver; webhook fails and API stays healthy.')
PY
proxy_started=$(docker inspect -f '{{.State.StartedAt}}' "$proxy_id")
receiver_id=$(docker create --name "$receiver_name" --label "${owner_label}=${run_id}" \
    --network "$network_name" --network-alias visitaki-ci-observability-receiver \
    --memory 64m --cpus 0.25 --pids-limit 64 --entrypoint nginx "$nginx_image" \
    -c /tmp/receiver.conf -g 'daemon off;')
docker cp "$fixture/receiver.conf" "$receiver_id:/tmp/receiver.conf" >/dev/null
docker start "$receiver_id" >/dev/null
python3 - "$proxy_id" <<'PY'
import subprocess, sys, time
proxy = sys.argv[1]
deadline = time.monotonic() + 60  # Includes the production resolver's 30s cache.
while time.monotonic() < deadline:
    reply = subprocess.run([
        'docker', 'exec', proxy, 'wget', '-T', '5', '-S', '-O', '-', '--no-check-certificate',
        '--header', 'X-Hub-Signature-256: sha256=fixture',
        '--header', 'X-GitHub-Delivery: late-receiver', '--post-data', '{}',
        'https://visitaki.com/internal-ci/github/events',
    ], capture_output=True, text=True, timeout=min(12, max(.1, deadline - time.monotonic())))
    if reply.returncode == 0 and '202 Accepted' in reply.stderr:
        assert reply.stdout == 'POST|/github/events|sha256=fixture|late-receiver', reply.stdout
        break
    time.sleep(.5)
else:
    raise SystemExit('Receiver did not resolve after joining the owned network')
print('Late receiver resolves through Docker DNS without proxy reload.')
PY
[[ $(docker inspect -f '{{.State.StartedAt}}' "$proxy_id") == "$proxy_started" ]]
[[ $(docker inspect -f '{{.RestartCount}}' "$proxy_id") == 0 ]]
