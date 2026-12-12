#!/usr/bin/env python3
"""
Tester sieci – testy radiowe: Wi-Fi (skan otoczenia, autotest połączenia) i Bluetooth (skan).

Uruchamiany jako root przez interfejs (reguły sudo z install.sh, tylko te dokładne polecenia):
  radio_autotest.py --wifi-scan     skan sieci Wi-Fi, jeden obiekt JSON
  radio_autotest.py --wifi-stream   autotest bieżącego połączenia Wi-Fi (JSON Lines jak LAN)
  radio_autotest.py --bt-scan       skan urządzeń Bluetooth, jeden obiekt JSON

Ręcznie (w terminalu):  sudo python3 radio_autotest.py --wifi-scan | python3 -m json.tool
"""

import argparse
import concurrent.futures as cf
import json
import os
import re
import sys
import time
from dataclasses import asdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lan_autotest as L  # noqa: E402  (testy L3/L4, Result, run, oui_vendor)

WIFI_IF = "wlan0"
BT_SCAN_S = 12
OK, WARN, FAIL, SKIP = L.OK, L.WARN, L.FAIL, L.SKIP
Result = L.Result
run = L.run


# ================================================================== Wi-Fi: skan
def freq_to_channel(f):
    if f == 2484:
        return 14
    if 2412 <= f <= 2472:
        return (f - 2407) // 5
    if 5150 <= f <= 5925:
        return (f - 5000) // 5
    if 5955 <= f <= 7115:
        return (f - 5950) // 5
    return None


def band_of(f):
    return "2,4 GHz" if f < 3000 else "5 GHz" if f < 5950 else "6 GHz"


def _security(block):
    rsn = re.search(r"\tRSN:(.*?)(?=\n\t\S|\Z)", block, re.S)
    wpa = re.search(r"\tWPA:(.*?)(?=\n\t\S|\Z)", block, re.S)
    privacy = re.search(r"capability:.*Privacy", block)
    tkip = False
    ft = False
    if rsn:
        auth = re.search(r"Authentication suites:\s*(.+)", rsn.group(1))
        auth = auth.group(1).split() if auth else []
        pair = re.search(r"Pairwise ciphers:\s*(.+)", rsn.group(1))
        tkip = bool(pair and "TKIP" in pair.group(1))
        ft = any(a.startswith("FT/") for a in auth)
        base = {a.split("/")[-1] if a.startswith("FT/") else a for a in auth}
        if "IEEE" in " ".join(auth) or "802.1X" in " ".join(auth):
            sec = "WPA2/3-Enterprise"
        elif "SAE" in base and "PSK" in base:
            sec = "WPA2/WPA3"
        elif "SAE" in base:
            sec = "WPA3"
        elif "OWE" in base:
            sec = "OWE (szyfr. bez hasła)"
        else:
            sec = "WPA2"
        mfp = "wymagane" if "MFP-required" in rsn.group(1) else \
              "dostępne" if "MFP-capable" in rsn.group(1) else "brak"
    elif wpa:
        sec, mfp, tkip = "WPA (stare)", "brak", True
    elif privacy:
        sec, mfp = "WEP (niebezpieczne)", "brak"
    else:
        sec, mfp = "otwarta", "brak"
    return sec, mfp, tkip, ft


