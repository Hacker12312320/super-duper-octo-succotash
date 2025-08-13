# Roblox PlaceId Tracker

Track which Roblox placeId you're currently in using your account's presence. Offers a simple CLI and an optional Tkinter UI.

## Setup

1. Create a config file:
   - Copy `config.json.example` to `config.json`
   - Fill in your `.ROBLOSECURITY` cookie and `USER_ID`

   Security note: treat `.ROBLOSECURITY` like a password. Do not share or commit it.

2. Install dependencies:

```bash
python3 -m pip install -r requirements.txt
```

## Usage

- Once-off check:

```bash
python3 roblox_place_tracker.py --config config.json --once
```

- Continuous CLI tracking (text output):

```bash
python3 roblox_place_tracker.py --config config.json --interval 5
```

- JSON lines output (easy to pipe to logs):

```bash
python3 roblox_place_tracker.py --config config.json --interval 5 --json
```

- Simple UI (requires Tkinter on your system):

```bash
python3 roblox_place_tracker.py --config config.json --ui
```

## Env var alternative

You can omit `--config` if you export these:

```bash
export ROBLOSECURITY="<your-cookie>"
export ROBLOX_USER_ID=<your-user-id>
```

Then run:

```bash
python3 roblox_place_tracker.py --once
```

## Notes

- Polling default is every 5 seconds; adjust with `--interval`.
- If you're not in a game, the tracker reports `placeId=None`.
- The script fetches place name/details from the public Games API for convenience.