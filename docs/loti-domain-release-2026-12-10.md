# Loti public pages: production verification

The production `loti.makepad.fr` host serves only support (`/assistance`), privacy (`/confidentialite`) and the three PNG assets embedded by those pages. All other paths use HTTP 308 to the identical path/query on `https://alerteconso.com`. HTTP ACME challenges remain available for renewal.

## Deployment

- Dedicated A record to existing ingress `135.181.141.31`.
- Let's Encrypt certificate verified with TLS 1.3, hostname `loti.makepad.fr`, expiry 2027-03-10.
- Existing Certbot timer and shared-edge deploy hook retained.
- Final helper validated all live Nginx config before atomically writing only `loti-prod.conf` and reloading the proxy; other config hashes and service settings were preserved.
- The shared edge uses a read-only bind-mounted config directory. Earlier Swarm template/config mount attempts failed and automatically rolled back; the final helper works with the actual bind-mounted layout.

## Evidence

`scripts/check-loti-public-pages.py` passed all 19 live checks: both pages and images, both schemes' redirects with path/query preservation, original website branding and JSON API health. Assertions additionally require script-free Loti pages, current telemetry privacy disclosures, the true `alerteconso.com` API hostname and the existing restrictive CSP.

Browser inspection confirms Loti support/privacy branding and the homepage redirect to AlerteConso. Local receipts and screenshots are retained in `/Users/kaanyagci/Documents/loti-release-evidence/2026-12-10/domain-build6/`.

A concurrent PWA deployment exposed a previously unmerged telemetry/privacy release. The website chat restored and merged those changes, persisted the secret overlay for subsequent releases, and omitted PWA scripts on the Loti host. Final website revision: `3c8a362231993eb7ea004531e0b877a5542fe425`. Public checks passed after that deployment.

Loti iOS 1.0.2 (build 6), containing these public links and revised French listing metadata, was submitted at 2026-12-10 22:16:37 UTC. Apple reports WAITING_FOR_REVIEW. The live listing changes only after approval. See Makepad-fr/alerteconso-ios#12 for binary tests and submission records.

## Review fixes and verified deployment at 22:43 UTC

PR #126 merged as `6e44d1ffd6c89e4820a018b37a34e812c993dd81` after its required checks passed. Both merged-commit workflows also passed before deployment. Review added the shared TLS SNI/HTTP Host mismatch guard, recovery that restores and reloads the previous configuration after validation/reload failure, and a deployment lock under root-owned `/run`.

Each repaired PR head passed 105 tests. Failure-injection tests reproduced the missing rollback before the fix. An isolated real NGINX fixture reproduced Visitaki-SNI access to the Loti virtual host before the guard and rejected it afterward. The final candidate also passed validation against the full live proxy configuration.

The 22:43 UTC rollout changed only `loti-prod.conf`. The proxy remained healthy with zero restarts; all 28 neighboring configuration files and the complete service specification were unchanged. All 19 public routing/content checks passed afterward, and both Visitaki-to-Loti and Loti-to-Visitaki mismatched-host probes returned HTTP 421 using verified TLS connections.

Sanitized receipts are retained in `/Users/kaanyagci/Documents/visitaki-release-evidence/pr-sweep-20261210/` (`loti126-deployment.json`, `loti126-postdeploy-public-checks.json`, and `loti126-postdeploy-isolation.json`). The private pre-deployment configuration and service backup remain on the application host under `/root/visitaki-release-evidence/loti126-6e44d1f/`.