def parse_iw_scan(text):
    nets = []
    for block in re.split(r"\n(?=BSS [0-9a-f:]{17})", text):
        m = re.match(r"BSS ([0-9a-f:]{17})", block)
        if not m:
            continue
        d = {"bssid": m.group(1)}
        f = re.search(r"\tfreq:\s*([\d.]+)", block)
        d["freq"] = int(float(f.group(1))) if f else 0
        d["channel"] = freq_to_channel(d["freq"])
        d["band"] = band_of(d["freq"]) if d["freq"] else "?"
        s = re.search(r"\tsignal:\s*(-?[\d.]+) dBm", block)
        d["signal"] = round(float(s.group(1))) if s else None
        ss = re.search(r"\tSSID: ?(.*)", block)
        ssid = ss.group(1).strip() if ss else ""
        d["ssid"] = "" if (not ssid or set(ssid) <= {"\\", "x", "0"}) else ssid
        d["hidden"] = not d["ssid"]
        # szerokość kanału
        width = 20
        if re.search(r"secondary channel offset:\s*(above|below)", block):
            width = 40
        vw = re.search(r"VHT operation:.*?channel width:\s*(\d)", block, re.S)
        if vw and vw.group(1) in ("1", "2", "3"):
            width = {"1": 80, "2": 160, "3": 160}[vw.group(1)]
        d["width"] = width
        d["standard"] = ("Wi-Fi 7" if "EHT capabilities" in block else
                         "Wi-Fi 6" if "HE capabilities" in block else
                         "Wi-Fi 5" if "VHT capabilities" in block else
                         "Wi-Fi 4" if "HT capabilities" in block else "starszy (a/b/g)")
        d["security"], d["pmf"], d["tkip"], ft = _security(block)
        d["wps"] = "\tWPS:" in block
        d["k"] = "RM enabled capabilities" in block
        d["v"] = "BSS Transition" in block
        d["r"] = ft or "Mobility domain" in block
        st = re.search(r"station count:\s*(\d+)", block)
        ut = re.search(r"channel utili[sz]ation:\s*(\d+)/255", block)
        d["stations"] = int(st.group(1)) if st else None
        d["utilization_pct"] = round(int(ut.group(1)) * 100 / 255) if ut else None
        d["vendor"] = ap_vendor(d["bssid"])
        d["connected"] = "-- associated" in block.split("\n", 1)[0]
        d["warnings"] = wifi_warnings(d)
        nets.append(d)
    nets.sort(key=lambda n: (n["signal"] is None, -(n["signal"] or -200)))
    return nets


def ap_vendor(bssid):
    """Punkty dostępowe nadające kilka sieci używają „lokalnych” BSSID (bit 0x02) –
    producenta szukamy wtedy po adresie z wyzerowanym tym bitem."""
    try:
        b0 = int(bssid[:2], 16)
    except ValueError:
        return ""
    if b0 & 0x02:
        base = f"{b0 & ~0x02:02x}" + bssid[2:]
        v = L.oui_vendor(base)
        return f"{v} (wirtualny AP)" if v and v != "losowy MAC" else "wirtualny AP"
    return L.oui_vendor(bssid)


def wifi_warnings(d):
    w = []
    if d["security"].startswith(("otwarta", "WEP", "WPA (")):
        w.append(d["security"])
    if d.get("tkip") and not d["security"].startswith("WPA ("):
        w.append("TKIP")
    if d.get("wps"):
        w.append("WPS włączone")
    if d["band"] == "2,4 GHz" and d["width"] >= 40:
        w.append("40 MHz w 2,4 GHz")
    if d["channel"] and d["band"] == "2,4 GHz" and d["channel"] not in (1, 6, 11, 13):
        w.append(f"kanał {d['channel']} zachodzi na sąsiednie")
    if d.get("hidden"):
        w.append("ukryta nazwa")
    return w


def _covered_5g(ch, width):
    blocks80 = [(36, 48), (52, 64), (100, 112), (116, 128), (132, 144), (149, 161)]
    if width >= 80:
        for a, b in blocks80:
            if a <= ch <= b:
                if width >= 160 and a in (36, 100):
                    return list(range(a, a + 29, 4))
                if width >= 160 and a in (52, 116):
                    return list(range(a - 16, a + 13, 4))
                return list(range(a, b + 1, 4))
    if width == 40:
        base = ch - ((ch - 36) % 8) if ch < 149 else ch - ((ch - 149) % 8)
        return [base, base + 4]
    return [ch]


def channel_advice(nets):
    """Najmniej zajęty kanał: 2,4 GHz spośród 1/6/11, 5 GHz spośród 36–48 (bez DFS).
    Waga sieci rośnie z siłą sygnału."""
    def weight(n):
        return max(0, (n["signal"] or -100) + 95)

    score24 = {c: 0 for c in (1, 6, 11)}
    score5 = {c: 0 for c in (36, 40, 44, 48)}
    for n in nets:
        ch = n["channel"]
        if not ch:
            continue
        if n["band"] == "2,4 GHz":
            span = 2 if n["width"] >= 40 else 0
            for c in score24:
                if abs(c - ch) <= 4 + span * 2:
                    score24[c] += weight(n)
        elif n["band"] == "5 GHz":
            for c in _covered_5g(ch, n["width"]):
                if c in score5:
                    score5[c] += weight(n)
    count = {}
    for n in nets:
        count[n["band"]] = count.get(n["band"], 0) + 1
    return {"best24": min(score24, key=score24.get), "best5": min(score5, key=score5.get),
            "score24": score24, "score5": score5, "per_band": count}


