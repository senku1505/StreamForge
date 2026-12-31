#!/usr/bin/env bash
# Put only the worker's files into a folder, laid out as the Hugging Face Space needs.
set -euo pipefail
cd "$(dirname "$0")/.."
out=${1:?usage: deploy/build-space.sh <folder>}
rm -rf "$out" && mkdir -p "$out"
git archive HEAD manage.py streamforge videos requirements.txt requirements-worker.txt \
    ':!videos/tests' ':!videos/static' ':!videos/templates' | tar -x -C "$out"
git show HEAD:Dockerfile.worker > "$out/Dockerfile"
git show HEAD:deploy/space-README.md > "$out/README.md"
