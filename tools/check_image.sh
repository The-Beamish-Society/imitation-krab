#!/bin/sh
# Build the image under a name of its own, so that a server running from another tag
# on this machine is never affected, and check that it starts.
set -eu
image=imitation-krab:check
version="$(make --silent --no-print-directory version)"
docker build --quiet --tag "$image" .
started="$(docker run --rm --network none --read-only --cap-drop ALL "$image" --version)"
if [ "$started" != "$version" ]; then
    echo "the image says $started, and the source says $version" >&2
    exit 1
fi
echo "The $version image starts."