def iw_scan(ifname=WIFI_IF):
    run(["rfkill", "unblock", "wifi"])
    run(["ip", "link", "set", ifname, "up"])
    for attempt in range(3):
        rc, out = run(["iw", "dev", ifname, "scan"], timeout=25)
        if rc == 0 and "BSS " in out:
            return out
        time.sleep(2)                    # „Device or resource busy” – trwa inny skan
    return ""


def reg_country():
    rc, out = run(["iw", "reg", "get"])
    m = re.search(r"country (\w\w):", out)
    return m.group(1) if m else "?"


def wifi_scan():
    t0 = time.monotonic()
    nets = parse_iw_scan(iw_scan())
    country = reg_country()
    res = {"type": "wifi_scan", "networks": nets, "country": country,
           "duration_s": round(time.monotonic() - t0, 1)}
    res.update(channel_advice(nets))
    if country in ("00", "?"):
        res["note"] = "kraj Wi-Fi nieustawiony – część kanałów 5 GHz może być niewidoczna (raspi-config → Localisation → WLAN Country)"
    return res


# ================================================================== Wi-Fi: autotest
def iw_link(ifname):
    rc, out = run(["iw", "dev", ifname, "link"])
    if "Not connected" in out or "Connected to" not in out:
        return None
    d = {}
    m = re.search(r"Connected to ([0-9a-f:]{17})", out)
    d["bssid"] = m.group(1) if m else None
    for key, rx in (("ssid", r"SSID: (.*)"), ("freq", r"freq: ([\d.]+)"),
                    ("signal", r"signal: (-?\d+) dBm"), ("rx", r"rx bitrate: (.*)"),
                    ("tx", r"tx bitrate: (.*)"), ("beacon_int", r"beacon int: (\d+)"),
                    ("dtim", r"dtim period: (\d+)")):
        m = re.search(rx, out)
        d[key] = m.group(1).strip() if m else None
    if d["freq"]:
        d["freq"] = int(float(d["freq"]))
    if d["signal"]:
        d["signal"] = int(d["signal"])
    rc, out = run(["iw", "dev", ifname, "station", "dump"])
    for key, rx in (("signal_avg", r"signal avg:\s*(-?\d+)"), ("tx_retries", r"tx retries:\s*(\d+)"),
                    ("tx_failed", r"tx failed:\s*(\d+)"), ("tx_packets", r"tx packets:\s*(\d+)"),
                    ("connected_s", r"connected time:\s*(\d+)")):
        m = re.search(rx, out)
        d[key] = int(m.group(1)) if m else None
    return d


def _rate(s):
    """'433.3 MBit/s VHT-MCS 9 80MHz short GI VHT-NSS 1' -> (433.3, 'VHT-MCS 9 · 80MHz · NSS 1')"""
    if not s:
        return None, ""
    m = re.match(r"([\d.]+) MBit/s(.*)", s)
    if not m:
        return None, s
    rest = m.group(2)
    if not rest.strip():
        return float(m.group(1)), ""
    parts = []
    mcs = re.search(r"((?:EHT|HE|VHT)-MCS \d+|MCS \d+)", rest)
    if mcs:
        parts.append(mcs.group(1))
    w = re.search(r"(\d+)MHz", rest)
    parts.append(f"{w.group(1)} MHz" if w else "20 MHz")
    nss = re.search(r"NSS (\d)", rest)
    if nss:
        parts.append(f"NSS {nss.group(1)}")
    return float(m.group(1)), " · ".join(parts)


def signal_quality(dbm):
    if dbm is None:
        return "?", FAIL
    if dbm >= -55:
        return "bardzo dobry", OK
    if dbm >= -67:
        return "dobry", OK
    if dbm >= -75:
        return "słaby", WARN
    return "bardzo słaby", FAIL


def t_wifi_signal(link):
    q, st = signal_quality(link["signal"])
    det = {"signal_dbm": link["signal"], "signal_avg_dbm": link.get("signal_avg"),
           "power_save": f"było: {link.get('power_save_before', '?')}, na czas testu: wyłączone",
           "bt_during_test": "wyłączony na czas testu (wspólne radio z Wi-Fi)",
           "quality": q, "note": "≥ −67 dBm wystarcza do rozmów wideo, poniżej −75 dBm połączenie się rwie"}
    r = Result("L1", "Sygnał", st, f"{link['signal']} dBm · {q}", det)
    r.short = f"{link['signal']} dBm\n{q}" + (f"\nśr. {link['signal_avg']} dBm" if link.get("signal_avg") else "")
    return r


