#!/bin/sh
# Builds lambda/dist/blood/bootstrap. Needs Docker with BuildKit (or the classic builder plus `docker cp`).
set -eu
cd "$(dirname "$0")"
docker build -t coldstart-blood-build --target build blood
id=$(docker create coldstart-blood-build)
trap 'docker rm "$id" >/dev/null' EXIT
mkdir -p dist/blood
docker cp "$id:/out/bootstrap" dist/blood/bootstrap
