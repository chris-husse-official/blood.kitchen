#!/bin/sh
# The only process of a container that owns a network: it sets the rules in $RULES, says so, and stays.
# The container of the agent or the gate only starts once /run/ready is there.
set -eu
printf '%s' "$RULES" | nft -f -
touch /run/ready
exec sleep infinity
