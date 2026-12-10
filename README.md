# Makepad Nginx

Shared Nginx reverse-proxy deployment for Makepad-fr applications. Application
repositories attach their services to the shared external overlay networks;
they do not deploy a second proxy.

## Consent Lens deployment

`consent.makepad.fr` uses `sites/consent-lens-prod.conf.template`, forwarding to `consent-lens-web:3000` on the encrypted, attachable overlay `makepad_consent_lens_prod_app` (`10.0.41.0/24`). `MAKEPAD_PROXY_CONSENT_LENS_APP_NETWORK` can override the shared network name in production Compose and must match the application deployment. The edge overwrites `X-Real-IP`; only this app-specific subnet is trusted by Consent Lens. Request limits, privacy-preserving logs, and unbuffered scan progress are configured in the route.

On the existing VM, use the additive deployment script so unrelated manually installed routes remain intact:

```bash
python3 scripts/deploy-consent-ingress.py --bootstrap --check
python3 scripts/deploy-consent-ingress.py --bootstrap
# Issue TLS with the existing Certbot account and /var/lib/letsencrypt webroot.
python3 scripts/deploy-consent-ingress.py --check
python3 scripts/deploy-consent-ingress.py
```

The script validates a complete candidate copied from the live proxy and preserves all unrelated configs, networks, environment, image, and mounts. TLS files live under `/etc/letsencrypt/live/consent.makepad.fr/`. The existing system Certbot renewal timer reloads the shared proxy.

`scripts/renew-betacrew-cert.sh` preserves the existing Betacrew Certbot directories and renewal schedule, but its deploy hook now validates and reloads the active proxy with `scripts/reload-shared-ingress.sh`. Certificate renewal must not redeploy a stale full proxy stack and remove newer application routes.

## Repository layout

- `compose.yml`: shared Nginx service and virtual-host configuration mounts.
- `envs/production/compose.yml`: production Swarm overrides and external
  network bindings.
- `envs/production/.env.proxy`: public hostnames, upstream aliases, and TLS
  paths.
- `sites/brio-staging.conf.template`: Brio application ingress.
- `sites/maildev-brio-staging.conf.template`: maintainer-only MailDev ingress.
- `sites/00-common.conf.template`: common limits and privacy-safe log formats.

The common configuration rejects unknown HTTP Host values with 421 and rejects
unknown TLS names during the handshake. This prevents the first tenant virtual
host from answering requests addressed to another name. The focused Docker
regression is `python3 -m unittest ./tests/test_unknown_host_ingress.py`.

## Brio staging ingress

The shared proxy joins two encrypted overlays for Brio. It validates them but
does not create or relabel them:

- `makepad_brio_staging_app`, owned by the Brio deployment, for the web service.
- `makepad_brio_staging_maildev_web`, owned by the MailDev deployment, for
  MailDev and its GitHub OAuth gate.

The Brio application route forwards to `http://brio-staging-app:8080`. The
MailDev route forwards to `http://maildev-brio-staging:1080` only after an
`auth_request` to `http://maildev-brio-staging-auth:4180`. MailDev relay paths
are denied explicitly even for authenticated maintainers.

Brio ingress removes client-IP forwarding headers, omits URLs, query strings,
IP addresses, referrers, user agents, and request bodies from access logs, and
uses private/no-store caching for MailDev. Both hosts receive HSTS,
clickjacking, MIME-sniffing, referrer, and no-index controls.

The deployment preflight validates both Brio certificates, renders every
existing virtual host, and runs `nginx -t` before changing the live service. It
then waits for Swarm convergence, probes Brio `/livez` for HTTP 204, and checks
that unauthenticated MailDev access redirects to OAuth. A failed release invokes
Swarm rollback and verifies that the exact prior service specification is
healthy again.

## Other application networks

The proxy continues to join the production, canary, Alerte Conso, au petit
coin, Vif, Makepad landing, Evidella, OpenPanel, and Runtrace networks defined
by their `MAKEPAD_PROXY_*_APP_NETWORK` environment values. Brio changes must
not alter those network names or virtual-host behavior.

## Node placement

The proxy service is pinned to nodes carrying:

```sh
docker node update --label-add infra.makepad.proxy=true <proxy-node>
```

## GitHub Actions

CI and deployment use only the existing Makepad self-hosted Linux runner:

```yaml
[self-hosted, Linux, X64, makepad]
```

No repository-specific runner, runner group, JIT runner, custom Checks App, or
launcher App is required. Pull-request CI uses the native `pull_request` event,
rejects forks and drafts before runner allocation, receives no secrets, checks
out the exact event SHA, runs pinned Actionlint and ShellCheck versions, and
exercises both Runtrace and Brio policies in containers.

