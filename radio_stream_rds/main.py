import asyncio
import json
import logging
import os
import re
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import aiohttp
import paho.mqtt.client as mqtt
from aiohttp import web

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("radiostream")

DATA = "/data"
SETTINGS_FILE = f"{DATA}/settings.json"
STATE_FILE = f"{DATA}/state.json"
SUP = "http://supervisor"
TOKEN = os.environ.get("SUPERVISOR_TOKEN", "")
B = "radio_stream_rds"
HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")

DEFAULT_SETTINGS = {
    "enabled": True,
    "interval_minutes": 2,
    "sample_seconds": 15,
    "active_station": "Radio Wnet",
    "stations": [{"name": "Radio Wnet", "url": "http://audio.radiownet.pl:8000/stream"}],
    "slots": [
        {"enabled": False, "start": "06:00", "end": "10:00"},
        {"enabled": False, "start": "12:00", "end": "14:00"},
        {"enabled": False, "start": "18:00", "end": "22:00"},
        {"enabled": False, "start": "00:00", "end": "00:00"},
        {"enabled": False, "start": "00:00", "end": "00:00"},
    ],
}


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def iso_now():
    return datetime.now(timezone.utc).isoformat()


class Core:
    def __init__(self):
        self.loop = None
        self.settings = {**DEFAULT_SETTINGS, **load_json(SETTINGS_FILE, {})}
        st = load_json(STATE_FILE, {})
        self.last_found = st.get("last_found", {})
        self.history = st.get("history", [])
        self.last_full = st.get("last_full")
        self.title = st.get("title", "Brak utworu")
        self.data = {}
        self.status = "oczekuje"
        self.last_check = None
        self.last_success = None
        self.busy = False
        self.tz = ZoneInfo("Europe/Warsaw")
        self.trigger = asyncio.Event()
        self.lock = asyncio.Lock()
        self.last_run = 0.0
        self.shazam = None
        self.mq = None
        self.mq_ok = False

    # ---------- ustawienia ----------
    def station(self):
        name = self.settings["active_station"]
        for s in self.settings["stations"]:
            if s["name"] == name:
                return s
        return self.settings["stations"][0]

    def update_settings(self, d):
        s = self.settings
        s["enabled"] = bool(d.get("enabled", s["enabled"]))
        s["interval_minutes"] = max(1, min(240, int(d.get("interval_minutes", s["interval_minutes"]))))
        s["sample_seconds"] = max(5, min(40, int(d.get("sample_seconds", s["sample_seconds"]))))
        stations = []
        for x in d.get("stations", s["stations"]):
            n, u = str(x.get("name", "")).strip(), str(x.get("url", "")).strip()
            if n and u.startswith(("http://", "https://")):
                stations.append({"name": n, "url": u})
        if stations:
            s["stations"] = stations
        active = d.get("active_station", s["active_station"])
        s["active_station"] = active if any(x["name"] == active for x in s["stations"]) else s["stations"][0]["name"]
        slots = []
        for x in (d.get("slots") or s["slots"])[:5]:
            a, b = str(x.get("start", "00:00")), str(x.get("end", "00:00"))
            slots.append({
                "enabled": bool(x.get("enabled")),
                "start": a if HHMM.match(a) else "00:00",
                "end": b if HHMM.match(b) else "00:00",
            })
        while len(slots) < 5:
            slots.append({"enabled": False, "start": "00:00", "end": "00:00"})
        s["slots"] = slots
        save_json(SETTINGS_FILE, s)
        self.status_idle()
        self.publish_all()

    def local_now(self):
        return datetime.now(self.tz)

    def in_slot(self):
        active = [x for x in self.settings["slots"] if x["enabled"]]
        if not active:
            return True
        t = self.local_now().strftime("%H:%M")
        for x in active:
            a, b = x["start"], x["end"]
            if a == b or (a < b and a <= t < b) or (a > b and (t >= a or t < b)):
                return True
        return False

    def status_idle(self):
        if self.busy:
            return
        if not self.settings["enabled"]:
            self.status = "wyłączony"
        elif not self.in_slot():
            self.status = "poza harmonogramem"
        elif self.status in ("wyłączony", "poza harmonogramem"):
            self.status = "oczekuje"

    # ---------- rozpoznawanie ----------
    async def capture(self, url, sec):
        cmd = ["ffmpeg", "-nostdin", "-loglevel", "error", "-user_agent", "Mozilla/5.0",
               "-i", url, "-t", str(sec), "-vn", "-ac", "1", "-ar", "44100",
               "-b:a", "128k", "-f", "mp3", "pipe:1"]
        p = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        try:
            out, err = await asyncio.wait_for(p.communicate(), sec + 30)
        except asyncio.TimeoutError:
            p.kill()
            raise RuntimeError("timeout pobierania streamu")
        if not out:
            raise RuntimeError((err.decode(errors="ignore")[-200:] or "pusty strumień"))
        return out

    async def check(self):
        if self.lock.locked():
            return
        async with self.lock:
            self.busy = True
            self.status = "pobieranie"
            self.publish_all()
            try:
                st = self.station()
                audio = await self.capture(st["url"], self.settings["sample_seconds"])
                if self.shazam is None:
                    from shazamio import Shazam
                    self.shazam = Shazam()
                res = await self.shazam.recognize(audio)
                track = (res or {}).get("track")
                if track:
                    artist, title = track.get("subtitle"), track.get("title")
                    full = f"{artist} - {title}"
                    cover = (track.get("images") or {}).get("coverart")
                    new = full != self.last_full
                    self.data = {"artist": artist, "track": title, "url": track.get("url"),
                                 "cover": cover, "track_changed": new}
                    if new or not self.last_found:
                        self.last_found = {"artist": artist, "track": title,
                                           "url": track.get("url"), "cover": cover,
                                           "station": st["name"], "recognized_at": iso_now()}
                        self.history.insert(0, dict(self.last_found))
                        del self.history[10:]
                    self.last_full = full
                    self.title = full[:255]
                    self.status = "rozpoznano"
                else:
                    self.title = "Brak utworu"
                    self.data = {"artist": None, "track": None, "url": None,
                                 "cover": None, "track_changed": False}
                    self.status = "brak dopasowania"
                self.last_success = iso_now()
                save_json(STATE_FILE, {"last_found": self.last_found, "history": self.history,
                                       "last_full": self.last_full, "title": self.title})
            except Exception as e:
                log.warning("Błąd rozpoznawania: %s", e)
                self.status = f"błąd: {type(e).__name__}"
            finally:
                self.last_check = iso_now()
                self.busy = False
                self.publish_all()

    async def scheduler(self):
        while True:
            try:
                await asyncio.wait_for(self.trigger.wait(), 5)
                self.trigger.clear()
                self.last_run = time.monotonic()
                await self.check()
                continue
            except asyncio.TimeoutError:
                pass
            before = self.status
            self.status_idle()
            if self.status != before:
                self.publish_all()
            s = self.settings
            if s["enabled"] and self.in_slot() and \
                    time.monotonic() - self.last_run >= s["interval_minutes"] * 60:
                self.last_run = time.monotonic()
                await self.check()

    # ---------- MQTT ----------
    def snapshot(self):
        return {
            "settings": self.settings,
            "state": {
                "title": self.title, "status": self.status, "busy": self.busy,
                "last_check": self.last_check, "last_success": self.last_success,
                "last_found": self.last_found, "history": self.history,
                "station": self.station()["name"], "mqtt": self.mq_ok,
                "in_slot": self.in_slot(), "data": self.data,
            },
        }

    def local_text(self, iso):
        if not iso:
            return "—"
        return datetime.fromisoformat(iso).astimezone(self.tz).strftime("%d.%m.%Y, %H:%M:%S")

    def publish_all(self):
        if not (self.mq and self.mq_ok):
            return
        p = lambda t, v: self.mq.publish(f"{B}/{t}", v, retain=True)
        p("now", self.title)
        p("status", self.status)
        p("last_check_time", self.local_text(self.last_check))
        if self.last_check:
            p("last_check_iso", self.last_check)
        p("monitoring", "ON" if self.settings["enabled"] else "OFF")
        p("attributes", json.dumps({
            **self.data,
            "status": self.status,
            "monitoring_enabled": self.settings["enabled"],
            "last_check": self.last_check,
            "last_success": self.last_success,
            "last_found": self.last_found,
            "history": self.history,
            "station": self.station()["name"],
        }, ensure_ascii=False))

    def discovery(self):
        dev = {"identifiers": [B], "name": "Radio Stream", "manufacturer": "DIY", "model": "Now Playing add-on"}
        av = f"{B}/availability"

        def cfg(comp, key, name, extra, ent):
            payload = {"name": name, "unique_id": f"{B}_{key}", "default_entity_id": f"{comp}.{ent}",
                       "device": dev, "availability_topic": av, **extra}
            self.mq.publish(f"homeassistant/{comp}/{B}/{key}/config", json.dumps(payload), retain=True)

        cfg("sensor", "now", "Radio Stream Now",
            {"state_topic": f"{B}/now", "json_attributes_topic": f"{B}/attributes", "icon": "mdi:radio"},
            "radio_stream_now")
        cfg("sensor", "status", "Radio Stream Status",
            {"state_topic": f"{B}/status", "icon": "mdi:information-outline"}, "radio_stream_status")
        cfg("sensor", "last_check_time", "Radio Stream Last Check Time",
            {"state_topic": f"{B}/last_check_time", "icon": "mdi:clock-outline"}, "radio_stream_last_check_time")
        cfg("sensor", "last_check", "Radio Stream Last Check",
            {"state_topic": f"{B}/last_check_iso", "device_class": "timestamp",
             "icon": "mdi:clock-check-outline"}, "radio_stream_last_check")
        cfg("switch", "monitoring", "Radio Stream Monitoring",
            {"state_topic": f"{B}/monitoring", "command_topic": f"{B}/monitoring/set",
             "icon": "mdi:radio-tower"}, "radio_stream_monitoring")
        cfg("button", "check_now", "Radio Stream Check Now",
            {"command_topic": f"{B}/check/press", "icon": "mdi:magnify-scan"}, "radio_stream_check_now")

    async def mqtt_start(self):
        try:
            async with aiohttp.ClientSession() as s:
                async with s.get(f"{SUP}/services/mqtt",
                                 headers={"Authorization": f"Bearer {TOKEN}"}) as r:
                    cred = (await r.json())["data"]
        except Exception as e:
            log.warning("Brak danych MQTT (%s) - działam tylko z panelem WWW", e)
            return
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=B)
        c.username_pw_set(cred.get("username"), cred.get("password"))
        c.will_set(f"{B}/availability", "offline", retain=True)

        def on_connect(cl, ud, flags, rc, props=None):
            log.info("MQTT połączono (%s)", rc)
            self.mq_ok = True
            self.discovery()
            cl.subscribe([(f"{B}/monitoring/set", 0), (f"{B}/check/press", 0)])
            cl.publish(f"{B}/availability", "online", retain=True)
            self.publish_all()

        def on_disconnect(cl, ud, flags, rc, props=None):
            self.mq_ok = False

        def on_message(cl, ud, msg):
            payload = msg.payload.decode().strip().upper()
            if msg.topic.endswith("/monitoring/set"):
                self.loop.call_soon_threadsafe(self.set_enabled, payload == "ON")
            elif msg.topic.endswith("/check/press"):
                self.loop.call_soon_threadsafe(self.trigger.set)

        c.on_connect, c.on_disconnect, c.on_message = on_connect, on_disconnect, on_message
        self.mq = c
        c.connect_async(cred["host"], int(cred["port"]))
        c.loop_start()

    def set_enabled(self, val):
        self.settings["enabled"] = val
        save_json(SETTINGS_FILE, self.settings)
        self.status_idle()
        if val:
            self.last_run = 0.0
        self.publish_all()


