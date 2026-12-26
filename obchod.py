#!/usr/bin/env python3
"""Obchód z Wi-Fi (prośba Piotra 2026-12-26): pomiar w nazwanych miejscach budynku i wskazanie najsłabszych.

Dwa sposoby:
  - połączony z siecią (hasło podane): sygnał, nadajnik, strata i opóźnienie do bramy; tester sam przechodzi między nadajnikami,
  - bez łączenia (hasła nie ma): sama siła sygnału z dwóch skanów.
Na koniec pomiaru w miejscu idzie skan, więc widać też, czy obok jest dużo mocniejszy nadajnik tej samej sieci.
Bez roota, poza skanem (radio_autotest.py --wifi-scan przez sudo, ta sama reguła co lista sieci).

  python3 obchod.py KARTA NAZWA_SIECI [bez]     jeden pomiar, wynik jako JSON
"""
import json
import os
import select
import statistics
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
if "/usr/sbin" not in os.environ.get("PATH", "").split(":"):
    os.environ["PATH"] = os.environ.get("PATH", "/usr/bin:/bin") + ":/usr/sbin"      # iw u zwykłego użytkownika
import dlugi_ping as dp            # noqa: E402
import radio_autotest as radio     # noqa: E402

RADIO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "radio_autotest.py")
PINGS, STEP_S = 40, 0.15           # ok. 6 s w miejscu
WEAK, BAD = -67, -75               # te same progi co na liście sieci
LOSS_WARN, LOSS_FAIL = 15, 40      # %; karta Raspberry Pi sama gubi kilka procent, gdy świeci ekran
STICKY_DB = 10                     # o tyle mocniejszy inny nadajnik = tester trzyma się dalszego
_RANK = {"BŁĄD": 0, "UWAGA": 1, "OK": 2}


def live(ifname):
    """Stan połączenia teraz: {"bssid", "signal", "freq", …} albo None."""
    return radio.iw_link(ifname)


def scan(ssid):
    """Nadajniki tej sieci z jednego skanu: [{"bssid", "signal", "channel", "band"}], najmocniejszy pierwszy; None = skan się nie udał."""
    try:
        p = subprocess.run(["sudo", "-n", "/usr/bin/python3", RADIO, "--wifi-scan"], capture_output=True, text=True, timeout=40)
        nets = json.loads(p.stdout.strip().splitlines()[-1])["networks"]
    except (OSError, subprocess.SubprocessError, ValueError, IndexError, KeyError, TypeError):
        return None
    return sorted(({k: n[k] for k in ("bssid", "signal", "channel", "band")} for n in nets
                   if n["ssid"] == ssid and n["signal"] is not None), key=lambda n: -n["signal"])


def ping(ifname, on_step=None):
    """(wyniki pingów bramy, próbki połączenia) z ok. 6 s; pingi puste, gdy nie ma bramy."""
    gw, links, rtts = dp.gateway(ifname), [], []
    p = dp.Pinger(ifname)
    sent, got = {}, {}
    t0 = nxt = time.monotonic()
    for seq in range(1, PINGS + 1):
        if seq % 7 == 1:                                   # mniej więcej co sekundę
            links.append(live(ifname))
            gw = gw or dp.gateway(ifname)
        sent[seq] = p.send(gw, seq) if gw else None
        nxt = max(nxt + STEP_S, time.monotonic())          # odczyt połączenia chwilę trwa – nie nadrabiać serią
        last = seq == PINGS
        end = nxt + (1.0 if last else 0)
        while (left := end - time.monotonic()) > 0:
            if select.select([p.sock], [], [], left)[0]:
                for n, at in p.receive():
                    if sent.get(n):
                        got.setdefault(n, max(0, at - sent[n]) / 1e6)
            if last and len(got) == sum(v is not None for v in sent.values()):
                break
        if on_step:
            on_step(time.monotonic() - t0)
    p.sock.close()
    if gw:
        rtts = [got.get(n) for n in sent]
    return rtts, links


def measure(ifname, ssid, connected=True):
    """Jeden pomiar w miejscu, bez oceny (ocenia judge, bo zależy od pozostałych miejsc)."""
    d = {"t": round(time.time()), "connected": False, "signal": None, "bssid": None, "band": None, "channel": None,
         "rate": None, "loss": None, "rtt": None, "best": None, "aps": None}
    if connected:
        rtts, links = ping(ifname)
        ok = [x for x in links if x and x.get("ssid") == ssid]
        if ok:
            sig = [x["signal"] for x in ok if x.get("signal") is not None]
            last = ok[-1]
            d.update(connected=len(ok) * 2 > len(links), signal=round(statistics.median(sig)) if sig else None, bssid=last["bssid"],
                     rate=radio._rate(last.get("tx"))[0], roamed=len({x["bssid"] for x in ok}) > 1)
            if last.get("freq"):
                d.update(band=radio.band_of(last["freq"]), channel=radio.freq_to_channel(last["freq"]))
            if rtts:
                good = [r for r in rtts if r is not None]
                d.update(loss=round(100 * (1 - len(good) / len(rtts))), rtt=round(statistics.median(good), 1) if good else None)
        aps = scan(ssid)
    else:
        a, b = scan(ssid), scan(ssid)                      # pojedynczy skan potrafi pominąć słaby nadajnik
        aps = None
        if a is not None or b is not None:
            m = {}
            for x in (a or []) + (b or []):
                m.setdefault(x["bssid"], []).append(x)
            aps = sorted(({**v[0], "signal": round(statistics.mean(x["signal"] for x in v))} for v in m.values()), key=lambda n: -n["signal"])
        if aps:
            d.update(signal=aps[0]["signal"], bssid=aps[0]["bssid"], band=aps[0]["band"], channel=aps[0]["channel"])
        d["scan_failed"] = aps is None
    if aps is not None:
        d["aps"], d["best"] = len(aps), aps[0] if aps else None
        d["bands"] = {b: max(x["signal"] for x in aps if x["band"] == b) for b in {x["band"] for x in aps}}
        if d["connected"]:                                 # do porównania z innymi nadajnikami: ten sam skan, nie pomiar z połączenia
            # i tylko w tym samym paśmie: 2,4 GHz tego samego punktu słychać mocniej niż 5 GHz, a to żadna usterka (próba 2026-12-26)
            d["scan_signal"] = next((x["signal"] for x in aps if x["bssid"] == d["bssid"]), None)
            d["best"] = next((x for x in aps if x["band"] == d["band"]), None)
    return d


