#!/bin/sh
# Builds lambda/dist/rust-jitter-{on,off}/ and lambda/dist/rust-blood-awslc/. Needs Docker.
set -eu
cd "$(dirname "$0")"
for jitter in on off; do
    docker build --build-arg "JITTER=$jitter" -t "coldstart-rust-build:$jitter" rust
    id=$(docker create "coldstart-rust-build:$jitter" true)
    mkdir -p "dist/rust-jitter-$jitter"
    docker cp "$id:/out/bootstrap" "dist/rust-jitter-$jitter/bootstrap"
    docker rm "$id" >/dev/null
done
docker build -f rust/Dockerfile.blood-awslc -t coldstart-rust-build:blood-awslc rust
id=$(docker create coldstart-rust-build:blood-awslc true)
mkdir -p dist/rust-blood-awslc
docker cp "$id:/out/bootstrap" dist/rust-blood-awslc/bootstrap
docker rm "$id" >/dev/null
