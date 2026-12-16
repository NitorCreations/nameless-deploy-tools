#!/bin/bash

# Copyright 2026 Nitor Creations Oy
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

set -eo pipefail

USAGE="Usage: $0 OUTPUT

Create a lock file with hashes for the ndt package in dist/ and all of its dependencies.
Install it with: pip install --require-hashes -r OUTPUT

Package metadata can't contain hashes, so the lock is published separately with each release."

if [ $# -ne 1 ] || [ "$1" = "-h" ] || [ "$1" = "--help" ]; then
  echo "$USAGE"
  exit 1
fi
OUTPUT="$1"

DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
# shellcheck source=./common.sh
source "$DIR/common.sh"

VERSION=$(grep -E '^VERSION' "$DIR/n_utils/__init__.py" | cut -d\" -f 2)
PACKAGES=("$DIR/dist/nameless_deploy_tools-$VERSION-py3-none-any.whl" "$DIR/dist/nameless_deploy_tools-$VERSION.tar.gz")
for PACKAGE in "${PACKAGES[@]}"; do
  [ -r "$PACKAGE" ] || print_error_and_exit "$PACKAGE not found. Build the package first."
done

TMP_DIR=$(mktemp -d)
trap 'rm -rf "$TMP_DIR"' EXIT

# Versions are already pinned in requirements.txt, this only adds the hashes
uv pip compile --quiet --universal --python-version 3.11 --generate-hashes --no-annotate --no-header \
  --output-file="$TMP_DIR/dependencies.txt" "$DIR/requirements.txt"

{
  echo "# nameless-deploy-tools $VERSION and all of its dependencies with hashes"
  echo "# pip install --require-hashes -r $(basename "$OUTPUT")"
  echo "nameless-deploy-tools==$VERSION \\"
  echo "    --hash=sha256:$(sha256sum "${PACKAGES[0]}" | cut -d' ' -f1) \\"
  echo "    --hash=sha256:$(sha256sum "${PACKAGES[1]}" | cut -d' ' -f1)"
  cat "$TMP_DIR/dependencies.txt"
} > "$TMP_DIR/lock"

# Make sure that the lock is complete and installable before it is published
uv venv --quiet "$TMP_DIR/venv"
uv pip install --quiet --python "$TMP_DIR/venv/bin/python" --require-hashes --find-links "$DIR/dist" -r "$TMP_DIR/lock"
INSTALLED=$("$TMP_DIR/venv/bin/python" -c "import n_utils; print(n_utils.VERSION)")
[ "$INSTALLED" = "$VERSION" ] || print_error_and_exit "Lock installed version $INSTALLED instead of $VERSION"

mkdir -p "$(dirname "$OUTPUT")"
cp "$TMP_DIR/lock" "$OUTPUT"
echo "Created $OUTPUT"
