#!/usr/bin/env python3
"""
Smart Aquaponics Greenhouse - live dashboard
Reads the hub through a serial port (SerialLoom) and serves a page your phone can open.

Install once:   pip install pyserial
Run:            python dashboard.py --port COM11
Test w/o sim:   python dashboard.py --demo
Phone:          open the http://<PC-IP>:8000 address printed on start (same WiFi)
"""
import argparse, json, queue, random, socket, threading, time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

zones = {}                      # "FISH" -> {"fields": {...}, "ts": epoch}
alerts = deque(maxlen=30)
cmds = deque(maxlen=15)
lock = threading.Lock()

# --- control panel support (control_panel.py talks to /sim) ---
ser_ref = None                  # the open serial port in real mode
ser_lock = threading.Lock()
DEMO = False
SIM_KEYS = {"FISH": ["temp", "lvl", "turb", "ph", "fault"],
            "PLANT": ["soil", "ph", "light"],
            "CLIM": ["temp", "hum"]}
sim_over = {"FISH": {}, "PLANT": {}, "CLIM": {}}   # demo mode: active overrides
sim_q = queue.Queue(maxsize=60)      # commands waiting to be written to the serial port
acks = deque(maxlen=20)              # "ACK,..." lines: a zone confirms it received a command
hubacks = deque(maxlen=20)           # "HUBACK,..." lines: the hub confirms it received a command
hub_ver = None                       # set by the hub heartbeat (HUB,alive,v3)
last_rx = 0.0                        # when the last line arrived from the hub
last_sim_error = ""


def handle_line(line):
    global last_rx, hub_ver
    last_rx = time.time()
    parts = line.strip().split(",")
    head = parts[0]
    if head in ("FISH", "PLANT", "CLIM"):
        fields = {}
        for p in parts[1:]:
            if "=" in p:
                k, v = p.split("=", 1)
                fields[k] = v
        if "state" in fields:
            with lock:
                zones[head] = {"fields": fields, "ts": time.time()}
    elif head == "ALERT" and len(parts) >= 3:
        with lock:
            alerts.appendleft({"t": time.strftime("%H:%M:%S"), "zone": parts[1],
                               "msg": ",".join(parts[2:])})
    elif head == "HUB" and len(parts) >= 3:
        hub_ver = parts[2]
    elif head == "HUBACK" and len(parts) >= 2:
        with lock:
            hubacks.appendleft({"ts": time.time(), "zone": parts[1]})
    elif head == "ACK" and len(parts) >= 3:
        with lock:
            acks.appendleft({"ts": time.time(), "t": time.strftime("%H:%M:%S"), "zone": parts[1],
                             "msg": ",".join(parts[2:])})
    elif head == "CMD":
        with lock:
            cmds.appendleft({"t": time.strftime("%H:%M:%S"), "msg": line.strip()})


def serial_loop(port, baud):
    import serial
    while True:
        try:
            with serial.Serial(port, baud, timeout=1, write_timeout=2) as ser:
                global ser_ref
                ser_ref = ser
                print(f"[serial] connected to {port}")
                while True:
                    raw = ser.readline().decode(errors="ignore").strip()
                    if raw:
                        handle_line(raw)
        except Exception as e:
            ser_ref = None
            print(f"[serial] {e} - retrying in 3 s")
            time.sleep(3)


def writer_loop():
    """Writes queued SIM lines to the serial port. Never blocks the web server."""
    global last_sim_error
    while True:
        line = sim_q.get()
        for attempt in range(3):
            ser = ser_ref
            if ser is None:
                time.sleep(0.5)
                continue
            try:
                ser.write((line + "\n").encode())
                print(f"[sim] sent  {line}")
                last_sim_error = ""
                break
            except Exception as e:
                last_sim_error = str(e) or e.__class__.__name__
                print(f"[sim] write failed ({last_sim_error}) - attempt {attempt + 1}/3")
                try:
                    ser.cancel_write()
                except Exception:
                    pass
                time.sleep(0.3)
        else:
            print(f"[sim] gave up on: {line}")


def hardware_ok():
    """True while the hub is really sending data through the serial port."""
    return DEMO or (ser_ref is not None and last_rx and time.time() - last_rx < 10)


def apply_sim(payload):
    """Manual control. Values are applied to the dashboard right here, so they always work.
    When the serial link is up they are also forwarded to the zones through the hub."""
    zone = str(payload.get("zone", "")).upper()
    if zone not in SIM_KEYS:
        raise ValueError("unknown zone")
    if payload.get("off"):
        line = f"SIM,{zone},off"
        sim_over[zone].clear()
    else:
        parts = []
        for k, v in (payload.get("fields") or {}).items():
            if k not in SIM_KEYS[zone]:
                raise ValueError(f"unknown field {k}")
            if v == "auto":
                parts.append(f"{k}=auto")
                sim_over[zone].pop(k, None)
            else:
                v = float(v)
                if not -1000 < v < 1000:
                    raise ValueError("value out of range")
                parts.append(f"{k}={v:g}")
                sim_over[zone][k] = v
        if not parts:
            raise ValueError("nothing to send")
        line = f"SIM,{zone}," + ",".join(parts)
    hardware = False
    if DEMO:
        hubacks.appendleft({"ts": time.time(), "zone": zone})
        acks.appendleft({"ts": time.time(), "t": time.strftime("%H:%M:%S"), "zone": zone,
                         "msg": line.split(",", 2)[2]})
    elif ser_ref is not None:
        try:
            sim_q.put_nowait(line)
            hardware = True
        except queue.Full:
            pass
    try:
        twin_step()                       # show the effect immediately
    except Exception as e:
        print(f"[manual] {e}")
    return {"line": line, "hardware": hardware}


# ---------------------------------------------------------------------------------------------
# Manual control layer: when a zone has manual values, the dashboard computes what that zone and
# the hub would report (states, heater, pumps, fan, window, alerts, commands) from those values.
# ---------------------------------------------------------------------------------------------
DEFAULTS = {"FISH": {"temp": 26.0, "lvl": 70.0, "turb": 20.0, "ph": 7.0, "fault": 0.0},
            "PLANT": {"soil": 55.0, "ph": 6.5, "light": 60.0},
            "CLIM": {"temp": 25.0, "hum": 55.0}}
