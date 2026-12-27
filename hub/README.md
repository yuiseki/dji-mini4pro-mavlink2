# The hub and its dashboard

```sh
HITL_TOKEN=... python hub.py PHONE_ADDRESS --record ../recordings      # then open http://127.0.0.1:8088
```

Python's standard library only. `hub.py` holds the one connection to the phone and shares it between the dashboard, programs that only look, and one program that flies: the bridge, at port 47102. It adds no command of its own. If it dies, commands stop, and the phone stops the aircraft. It listens on this computer only.

On a Mac start it with `hub.command`, which opens in Terminal: macOS keeps programs left behind by an ssh session from the local network. It reads the token and the address of the phone from `~/.config/dji/link_token` and `~/.config/dji/phone_address`.

| file | |
|---|---|
| `dashboard.html` | the page. `open_dashboard.sh` opens it in a window of its own on a Mac |
| `recording.py` | writes, exports and plays recordings |
| `phone.sh` | starts and stops the phone's side over adb |

**Recordings hold coordinates, and the video shows the place.** They start by themselves when the motors do. The page shows metres from take-off, never coordinates.

## The dashboard

The picture fills the window, and everything is laid into it as a direction or a place, through the same lens: the compass lies on the horizon, or on a circle around straight down when the camera looks there; distances are rings on the ground; the take-off point is a pole where it stands, and the way flown is dots on the ground.

The title has the colour of who flies: lime the computer, white the person with the remote, violet the aircraft's own take-off, landing, return or mission. A red or amber plate says that something cannot be known, or waits for a person. Whatever is silent for 1 s is no longer shown as current. DATA (or D) opens the last 60 s and the log.

What these lines are worth:

- Level: right to about 1 degree on one flight, from the pitch of the gimbal and a lens 68.5 degrees wide. Hidden when the picture is late and when the gimbal reports a roll above 1 degree; faint while the gimbal moves.
- The rings: right where the ground is level with the take-off place, and only as good as the height.
- The compass, and with it the direction of the pole: the aircraft's own heading. On one flight the sun showed it to be about 28 degrees off.
