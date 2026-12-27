#!/bin/sh
# Closes the dashboard window opened by this script before, then opens a new one. Not full screen. For a Mac.
[ "$(uname)" = Darwin ] || { echo "run this on the Mac" >&2; exit 1; }
profile=/tmp/dash-profile
# By the start of the command line, so that a shell that only mentions the profile is not taken for Chrome.
pid=$(ps -axo pid=,command= | awk -v c="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome --user-data-dir=$profile" \
  '{ p = $1; sub(/^ *[0-9]+ /, ""); if (index($0, c) == 1) { print p; exit } }')
if [ -n "$pid" ]; then
  kill "$pid"
  n=0; while kill -0 "$pid" 2>/dev/null && [ $n -lt 50 ]; do sleep 0.1; n=$((n + 1)); done
fi
exec open -na "Google Chrome" --args --user-data-dir="$profile" --no-first-run --no-default-browser-check \
  --hide-crash-restore-bubble --window-size=1500,872 --app="http://127.0.0.1:${1:-8088}/"
