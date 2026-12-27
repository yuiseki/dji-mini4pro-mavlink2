#!/bin/sh
# Builds the app with DJI's key and makes sure that the key is in it: without one the app starts, but never finds the aircraft.
#   DJI_APP_KEY=... [DJI_APPLICATION_ID=...] build.sh [more gradle tasks]     prints the path of the APK
# The key is made at developer.dji.com for one application id, and works with no other.
set -eu
: "${DJI_APP_KEY:?the app key of developer.dji.com}"
cd "$(dirname "$0")"
export ORG_GRADLE_PROJECT_DJI_APP_KEY=$DJI_APP_KEY
[ -z "${DJI_APPLICATION_ID:-}" ] || export ORG_GRADLE_PROJECT_DJI_APPLICATION_ID=$DJI_APPLICATION_ID
./gradlew --no-daemon -q "$@" :app:assembleDebug >&2
apk=$PWD/app/build/outputs/apk/debug/app-debug.apk
aapt=$(ls "${ANDROID_HOME:-$HOME/Android/Sdk}"/build-tools/*/aapt2 | tail -1)
"$aapt" dump xmltree --file AndroidManifest.xml "$apk" | grep -qF "\"$DJI_APP_KEY\"" || { echo "the key is not in the APK" >&2; exit 1; }
echo "$apk"