twin_lock = threading.Lock()
twin_mem = {"heat": False, "fwant": False, "ppump": False, "fan": False}
twin_prev = {}
effective = {}                          # zone -> fields, only for zones under manual control


def _num(fields, key, default):
    try:
        return float(fields[key])
    except (KeyError, ValueError, TypeError):
        return default


def _alert(zone, msg):
    with lock:
        alerts.appendleft({"t": time.strftime("%H:%M:%S"), "zone": zone, "msg": msg})


def _cmd(text):
    with lock:
        cmds.appendleft({"t": time.strftime("%H:%M:%S"), "msg": text})


def _edge(key, cond):
    prev = twin_prev.get(key, False)
    twin_prev[key] = bool(cond)
    return bool(cond) and not prev


def twin_step():
    global effective
    with twin_lock:
        now = time.time()
        with lock:
            real = {z: (dict(v["fields"]), now - v["ts"]) for z, v in zones.items()}
        ov = {z: dict(d) for z, d in sim_over.items()}

        def base(z):
            f, age = real.get(z, ({}, 999.0))
            return f if age <= 15 else {}

        speak = not hardware_ok()       # the real hub raises alerts itself while the link is up
        eff = {}
        fish_lvl = None

        if ov["FISH"]:
            b = base("FISH"); o = ov["FISH"]
            g = lambda k: o.get(k, _num(b, k, DEFAULTS["FISH"][k]))
            temp, lvl, turb, ph, fault = g("temp"), g("lvl"), g("turb"), g("ph"), g("fault") > 0.5
            fish_lvl = lvl
            sev = max(0 if 24 <= temp <= 28 else (1 if 20 <= temp <= 31 else 2),
                      0 if lvl > 40 else (1 if lvl >= 20 else 2),
                      0 if turb < 40 else (1 if turb <= 70 else 2),
                      0 if 6.5 <= ph <= 7.5 else (1 if 6.0 <= ph <= 8.0 else 2))
            if fault:
                sev = 2
            if temp < 24:
                twin_mem["heat"] = True
            elif temp >= 26:
                twin_mem["heat"] = False
            if turb >= 40:
                twin_mem["fwant"] = True
            elif turb < 35:
                twin_mem["fwant"] = False
            heat = twin_mem["heat"] and lvl >= 20
            pump = twin_mem["fwant"] and not fault and lvl >= 20
            state = ("OK", "WARN", "CRIT")[sev]
            eff["FISH"] = {"temp": f"{temp:.1f}", "lvl": str(int(lvl)), "turb": str(int(turb)), "ph": f"{ph:.1f}",
                           "heat": str(int(heat)), "pump": str(int(pump)), "fault": str(int(fault)),
                           "chg": str(int(turb > 70)), "sim": "+".join(sorted(o)), "state": state}
            if speak:
                if _edge("fish_crit", state == "CRIT"): _alert("FISH", "critical")
                if _edge("fish_chg", turb > 70): _alert("FISH", "change the water")
                if _edge("fish_fault", fault): _alert("FISH", "pump failure")
                want = int(twin_mem["fwant"])
                if twin_prev.get("fish_want") != want:
                    _cmd(f"CMD,FISH,PUMP,{want}")
                    twin_prev["fish_want"] = want
        else:
            fl = _num(base("FISH"), "lvl", None)
            fish_lvl = fl

        if ov["PLANT"]:
            b = base("PLANT"); o = ov["PLANT"]
            g = lambda k: o.get(k, _num(b, k, DEFAULTS["PLANT"][k]))
            soil, ph, light = g("soil"), g("ph"), g("light")
            tank_low = fish_lvl is not None and fish_lvl < 20
            sev = max(2 if (soil < 20 or soil > 90) else (1 if (soil < 30 or soil > 80) else 0),
                      2 if (ph < 5.5 or ph > 7.5) else (1 if (ph < 6.0 or ph > 7.0) else 0),
                      2 if light < 15 else (1 if light < 30 else 0))
            if soil < 30:
                twin_mem["ppump"] = True
            elif soil > 45:
                twin_mem["ppump"] = False
            pump = twin_mem["ppump"] and not tank_low and soil <= 90
            lamp = int(round(100 + (light) * (20 - 100) / 30.0)) if light < 30 else 0
            state = ("OK", "WARN", "CRIT")[sev]
            eff["PLANT"] = {"soil": str(int(soil)), "ph": f"{ph:.1f}", "light": str(int(light)), "pump": str(int(pump)),
                            "lamp": str(lamp), "sim": "+".join(sorted(o)), "state": state}
            if speak:
                if _edge("plant_crit", state == "CRIT"): _alert("PLANT", "critical")
                if _edge("plant_block", tank_low):
                    _alert("PLANT", "irrigation blocked: tank low")
                    _cmd("CMD,PLANT,PUMP,0")

        if ov["CLIM"]:
            b = base("CLIM"); o = ov["CLIM"]
            g = lambda k: o.get(k, _num(b, k, DEFAULTS["CLIM"][k]))
            temp, hum = g("temp"), g("hum")
            if temp >= 28:
                twin_mem["fan"] = True
            elif temp <= 25:
                twin_mem["fan"] = False
            fan = twin_mem["fan"]
            state = "CRIT" if temp >= 35 else ("WARN" if temp >= 28 else "OK")
            eff["CLIM"] = {"temp": f"{temp:.1f}", "hum": str(int(hum)), "fan": str(int(fan)), "win": str(int(fan)),
                           "sim": "+".join(sorted(o)), "state": state}
            if speak:
                if _edge("clim_crit", state == "CRIT"): _alert("CLIM", "critical")
                if twin_prev.get("clim_fan") != int(fan):
                    _cmd(f"CMD,CLIM,FAN,{int(fan)}")
                    twin_prev["clim_fan"] = int(fan)

        effective = eff


def twin_loop():
    while True:
        try:
            twin_step()
        except Exception as e:
            print(f"[manual] {e}")
        time.sleep(1)


def simpart(d):
    return f"sim={'+'.join(d)}," if d else ""


