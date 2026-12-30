# The app

[日本語](README.ja.md)

Runs on the phone that is plugged into the RC-N2. It sends the live picture and the telemetry to a computer and, when a person allows it, flies what the computer asks for, within limits.

**State:** the code has flown a Mini 4 Pro (take-off, hover, landing, and missions) and its simulator (missions, return) inside DJI's sample app. This app on its own has flown missions in the simulator of a real Mini 4 Pro (2026-12-30): the pause button and a stick stopped them within about 0.1 s, going on was refused until the phone was unlocked, and worked after that. **It has not flown for real yet.** Tried with a Pixel 7, Android 17, MSDK 5.20.1 and RC-N2 only.

![The app's screen on the phone: propellers turning, taking off by itself, the computer flying, a mission at 24 m, landing by itself, each with height, batteries, signal and the live picture](../docs/app.gif)

What the safety pilot sees. The app's screen, replayed with the values and pictures recorded in two real flights on 2026-12-30, with cuts between the scenes. The strength of the Wi-Fi was not recorded.

## What the screen says about links and heat

| | |
|---|---|
| BATTERY, AIRCRAFT TEMP | of the aircraft's battery. The aircraft overheats elsewhere: its own warning (`0x17010023`) is what counts, and is shown as AIRCRAFT TOO HOT |
| SIGNAL, AIRCRAFT | DJI's own quality of the radio, the worse of both directions |
| SIGNAL, WI-FI | strength at the phone. On one day a hotspot broke off at -64 to -73 dBm and held at -52 |
| SIGNAL, COMPUTER | how much later the computer's pings come than the quickest of the last minute, the worst of the last 3 s. In seconds, and red, when none come any more |

## Build

DJI binds an app key to one application id. Make an app at [developer.dji.com](https://developer.dji.com/) with an id of your own, then

```sh
DJI_APP_KEY=... DJI_APPLICATION_ID=your.id ./build.sh        # prints the path of the APK
```

Keep the key out of the repository. It is readable in the APK, so do not hand that around either. The phone needs the internet once, for the registration with DJI.

Android may say that the app is not 16 KB aligned. That is about DJI's libraries, and does not stop it on a phone with 4 KB pages.

## Start

```sh
export HITL_TOKEN=$(openssl rand -hex 16)          # a secret between the phone and the computer; keep it
ADB_SERIAL=... DJI_APPLICATION_ID=your.id ./phone.sh read
```

The app has to be on the screen, unlocked, at that moment. After that a foreground service keeps the link going, and the buttons on the screen can start it again without adb. The presets are in `Preset.kt`:

| | the computer may |
|---|---|
| `read` | look |
| `sim` | fly in the aircraft's own simulator, after `phone.sh sim_start` |
| `fly`, on the screen "Allow flying" | fly for real: up to 1 m/s, within 10 m of where the computer took the sticks and 10 m high |
| on the screen only, "Allow flying + missions" | also a small mission: up to 30 points, 5 to 25 m high, within 25 m, 3 m/s |
| on the screen only, "Allow flying + survey" | instead a larger mission from high up: up to 120 points, 40 to 55 m high, within 150 m, 5 m/s. Not flown for real yet |

## What keeps it safe

All of this runs on the phone, so it does not need the computer or the network.

- Take-off is refused unless the simulator is running, or, for a real flight, when it has been used: restart the aircraft and the app after it.
- A velocity lasts 0.4 s. After that the aircraft stops; after 3 s without one the sticks go back to the remote.
- While the computer steers or a mission flies, a push on any stick of the remote or a change of its flight mode switch ends the computer's control. Only a person at the phone, or adb, brings it back. During the aircraft's own take-off, landing and return the remote stops the aircraft as always, but the computer is not locked out.
- Speeds are clamped. At the ceiling, the floor and the radius only the way back is open. The radius is measured from where the computer took the sticks.
- Take-off, landing, return and missions are the aircraft's own functions. The limits above do not apply to them. A mission is read and checked before it starts (`MissionCheck.kt`).

The presets fit one place and one set of rules. **Check them against yours before you fly.**

The link is plain TCP on port 47101 with the token in clear. Use it on a network you trust. The log on the phone (`files/LOG/link.log`) names flight events, without coordinates.