Deployment is a protected manual workflow. It refuses to run from anything
except `refs/heads/main`, checks out the exact dispatch SHA, and uses the
`production` GitHub environment. Required human review and successful CI are
enforced before changes reach `main`; the deployment workflow does not create a
second release authority.

## Deployment values

The `production` environment requires these secrets:

- `DEPLOY_SSH_PRIVATE_KEY`
- `DEPLOY_SSH_KNOWN_HOSTS`
- `MAKEPAD_PROXY_PROD_APP_NETWORK`
- `MAKEPAD_PROXY_CANARY_APP_NETWORK`
- `MAKEPAD_PROXY_ALERTECONSO_APP_NETWORK`
- `MAKEPAD_PROXY_LE_PETIT_COIN_APP_NETWORK`
- `MAKEPAD_PROXY_VIF_APP_NETWORK`
- `MAKEPAD_PROXY_MAKEPAD_LANDING_APP_NETWORK`
- `MAKEPAD_PROXY_EVIDELLA_APP_NETWORK`
- `MAKEPAD_PROXY_OPENPANEL_APP_NETWORK`
- `MAKEPAD_PROXY_RUNTRACE_APP_NETWORK`
- `MAKEPAD_PROXY_BRIO_STAGING_APP_NETWORK`, exactly
  `makepad_brio_staging_app`
- `MAKEPAD_PROXY_MAILDEV_BRIO_STAGING_WEB_NETWORK`, exactly
  `makepad_brio_staging_maildev_web`

These non-secret deployment coordinates are protected environment variables:

- `NGINX_DEPLOY_HOST`
- `NGINX_DEPLOY_PORT`
- `NGINX_DEPLOY_USER`
- `NGINX_DEPLOY_REMOTE_DIR`
- `NGINX_DEPLOY_STACK_NAME`

The workflow rejects root SSH, uses a pinned known-hosts file, disables ambient
SSH configuration and agents, and keeps SSH material and deployment bundles in
run-scoped temporary directories that are removed in an `always()` step.

Canonical long-lived credentials remain in the existing Proton Pass records
and are mirrored only to the protected GitHub environment. Repository code does
not create, rotate, delete, or move credentials.

Install the Brio release-evidence observer on the proxy host from a protected
`main` checkout before collecting a release package:

```sh
sudo scripts/install-brio-control-receipt.sh
```

The installer atomically publishes the fixed helper at
`/usr/local/libexec/makepad/brio-nginx-control-receipt` as root-owned mode
`0755`. The helper emits canonical `makepad.brio.runtime-controls.v1` JSON. It
reads only the active Swarm service/task, Brio network metadata, and rendered
Nginx configuration; it runs `nginx -t`, makes body-free HTTPS header requests,
and performs verified loopback TLS handshakes with each production SNI name.
It fails closed unless the only public service ports are TCP 80/443, the exact
Brio and MailDev route-policy digests/upstreams are active, both certificate
chains and exact SAN sets are valid with at least seven days remaining, and
the live responses carry the reviewed security and private/no-store headers.
The receipt contains public certificate digests/expiry only. The helper never
opens or emits private-key material, response bodies, cookies, query strings,
client addresses, or upstream payloads; its `nginx -t` subprocess performs the
same certificate/key readability check as deployment. It performs no reload,
rollout, or provider mutation.

### Credential and variable inventory

The exact Proton-to-GitHub map is recorded in
`deploy/credential-inventory.json`. Run the names-only audit with
`./scripts/sync-github-credentials.sh --check --scope production`. The bounded
write mode requires an exact clean protected `main` checkout plus
`--sync --scope production --confirm Makepad-fr/nginx:production`; it must be
run only after explicit operator approval. It streams values through anonymous
pipes and never manages runners, Apps, OAuth resources, or provider policy.
See `docs/credential-sync.md` for the field map and recovery behavior.

## TLS

Certificates must exist on the proxy host under `/etc/letsencrypt`. Brio
requires:

- `/etc/letsencrypt/live/brio-staging.makepad.fr/fullchain.pem`
- `/etc/letsencrypt/live/brio-staging.makepad.fr/privkey.pem`
- `/etc/letsencrypt/live/maildev.makepad.fr/fullchain.pem`
- `/etc/letsencrypt/live/maildev.makepad.fr/privkey.pem`

DNS must point both names to the proxy host before certificate issuance. The
deployment requires each certificate to cover its hostname, chain to the host
trust store, and remain valid for at least seven days.

## Local validation

