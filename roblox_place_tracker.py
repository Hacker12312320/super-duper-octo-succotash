#!/usr/bin/env python3
import argparse
import json
import logging
import os
import sys
import threading
import time
from typing import Any, Dict, Optional

import requests


class RobloxPresenceClient:
    """Lightweight client for Roblox presence and place detail APIs."""

    PRESENCE_URL = "https://presence.roblox.com/v1/presence/users"
    LOGOUT_URL = "https://auth.roblox.com/v2/logout"
    PLACE_DETAILS_URL = "https://games.roblox.com/v1/games/multiget-place-details"

    def __init__(self, roblosecurity_cookie: str, user_id: int, request_timeout_s: float = 8.0) -> None:
        if not roblosecurity_cookie:
            raise ValueError("ROBLOSECURITY cookie is required")
        if not user_id:
            raise ValueError("USER_ID is required")

        self.user_id = int(user_id)
        self.timeout_s = request_timeout_s

        self.session = requests.Session()
        # Minimal but helpful headers
        self.session.headers.update(
            {
                "User-Agent": "RobloxPlaceTracker/1.0 (+https://github.com/)",
                "Accept": "application/json, text/plain, */*",
                "Referer": "https://www.roblox.com/",
            }
        )
        self.session.cookies.set(".ROBLOSECURITY", roblosecurity_cookie, domain=".roblox.com")
        self._csrf_token: Optional[str] = None

    def _ensure_csrf(self) -> None:
        """Fetch and cache a CSRF token by intentionally calling logout endpoint."""
        resp = self.session.post(self.LOGOUT_URL, timeout=self.timeout_s)
        token = resp.headers.get("x-csrf-token") or resp.headers.get("X-CSRF-TOKEN")
        if token:
            self._csrf_token = token
            self.session.headers["X-CSRF-TOKEN"] = token

    def _post_with_csrf_retry(self, url: str, json_body: Dict[str, Any]) -> requests.Response:
        resp = self.session.post(url, json=json_body, timeout=self.timeout_s)
        if resp.status_code == 403 and "x-csrf-token" in resp.headers:
            # Get CSRF then retry once
            self._ensure_csrf()
            resp = self.session.post(url, json=json_body, timeout=self.timeout_s)
        return resp

    def get_current_place_id(self) -> Optional[str]:
        """Return current placeId as string if the user is in a place, else None."""
        payload = {"userIds": [self.user_id]}
        try:
            resp = self._post_with_csrf_retry(self.PRESENCE_URL, payload)
            resp.raise_for_status()
            data = resp.json()
            presences = data.get("userPresences") or []
            if not presences:
                return None
            place_id = presences[0].get("placeId")
            # Roblox returns 0 when not in a place
            if place_id and int(place_id) != 0:
                return str(place_id)
            return None
        except Exception:
            return None

    def get_place_details(self, place_id: str) -> Optional[Dict[str, Any]]:
        """Return place details (name, universeId, etc.) for a placeId."""
        try:
            resp = self.session.get(
                self.PLACE_DETAILS_URL, params={"placeIds": place_id}, timeout=self.timeout_s
            )
            resp.raise_for_status()
            items = resp.json() or []
            return items[0] if items else None
        except Exception:
            return None


def load_config(config_path: Optional[str]) -> Dict[str, Any]:
    cfg: Dict[str, Any] = {}
    if config_path and os.path.exists(config_path):
        with open(config_path, "r", encoding="utf-8") as f:
            cfg = json.load(f)
    # Environment fallbacks
    cfg.setdefault("ROBLOSECURITY", os.environ.get("ROBLOSECURITY", ""))
    # Support alternate env var name too
    if not cfg["ROBLOSECURITY"]:
        cfg["ROBLOSECURITY"] = os.environ.get("ROBLOX_ROBLOSECURITY", "")
    # USER_ID
    if "USER_ID" not in cfg or not cfg["USER_ID"]:
        env_uid = os.environ.get("ROBLOX_USER_ID") or os.environ.get("USER_ID")
        cfg["USER_ID"] = int(env_uid) if env_uid else None
    return cfg


def configure_logging(verbosity: int) -> None:
    level = logging.WARNING
    if verbosity == 1:
        level = logging.INFO
    elif verbosity >= 2:
        level = logging.DEBUG
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )


class TrackerThread(threading.Thread):
    def __init__(
        self,
        client: RobloxPresenceClient,
        interval_s: float,
        on_update,
        stop_event: threading.Event,
    ) -> None:
        super().__init__(daemon=True)
        self.client = client
        self.interval_s = interval_s
        self.on_update = on_update
        self.stop_event = stop_event
        self._last_place_id: Optional[str] = None

    def run(self) -> None:
        while not self.stop_event.is_set():
            place_id = self.client.get_current_place_id()
            details = None
            if place_id:
                details = self.client.get_place_details(place_id)
            changed = place_id != self._last_place_id
            self._last_place_id = place_id
            try:
                self.on_update(place_id, details, changed)
            except Exception:
                logging.exception("on_update handler failed")
            self.stop_event.wait(self.interval_s)


