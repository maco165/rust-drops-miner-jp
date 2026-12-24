#!/usr/bin/env bash

# the folder that this one is in
dirpath=$(dirname "$(dirname "$(readlink -f "$0")")")
cd "$dirpath" || exit 1

# Check for uncommitted changes first, as the build takes a while
# Always start from a fresh build, so that the licenses match what's inside the executable
env/bin/python tools/pack.py --check && tools/build.sh --nopause && env/bin/python tools/pack.py
status=$?
[ "$1" == "--nopause" ] || read -r -p "Press Enter to continue..."
exit $status