```sh
actionlint
docker run --rm --network none \
  --volume "$PWD:/workspace:ro" --workdir /workspace \
  docker.io/koalaman/shellcheck:v0.11.0@sha256:61862eba1fcf09a484ebcc6feea46f1782532571a34ed51fedf90dd25f925a8d \
  --severity=warning scripts/*.sh
./scripts/test-runtrace-upload-policy.sh
./scripts/test-brio-staging-policy.sh
python3 -m unittest ./tests/test_credential_sync.py
python3 -m unittest ./tests/test_brio_nginx_control_receipt.py
```

## Add Brio staging to the existing ingress

Run `Deploy Brio staging ingress` from main to add Brio and its MailDev OAuth
routes without replacing other projects. This workflow preserves the running
image, environment, mounts, existing configuration objects and network bindings.
It validates the complete candidate configuration beside the current service,
then updates only Brio configuration objects and its two network attachments.
A failed update restores the previous service specification. The same helper
supports `--check` for host-side syntax validation without deployment.

The additive Brio ingress deployment also applies the `nginx -t` health check declared in `compose.yml` to older shared services. It verifies healthy convergence and retains the existing rollback behavior.

### Sentry error monitoring

`sentry.makepad.fr` uses the encrypted attachable `makepad_sentry_prod_app` overlay (`10.0.42.0/24`), configurable through `MAKEPAD_PROXY_SENTRY_APP_NETWORK`. The upstream `makepad-sentry-ingress:80` is the upstream Sentry distribution's internal router on the app VM. Shared Nginx owns public TLS using `/etc/letsencrypt/live/sentry.makepad.fr/`; the existing Certbot renewal hook reloads this proxy. Sentry's own registration is disabled and its dashboard requires sign-in.

Use `python3 scripts/deploy-sentry-ingress.py --check` followed by the same command without `--check` for an additive runtime update preserving all other routes, mounts, environment, image and networks. `--bootstrap` serves only HTTP ACME while provisioning the certificate. Both monitoring deployers acquire the installed shared release guard and refuse rollback over unrelated service history. Sentry logs use the existing metadata-only format, excluding URLs, query strings, cookies, and authorization. This requires the overlay to exist first. Do not deploy a stale full stack over runtime routes created by other projects.
## Airloom support website

Airloom at `airloom.makepad.fr` uses the shared proxy and its dedicated encrypted attachable overlay `makepad_airloom_prod_app`. The app's `DEPLOY_APP_NETWORK` matches `MAKEPAD_PROXY_AIRLOOM_APP_NETWORK`. It serves static content at `airloom-prod-web:8080` with no published app ports.

Provision the overlay with `docker network create --driver overlay --attachable --opt encrypted=true --label com.makepad.owner=Makepad-fr/nginx makepad_airloom_prod_app`. Deploy the reviewed Airloom container first. Run `scripts/deploy-airloom-ingress.py --bootstrap --check` then `--bootstrap` for HTTP/ACME. Issue the hostname certificate using the host's existing Certbot account and `/var/lib/letsencrypt` webroot. Run the script with `--check`, then without flags, for HTTPS. The existing Certbot timer and deploy hook renew certificates and reload the shared proxy.

The scoped helper validates all current rendered routes and verifies the stored content of reused Docker configs before replacing only Airloom's config, checks service-version drift, preserves existing networks/mounts/environment/image, and checks health after convergence. Do not redeploy a stale full stack over live application-owned additions. Verify `/support`, `/privacy`, missing-path 404, HTTP redirect, TLS hostname/chain/expiry and unrelated public routes after deployment. Retain the prior service spec and image for rollback.
## Makepad Scan

Makepad Scan uses scan.makepad.fr and sites/scan.conf.template. Add the scanner application overlay (MAKEPAD_PROXY_SCAN_APP_NETWORK=makepad_scan_app) to the existing proxy and mount only the new virtual host. Validate all existing virtual hosts before reloading; preserve current image, networks and configuration mounts.

## Pluck hostname

Pluck uses `pluck.makepad.fr` (A: `135.181.141.31`) and `sites/pluck.conf.template`. Keep `sites/scan.conf.template` mounted for legacy apps and links. Both hosts proxy to the same protected scanner API without redirects between hosts. Issue the Pluck certificate using the existing `/var/lib/letsencrypt` webroot before adding the TLS virtual host. The existing Certbot renewal hook reloads the shared proxy. Add only the new immutable configuration to the running proxy, preserving its existing image, mounts, networks, and virtual hosts; rollback removes only that configuration. Validate the full live configuration before updating the service.