def run_cli(client: RobloxPresenceClient, interval: float, once: bool, json_out: bool) -> int:
    last_place: Optional[str] = None

    def emit(place_id: Optional[str], details: Optional[Dict[str, Any]], changed: bool) -> None:
        nonlocal last_place
        last_place = place_id
        if json_out:
            print(json.dumps({
                "placeId": place_id,
                "changed": changed,
                "details": details or None,
                "timestamp": int(time.time()),
            }, ensure_ascii=False))
            sys.stdout.flush()
            return
        if place_id is None:
            print("Not in a place (placeId=None)")
        else:
            name = (details or {}).get("name")
            universe_id = (details or {}).get("universeId")
            if name:
                print(f"placeId={place_id} | name={name} | universeId={universe_id}")
            else:
                print(f"placeId={place_id}")
        sys.stdout.flush()

    if once:
        place_id = client.get_current_place_id()
        details = client.get_place_details(place_id) if place_id else None
        emit(place_id, details, changed=True)
        return 0

    stop_event = threading.Event()
    tracker = TrackerThread(client, interval, emit, stop_event)
    tracker.start()
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        stop_event.set()
        tracker.join(timeout=2.0)
    return 0


def run_ui(client: RobloxPresenceClient, interval: float) -> int:
    try:
        import tkinter as tk
        from tkinter import ttk
    except Exception:
        logging.error("Tkinter is not available. Falling back to CLI.")
        return run_cli(client, interval, once=False, json_out=False)

    root = tk.Tk()
    root.title("Roblox Place Tracker")
    root.geometry("420x180")

    place_var = tk.StringVar(value="placeId: loading…")
    name_var = tk.StringVar(value="name: loading…")
    ts_var = tk.StringVar(value="updated: —")

    frm = ttk.Frame(root, padding=10)
    frm.pack(fill="both", expand=True)
    ttk.Label(frm, textvariable=place_var, font=("Segoe UI", 12, "bold")).pack(anchor="w", pady=(0, 6))
    ttk.Label(frm, textvariable=name_var).pack(anchor="w")
    ttk.Label(frm, textvariable=ts_var, foreground="#666").pack(anchor="w", pady=(8, 0))

    stop_event = threading.Event()

    def on_update(place_id: Optional[str], details: Optional[Dict[str, Any]], changed: bool) -> None:
        ts = time.strftime("%H:%M:%S")
        if place_id is None:
            root.after(0, lambda: (
                place_var.set("placeId: —"),
                name_var.set("name: Not in a place"),
                ts_var.set(f"updated: {ts}")
            ))
            return
        name = (details or {}).get("name") or "(unknown)"
        root.after(0, lambda: (
            place_var.set(f"placeId: {place_id}"),
            name_var.set(f"name: {name}"),
            ts_var.set(f"updated: {ts}")
        ))

    tracker = TrackerThread(client, interval, on_update, stop_event)
    tracker.start()

    def on_close() -> None:
        stop_event.set()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)
    root.mainloop()
    tracker.join(timeout=2.0)
    return 0


def parse_args(argv: Optional[list] = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Track your current Roblox placeId in real time.")
    p.add_argument("--config", help="Path to config.json containing ROBLOSECURITY and USER_ID")
    p.add_argument("--interval", type=float, default=5.0, help="Polling interval in seconds (default: 5)")
    p.add_argument("--once", action="store_true", help="Query once and exit")
    p.add_argument("--json", action="store_true", help="Emit JSON lines instead of text")
    p.add_argument("--ui", action="store_true", help="Launch simple Tkinter UI")
    p.add_argument("-v", "--verbose", action="count", default=0, help="Increase verbosity (-v, -vv)")
    return p.parse_args(argv)


def main(argv: Optional[list] = None) -> int:
    args = parse_args(argv)
    configure_logging(args.verbose)

    cfg = load_config(args.config)
    roblosecurity = cfg.get("ROBLOSECURITY", "")
    user_id = cfg.get("USER_ID")
    if not roblosecurity or not user_id:
        print(
            "Missing credentials. Provide ROBLOSECURITY and USER_ID via --config or env vars ROBLOSECURITY and ROBLOX_USER_ID.",
            file=sys.stderr,
        )
        return 2

    client = RobloxPresenceClient(roblosecurity, int(user_id))

    if args.ui:
        return run_ui(client, interval=args.interval)
    return run_cli(client, interval=args.interval, once=args.once, json_out=args.json)


if __name__ == "__main__":
    sys.exit(main())