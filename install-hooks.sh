#!/bin/sh
# Install git hooks (pylint 10/10 pre-push gate) into .git/hooks.
# Run once after cloning. Requires python + pylint in PATH (or uv).
set -eu

cd "$(dirname "$0")"

if [ ! -f "hooks/pre-push" ]; then
    echo "[ERROR] hooks/pre-push not found" >&2
    exit 1
fi

mkdir -p .git/hooks
cp hooks/pre-push .git/hooks/pre-push
chmod +x .git/hooks/pre-push
echo "Installed: .git/hooks/pre-push"
echo "pylint 10.00/10 required before every git push."
