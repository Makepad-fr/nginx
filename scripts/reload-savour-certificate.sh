#!/bin/sh
# Certbot deploy hook: only act when this certificate was actually renewed.
set -eu
case " ${RENEWED_DOMAINS:-} " in
  *' savour.makepad.fr '*) ;;
  *) exit 0 ;;
esac
containers=$(docker ps -q --filter label=com.docker.swarm.service.name=makepad-edge_nginx)
# IDs have no whitespace; intentionally split to validate exactly one task.
set -- $containers
if [ "$#" -ne 1 ]; then
  echo 'Expected exactly one running shared Nginx task; certificate reload aborted' >&2
  exit 1
fi
docker exec "$1" nginx -t
docker exec "$1" nginx -s reload