def t_wifi_rate(link):
    tx, txd = _rate(link.get("tx"))
    rx, rxd = _rate(link.get("rx"))
    retr = link.get("tx_retries")
    pk = link.get("tx_packets") or 0
    retry_pct = round(retr * 100 / pk, 1) if retr is not None and pk > 50 else None
    st = OK
    if tx is not None and tx < 50:
        st = WARN
    if retry_pct is not None and retry_pct > 15:
        st = WARN
    det = {"tx_rate": link.get("tx"), "rx_rate": link.get("rx"), "tx_retries": retr,
           "tx_failed": link.get("tx_failed"), "retry_pct": retry_pct}
    r = Result("L1", "Prędkość", st, f"tx {tx or '?'} / rx {rx or '?'} Mb/s", det)
    det["note"] = "rx to prędkość ostatniej odebranej ramki – przy małym ruchu bywa niska (ramki zarządzania)"
    mcs = txd.split(" · ")[0] if txd and "MCS" in txd else ""
    r.short = "\n".join(x for x in (f"tx {tx:g} Mb/s" if tx else "tx ?",
                                    f"rx {rx:g} Mb/s (ost.)" if rx else "rx ?",
                                    mcs,
                                    f"powtórzenia {retry_pct:g}%".replace(".", ",") if retry_pct is not None else "") if x)
    return r


def _match(link, nets):
    return next((n for n in nets if n["bssid"] == link.get("bssid")), None)


def t_wifi_channel(link, nets):
    f = link.get("freq") or 0
    ch = freq_to_channel(f)
    me = _match(link, nets) or {}
    width = me.get("width") or "?"
    band = band_of(f) if f else "?"
    same = [n for n in nets if n["band"] == band and n["bssid"] != link.get("bssid")
            and n["channel"] and ch and (abs(n["channel"] - ch) <= 4 if band == "2,4 GHz" else n["channel"] == ch)]
    strong = [n for n in same if (n["signal"] or -100) >= -75]
    st = WARN if (band == "2,4 GHz" and len(strong) >= 4) else OK
    det = {"channel": ch, "band": band, "freq_mhz": f, "width_mhz": width, "bssid": link.get("bssid"),
           "ap_vendor": ap_vendor(link.get("bssid") or ""), "standard": me.get("standard"),
           "beacon_int": link.get("beacon_int"), "dtim": link.get("dtim"),
           "neighbours_same_channel": len(same), "neighbours_strong": len(strong),
           "stations": me.get("stations"), "utilization_pct": me.get("utilization_pct")}
    r = Result("L1", "Kanał", st, f"kanał {ch} · {band} · {width} MHz", det)
    r.short = "\n".join(x for x in (f"kanał {ch} · {band}", f"{width} MHz · {me.get('standard') or ''}".rstrip(" ·"),
                                    f"sąsiedzi: {len(same)} ({len(strong)} silnych)",
                                    f"zajętość {me['utilization_pct']}%" if me.get("utilization_pct") is not None else "",
                                    f"klienci AP: {me['stations']}" if me.get("stations") is not None else "") if x)
    return r


def t_wifi_security(link, nets):
    me = _match(link, nets)
    if not me:
        return Result("L2", "Zabezpieczenia", WARN, "punkt dostępowy nie znaleziony w skanie", {})
    st = OK
    if me["security"].startswith(("otwarta", "WEP")):
        st = FAIL
    elif me["security"].startswith("WPA (") or me["tkip"] or me["wps"]:
        st = WARN
    det = {"security": me["security"], "pmf": me["pmf"], "tkip": "tak" if me["tkip"] else "nie",
           "wps": "włączone" if me["wps"] else "wyłączone", "warnings": ", ".join(me["warnings"]) or "brak"}
    r = Result("L2", "Zabezpieczenia", st, me["security"], det)
    r.short = "\n".join(x for x in (me["security"], f"PMF: {me['pmf']}",
                                    "WPS włączone!" if me["wps"] else "WPS wyłączone",
                                    "TKIP!" if me["tkip"] else "") if x)
    return r


