#!/bin/sh
# Installs Wrangler and the test app's libraries, then builds setup.wasm for the two Rust Workers.
# Docker is needed only for the Rust Workers.
set -eu
cd "$(dirname "$0")"
npm ci --silent
if ! docker info >/dev/null 2>&1; then
    echo "Docker is not running, so the rust-eager and rust-lazy Workers were not built." >&2
    echo "The other variants work without it. To build them: start Docker (colima start) and rerun." >&2
    exit 0
fi
docker build -t coldstart-wasm-build .
id=$(docker create coldstart-wasm-build true)
docker cp "$id:/src/target/wasm32-unknown-unknown/release/setup.wasm" rust-eager/setup.wasm
docker rm "$id" >/dev/null
cp rust-eager/setup.wasm rust-lazy/setup.wasm