def judge(d, connected, gw_seen=True):
    """(stan, co wpisać) dla miejsca. gw_seen: brama choć raz odpowiedziała w tym obchodzie – inaczej sama nie odpowiada na ping."""
    if connected and not d["connected"]:
        b = d.get("best")
        return "BŁĄD", "brak połączenia" + (f", choć sieć słychać ({b['signal']} dBm)" if b else ", sieci nie słychać" if d["aps"] == 0 else "")
    if not connected and d["signal"] is None:
        return "BŁĄD", "skan się nie udał, zmierz jeszcze raz" if d.get("scan_failed") else "sieci nie słychać"
    s, st, txt = d["signal"], "OK", []
    if s is not None:
        st = "BŁĄD" if s < BAD else "UWAGA" if s < WEAK else "OK"
        txt.append(radio.signal_quality(s)[0] + " sygnał")
        if not connected and not str(d["band"]).startswith("5") and (five := (d.get("bands") or {}).get("5 GHz")) is not None:
            txt.append(f"w paśmie 5 GHz {five} dBm")
    loss = d["loss"] if gw_seen else None
    if loss:
        txt.append(f"giną pakiety: {loss}%")
        lst = "BŁĄD" if loss >= LOSS_FAIL else "UWAGA" if loss >= LOSS_WARN else "OK"
        st = min(st, lst, key=_RANK.get)
    if connected and sticky(d):
        st = min(st, "UWAGA", key=_RANK.get)
        txt.append(f"obok jest mocniejszy nadajnik ({d['best']['signal']} dBm), a tester trzyma się dalszego")
    return st, ", ".join(txt)


def sticky(d):
    b, own = d.get("best"), d.get("scan_signal")
    return bool(d["connected"] and b and own is not None and b["bssid"] != d["bssid"] and b["signal"] - own >= STICKY_DB)


def review(places, connected):
    """Ocenia wszystkie miejsca i oznacza nadajniki literami (bez MAC-ów w raporcie). Zmienia listę w miejscu."""
    seen = any(p["loss"] is not None and p["loss"] < 100 for p in places)
    letters = {}
    for p in places:
        if p["bssid"]:
            p["ap"] = letters.setdefault(p["bssid"], chr(65 + len(letters)) if len(letters) < 26 else str(len(letters) + 1))
        p["status"], p["text"] = judge(p, connected, seen)
    return places


def ranked(places):
    """Od najgorszego: najpierw stan, potem sygnał (brak sygnału = najgorszy)."""
    return sorted(places, key=lambda p: (_RANK[p["status"]], p["signal"] if p["signal"] is not None else -200))


def where(p):
    """„nadajnik A, 5 GHz, kanał 40”"""
    return ", ".join(x for x in (f"nadajnik {p['ap']}" if p.get("ap") else "", p.get("band") or "", f"kanał {p['channel']}" if p.get("channel") else "") if x)


def numbers(p):
    """„-61 dBm · 4,5 ms · strata 0%”"""
    out = [f"{p['signal']} dBm" if p["signal"] is not None else ""]
    if p.get("rtt") is not None:
        out.append(f"{p['rtt']:.1f} ms".replace(".", ","))
        out.append(f"strata {p['loss']}%")
    return " · ".join(x for x in out if x)


def summary(places):
    """Jedno zdanie na górę ekranu i do raportu."""
    if not places:
        return ""
    bad = [p for p in ranked(places) if p["status"] != "OK"]
    if not bad:
        w = ranked(places)[0]
        return f"wszędzie dobrze, najsłabiej: {w['name']}"
    return "do poprawy: " + ", ".join(p["name"] for p in bad[:4]) + (f" i {len(bad) - 4} więcej" if len(bad) > 4 else "")


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    con = sys.argv[3:] != ["bez"]
    d = {"name": "próba", **measure(sys.argv[1], sys.argv[2], con)}
    print(json.dumps(review([d], con)[0], ensure_ascii=False))


if __name__ == "__main__":
    main()
