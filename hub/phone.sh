#!/bin/sh
# Starts and stops the phone's side over adb. The limits of each place are in Preset.kt. Needs ADB_SERIAL, and HITL_TOKEN for the start commands;
# DJI_APPLICATION_ID if the app was built with one.
#   phone.sh read | sim | garden | field | sim_start | sim_stop | home_height METRES | unlock | stop
set -eu
send() { adb -s "$ADB_SERIAL" shell am broadcast -a io.github.yuiseki.mini4probridge.LINK -p "${DJI_APPLICATION_ID:-io.github.yuiseki.mini4probridge}" "$@" | tail -1; }
start() { send --es cmd start --es token "$HITL_TOKEN" --es preset "$1"; }
case "${1:-}" in
  read|sim|garden|field) start "$1" ;;
  home_height) send --es cmd home_height --ei metres "$2" ;;
  sim_start|sim_stop|unlock|stop) send --es cmd "$1" ;;
  *) sed -n 2,5p "$0"; exit 2 ;;
esac
