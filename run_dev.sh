#!/usr/bin/env bash

dirpath=$(dirname "$(readlink -f "$0")")
# Without -E, tkinter runs the .Tk.py file from the home folder, if there's one
exec "$dirpath/env/bin/python" -E "$dirpath/main.py" "$@"
