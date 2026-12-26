#!/usr/bin/env python3
"""Obchód z Wi-Fi bez sprzętu: oceny miejsc, zapis obok gniazd, raport PDF (gdy jest PySide6)."""
import os
import sys
import tempfile

os.environ["HOME"] = tempfile.mkdtemp()                       # pomiary.py zapisuje w katalogu domowym
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import obchod as o                                             # noqa: E402
import pomiary                                                 # noqa: E402

A, B = "02:00:00:00:00:0a", "02:00:00:00:00:0b"
bad = []


def check(name, ok, got=""):
    print(("ok   " if ok else "ŹLE  ") + name + ("" if ok else f"  {got}"))
    if not ok:
        bad.append(name)


def place(name, sig, loss=0, bssid=A, con=True, **kw):
    return {"name": name, "t": 0, "connected": con, "signal": sig, "bssid": bssid, "band": "5 GHz", "channel": 40, "rate": 200,
            "loss": loss, "rtt": 4.5, "best": {"bssid": bssid, "signal": sig}, "scan_signal": sig, "aps": 1, **kw}


def st(*places, con=True):
    return [p["status"] for p in o.review(list(places), con)]


def main():
    check("progi sygnału", st(place("a", -67), place("b", -68), place("c", -75), place("d", -76)) == ["OK", "UWAGA", "UWAGA", "BŁĄD"])
    check("straty", st(place("a", -50, 8), place("b", -50, 15), place("c", -50, 40)) == ["OK", "UWAGA", "BŁĄD"])
    check("router, który nigdy nie odpowiada na ping, nie psuje oceny", st(place("a", -50, 100), place("b", -55, 100)) == ["OK", "OK"])
    check("ten sam brak odpowiedzi w jednym miejscu to błąd", st(place("a", -50, 0), place("b", -55, 100)) == ["OK", "BŁĄD"])
    p = place("a", -66, best={"bssid": B, "signal": -50})
    check("trzyma się dalszego nadajnika", st(p) == ["UWAGA"] and "-50 dBm" in p["text"], p)
    check("niewielka różnica nie przeszkadza", st(place("a", -60, best={"bssid": B, "signal": -55})) == ["OK"])
    # prawdziwy pomiar 2026-12-26: 2,4 GHz tego samego punktu o 10 dB mocniejsze niż 5 GHz – nie jest to „mocniejszy nadajnik obok”
    o.ping = lambda ifname: ([2.0] * 5, [{"ssid": "s", "signal": -57, "bssid": A, "freq": 5180, "tx": None}] * 3)
    o.scan = lambda ssid: [{"bssid": B, "signal": -47, "channel": 6, "band": "2,4 GHz"}, {"bssid": A, "signal": -57, "channel": 36, "band": "5 GHz"}]
    p = {"name": "x", **o.measure("wlan0", "s", True)}
    check("mocniejsze 2,4 GHz tego samego punktu bez uwagi", st(p) == ["OK"] and p["signal"] == -57, p)
    p = {"name": "x", **o.measure("wlan0", "s", False)}
    check("bez łączenia: podany też sygnał 5 GHz", st(p, con=False) == ["OK"] and "5 GHz -57" in p["text"], p)
    off = place("piwnica", None, None, None, con=False, best={"bssid": B, "signal": -84}, aps=1)
    check("brak połączenia przy słyszalnej sieci", st(off) == ["BŁĄD"] and "-84" in off["text"], off["text"])
    off = place("schron", None, None, None, con=False, best=None, aps=0)
    check("sieci nie słychać", st(off) == ["BŁĄD"] and "nie słychać" in off["text"], off["text"])
    check("bez łączenia", st(place("a", -60, None, con=False, rtt=None), place("b", None, None, None, con=False, aps=0), con=False) == ["OK", "BŁĄD"])

    pl = o.review([place("salon", -50), place("taras <b>", -71, bssid=B), place("piwnica", -80, 20)], True)
    check("nadajniki literami", [x["ap"] for x in pl] == ["A", "B", "A"])
    check("najsłabsze pierwsze", [x["name"] for x in o.ranked(pl)] == ["piwnica", "taras <b>", "salon"])
    check("podsumowanie", o.summary(pl) == "do poprawy: piwnica, taras <b>", o.summary(pl))

    day = "2026-12-26"
    w = {"ssid": "siec-testowa", "connected": True, "places": pl}
    f1 = pomiary.save_walk("Wi-Fi siec-testowa", day + " 12:00:00", 60, w)
    pomiary.set_note(f1, "uwaga klienta")
    f2 = pomiary.save_walk("Wi-Fi siec-testowa", day + " 12:00:00", 90, w)
    recs = pomiary.load()
    check("kolejny zapis to ten sam plik, uwagi zostają", f1 == f2 and len(recs) == 1 and recs[0]["note"] == "uwaga klienta")
    check("obchód nie zmienia podpowiedzi nazw gniazd", pomiary.suggest(recs, day) == "gniazdo 1")
    check("nazwy gniazd", (pomiary.suggest([{"time": day, "name": "salon 1"}], day), pomiary.suggest([{"time": day, "name": "kuchnia"}], day))
          == ("salon 2", "kuchnia 2"))
    check("tabela dnia na GitHub", "- piwnica: BŁĄD" in pomiary.day_table(day, recs))
    try:
        import raport_pdf
    except ImportError:
        print("     PDF pominięty (brak PySide6)")
    else:
        from PySide6.QtGui import QGuiApplication
        app = QGuiApplication.instance() or QGuiApplication(["t", "-platform", "offscreen"])
        h = raport_pdf.build_html(recs, day, "Klient", "Ja")
        check("raport: tylko Wi-Fi, bez gniazd i bez MAC-ów", "Raport z pomiarów sieci Wi-Fi" in h and "Sprawdzone gniazda" not in h
              and A not in h and "taras &lt;b&gt;" in h)
        sock = [{"name": "Link", "status": "OK", "summary": "1000 Mb/s", "details": {"speed": "1000"}, "layer": "L1"}]
        pomiary.save("biuro 1", day + " 13:00:00", 12, sock)
        path, n, pages = raport_pdf.create(day, "Klient", "Ja")
        check("raport: gniazdo i obchód razem", n == 2 and pages >= 1 and os.path.getsize(path) > 5000, (n, pages))
        if len(sys.argv) > 1:
            import shutil
            shutil.copy(path, sys.argv[1])
        del app
    print("ŹLE: " + ", ".join(bad) if bad else "wszystko dobrze")
    return bool(bad)


if __name__ == "__main__":
    sys.exit(main())
