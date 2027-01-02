#!/bin/sh
# In the place of the starter's own `docker`: before it removes anything, what there is goes into /seen.
docker=/opt/swarm/docker
if [ "$1" = ps ] && [ ! -e /seen/images ]; then
  { "$docker" ps --all --quiet; "$docker" volume ls --quiet; "$docker" network ls --format '{{.Name}}' | sort; } > /seen/others
  "$docker" image ls --format '{{.Repository}}' > /seen/images
fi
exec "$docker" "$@"
