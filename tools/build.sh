#!/usr/bin/env bash

# the folder that this one is in
dirpath=$(dirname "$(dirname "$(readlink -f "$0")")")

pause() {
    [ "$nopause" ] || read -r -p "Press Enter to continue..."
}

[ "$1" == "--nopause" ] && nopause=1

# Check if the virtual environment exists
if [ ! -d "$dirpath/env" ]; then
    echo
    echo "No virtual environment found! Run setup_env.sh to set it up first."
    echo
    pause
    exit 1
fi

# Check if PyInstaller is installed in the virtual environment
if [ ! -f "$dirpath/env/bin/pyinstaller" ]; then
    echo
    echo "Installing PyInstaller..."
    if ! "$dirpath/env/bin/python" -m pip install --require-hashes -r "$dirpath/requirements/dev.lock.txt"; then
        echo
        echo "Failed to install PyInstaller."
        echo
        pause
        exit 1
    fi
fi

# The application keeps its settings and login next to the executable, and a build deletes
# everything that's in there
if [ -f "$dirpath/dist/Rust Drops Miner JP/settings.json" ]; then
    echo
    echo "The application has been used from inside of the dist folder. Move its folder elsewhere first,"
    echo "because building would delete its settings and login."
    echo
    pause
    exit 1
fi

# Run PyInstaller with the specified build spec file
echo
echo "Building..."
if ! "$dirpath/env/bin/python" -m PyInstaller --noconfirm --distpath "$dirpath/dist" --workpath "$dirpath/build" "$dirpath/tools/build.spec"; then
    echo
    echo "PyInstaller build failed."
    echo
    pause
    exit 1
fi

echo
echo "Build completed successfully."
echo
pause
exit 0