def t_wifi_roaming(link, nets):
    me = _match(link, nets) or {}
    ssid = link.get("ssid")
    others = [n for n in nets if n["ssid"] == ssid and n["bssid"] != link.get("bssid")]
    best = max(others, key=lambda n: n["signal"] or -200) if others else None
    st = OK
    note = None
    if best and link.get("signal") is not None and (best["signal"] or -200) - link["signal"] >= 8:
        st = WARN
        note = (f"inny punkt tej sieci ({best['bssid']}, kanał {best['channel']}) ma sygnał "
                f"o {best['signal'] - link['signal']} dB lepszy – tester „przykleił się” do słabszego AP")
    kvr = "/".join("tak" if me.get(x) else "nie" for x in ("k", "v", "r"))
    det = {"other_aps": "; ".join(f"{n['bssid']} k.{n['channel']} {n['signal']} dBm" for n in others) or "brak",
           "roaming_kvr": kvr}
    if note:
        det["note"] = note
    r = Result("L2", "Roaming", st, f"{len(others)} innych AP tej sieci", det)
    r.short = "\n".join(x for x in (f"{len(others)} innych AP",
                                    f"najlepszy {best['signal']} dBm" if best else "",
                                    f"k/v/r: {kvr}", "lepszy AP obok!" if note else "") if x)
    return r


WIFI_PLAN = [("L1", "Sygnał"), ("L1", "Prędkość"), ("L1", "Kanał"), ("L2", "Zabezpieczenia"),
             ("L2", "Roaming"), ("L2", "Serwery DHCP"), ("L2", "Sąsiedzi (ARP)"), ("L3", "Adres IP"),
             ("L3", "Brama"), ("L3", "DNS"), ("L3", "Internet"), ("L4", "Porty TCP")]


def wifi_autotest(emit, ifname=WIFI_IF):
    t_start = time.monotonic()

    def timed(fn, *a):
        t0 = time.monotonic()
        try:
            r = fn(*a)
        except Exception as e:  # noqa: BLE001
            r = Result("?", getattr(fn, "__name__", "?"), FAIL, f"wyjątek: {e}")
        r.duration_s = round(time.monotonic() - t0, 2)
        if not r.short:
            r.short = L.shorten(r)
        return r

    link = iw_link(ifname)
    if not link:
        for i, (layer, name) in enumerate(WIFI_PLAN):
            r = Result(layer, name, FAIL if i == 0 else SKIP,
                       "brak połączenia Wi-Fi" if i == 0 else "brak połączenia")
            r.short = "brak połączenia\nWi-Fi" if i == 0 else "brak połączenia"
            emit(i, r)
        return time.monotonic() - t_start

    # Oszczędzanie energii karty Wi-Fi (domyślnie włączone w Raspberry Pi) daje skoki
    # opóźnień do ~300 ms i gubienie pingów – na czas testu wyłączamy je.
    rc, ps = run(["iw", "dev", ifname, "get", "power_save"])
    ps_was = "on" if "on" in ps.lower() else "off"
    run(["iw", "dev", ifname, "set", "power_save", "off"])
    link["power_save_before"] = ps_was
    # Wi-Fi i Bluetooth w Raspberry Pi to jeden układ z jedną anteną – nasłuch Bluetooth
    # zabiera Wi-Fi czas radia (pomiar: straty 12% → 4%). Na czas testu wyłączamy BT.
    rc, rf = run(["rfkill", "list", "bluetooth"])
    bt_was_on = "Soft blocked: no" in rf
    if bt_was_on:
        run(["rfkill", "block", "bluetooth"])
        time.sleep(0.5)
    # skan (do kanałów, zabezpieczeń i roamingu) – przed pomiarami opóźnień,
    # bo karta podczas skanu na chwilę opuszcza swój kanał
    nets = parse_iw_scan(iw_scan(ifname))
    ctx = L.Ctx(ifname)
    radio = [(t_wifi_signal, link), (t_wifi_rate, link), (t_wifi_channel, link, nets),
             (t_wifi_security, link, nets), (t_wifi_roaming, link, nets)]
    for i, (fn, *a) in enumerate(radio):
        emit(i, timed(fn, *a))
    time.sleep(1.5)        # karta wraca na swój kanał po skanie
    latency = [(7, L.t_address), (8, L.t_gateway), (9, L.t_dns), (10, L.t_internet), (11, L.t_tcp)]
    noisy = [(5, L.t_dhcp_servers), (6, L.t_arp)]
    try:
        bi = float(link.get("beacon_int") or 100) * 1.024        # TU → ms
        dtim_ms = bi * float(link.get("dtim") or 1)
    except ValueError:
        dtim_ms = None

    def dtim_note(r):
        mx = (r.details or {}).get("max_ms")
        if dtim_ms and mx and abs(mx - dtim_ms) < 0.12 * dtim_ms and dtim_ms > 150:
            r.details["note"] = (f"skoki ≈ {dtim_ms:.0f} ms = okres DTIM ({link.get('dtim')} × beacon): "
                                 "punkt dostępowy przetrzymuje ramki dla testera do najbliższego DTIM, "
                                 "jak dla urządzenia w trybie uśpienia")
        return r
    with cf.ThreadPoolExecutor(max_workers=6) as ex:
        futs = {ex.submit(timed, fn, ctx): i for i, fn in latency}
        for f in cf.as_completed(futs):
            emit(futs[f], dtim_note(f.result()))
        futs = {ex.submit(timed, fn, ctx): i for i, fn in noisy}
        for f in cf.as_completed(futs):
            emit(futs[f], f.result())
    if bt_was_on:
        run(["rfkill", "unblock", "bluetooth"])
    return time.monotonic() - t_start


