#!/bin/sh
# Build the image under a name of its own, so that a server running from another tag
# on this machine is never affected. Then start its server and ask for its health.
set -eu
image=imitation-krab:check
version="$(make --silent --no-print-directory version)"
docker build --quiet --tag "$image" .
said="$(docker run --rm --network none --read-only --cap-drop ALL "$image" --version)"
if [ "$said" != "$version" ]; then
    echo "the image says $said, and the source says $version" >&2
    exit 1
fi

# As in a real installation: initialize, then start. There is no network and no published
# port, and the storage is made for this run and removed after it.
storage="krab-check-$$"
cleanup() {
    docker rm --force "$storage" > /dev/null 2>&1 || true
    docker volume rm --force "$storage-data" "$storage-secrets" > /dev/null
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
run() {
    docker run --name "$storage" --network none --read-only --cap-drop ALL \
        --volume "$storage-data:/var/lib/imitation-krab/data" \
        --volume "$storage-secrets:/var/lib/imitation-krab/secrets" "$@"
}
docker volume create "$storage-data" > /dev/null
docker volume create "$storage-secrets" > /dev/null
run --rm "$image" init > /dev/null
run --detach "$image" > /dev/null
tries=0
until docker exec "$storage" python -c "
import json, urllib.request
answer = urllib.request.urlopen('http://127.0.0.1:8765/v1/health', timeout=2)
raise SystemExit(json.load(answer) != {'status': 'ok'})" 2> /dev/null; do
    tries=$((tries + 1))
    if [ "$tries" -ge 20 ]; then
        echo "the server in the image never answered:" >&2
        docker logs "$storage" >&2
        exit 1
    fi
    sleep 1
done
echo "The $version image starts and answers."
