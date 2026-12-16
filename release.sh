#!/bin/bash

# Copyright 2016-2024 Nitor Creations Oy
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

USAGE="Usage: $0 [OPTIONS] [MESSAGE]

Create new release for ndt.

Arguments:
  [MESSAGE]    Optional commit message for git commit (default is the new version).

OPTIONS: All options are optional
  -h | --help                 Display these instructions.
  -d | --dryrun               Only print commands instead of executing them.
  -m | --major                Increment major version and reset minor version to 0.
       --message              Message for git version tag.
  -v | --version [VERSION]    Set the new version explicitly.
  -x | --verbose              Display commands being executed."

init_options() {
  DRYRUN=false
  INCREMENT_MAJOR=false
  while [ $# -gt 0 ]; do
    case "$1" in
      -h | --help)
        echo "$USAGE"
        exit 1
        ;;
      -d | --dryrun)
        DRYRUN=true
        ;;
      -m | --major)
        INCREMENT_MAJOR=true
        ;;
      --message)
        MESSAGE="$2"
        shift
        ;;
      -v | --version)
        NEW_VERSION="$2"
        shift
        ;;
      -x | --verbose)
        set -x
        ;;
      *)
        MESSAGE="$1"
        ;;
    esac
    shift
  done
}

init_options "$@"

# Import common functions
DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
# shellcheck source=./common.sh
source "$DIR/common.sh"

VERSION=$(grep -E '^VERSION' n_utils/__init__.py | cut -d\" -f 2)
MAJOR=${VERSION//.*/}
MINOR=${VERSION##*.}

if [ "$INCREMENT_MAJOR" = true ]; then
  echo "Incrementing major version"
  MAJOR=$(($MAJOR + 1))
  MINOR="0"
  NEW_VERSION=$MAJOR.$MINOR
elif [ -z "$NEW_VERSION" ]; then
  echo "Incrementing minor version"
  MINOR=$(($MINOR + 1))
  NEW_VERSION=$MAJOR.$MINOR
fi

echo "Current version: $VERSION"
print_green "New version:     $NEW_VERSION"

# Check these before anything is tagged or pushed
[ -n "$(command -v uv)" ] || print_error_and_exit "uv is required for creating the lock file: https://github.com/astral-sh/uv"
[ "$(gh api 'repos/{owner}/{repo}' --jq .permissions.push 2> /dev/null)" = "true" ] \
  || print_error_and_exit "GitHub CLI with write access to the repository is required for publishing the lock file. Log in with: gh auth login"

if [ -z "$MESSAGE" ]; then
  print_yellow "No message given, using new version"
  MESSAGE="$NEW_VERSION"
fi

print_magenta "Updating command list..."
./update-commandlist.sh
"${SED_COMMAND[@]}" "s/$VERSION/$NEW_VERSION/g" pyproject.toml
"${SED_COMMAND[@]}" "s/## Released version.*/## Released version $NEW_VERSION/g" README.md
"${SED_COMMAND[@]}" "s/^VERSION.*=.*/VERSION\ =\ \"$NEW_VERSION\"/" n_utils/__init__.py

print_magenta "Version tagging release..."
run_command git commit -m "$MESSAGE" pyproject.toml README.md docs/commands.md n_utils/__init__.py
run_command git tag "$NEW_VERSION" -m "$MESSAGE"
run_command git push
run_command git push origin "$NEW_VERSION"

print_magenta "Building package..."
rm -rf dist/*
check_and_set_python
# Prefer the project venv: system twine may be too old for Metadata-Version 2.4 wheels
if [ -x "$DIR/.venv/bin/python" ]; then
  PYTHON="$DIR/.venv/bin/python"
  echo "Using venv python: $PYTHON"
fi
# https://pypa-build.readthedocs.io/en/stable/
$PYTHON -m build

print_magenta "Uploading package..."
$PYTHON -m twine check dist/*
# Not in dist/ since everything there is uploaded to PyPI
LOCK_FILE="$DIR/build/ndt-$NEW_VERSION.lock"
./create-lock.sh "$LOCK_FILE"
run_command $PYTHON -m twine upload dist/*

print_magenta "Publishing lock file..."
NOTES_FILE="$DIR/build/release-notes-$NEW_VERSION.md"
{
  # Changelog section of this version
  awk -v heading="## [$NEW_VERSION]" 'index($0, "## [") == 1 { found = index($0, heading) == 1; next } found' CHANGELOG.md
  echo "### Verified install"
  echo "\`ndt-$NEW_VERSION.lock\` has the hashes of this version and all of its dependencies:"
  echo "\`\`\`"
  echo "pip install --require-hashes -r ndt-$NEW_VERSION.lock"
  echo "\`\`\`"
} > "$NOTES_FILE"
run_command gh release create "$NEW_VERSION" "$LOCK_FILE" --verify-tag --title "$NEW_VERSION" --notes-file "$NOTES_FILE"