For the additive Pluck activation, run `python3 scripts/deploy-pluck-ingress.py` on the app VM from this checked-out repository after certificate issuance. It saves a protected pre-update snapshot, validates the full candidate Nginx configuration using the current image and network, detects concurrent service changes, preserves existing configuration IDs and networks, and rolls back a failed update. A second activation fails closed rather than adding duplicate routes.

## Posey landing page and existing community routes

The template preserves the already-live `/api/community/` API and exact Apple association route. Real-Nginx CI tests cover route boundaries, backend rejection forwarding, and scoped upload limits.

`posey.makepad.fr` routes to `posey-prod_web:8080` on encrypted attachable overlay `makepad_posey_prod_app`. Use the additive `scripts/deploy-posey-ingress.py` helper to preserve unrelated routes. `--bootstrap` installs HTTP ACME only; `--check` validates a candidate without modifying the proxy. Issue TLS into `/etc/letsencrypt/live/posey.makepad.fr/` using the existing webroot and account, then apply the HTTPS template. Existing certificate renewal reloads the proxy. Do not deploy the entire shared proxy stack for this change.
## CartHop additive ingress

CartHop uses the encrypted `makepad_carthop_prod_app` overlay (`MAKEPAD_PROXY_CARTHOP_APP_NETWORK`, matching the app's `DEPLOY_APP_NETWORK`) and `carthop.makepad.fr`. The optional `compose.carthop.yml` overlay adds only its network/config to the base compose files. This overlay introduces no credential or workflow secret.

For the live shared ingress, `scripts/deploy-carthop-ingress.py --check` validates a candidate with every current route. `--bootstrap` installs only HTTP ACME routing; after certificate issuance, run without that flag to install HTTPS. The script verifies reused config contents, checks service-version drift, preserves all unrelated config IDs and networks, and relies on existing Swarm rollback. It never replaces the complete shared stack. Access logging is disabled on this route to avoid retaining query locations or account details. CartHop owns its backend, TLS issuance/renewal operation, and service acceptance checks.

Run `python3 scripts/test-carthop-ingress.py` before a CartHop ingress change. CI runs this suite together with the config-content checks. These non-mutating tests reject stale config IDs, missing networks and rolled-back updates. The deploy helper additionally runs `nginx -t` with all live routes before updating anything, and checks unrelated configs, mounts, environment, image and networks afterward.

### Brio private event photos

Brio's authenticated event create/edit routes allow 11 MB request bodies for a
10 MB JPEG/PNG upload plus multipart fields; other routes retain the 1 MB limit.
The application still enforces admin authorization, CSRF, decoded content and
pixel limits.

Only `/brio-staging-event-photos/brio/<64 lowercase hex characters>.jpg` is
proxied over the private network to shared MinIO at `10.80.0.2:9000`. The public
connection uses Brio's existing HTTPS certificate. Preserve the original Host
and SigV4 headers; omit browser cookies and client address headers. All other
paths under the bucket prefix return 404. The bucket remains private and Brio's
service key must permit only GetObject/PutObject/DeleteObject on its `brio/*`
prefix. Anonymous object reads must return 403 before rollout acceptance.

This is a supporting change for Brio native stack #108. Apply through the
existing additive Brio ingress helper after CI and candidate `nginx -t`, retain
the previous service/config references, and verify neighboring routes unchanged.
No global upload-limit increase, new public bucket or storage instance is added.

### Visitaki restricted preview

`envs/production/visitaki-preview.compose.yml` adds `visitaki.com`, its
`www` redirect, and `auth.visitaki.com` to the existing proxy. It is deliberately outside the default
production composition until Visitaki readiness is established. Its
`MAKEPAD_PROXY_VISITAKI_APP_NETWORK` must equal Visitaki's `DEPLOY_APP_NETWORK`.
The apex certificate must cover both apex and www names. Identity requires its own
`/etc/letsencrypt/live/auth.visitaki.com/` certificate and the dedicated
`makepad_keycloak_visitaki_proxy` overlay on the application host. Only Visitaki
realm and theme resources are public; administrative, other-realm, health and
metrics endpoints return 404. Identity access logs are disabled and client IP
headers are cleared. Preserve all existing remote configs and
network attachments when activating this overlay; record the current service
specification before updating, validate `nginx -t`, verify both HTTPS names and
neighboring routes, and roll back the service on a failed check. Do not enable
request access logs: API paths can contain voucher and device values.

The manual `Deploy Visitaki ingress` workflow uses the existing protected
`production` environment and the same deployment concurrency group as the shared
proxy release. Run `bootstrap` first: it adds only HTTP challenge handling and
503 responses for the three Visitaki hosts. Point their DNS at the application
host and issue certificates with the existing Certbot webroot and renewal hook.
Then run `identity` after the dedicated instance is healthy, and `app` after API
compatibility checks pass. Each phase validates the complete live candidate
configuration, preserves unrelated settings and networks, and records the prior
service specification for rollback. Test HTTPS externally and verify neighboring
routes before declaring delivery. The application overlay network is
`makepad_visitaki_preview_app`.

The app route also has one exact CI webhook endpoint,
`POST https://visitaki.com/internal-ci/github/events`. It forwards to
`visitaki-ci-observability-receiver:19418/github/events` on that same application
network, preserving GitHub's signature, event and delivery headers. The receiver
must verify the HMAC signature before accepting a delivery. The route accepts at
most 2 MiB, limits requests to 5/second with a burst of 30, and retains disabled
access logging. Grafana, Prometheus and OTLP have no public routes.

The receiver is optional at proxy startup: variable-based resolution uses the
existing Docker resolver only when a webhook request arrives. Before enabling
the repository webhook, deploy and verify the receiver with its exact network
alias, then apply this route through the existing `app` phase. Verify a signed
ping, rejection of an invalid signature and unchanged neighboring routes. If the
receiver is unavailable, webhook requests fail; ordinary Visitaki traffic keeps
its existing API route. Rollback disables only the new repository webhook and
restores the prior reviewed Visitaki route, preserving receiver data and all
other proxy settings.

Webhook DNS lookup has its own two-second timeout; proxy connection and read
timeouts alone do not bound DNS resolution. The isolated CI fixture starts the
proxy without the receiver, then starts the receiver under the production network
alias and verifies successful delivery without a proxy restart or reload.

The Visitaki helper sends a single Engine API update with the originally reviewed
service version, through the workflow's existing Docker SSH context. It uses the
Docker CLI's internal `system dial-stdio` transport; an unsupported transport or
an uncertain response fails without retrying. After an acknowledged update,
automatic recovery requires the exact candidate and predecessor specifications
and restores the saved full specification with another version-bound request.
An unrelated update or an ambiguous dispatch requires operator reconciliation;
the helper never invokes a blind `docker service rollback`. Full service snapshots
and recovery receipts are created exclusively with mode `0600`; existing evidence
is never overwritten.

Sanitized receipts are written to the deployment log and workflow summary;
artifact uploads are supplementary because the organization can exhaust its
artifact storage quota. Copy the successful receipt into the release record and
verify live state. A failed deployment or failed summary step still fails the job.

### Brio release coordination

Both the scoped Brio ingress deployment and the full shared-proxy deployment
reuse the already installed `/run/lock/brio-release-evidence.guard` and
`brio-release-evidence.lease` authority. They reject an active recording, a
concurrent app deployment, malformed leases and unsafe file ownership before
changing the proxy. The lock is held through verification and rollback and is
released when the process exits. A missing authority fails closed.

This replaces the undeployed second cross-host coordinator proposed in old
PRs #14–#16. No KVM/JIT runners, new GitHub Apps, root credentials, host users or
second lease authority are required. The current protected runner and credential
inventory remain unchanged. The helper itself contains no secrets.

### Vif staging routes (explicit opt-in)

`sites/vif-staging.conf.template` reserves `/walking-club` for the existing Brio
app and `/platform` for the isolated Vif platform. `/` is an empty 204 response;
unknown paths and unapproved hosts fail closed. The CNAME target
`domains.staging.vif.io` serves ACME challenges but never community content.
All HTTPS responses carry `noindex`; forwarding headers are overwritten or
removed, and the existing privacy log format excludes URLs and identities.

The staging HTTPS edge owns the cache policy: it suppresses upstream
`Cache-Control` fields and emits exactly one `Cache-Control: private, no-store`
field, including for authenticated downloads and private media. This also
overrides public cache directives from application assets. Keep the application's
own private-response headers for direct upstream access; do not remove them to
resolve duplicate edge headers. The ingress fixture verifies identical and
conflicting upstream policies. After a route update, confirm the single header
on a synthetic account export through the actual staging hostname.

The dormant `envs/production/vif-staging.compose.yml` overlay requires
`MAKEPAD_PROXY_VIF_PLATFORM_STAGING_APP_NETWORK=makepad_vif_platform_staging_edge`,
matching the application platform edge network. Store it in the protected GitHub
Environment and Proton Pass before deployment. Shared ingress owns the encrypted
attachable overlay; the platform application attaches to it. Use the existing
Brio deployment lock and a scoped, reviewed ingress update with an immutable
`vif_staging_` config after runtime, migration and TLS verification. The ordinary
shared release retains an installed Vif route and its platform network but does
not activate the dormant overlay. Production `vif.io` is unchanged.

The local Nginx integration fixture checks actual host/path dispatch, prefix
boundaries, forwarding-header redaction, CNAME denial, robots and staging
headers without exposing host ports. It is not browser or live-staging evidence.

Run `scripts/provision-vif-platform-edge.sh` on the existing app-host Swarm
manager before starting the platform; it refuses a mismatched existing network.
The platform overlay name is inventoried as the app-scoped
`MAKEPAD_PROXY_VIF_PLATFORM_STAGING_APP_NETWORK` secret in this shared repo's
protected infrastructure environment, sourced from the same Proton Pass field
as the application's `VIF_PLATFORM_EDGE_NETWORK`.

After the staging services and certificate are ready, invoke the existing scoped
installer with `--vif-staging --check`, then `--vif-staging`. This selects only the
new route and platform edge network, retaining the old Brio/MailDev routes and
all production configurations. Supply the inventoried overlay setting in the
protected operator's proxy environment file. The installer holds the Brio
release lock, validates the combined Nginx configuration with existing mounts,
verifies unchanged shared resources, and refuses to roll back an unrelated
concurrent update. The caller must bind the operator run to reviewed source and
its passing CI and retain the source/configuration identifiers in Slack evidence.

For the reviewed Brio migration, add `--legacy-cutover` to both the check and
apply commands. This replaces only the old Brio application virtual host: public
GET/HEAD links redirect to the Walking Club base path, obsolete OIDC callbacks
start fresh login without carrying codes, and signed Stripe/Tally POST bodies
continue to the corresponding prefixed webhook. Other mutations are rejected.
MailDev and production routes remain unchanged. The shared release preserves
this explicitly installed replacement; the scoped installer's rollback restores
the prior service specification if its own update fails.

## Vif public landing and community routes

The explicit staging overlay sends `/` and `/assets/vif/` to the independent
Go landing process `vif-landing-app:8080`. It removes browser cookies and
Authorization before forwarding. `/walking-club` and `/platform` retain their
existing exact-boundary upstreams and full paths; no landing-service redirect
selects a community. Unknown paths fail closed. All staging remains noindex.

First provision the inventoried landing edge with
`scripts/provision-vif-landing-edge.sh`, deploy the reviewed landing image from
Makepad-fr/brio, then use the existing locked `deploy-brio-ingress.py
--vif-staging --check` and deployment procedure. The public landing has no
community/database network. Capture the previous edge specification for rollback.
Do not activate production as part of this staging operation.

`docs/vif-production-routing.conf.example` prepares the equivalent production
host/path layout without activating it. It is not included by any compose or
deployment command. Production media requires its own reviewed route and storage
policy; never copy the staging object bucket into production.

### Preserve the landing during later shared releases

The ordinary shared release reuses the exact existing opt-in Vif route config
and its dedicated landing network. Both must be retained together: preserving
only the route leaves nginx unable to resolve the landing upstream. The renderer
regression in `tests/test_preserve_vif_landing.py` executes the workflow's actual
render step against a prior service containing that network and checks that the
config, external network and aliases survive.

Keep the landing service's deployment receipt separate from the edge receipt.
An edge rollback restores the previous edge specification; it must not roll back
community data or replace another project's routes. A landing-only rollback uses
its own service specification and leaves all community runtimes in place.

## Pocket Gremlin scoped ingress

`pocketgremlin.makepad.fr` serves the existing Makepad landing application's `/pocket-gremlin/` pages through its already-attached `makepad_landing_prod_app` overlay. The route preserves relative assets and exposes landing, privacy, and support pages. Use `python3 scripts/deploy-pocket-gremlin-ingress.py --check` on the app host for full live syntax/TLS-file validation, then run without `--check` to activate the exact reviewed checkout. The dedicated certificate must already exist. The helper preserves every unrelated service field and route, verifies stored configuration contents, checks completed convergence, and relies on Swarm's existing automatic rollback. It does not change the shared landing network or require a root shell.

CI exercises actual Nginx forwarding, route failures, and configuration integrity. Verify live TLS, all three pages, CSS and neighboring services after activation.

### BetaCrew scoped ingress and certificate renewal

`sites/betacrew-prod.conf.template` and `envs/production/.env.betacrew`
describe the existing BetaCrew host. Reconcile it with
`scripts/deploy-betacrew-overlay.sh --check`, then the same command without
`--check`. This requires the existing reviewed environment, mounted certificates,
and app overlay; it preserves all other proxy routes, mounts, environment and
networks. It does not reconstruct the shared stack from the Compose baseline.

After a successful app-scoped certificate renewal,
`scripts/renew-betacrew-cert.sh` validates and reloads the existing Nginx
configuration without replacing its service or routes. The certificate paths
remain under `/srv/makepad/nginx/betacrew-letsencrypt` and the ACME webroot under
`/srv/makepad/nginx/betacrew-acme`. The issue/renewal scripts require these
existing mounts and the already installed HTTP challenge route.

Run `python3 scripts/test-betacrew-ingress.py` and
`python3 scripts/test-betacrew-routing.py` before release. CI exercises configuration
and convergence failures, safe reload behavior, real proxy routing and redirects,
security headers, and the accepted/rejected upload boundary.

### Shared proxy image-only releases

For a reviewed image digest change, use `scripts/upgrade-shared-image.py` on
its existing application host with that exact revision's `compose.yml`.
Supply `--expected-image` with the independently verified current digest and
first run `--check`. The helper validates every live rendered route with the
candidate image and existing mounts/networks, then updates only the image
through Docker's version-checked service API. It preserves the full live
service configuration, including routes installed by scoped releases.

After the check succeeds, run without `--check`, verify the receipt and
smoke-test all affected public routes. Do not use the broad stack deployment
for an image-only release. Swarm owns health-failure rollback; if the helper
fails, inspect its update/rollback state and restore service before another
release. Never issue a second blind rollback after automatic recovery.

### Shared proxy host-guard preflight (no rollout)

`scripts/preflight_shared_host_guard.py` is a dry-run gate for the existing
single-replica edge. On the application host, pass the independently reviewed
live service version and image digest as `--expected-service-version` and
`--expected-image`. It reads all 27 attached Docker Config bodies, including
drifted and application-owned routes, and requires the reviewed 27 networks,
25 TLS config files, and 29 tenant TLS vhosts. It adds the rejecting defaults
and SNI/Host guards only in a temporary candidate, leaving the exact live Brio
common zones and tenant routes intact apart from the guard insertion. The guard
requires SNI, the request-target authority, and the literal Host authority to
agree, so an absolute-form request cannot hide a conflicting Host header. A
disposable container uses the running image, network namespace, and verified
read-only certificate/ACME mounts for `nginx -t`; candidate files stay on a
verified `/dev/shm` tmpfs and environment values stay in a memory-only file
descriptor. Raw and rendered configs must have no includes outside `location`
blocks, where an included file cannot add a TLS vhost; unexpected include
placement requires manual review. The command emits counts and hashes, never
configuration bodies or Docker diagnostics. It neither creates Docker Configs
nor updates the service. A changed inventory, failed render, or concurrent
service update invalidates the result.

Passing this preflight is **not a deployment receipt**. The actual 28-config
update, preservation of all 27 networks, rollback, and public positive/negative
Host/SNI smoke tests need a separately reviewed rollout and explicit approval.

Vif production activation uses `envs/production/vif-production.compose.yml` after
reviewed app, platform and landing readiness. It replaces only the existing Vif
production config with path routing to three dedicated overlays. Unknown paths
return 404; client-supplied forwarding headers are overwritten, and root landing
requests strip cookies and Authorization. Production has no blanket `noindex`.
Keep staging and all unrelated live service specifications unchanged during the
configuration-preserving rollout; capture the prior config and networks for rollback.

## Optional Amiary ingress

`compose.amiary.yml` stages separate production/canary routes and privacy-safe logging. It is excluded from default deployment. Its external overlays must be encrypted; DNS, TLS and healthy application upstreams must be verified before a scoped ingress release. Preserve all live routes when rendering the candidate.

Run `python3 scripts/verify-amiary-networks.py` with the two reviewed network names before rendering or deploying the Amiary overlay. It refuses plaintext, bridge, non-attachable or shared production/canary networks.
## Optional Fashion routing overlay

`compose.fashion.yml` adds BackInMySize, the Scraping administration endpoint and Vestiaire routes. It is excluded from the default deployment. Provision the exact certificate files and external application networks, render and test the complete candidate, and preserve the live ingress inventory before selecting the overlay. Existing OpenPanel, Runtrace, Visitaki and Brio routes retain their current definitions.

## Savour private recipe book

The optional `envs/production/savour.compose.yml` overlay owns
`makepad_savour_prod_app` (`MAKEPAD_PROXY_SAVOUR_APP_NETWORK`, matching Savour's
`DEPLOY_APP_NETWORK`). It is not enabled by the existing workflows; no new
workflow secret is required. The route is `https://savour.makepad.fr` →
`savour-prod-login:4180` (Keycloak session gateway) → private Savour web/API.
There is no direct API ingress or published container port.

For an already-running shared edge, use `scripts/deploy-savour-ingress.py` instead
of redeploying a partial set of Compose overlays. The script validates the entire
current Nginx configuration with the candidate route, checks service-version
consistency, adds only the Savour config/network and verifies the other configs,
networks, mounts, environment and image were preserved. `--check` only validates;
`--bootstrap` installs the ACME-only HTTP route (all other requests return 503).
The default invocation installs HTTPS and requires the certificate to exist.
All mutating invocations require deployment approval.

Activation order, on the app Swarm manager, after approval:

```sh
docker network create --driver overlay --attachable --opt encrypted=true makepad_savour_prod_app
python3 scripts/deploy-savour-ingress.py --bootstrap --check
python3 scripts/deploy-savour-ingress.py --bootstrap
# Create DNS A savour.makepad.fr -> 135.181.141.31 (no AAAA until IPv6 is verified).
sudo certbot certonly --webroot -w /var/lib/letsencrypt -d savour.makepad.fr
# Configure renewal to reload the running shared Nginx after nginx -t succeeds.
# Deploy and verify the private app/login stack using Makepad-fr/savour's runbook.
python3 scripts/deploy-savour-ingress.py --check
python3 scripts/deploy-savour-ingress.py
```

TLS files use `/etc/letsencrypt/live/savour.makepad.fr/{fullchain,privkey}.pem`,
inside the shared edge's existing read-only `/etc/letsencrypt` mount. Test renewal
with `certbot renew --cert-name savour.makepad.fr --dry-run` before calling this
ready. The TLS route enforces SNI/Host agreement, accepts 8 MB capture requests,
redacts identity/URL access logs and hides internal probes. Verify login, reject an
unauthorized account, save/edit/export a recipe, restart the app and confirm the
recipe remains, then smoke-test existing tenants. A failed Swarm update uses the
shared edge's configured automatic rollback; inspect its current state before
any manual rollback so an unrelated deployment is not undone.

Local validation: `python3 scripts/test-savour-config.py` and
`python3 scripts/test-savour-ingress.py` (isolated Docker fixture, no live changes).

After approval, install the Savour-specific renewal hook from the reviewed checkout:

```sh
sudo install -m 0755 scripts/reload-savour-certificate.sh /etc/letsencrypt/renewal-hooks/deploy/50-savour-nginx
sudo certbot renew --cert-name savour.makepad.fr --dry-run --run-deploy-hooks
```

The hook ignores other domains, refuses zero/multiple shared Nginx tasks, and
runs `nginx -t` before reloading. A failed hook exits nonzero; route its failure
through the host's existing renewal alerting. It never restarts the shared service.
Verify with `python3 scripts/test-savour-certificate-hook.py`.

The Savour deployment helper must run on the ingress host using its local Docker socket. It submits the preserved service specification against the exact validated Swarm version; concurrent updates are rejected, and an ambiguous response is never retried automatically.

The MailDev web UI uses `maildev.makepad.fr`; SMTP keeps the certificate
identity `maildev-brio-staging.makepad.fr`. The latter has an HTTP-only ACME
route in `sites/maildev-brio-staging.conf.template` so renewal continues after
the web-domain migration. Other paths on that legacy HTTP hostname return 404.

## Loti iOS public links

`loti.makepad.fr` serves only `/assistance`, `/confidentialite` and their three PNG assets from the existing recall service on the already-attached `makepad_alerteconso_prod_app` overlay. The dedicated host changes the AlerteConso label to Loti only in those HTML pages. Every other HTTPS path, including `/`, `/recalls`, APIs and unknown paths, returns 308 to `https://alerteconso.com$request_uri`, preserving path and query. The original site and factual API-host disclosures stay unchanged. No new application, credential or network is introduced.

Run the helper as root on the proxy host; its deployment lock lives in root-owned `/run`. Use `scripts/deploy-loti-ingress.py --bootstrap --check` then `--bootstrap` to expose HTTP ACME. Issue the dedicated certificate using the existing Certbot account/webroot and renewal hook. Run the helper with `--check` before applying HTTPS. It validates the full live configuration, atomically writes only `loti-prod.conf` into the existing host bind mount and reloads Nginx. It preserves all other config hashes and the entire service specification. The active proxy uses a read-only bind directory; template/config mounts must not be added through Swarm. Rollback restores/removes only the Loti file and reloads Nginx; do not redeploy the shared stack. Verify public DNS, certificate hostname, support/privacy and embedded images, redirect paths/queries and neighboring routes after deployment.