# ================================================================== Bluetooth
BT_COMPANIES = {0x004C: "Apple", 0x0006: "Microsoft", 0x0075: "Samsung", 0x00E0: "Google",
                0x0087: "Garmin", 0x038F: "Xiaomi", 0x0157: "Huami (Amazfit)", 0x02E5: "Espressif",
                0x0059: "Nordic Semiconductor", 0x000D: "Texas Instruments", 0x0171: "Amazon",
                0x0499: "Ruuvi", 0x0131: "Cypress", 0x001D: "Qualcomm", 0x000F: "Broadcom",
                0x0002: "Intel", 0x00D7: "Qualcomm", 0x0310: "SGL Italia", 0x0822: "Shelly",
                0x0969: "Woan (SwitchBot)", 0x027D: "Huawei", 0x01DA: "Logitech", 0x0110: "Nippon Seiki",
                0x0BDA: "Realtek", 0x0A12: "Cambridge Silicon Radio", 0x0030: "ST Microelectronics",
                0x0047: "Sony Ericsson", 0x012D: "Sony", 0x0078: "Nike", 0x01A9: "Canon",
                0x00C4: "LG Electronics", 0x0397: "LEGO", 0x0154: "Bose", 0x009E: "Bose",
                0x0057: "Harman"}
BT_ICONS = {"phone": "telefon", "computer": "komputer", "audio-card": "audio", "audio-headset":
            "słuchawki", "audio-headphones": "słuchawki", "input-keyboard": "klawiatura",
            "input-mouse": "mysz", "input-gaming": "kontroler gier", "video-display": "TV / ekran",
            "camera-photo": "aparat", "printer": "drukarka", "multimedia-player": "odtwarzacz",
            "network-wireless": "sieć"}

BT_UUID16 = {0xFE95: "Xiaomi", 0xFE2C: "Google (Fast Pair)", 0xFEAA: "Google (Eddystone)",
             0xFCF1: "Google", 0xFE9F: "Google", 0xFD6F: "powiadomienia o narażeniu",
             0xFEED: "Tile", 0xFE07: "Sonos", 0xFDF0: "Google", 0xFD5A: "Samsung",
             0xFE03: "Amazon", 0xFE0F: "Philips (Hue)", 0x180F: "bateria", 0x181A: "czujnik środowiska",
             0x1812: "urządzenie HID", 0x180D: "tętno", 0x1816: "rower (prędkość)"}

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x01|\x02")


