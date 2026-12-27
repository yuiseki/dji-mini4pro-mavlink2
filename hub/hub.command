#!/bin/sh
# Opens in Terminal on a Mac. The hub has to run there: macOS lets a program that was left behind
# by an ssh session reach the internet, but not the phone on the local network.
cd "$(dirname "$0")" || exit 1
HITL_TOKEN=$(cat ~/.config/dji/link_token); export HITL_TOKEN
exec "${PYTHON:-python3}" -u hub.py $(cat ~/.config/dji/phone_address) --record ../recordings