def demo_loop():
    """Fake data so you can test the dashboard and the control panel without SimulIDE."""
    t, lvl, turb, ph, soil, ct, hum = 25.0, 60.0, 30.0, 7.0, 50.0, 25.0, 55.0
    last_alert = 0
    while True:
        t += random.uniform(-0.8, 0.8); lvl += random.uniform(-3, 3)
        turb += random.uniform(-6, 6); ph += random.uniform(-0.2, 0.2)
        soil += random.uniform(-4, 4); ct += random.uniform(-0.7, 0.7)
        hum += random.uniform(-3, 3)
        t = min(max(t, 12), 36); lvl = min(max(lvl, 5), 100); turb = min(max(turb, 0), 100)
        ph = min(max(ph, 5), 9); soil = min(max(soil, 5), 100)
        ct = min(max(ct, 15), 36); hum = min(max(hum, 20), 95)
        # values set from the control panel win over the random walk
        of, op, oc = sim_over["FISH"], sim_over["PLANT"], sim_over["CLIM"]
        t = of.get("temp", t); lvl = of.get("lvl", lvl); turb = of.get("turb", turb); ph = of.get("ph", ph)
        fault = int(of.get("fault", 0) > 0.5)
        if "soil" in op:
            soil = op["soil"]
        sph = op.get("ph", random.uniform(6.2, 6.8)); lt = int(op.get("light", random.randint(10, 80)))
        ct = oc.get("temp", ct); hum = oc.get("hum", hum)
        fs = "CRIT" if (fault or lvl < 20 or turb > 70 or t < 20 or t > 31 or ph < 6 or ph > 8) else \
             "WARN" if (lvl <= 40 or turb >= 40 or t < 24 or t > 28 or ph < 6.5 or ph > 7.5) else "OK"
        ps = "CRIT" if (soil < 20 or soil > 90 or sph < 5.5 or sph > 7.5 or lt < 15) else \
             "WARN" if (soil < 30 or soil > 80 or sph < 6.0 or sph > 7.0 or lt < 30) else "OK"
        cs = "CRIT" if (ct > 32 or hum < 30 or hum > 85) else \
             "WARN" if (ct > 28 or ct < 18 or hum < 40 or hum > 70) else "OK"
        pump = int(turb >= 40 and not fault and lvl >= 20)
        handle_line(f"FISH,temp={t:.1f},lvl={int(lvl)},turb={int(turb)},ph={ph:.1f},"
                    f"heat={int(t < 24 and lvl >= 20)},pump={pump},fault={fault},chg={int(turb > 70)},{simpart(of)}state={fs}")
        handle_line(f"PLANT,soil={int(soil)},ph={sph:.1f},light={lt},pump={int(soil < 30)},"
                    f"lamp={100 - lt if lt < 30 else 0},{simpart(op)}state={ps}")
        handle_line(f"CLIM,temp={ct:.1f},hum={int(hum)},fan={int(ct >= 28)},win={int(ct >= 28)},{simpart(oc)}state={cs}")
        if fs == "CRIT" and time.time() - last_alert > 8:
            handle_line("ALERT,FISH,critical"); last_alert = time.time()
        time.sleep(1.5)


PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="theme-color" content="#1f9d6b">
<title>Smart Aquaponics Greenhouse</title>
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'%3E%3Ctext y='.9em' font-size='90'%3E%F0%9F%8C%BF%3C/text%3E%3C/svg%3E">
<style>
:root{
 --bg1:#e6f3ec;--bg2:#f8f6ee;--card:rgba(255,255,255,.82);--text:#13261c;--mute:#5b6f64;--line:rgba(19,38,28,.10);
 --ok:#1f9d6b;--warn:#e29a12;--crit:#df4b4b;--off:#8a948e;--shadow:0 12px 34px rgba(20,70,45,.13);
 --wall:#e8f0ea;--wall2:#d3e0d6;--sky1:#8fd0f2;--sky2:#e4f6fd;--chip:rgba(19,38,28,.05);
}
@media (prefers-color-scheme:dark){:root{
 --bg1:#0b1812;--bg2:#101b19;--card:rgba(22,37,30,.80);--text:#e8f3ec;--mute:#93a99b;--line:rgba(255,255,255,.09);
 --shadow:0 12px 34px rgba(0,0,0,.5);--wall:#1f3028;--wall2:#192721;--sky1:#2d5876;--sky2:#4a83a1;--chip:rgba(255,255,255,.06)}}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;min-height:100vh;color:var(--text);font:15px/1.45 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;
 background:radial-gradient(1200px 600px at 10% -10%,rgba(31,157,107,.18),transparent 60%),
 radial-gradient(900px 500px at 100% 0,rgba(62,150,200,.16),transparent 55%),linear-gradient(160deg,var(--bg1),var(--bg2));background-attachment:fixed}
.wrap{max-width:1220px;margin:0 auto;padding:18px 16px 40px}
.hero{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:14px;margin:6px 2px 20px}
.brand{display:flex;align-items:center;gap:14px}
.logo{width:52px;height:52px;border-radius:16px;background:linear-gradient(135deg,#27b27c,#1a7f9c);display:grid;place-items:center;box-shadow:var(--shadow)}
h1{font-size:clamp(20px,3.4vw,30px);line-height:1.1;margin:0;letter-spacing:-.02em}
.sub{color:var(--mute);font-size:13px;margin-top:3px}
.live{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.pill{display:inline-flex;align-items:center;gap:8px;font-weight:600;font-size:13px;padding:8px 14px;border-radius:99px;background:var(--card);border:1px solid var(--line);box-shadow:var(--shadow)}
.dot{width:9px;height:9px;border-radius:50%;background:var(--off)}
.live-on .dot{background:var(--ok);box-shadow:0 0 0 4px rgba(31,157,107,.22);animation:pulse 2s infinite}
.pill.OK .dot{background:var(--ok)}.pill.WARN .dot{background:var(--warn)}.pill.CRIT .dot{background:var(--crit)}
@keyframes pulse{50%{box-shadow:0 0 0 7px rgba(31,157,107,0)}}
.zones{display:grid;grid-template-columns:repeat(auto-fit,minmax(310px,1fr));gap:18px}
.zone{position:relative;background:var(--card);backdrop-filter:blur(10px);-webkit-backdrop-filter:blur(10px);border:1px solid var(--line);border-radius:22px;box-shadow:var(--shadow);overflow:hidden;--ring:var(--ok)}
.zone.WARN{--ring:var(--warn)}.zone.CRIT{--ring:var(--crit)}.zone.OFFLINE{--ring:var(--off)}
.zone::before{content:"";position:absolute;left:0;right:0;top:0;height:5px;background:var(--ring)}
.zhead{display:flex;align-items:center;justify-content:space-between;padding:18px 18px 4px}
.zhead b{font-size:17px;letter-spacing:-.01em}
.zhead small{display:block;color:var(--mute);font-size:12px;font-weight:400}
.badge{font-size:12px;font-weight:700;letter-spacing:.04em;color:#fff;padding:5px 12px;border-radius:99px;background:var(--ring)}
.art{display:block;width:100%;height:auto;padding:4px 10px 0;transition:filter .4s,opacity .4s}
.zone.OFFLINE .art{filter:grayscale(1);opacity:.5}
.chips{display:grid;grid-template-columns:repeat(auto-fit,minmax(92px,1fr));gap:8px;padding:6px 16px 18px}
.chip{background:var(--chip);border-radius:12px;padding:8px 10px}
.chip span{display:block;font-size:11.5px;color:var(--mute)}
.chip strong{font-size:17px;letter-spacing:-.01em}
.chip em{font-style:normal;font-size:12px;color:var(--mute);margin-left:2px}
.on{color:var(--ok)}.bad{color:var(--crit)}
.panels{display:grid;grid-template-columns:repeat(auto-fit,minmax(310px,1fr));gap:18px;margin-top:18px}
.panel{background:var(--card);border:1px solid var(--line);border-radius:22px;box-shadow:var(--shadow);padding:16px 18px}
.panel h2{font-size:15px;margin:0 0 8px;display:flex;align-items:center;gap:8px}
ul{list-style:none;margin:0;padding:0;font-size:13.5px}
li{display:flex;gap:10px;padding:8px 0;border-top:1px solid var(--line);align-items:flex-start}
li:first-child{border-top:0}
li time{color:var(--mute);font-variant-numeric:tabular-nums;min-width:62px}
li .tag{font-size:11px;font-weight:700;padding:2px 8px;border-radius:99px;color:#fff;background:var(--crit)}
li .tag.cmd{background:#4c7fd6}
.empty{color:var(--mute)}
footer{margin-top:22px;text-align:center;color:var(--mute);font-size:12px}
/* ---------- SVG parts ---------- */
.t{fill:var(--text);font-family:system-ui,-apple-system,"Segoe UI",sans-serif}
.tm{fill:var(--mute);font-family:system-ui,-apple-system,"Segoe UI",sans-serif}
.big{font-size:22px;font-weight:700}.mid{font-size:13px;font-weight:600}.sm{font-size:10.5px}
.white{fill:#fff;font-family:system-ui,sans-serif;font-weight:600}
.glassfill{fill:rgba(160,215,235,.14)}
.stopsky1{stop-color:var(--sky1)}.stopsky2{stop-color:var(--sky2)}
.wall{fill:var(--wall)}.wall2{fill:var(--wall2)}
/* fish tank */
.fish{transform-box:fill-box;transform-origin:center;animation:swim 11s linear infinite}
.fish.f2{animation-duration:15s;animation-delay:-5s}
@keyframes swim{0%{transform:translateX(0) scaleX(1)}49%{transform:translateX(120px) scaleX(1)}50%{transform:translateX(120px) scaleX(-1)}99%{transform:translateX(0) scaleX(-1)}100%{transform:translateX(0) scaleX(1)}}
.sway{transform-box:fill-box;transform-origin:50% 100%;animation:sway 4s ease-in-out infinite alternate}
.sway.s2{animation-duration:5.5s;animation-delay:-2s}
@keyframes sway{from{transform:rotate(-5deg)}to{transform:rotate(5deg)}}
.bub{display:none;fill:rgba(255,255,255,.55);animation:rise 2.6s linear infinite}
.bub.b2{animation-delay:-.9s}.bub.b3{animation-delay:-1.7s}.bub.b4{animation-delay:-2.2s}
.pumpOn .bub{display:block}
@keyframes rise{0%{transform:translateY(0);opacity:0}15%{opacity:1}100%{transform:translateY(-120px);opacity:0}}
/* plant */
.plant{transform-box:fill-box;transform-origin:50% 100%;transition:transform .8s ease}
.leaf{transition:fill .8s}
.drop{display:none;fill:#5bb8e8;animation:fall 1.1s ease-in infinite}
.drop.d2{animation-delay:-.3s}.drop.d3{animation-delay:-.6s}.drop.d4{animation-delay:-.9s}
.dripOn .drop{display:block}
@keyframes fall{0%{transform:translateY(0);opacity:0}20%{opacity:1}100%{transform:translateY(46px);opacity:0}}
/* climate */
.sash{transform-origin:34px 91px;transition:transform 1s ease}
.winOpen .sash{transform:scaleX(.3) skewY(-8deg)}
.blades{transform-origin:240px 88px}
.fanOn .blades{animation:spin .7s linear infinite}
@keyframes spin{to{transform:rotate(360deg)}}
@media (prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}
</style></head><body>
<div class="wrap">
 <div class="hero">
  <div class="brand">
   <div class="logo"><svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M11 20A7 7 0 0 1 9.8 6.1C15.5 5 17 4.5 19 2c1 2 2 4.2 2 8 0 5.5-4.8 10-10 10Z"/><path d="M2 21c0-3 1.9-5.5 5-7"/></svg></div>
   <div><h1>Smart Aquaponics Greenhouse</h1><div class="sub">Live monitoring: fish tank, plant bed and climate</div></div>
  </div>
  <div class="live">
   <div class="pill" id="overall"><span class="dot"></span><span id="overallTxt">Connecting...</span></div>
   <div class="pill" id="status"><span class="dot"></span><span id="statusTxt">offline</span></div>
  </div>
 </div>

 <div class="zones">
  <!-- ================= FISH TANK ================= -->
  <section class="zone OFFLINE" id="z_FISH">
   <div class="zhead"><div><b>Fish tank</b><small id="s_FISH">Water quality and circulation</small></div><span class="badge" id="b_FISH">OFFLINE</span></div>
   <svg class="art" id="fishSvg" viewBox="0 0 320 232" role="img" aria-label="Fish tank">
    <defs>
     <linearGradient id="gWater" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#86d6f2"/><stop offset="1" stop-color="#2c82b8"/></linearGradient>
     <linearGradient id="gHeat" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffbf5a"/><stop offset="1" stop-color="#e5412b"/></linearGradient>
     <clipPath id="tankClip"><rect x="29" y="49" width="222" height="146" rx="10"/></clipPath>
     <g id="fishShape"><ellipse cx="0" cy="0" rx="15" ry="8.5"/><path d="M-12 0 L-26 -9 L-26 9 Z"/><path d="M-2 -8 Q4 -17 10 -7 Z" opacity=".8"/><circle cx="8" cy="-2" r="2.1" fill="#16222a"/></g>
    </defs>
    <ellipse cx="140" cy="212" rx="128" ry="8" fill="rgba(0,0,0,.14)"/>
    <rect x="24" y="44" width="232" height="156" rx="14" class="glassfill"/>
    <g clip-path="url(#tankClip)">
     <rect id="f_water" x="29" y="49" width="222" height="0" fill="url(#gWater)"/>
     <rect id="f_murk" x="29" y="49" width="222" height="0" fill="#9a7a3a" opacity="0"/>
     <rect x="29" y="178" width="222" height="17" fill="#bba886"/>
     <circle cx="48" cy="184" r="3" fill="#a08c6a"/><circle cx="90" cy="187" r="3.5" fill="#d3c3a2"/><circle cx="132" cy="183" r="3" fill="#a08c6a"/><circle cx="176" cy="188" r="3.5" fill="#d3c3a2"/><circle cx="214" cy="184" r="3" fill="#a08c6a"/>
     <path class="sway" d="M70 182 C60 160 80 148 68 120" stroke="#2f9e5b" stroke-width="6" fill="none" stroke-linecap="round"/>
     <path class="sway s2" d="M84 182 C94 164 78 150 90 128" stroke="#3db36b" stroke-width="5" fill="none" stroke-linecap="round"/>
     <path class="sway" d="M196 182 C186 166 204 154 192 132" stroke="#2f9e5b" stroke-width="6" fill="none" stroke-linecap="round"/>
     <g id="f_fishes">
      <g transform="translate(60,96)"><g class="fish f1"><use href="#fishShape" fill="#ff8c3d"/></g></g>
      <g transform="translate(70,138)"><g class="fish f2"><use href="#fishShape" fill="#ffd25a"/></g></g>
     </g>
     <rect x="54" y="178" width="14" height="8" rx="3" fill="#6c7a74"/>
     <circle class="bub b1" cx="61" cy="176" r="3"/><circle class="bub b2" cx="58" cy="176" r="2.2"/><circle class="bub b3" cx="64" cy="176" r="2.6"/><circle class="bub b4" cx="60" cy="176" r="1.8"/>
    </g>
    <rect x="224" y="62" width="9" height="104" rx="4.5" id="f_heat" fill="#6f7d77"/>
    <rect x="220" y="58" width="17" height="8" rx="3" fill="#3d4a45"/>
    <rect x="24" y="44" width="232" height="156" rx="14" fill="none" stroke="rgba(120,190,215,.85)" stroke-width="3"/>
    <rect x="18" y="36" width="244" height="11" rx="5.5" fill="#3a4a44"/>
    <g id="f_mark" style="transition:transform .6s ease"><line x1="256" x2="268" y1="0" y2="0" stroke="var(--mute)" stroke-width="2"/><text id="f_lvl" x="272" y="4" class="t mid">--</text></g>
    <text x="24" y="11" class="tm sm">WATER TEMPERATURE</text>
    <text id="f_temp2" x="24" y="32" class="t big">-- &#176;C</text>
    <g transform="translate(160,205)"><rect width="96" height="22" rx="11" fill="var(--chip)"/><circle id="f_pdot" cx="14" cy="11" r="5" fill="var(--off)"/><text x="26" y="15" class="t sm" style="font-weight:700">PUMP</text><text id="f_ptxt" x="68" y="15" class="tm sm">off</text></g>
    <g transform="translate(24,205)"><rect width="96" height="22" rx="11" fill="var(--chip)"/><circle id="f_hdot" cx="14" cy="11" r="5" fill="var(--off)"/><text x="26" y="15" class="t sm" style="font-weight:700">HEATER</text><text id="f_htxt" x="78" y="15" class="tm sm">off</text></g>
   </svg>
   <div class="chips" id="c_FISH"></div>
  </section>

  <!-- ================= PLANT BED ================= -->
  <section class="zone OFFLINE" id="z_PLANT">
   <div class="zhead"><div><b>Plant bed</b><small id="s_PLANT">Soil, light and irrigation</small></div><span class="badge" id="b_PLANT">OFFLINE</span></div>
   <svg class="art" id="plantSvg" viewBox="0 0 320 232" role="img" aria-label="Plant bed">
    <defs>
     <linearGradient id="gLight" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff2a6" stop-opacity=".95"/><stop offset="1" stop-color="#fff2a6" stop-opacity="0"/></linearGradient>
     <linearGradient id="gSky" x1="0" y1="0" x2="0" y2="1"><stop offset="0" class="stopsky1"/><stop offset="1" class="stopsky2"/></linearGradient>
    </defs>
    <rect x="10" y="10" width="300" height="212" rx="16" fill="url(#gSky)" opacity=".55"/>
    <polygon id="p_cone" points="74,38 246,38 292,172 28,172" fill="url(#gLight)" opacity="0"/>
    <text x="60" y="21" id="p_lampTxt" class="t mid">Grow lamp</text>
    <rect x="56" y="24" width="208" height="10" rx="5" fill="#4a5a53"/>
    <g id="p_bulbs" fill="#8c9a94"><rect x="78" y="34" width="26" height="6" rx="3"/><rect x="128" y="34" width="26" height="6" rx="3"/><rect x="178" y="34" width="26" height="6" rx="3"/><rect x="228" y="34" width="26" height="6" rx="3"/></g>
    <circle cx="288" cy="34" r="8" fill="#ffc933"/><g stroke="#ffc933" stroke-width="2" stroke-linecap="round"><line x1="288" y1="20" x2="288" y2="16"/><line x1="288" y1="48" x2="288" y2="52"/><line x1="274" y1="34" x2="270" y2="34"/><line x1="302" y1="34" x2="306" y2="34"/></g>
    <text id="p_lightTxt" x="304" y="68" text-anchor="end" class="t sm" style="font-weight:700">Light --</text>
    <rect x="40" y="100" width="240" height="5" rx="2.5" fill="#5f737b"/>
    <g fill="#4b5d65"><rect x="78" y="105" width="5" height="6" rx="1"/><rect x="138" y="105" width="5" height="6" rx="1"/><rect x="198" y="105" width="5" height="6" rx="1"/><rect x="258" y="105" width="5" height="6" rx="1"/></g>
    <circle class="drop d1" cx="80.5" cy="118" r="2.6"/><circle class="drop d2" cx="140.5" cy="118" r="2.6"/><circle class="drop d3" cx="200.5" cy="118" r="2.6"/><circle class="drop d4" cx="260.5" cy="118" r="2.6"/>
    <rect id="p_soil" x="36" y="170" width="248" height="44" rx="9" fill="#7a5a3f"/>
    <rect x="36" y="170" width="248" height="7" rx="3.5" fill="rgba(255,255,255,.12)"/>
    <g transform="translate(80,170)"><g class="plant"><path d="M0 0 C-2 -18 2 -34 0 -52" stroke="#2e8b4f" stroke-width="4" fill="none" stroke-linecap="round"/><ellipse class="leaf lf" cx="-12" cy="-26" rx="13" ry="6" transform="rotate(-28 -12 -26)"/><ellipse class="leaf lf" cx="12" cy="-38" rx="13" ry="6" transform="rotate(28 12 -38)"/><ellipse class="leaf lf" cx="0" cy="-56" rx="7" ry="11"/></g></g>
    <g transform="translate(140,170)"><g class="plant"><path d="M0 0 C-2 -18 2 -34 0 -52" stroke="#2e8b4f" stroke-width="4" fill="none" stroke-linecap="round"/><ellipse class="leaf lf" cx="-12" cy="-26" rx="13" ry="6" transform="rotate(-28 -12 -26)"/><ellipse class="leaf lf" cx="12" cy="-38" rx="13" ry="6" transform="rotate(28 12 -38)"/><ellipse class="leaf lf" cx="0" cy="-56" rx="7" ry="11"/></g></g>
    <g transform="translate(200,170)"><g class="plant"><path d="M0 0 C-2 -18 2 -34 0 -52" stroke="#2e8b4f" stroke-width="4" fill="none" stroke-linecap="round"/><ellipse class="leaf lf" cx="-12" cy="-26" rx="13" ry="6" transform="rotate(-28 -12 -26)"/><ellipse class="leaf lf" cx="12" cy="-38" rx="13" ry="6" transform="rotate(28 12 -38)"/><ellipse class="leaf lf" cx="0" cy="-56" rx="7" ry="11"/></g></g>
    <g transform="translate(260,170)"><g class="plant"><path d="M0 0 C-2 -18 2 -34 0 -52" stroke="#2e8b4f" stroke-width="4" fill="none" stroke-linecap="round"/><ellipse class="leaf lf" cx="-12" cy="-26" rx="13" ry="6" transform="rotate(-28 -12 -26)"/><ellipse class="leaf lf" cx="12" cy="-38" rx="13" ry="6" transform="rotate(28 12 -38)"/><ellipse class="leaf lf" cx="0" cy="-56" rx="7" ry="11"/></g></g>
    <text id="p_soilTxt" x="160" y="200" text-anchor="middle" class="white" style="font-size:14px">Soil --</text>
    <g transform="translate(24,60)"><rect width="96" height="22" rx="11" fill="var(--chip)"/><circle id="p_pdot" cx="14" cy="11" r="5" fill="var(--off)"/><text x="26" y="15" class="t sm" style="font-weight:700">PUMP</text><text id="p_ptxt" x="68" y="15" class="tm sm">off</text></g>
   </svg>
   <div class="chips" id="c_PLANT"></div>
  </section>

  <!-- ================= CLIMATE ================= -->
  <section class="zone OFFLINE" id="z_CLIM">
   <div class="zhead"><div><b>Climate</b><small id="s_CLIM">Air, ventilation and window</small></div><span class="badge" id="b_CLIM">OFFLINE</span></div>
   <svg class="art" id="climSvg" viewBox="0 0 320 232" role="img" aria-label="Greenhouse climate">
    <defs>
     <linearGradient id="gView" x1="0" y1="0" x2="0" y2="1"><stop offset="0" class="stopsky1"/><stop offset="1" class="stopsky2"/></linearGradient>
    </defs>
    <rect x="10" y="10" width="300" height="212" rx="16" class="wall"/>
    <rect x="34" y="36" width="120" height="110" rx="4" fill="url(#gView)"/>
    <ellipse cx="70" cy="68" rx="20" ry="8" fill="rgba(255,255,255,.8)"/><ellipse cx="84" cy="64" rx="14" ry="7" fill="rgba(255,255,255,.8)"/>
    <path d="M34 146 L34 124 Q70 100 104 122 Q130 108 154 124 L154 146 Z" fill="#5fae6e" opacity=".85"/>
    <g class="sash"><rect x="34" y="36" width="120" height="110" rx="4" fill="rgba(190,225,240,.40)" stroke="#8a9a93" stroke-width="5"/><line x1="94" y1="38" x2="94" y2="144" stroke="#8a9a93" stroke-width="3"/><line x1="36" y1="91" x2="152" y2="91" stroke="#8a9a93" stroke-width="3"/></g>
    <rect x="31" y="33" width="126" height="116" rx="6" fill="none" stroke="#7c8c85" stroke-width="3"/>
    <text id="c_winTxt" x="94" y="166" text-anchor="middle" class="t mid">Window --</text>
    <circle cx="240" cy="88" r="50" class="wall2" stroke="#8a9a93" stroke-width="3"/>
    <g id="c_blades" class="blades"><g fill="#6e8f86"><ellipse cx="240" cy="62" rx="10" ry="24"/><ellipse cx="240" cy="62" rx="10" ry="24" transform="rotate(90 240 88)"/><ellipse cx="240" cy="62" rx="10" ry="24" transform="rotate(180 240 88)"/><ellipse cx="240" cy="62" rx="10" ry="24" transform="rotate(270 240 88)"/></g></g>
    <circle cx="240" cy="88" r="7" fill="#3d4a45"/>
    <circle cx="240" cy="88" r="44" fill="none" stroke="#8a9a93" stroke-width="1.5" stroke-dasharray="3 5"/>
    <text id="c_fanTxt" x="240" y="156" text-anchor="middle" class="t mid">Fan --</text>
    <text x="34" y="184" class="tm sm">AIR TEMPERATURE</text>
    <text id="c_temp" x="34" y="206" class="t big">-- &#176;C</text>
    <rect x="34" y="212" width="132" height="6" rx="3" fill="var(--chip)"/><rect id="c_bar" x="34" y="212" width="0" height="6" rx="3" fill="#1f9d6b" style="transition:width .6s,fill .6s"/>
    <text x="196" y="184" class="tm sm">HUMIDITY</text>
    <text id="c_hum" x="196" y="206" class="t big">--%</text>
    <path d="M296 190 q-8 11 -8 17 a8 8 0 0 0 16 0 q0 -6 -8 -17z" fill="#5bb8e8"/>
   </svg>
   <div class="chips" id="c_CLIM"></div>
  </section>
 </div>

 <div class="panels">
  <div class="panel"><h2>&#9888;&#65039; Alerts</h2><ul id="alerts"><li class="empty">No alerts yet</li></ul></div>
  <div class="panel"><h2>&#128225; Hub commands</h2><ul id="cmds"><li class="empty">None yet</li></ul></div>
 </div>
 <footer>Smart Aquaponics Greenhouse &middot; SimulIDE simulation &middot; Arduino zones, Mega hub, Python bridge</footer>
</div>
<script>
var SPEC={
 FISH:[["temp","Water temp","\u00b0C"],["lvl","Water level","%"],["turb","Turbidity",""],["ph","pH",""],["heat","Heater","onoff"],["pump","Pump","onoff"],["fault","Pump fault","fault"]],
 PLANT:[["soil","Soil moisture","%"],["ph","Soil pH",""],["light","Light","%"],["pump","Irrigation","onoff"],["lamp","Grow lamp","%"]],
 CLIM:[["temp","Air temp","\u00b0C"],["hum","Humidity","%"],["fan","Fan","onoff"],["win","Window","openclosed"]]
};
var OFFLINE_AFTER=15;
function $(id){return document.getElementById(id);}
function num(f,k,d){var v=parseFloat(f[k]);return isNaN(v)?(d||0):v;}
function clamp(v,a,b){return Math.max(a,Math.min(b,v));}
function esc(s){return String(s).replace(/[&<>]/g,function(c){return {"&":"&amp;","<":"&lt;",">":"&gt;"}[c];});}
function fmt(v,u){
 if(u==="onoff")return v==="1"?'<strong class="on">ON</strong>':'<strong>off</strong>';
 if(u==="openclosed")return v==="1"?'<strong class="on">OPEN</strong>':'<strong>closed</strong>';
 if(u==="fault")return v==="1"?'<strong class="bad">FAULT</strong>':'<strong>none</strong>';
 return '<strong>'+esc(v)+'</strong>'+(u?'<em>'+u+'</em>':'');
}
function hex2rgb(h){return [parseInt(h.substr(1,2),16),parseInt(h.substr(3,2),16),parseInt(h.substr(5,2),16)];}
function mix(a,b,t){var A=hex2rgb(a),B=hex2rgb(b);return 'rgb('+A.map(function(x,i){return Math.round(x+(B[i]-x)*t);}).join(',')+')';}

/* ---------- fish tank ---------- */
function updFish(f,st){
 var lvl=clamp(num(f,"lvl"),0,100),h=146*lvl/100,y=195-h,turb=clamp(num(f,"turb"),0,100);
 $("f_water").setAttribute("y",y);$("f_water").setAttribute("height",h);
 $("f_murk").setAttribute("y",y);$("f_murk").setAttribute("height",h);$("f_murk").setAttribute("opacity",(turb/100*0.7).toFixed(2));
 $("f_fishes").style.opacity=lvl>25?1:0;$("f_fishes").style.transition="opacity .6s";
 $("f_mark").style.transform="translateY("+(y)+"px)";
 $("f_lvl").textContent=Math.round(lvl)+"%";
 $("f_temp2").innerHTML=num(f,"temp").toFixed(1)+" &#176;C";
 var pump=f.pump==="1",heat=f.heat==="1";
 $("fishSvg").classList.toggle("pumpOn",pump);
 $("f_heat").setAttribute("fill",heat?"url(#gHeat)":"#6f7d77");
 $("f_pdot").setAttribute("fill",pump?"#1f9d6b":"#8a948e");$("f_ptxt").textContent=pump?"ON":"off";
 $("f_hdot").setAttribute("fill",heat?"#e5412b":"#8a948e");$("f_htxt").textContent=heat?"ON":"off";
}
/* ---------- plant bed ---------- */
function updPlant(f,st){
 var soil=clamp(num(f,"soil"),0,100),lamp=clamp(num(f,"lamp"),0,100),light=clamp(num(f,"light"),0,100);
 $("p_soil").setAttribute("fill",mix("#c8a279","#4a3425",soil/100));
 $("p_soilTxt").textContent="Soil moisture "+Math.round(soil)+"%";
 var leaf=st==="CRIT"?"#a5703b":(st==="WARN"?"#c8b02c":"#3fa85f");
 var sc=0.72+0.28*clamp(soil,0,70)/70;
 var leaves=document.querySelectorAll("#plantSvg .lf"),i;
 for(i=0;i<leaves.length;i++)leaves[i].setAttribute("fill",leaf);
 var plants=document.querySelectorAll("#plantSvg .plant");
 for(i=0;i<plants.length;i++)plants[i].style.transform="scale("+sc.toFixed(2)+")";
 $("p_cone").setAttribute("opacity",(lamp/100*0.75).toFixed(2));
 $("p_bulbs").setAttribute("fill",lamp>0?"#fff1a0":"#8c9a94");
 $("p_lampTxt").textContent="Grow lamp "+Math.round(lamp)+"%";
 $("p_lightTxt").textContent="Light "+Math.round(light)+"%";
 var pump=f.pump==="1";
 $("plantSvg").classList.toggle("dripOn",pump);
 $("p_pdot").setAttribute("fill",pump?"#1f9d6b":"#8a948e");$("p_ptxt").textContent=pump?"ON":"off";
}
/* ---------- climate ---------- */
function updClim(f,st){
 var t=num(f,"temp"),h=num(f,"hum");
 $("c_temp").innerHTML=t.toFixed(1)+" &#176;C";
 $("c_hum").textContent=Math.round(h)+"%";
 var bar=$("c_bar");bar.setAttribute("width",(132*clamp((t-10)/30,0,1)).toFixed(1));
 bar.setAttribute("fill",t<18?"#3b8fd9":(t<28?"#1f9d6b":(t<35?"#e29a12":"#df4b4b")));
 var fan=f.fan==="1",win=f.win==="1";
 $("climSvg").classList.toggle("fanOn",fan);$("climSvg").classList.toggle("winOpen",win);
 $("c_fanTxt").textContent="Fan "+(fan?"ON":"off");
 $("c_winTxt").textContent="Window "+(win?"OPEN":"closed");
}
var UPD={FISH:updFish,PLANT:updPlant,CLIM:updClim};

function tick(){
 fetch("/data",{cache:"no-store"}).then(function(r){return r.json();}).then(function(d){
  var worst="OK",off=0,zs=["FISH","PLANT","CLIM"];
  zs.forEach(function(z){
   var info=d.zones[z],st="OFFLINE",f={};
   if(info){f=info.fields;if(info.age<=OFFLINE_AFTER)st=f.state||"OK";}
   if(st==="OFFLINE")off++;
   else if(st==="CRIT")worst="CRIT";
   else if(st==="WARN"&&worst!=="CRIT")worst="WARN";
   $("z_"+z).className="zone "+st;
   $("b_"+z).textContent=st;
   var sm=$("s_"+z);if(sm){var base=sm.getAttribute("data-b");if(base===null){base=sm.textContent;sm.setAttribute("data-b",base);}
    sm.textContent=base+(f.sim?"  \u00b7  manual: "+f.sim.split("+").join(", "):"");}
   if(info){
    try{UPD[z](f,st);}catch(e){console.error(z,e);}
    $("c_"+z).innerHTML=SPEC[z].filter(function(x){return x[0] in f;}).map(function(x){
     return '<div class="chip"><span>'+x[1]+'</span>'+fmt(f[x[0]],x[2])+'</div>';}).join("");
   }
  });
  var ov=$("overall");ov.className="pill "+(off===3?"":worst);
  $("overallTxt").textContent=off===3?"Waiting for data":(worst==="OK"?"All systems normal":(worst==="WARN"?"Attention: warning":"Critical alert"));
  $("alerts").innerHTML=d.alerts.length?d.alerts.map(function(a){return '<li><time>'+a.t+'</time><span class="tag">'+esc(a.zone)+'</span><span>'+esc(a.msg)+'</span></li>';}).join(""):'<li class="empty">No alerts yet</li>';
  $("cmds").innerHTML=d.cmds.length?d.cmds.map(function(a){return '<li><time>'+a.t+'</time><span class="tag cmd">CMD</span><span>'+esc(a.msg.replace(/^CMD,/,""))+'</span></li>';}).join(""):'<li class="empty">None yet</li>';
  $("status").className="pill live-on";$("statusTxt").textContent="live \u00b7 "+new Date().toLocaleTimeString();
 }).catch(function(){
  $("status").className="pill";$("statusTxt").textContent="server unreachable";
 });
}
tick();setInterval(tick,1000);
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path.startswith("/data"):
            now = time.time()
            with lock:
                zs = {k: {"fields": dict(v["fields"]), "age": round(now - v["ts"], 1)} for k, v in zones.items()}
                real_f = {k: dict(v["fields"]) for k, v in zones.items() if now - v["ts"] <= 15}
                for zk, ff in list(effective.items()):
                    zs[zk] = {"fields": dict(ff), "age": 0.0}
                out = {"zones": zs, "real": real_f,
                       "overrides": {zk: dict(dd) for zk, dd in sim_over.items() if dd},
                       "hw_ok": bool(hardware_ok()),
                       "alerts": list(alerts), "cmds": list(cmds),
                       "mode": "demo" if DEMO else "serial", "serial_ok": DEMO or ser_ref is not None,
                       "rx_age": round(now - last_rx, 1) if last_rx else None,
                       "acks": list(acks)[:12], "hubacks": list(hubacks)[:12], "hub_ver": ("demo" if DEMO else hub_ver),
                       "sim_error": last_sim_error, "queued": sim_q.qsize()}
            body = json.dumps(out).encode()
            ctype = "application/json"
        elif self.path in ("/", "/index.html"):
            body = PAGE.encode("utf-8")
            ctype = "text/html; charset=utf-8"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)


def _post_sim(self):
    if self.path != "/sim":
        self.send_error(404)
        return
    if self.client_address[0] not in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
        self.send_error(403, "the control panel only works from this PC")
        return
    try:
        n = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(n) or b"{}")
        res = apply_sim(payload)
        out, code = {"ok": True, "line": res["line"], "hardware": res["hardware"]}, 200
    except Exception as e:
        out, code = {"ok": False, "error": str(e)}, 400
    body = json.dumps(out).encode()
    self.send_response(code)
    self.send_header("Content-Type", "application/json")
    self.send_header("Content-Length", str(len(body)))
    self.end_headers()
    self.wfile.write(body)


Handler.do_POST = _post_sim


class QuietServer(ThreadingHTTPServer):
    """Ignore phones that close a connection mid-request (harmless)."""
    daemon_threads = True

    def handle_error(self, request, client_address):
        import sys
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionResetError, BrokenPipeError, ConnectionAbortedError)):
            return
        super().handle_error(request, client_address)


def local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        s.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM11", help="serial port, the free end of the SerialLoom pair")
    ap.add_argument("--baud", type=int, default=9600)
    ap.add_argument("--http", type=int, default=8000, help="dashboard web port")
    ap.add_argument("--demo", action="store_true", help="fake data, no serial needed")
    a = ap.parse_args()
    DEMO = a.demo

    target = demo_loop if a.demo else (lambda: serial_loop(a.port, a.baud))
    threading.Thread(target=target, daemon=True).start()
    if not a.demo:
        threading.Thread(target=writer_loop, daemon=True).start()
    threading.Thread(target=twin_loop, daemon=True).start()

    print(f"Dashboard on this PC:  http://localhost:{a.http}")
    print(f"Dashboard on phone:    http://{local_ip()}:{a.http}   (same WiFi)")
    print("Control panel:           python control_panel.py   (separate window, this PC only)")
    print("Ctrl+C to stop")
    try:
        QuietServer(("0.0.0.0", a.http), Handler).serve_forever()
    except KeyboardInterrupt:
        pass
