#!/usr/bin/env bash

dirpath=$(dirname "$(readlink -f "$0")")

pause() {
    [ "$nopause" ] || read -r -p "Press Enter to continue..."
}

[ "$1" == "--nopause" ] && nopause=1

# Check if git is installed
if ! command -v git &> /dev/null; then
    echo
    echo "No git executable found in PATH!"
    echo
    pause
    exit 1
fi

# Check if Python is new enough, and has everything that's needed for showing a window
if ! python3 -c "import sys; sys.exit(sys.version_info < (3, 11))" 2> /dev/null; then
    echo
    echo "Python 3.11 or higher is required!"
    echo
    pause
    exit 1
elif ! python3 -c "import tkinter, venv, ensurepip" 2> /dev/null; then
    echo
    echo "Some parts of Python are missing! On Ubuntu and Debian, this installs them:"
    echo "sudo apt install python3-tk python3-venv"
    echo
    pause
    exit 1
fi

# Create the virtual environment if it doesn't exist
if [ ! -d "$dirpath/env" ]; then
    echo
    echo "Creating the env folder..."
    if ! python3 -m venv "$dirpath/env"; then
        echo
        echo "Failed to create virtual environment!"
        echo
        pause
        exit 1
    fi
fi

# Install the requirements. The hash of everything is checked. Without --no-build-isolation,
# pip also downloads the newest setuptools for building, and doesn't check that one.
echo
echo "Installing requirements..."
python="$dirpath/env/bin/python"
if ! "$python" -m pip install --require-hashes -r "$dirpath/requirements/setup.lock.txt" ||
    ! "$python" -m pip install --require-hashes --no-build-isolation -r "$dirpath/requirements/app.lock.txt"; then
    echo
    echo "Failed to install requirements."
    echo
    pause
    exit 1
fi

echo
echo "Environment setup completed successfully."
echo
pause
exit 0
