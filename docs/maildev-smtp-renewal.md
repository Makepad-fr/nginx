# MailDev SMTP certificate recovery

The web hostname is `maildev.makepad.fr`. SMTP still verifies
`maildev-brio-staging.makepad.fr`; preserve its dedicated HTTP ACME route.
Do not change SMTP clients or redirect ACME requests through the web login.

1. Confirm the old hostname's A/AAAA records still reach the app host and a
   synthetic challenge in the active Certbot webroot is readable over HTTP on
   both address families. In the recovered deployment, the host webroot is
   `/srv/visitaki-recovery/acme`, mounted at `/var/lib/letsencrypt` in Nginx.
   Remove the fixture after use.
2. Apply only the MailDev template change to the existing shared service. Hold
   `scripts/brio_release_guard.py` throughout the operation, validate the entire
   rendered configuration with the existing pinned image, and preserve the
   current host-header guards, image, networks, mounts and other configurations.
   Verify the service converges and neighboring HTTPS routes retain their status.
3. Identify the active Certbot lineage from the mounted certificate, checking
   its fingerprint and SANs against the SMTP listener. The recovered lineage is
   `maildev-recovery-20261206` and covers both MailDev hostnames; the former
   `maildev-brio-staging.makepad.fr` lineage is absent. Run
   `certbot renew --cert-name maildev-recovery-20261206 --dry-run` after verifying
   that binding. Renew only that lineage when due. Do not retry unrelated failed
   lineages or disable default-host rejection.
4. MailDev uses its own certificate copy. Follow the MailDev repository's
   fingerprint-approval and atomic TLS-publication procedure for the actual
   running service. The recovered deployment uses Swarm and TLS bind mounts;
   never invoke a legacy Compose recreation against it. Then verify the
   presented SMTP certificate, container health, authenticated capture and
   retention heartbeat. A successful Certbot issuance alone is insufficient.
5. Check Grafana for service, restart and retention recovery. Keep Slack
   notification delivery disabled; retention itself must remain enabled.

In the December 2026 incident, requests for the SMTP identity reached the
unknown-host handler (HTTP 421) after the UI hostname migration. Its certificate
expired December 4. A separate pinned MailDev runtime bug allowed rejected TLS
handshakes to terminate the server; repairing the route and containing that
client error are separate fixes.