core = Core()


async def h_index(req):
    return web.FileResponse("/app/index.html")


async def h_state(req):
    return web.json_response(core.snapshot())


async def h_settings(req):
    try:
        core.update_settings(await req.json())
    except Exception as e:
        return web.json_response({"ok": False, "error": str(e)}, status=400)
    return web.json_response({"ok": True})


async def h_check(req):
    core.trigger.set()
    return web.json_response({"ok": True})


async def h_toggle(req):
    d = await req.json()
    core.set_enabled(bool(d.get("enabled")))
    return web.json_response({"ok": True})


async def main():
    core.loop = asyncio.get_running_loop()
    try:
        async with aiohttp.ClientSession() as s:
            async with s.get(f"{SUP}/info", headers={"Authorization": f"Bearer {TOKEN}"}) as r:
                core.tz = ZoneInfo((await r.json())["data"]["timezone"])
    except Exception as e:
        log.warning("Nie pobrano strefy czasowej (%s), używam Europe/Warsaw", e)
    core.status_idle()

    app = web.Application()
    app.router.add_get("/", h_index)
    app.router.add_get("/api/state", h_state)
    app.router.add_post("/api/settings", h_settings)
    app.router.add_post("/api/check", h_check)
    app.router.add_post("/api/toggle", h_toggle)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", 8099).start()

    await core.mqtt_start()
    await core.scheduler()


if __name__ == "__main__":
    asyncio.run(main())
