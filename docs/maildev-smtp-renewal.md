# MailDev SMTP certificate recovery

The web hostname is `maildev.makepad.fr`. SMTP still verifies
`maildev-brio-staging.makepad.fr`; preserve its dedicated HTTP ACME route.
Do not change SMTP clients or redirect ACME requests through the web login.

1. Confirm the old hostname's A/AAAA records still reach the app host and a
   synthetic challenge in `/var/lib/letsencrypt/.well-known/acme-challenge/`
   is readable over HTTP on both address families. Remove the fixture after use.
2. Apply only the MailDev template change to the existing shared service. Hold
   `scripts/brio_release_guard.py` throughout the operation, validate the entire
   rendered configuration with the existing pinned image, and preserve the
   current host-header guards, image, networks, mounts and other configurations.
   Verify the service converges and neighboring HTTPS routes retain their status.
3. Run `certbot renew --cert-name maildev-brio-staging.makepad.fr --dry-run`.
   After success, renew that exact lineage. Do not retry other failed lineages
   or disable the default-host rejection as part of this recovery.
4. MailDev uses its own certificate copy. Follow the MailDev repository's
   fingerprint-approval and atomic TLS-publication procedure, then verify the
   presented SMTP certificate, container health, authenticated capture and
   retention heartbeat. A successful Certbot issuance alone is insufficient.
5. Check Grafana for service, restart and retention recovery. Keep Slack
   notification delivery disabled; retention itself must remain enabled.

In the December 2026 incident, requests for the SMTP identity reached the
unknown-host handler (HTTP 421) after the UI hostname migration. Its certificate
expired December 4. A separate pinned MailDev runtime bug allowed rejected TLS
handshakes to terminate the server; repairing the route and containing that
client error are separate fixes.
