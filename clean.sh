#!/bin/sh
# Frees the disk space used by this project's Docker images.
# Covers both the Workers build and the prototype in lambda/. Keeps your source, results and built files.
# Does not touch AWS resources.
set -eu

if ! docker info >/dev/null 2>&1; then
    echo "Docker is not running. Start it first: colima start" >&2
    exit 1
fi

# coldstart-blood is the image from the first feasibility test.
# The two Amazon Linux images are removed by tag; Docker keeps any that a container still uses.
for image in \
    coldstart-blood-build \
    coldstart-wasm-build \
    coldstart-rust-build:on \
    coldstart-rust-build:off \
    coldstart-rust-build:blood-awslc \
    coldstart-blood \
    public.ecr.aws/amazonlinux/amazonlinux:2023 \
    public.ecr.aws/lambda/provided:al2023
do
    if docker image inspect "$image" >/dev/null 2>&1; then
        docker rmi "$image" >/dev/null && echo "removed $image" || echo "kept $image (in use)"
    fi
done

# Deleting images does not shrink Colima's disk until it is trimmed.
if command -v colima >/dev/null 2>&1 && colima status >/dev/null 2>&1; then
    colima ssh -- sudo fstrim -a && echo "returned free space to macOS"
fi