def bt_scan(seconds=BT_SCAN_S):
    import subprocess
    t0 = time.monotonic()
    run(["rfkill", "unblock", "bluetooth"])
    rc, show = run(["bluetoothctl", "show"])
    show = ANSI.sub("", show)
    if rc != 0 or "Controller" not in show:
        return {"type": "bt_scan", "error": "brak kontrolera Bluetooth (usługa bluetooth wyłączona?)",
                "devices": []}
    run(["bluetoothctl", "power", "on"])
    # skan w tle; informacje (z RSSI) czytamy, gdy wykrywanie jeszcze trwa –
    # po jego zakończeniu bluetoothd kasuje RSSI
    scan = subprocess.Popen(["bluetoothctl", "--timeout", str(seconds + 8), "scan", "on"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(seconds)
    rc, lst = run(["bluetoothctl", "devices"])
    macs = re.findall(r"Device ([0-9A-F:]{17})", ANSI.sub("", lst))
    devs, raw_sample = [], ""
    for mac in macs:
        rc, info = run(["bluetoothctl", "info", mac])
        info = ANSI.sub("", info)
        if not raw_sample and "RSSI" in info:
            raw_sample = info[:1500]

        def g(key):
            m = re.search(rf"^\s*{key}: (.+)$", info, re.M)
            return m.group(1).strip() if m else None
        r = g("RSSI")
        rssi = None
        if r:
            m = re.search(r"\((-?\d+)\)", r) or re.fullmatch(r"(-?\d+)", r)
            rssi = int(m.group(1)) if m else None
        connected = g("Connected") == "yes"
        heard = rssi is not None or connected or re.search(
            r"ManufacturerData|ServiceData|AdvertisingFlags|TxPower", info)
        if not heard:
            continue                                  # znane wcześniej, teraz niewidoczne
        first = re.search(r"Device [0-9A-F:]{17} \((\w+)\)", info)
        atype = (g("AddressType") or (first.group(1) if first else "?")).lower()
        manu = re.search(r"ManufacturerData\.?\s?Key: 0x([0-9a-f]{4})", info)
        company = None
        if manu:
            cid = int(manu.group(1), 16)
            company = BT_COMPANIES.get(cid, f"firma 0x{cid:04x}")
        if not company:
            for u in re.findall(r"\b0000([0-9a-f]{4})-0000-1000-8000-00805f9b34fb", info):
                if int(u, 16) in BT_UUID16:
                    company = BT_UUID16[int(u, 16)]
                    break
        icon = g("Icon")
        name = g("Name") or ""
        vendor = L.oui_vendor(mac.lower()) if atype == "public" else ""
        uuids = [u for u in re.findall(r"UUID: (.+?) +\(", info) if u != "Unknown"]
        devs.append({"mac": mac, "name": name, "rssi": rssi,
                     "address_type": {"public": "publiczny", "random": "losowy (prywatność)"}.get(atype, atype),
                     "kind": BT_ICONS.get(icon or "", icon or ""), "vendor": vendor, "company": company,
                     "paired": g("Paired") == "yes", "connected": connected,
                     "tx_power": g("TxPower"), "services": ", ".join(uuids[:6])})
    run(["bluetoothctl", "scan", "off"])
    try:
        scan.wait(timeout=10)
    except subprocess.TimeoutExpired:
        scan.kill()
    devs.sort(key=lambda d: (d["rssi"] is None, -(d["rssi"] or -200)))
    m = re.search(r"Controller ([0-9A-F:]{17})", show)
    adapter = {"address": m.group(1) if m else None}
    for key in ("Name", "Powered"):
        m = re.search(rf"^\s*{key}: (.+)$", show, re.M)
        adapter[key.lower()] = m.group(1).strip() if m else None
    return {"type": "bt_scan", "devices": devs, "adapter": adapter, "seconds": seconds,
            "duration_s": round(time.monotonic() - t0, 1), "raw_sample": raw_sample}


# ================================================================== main
def main():
    ap = argparse.ArgumentParser(description="Testy Wi-Fi i Bluetooth")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--wifi-scan", action="store_true")
    g.add_argument("--wifi-stream", action="store_true")
    g.add_argument("--bt-scan", action="store_true")
    args = ap.parse_args()
    if os.geteuid() != 0:
        sys.exit("Uruchom przez sudo")

    def out(obj):
        print(json.dumps(obj, ensure_ascii=False), flush=True)

    if args.wifi_scan:
        out(wifi_scan())
    elif args.bt_scan:
        out(bt_scan())
    else:
        out({"type": "plan", "interface": WIFI_IF,
             "tests": [{"layer": la, "name": n} for la, n in WIFI_PLAN]})
        total = wifi_autotest(lambda i, r: out({"type": "result", "idx": i, **asdict(r)}))
        out({"type": "done", "duration_s": round(total, 1)})


if __name__ == "__main__":
    main()
