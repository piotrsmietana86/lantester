#!/usr/bin/env python3
"""Podszyty punkt dostępowy (radio_autotest.mark_suspects) i ocena izolacji gości (izolacja.judge) – bez sprzętu i roota:
python3 testy/test_wifi_bezp.py"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import izolacja  # noqa: E402
import radio_autotest as R  # noqa: E402

FIRMS = {"24:5a:4c": "Ubiquiti", "d8:b3:70": "Ubiquiti", "b8:d4:bc": "TP-Link", "b0:be:76": "TP-LINK TECHNOLOGIES", "00:1b:21": "Intel", "78:20:51": "Sagemcom"}
R.L.oui_vendor = lambda m: "losowy MAC" if int(m[:2], 16) & 2 else FIRMS.get(m[:8], "")
bad = 0


def check(name, got, want):
    global bad
    bad += got != want
    print("ok " if got == want else "ŹLE", name, "" if got == want else f"– jest {got!r}, ma być {want!r}")


def scan(*aps):
    nets = [{"ssid": s, "bssid": b, "security": sec} for s, b, sec in aps]
    return ["-" if "suspect" not in n else "mocne" if n["suspect"]["strong"] else "słabe" for n in R.mark_suspects(nets)]


U1, U2, U3, V = "24:5a:4c:00:00:01", "d8:b3:70:00:00:02", "24:5a:4c:00:00:03", "26:5a:4c:00:00:01"
TP, TP2, INT, RND = "b8:d4:bc:00:00:01", "b0:be:76:00:00:01", "00:1b:21:00:00:01", "02:11:22:33:44:55"
check("jedna firma, wirtualny adres", scan(("dom", U1, "WPA2"), ("dom", U2, "WPA2/WPA3"), ("dom", V, "WPA2")), ["-"] * 3)
check("jeden punkt", scan(("dom", U1, "otwarta")), ["-"])
check("otwarta kopia", scan(("dom", U1, "WPA2"), ("dom", U2, "WPA2"), ("dom", INT, "otwarta")), ["-", "-", "mocne"])
check("otwarta kopia z adresem tej samej firmy", scan(("dom", U1, "WPA2"), ("dom", U2, "otwarta")), ["-", "mocne"])
check("wszystkie otwarte", scan(("hotel", U1, "otwarta"), ("hotel", U2, "otwarta")), ["-", "-"])
check("OWE obok hasła nie jest otwarta", scan(("dom", U1, "WPA2"), ("dom", U2, "OWE (szyfr. bez hasła)")), ["-", "-"])
check("firmowa i zwykłe hasło", scan(("biuro", U1, "WPA2/3-Enterprise"), ("biuro", U2, "WPA2")), ["-", "mocne"])
check("obca firma w mniejszości", scan(("dom", U1, "WPA2"), ("dom", U2, "WPA2"), ("dom", TP, "WPA2")), ["-", "-", "słabe"])
check("dwie firmy po równo", scan(("dom", U1, "WPA2"), ("dom", TP, "WPA2")), ["słabe", "słabe"])
check("ta sama firma pod dwiema nazwami", scan(("dom", TP, "WPA2/WPA3"), ("dom", TP2, "WPA2")), ["-", "-"])
check("telefon udaje sieć", scan(("dom", U1, "WPA2"), ("dom", RND, "WPA2")), ["-", "słabe"])
check("wirtualny adres z innym pierwszym bajtem", scan(("dom", "78:20:51:00:00:01", "WPA2"), ("dom", "7e:20:51:00:00:01", "WPA2")), ["-", "-"])
check("podobna nazwa, obca firma", scan(("Garaż", U1, "WPA2"), ("Garaż", U2, "WPA2"), ("GARAZ", INT, "WPA2")), ["-", "-", "słabe"])
check("podobna nazwa, ta sama firma", scan(("Dom", U1, "WPA2"), ("dom", U2, "WPA2")), ["-", "-"])
check("różne sieci", scan(("dom", U1, "WPA2"), ("dom-goscie", INT, "otwarta")), ["-", "-"])
check("ukryte nie są porównywane", scan(("", U1, "WPA2"), ("", INT, "otwarta")), ["-", "-"])

NET = {"ip": "192.168.50.20", "prefix": 24, "gw": "192.168.50.1"}
YES, NO = {"mac": "x", "ping": True, "open": [80], "refused": True}, {"mac": "x", "ping": False, "open": [], "refused": False}
REF = {**NO, "refused": True}


def j(seen=None, main=None, sub="192.168.1.0/24", gw=(), net=NET, swept=True):
    r = izolacja.judge(net, seen or {}, main or {}, sub, list(gw), True, swept)
    return r["status"], len(r["warnings"]), r["summary"]


check("dobra izolacja", j(main={"192.168.1.10": NO}), ("OK", 0, "nie widać innych urządzeń"))
check("widać sąsiada", j({"192.168.50.30": YES}), ("BŁĄD", 1, "gość widzi inne urządzenia"))
check("odmowa portu to też dostęp", j({"192.168.50.30": REF})[0], "BŁĄD")
check("sam adres MAC to nie dostęp", j({"192.168.50.30": NO})[0], "OK")
check("dostęp do sieci głównej", j(main={"192.168.1.10": YES}), ("BŁĄD", 1, "gość widzi inne urządzenia"))
check("ta sama podsieć, nic nie widać", j(sub="192.168.50.0/24"), ("UWAGA", 1, "wspólna podsieć z siecią główną"))
check("ta sama podsieć i widać urządzenia", j({"192.168.50.30": YES}, sub="192.168.50.0/24")[:2], ("BŁĄD", 2))
check("router otwarty", j(gw=[443]), ("UWAGA", 1, "router otwarty dla gości"))
check("za duża podsieć", j(swept=False)[0], "UWAGA")
check("bez testu po kablu", j(sub=None)[0], "OK")


def jj(seen=None, **k):
    return izolacja.judge(NET, seen or {}, {}, "192.168.1.0/24", [], True, **k)


r = jj(names={"192.168.1.10": ["NAS"], "192.168.50.30": ["telefon"], "192.168.50.1": ["router"]})
check("nazwy z sieci głównej", (r["status"], list(r["names"]), r["summary"]), ("UWAGA", ["192.168.1.10"], "gość widzi nazwy urządzeń"))
check("nazwy tylko z podsieci gości", jj(names={"192.168.50.30": ["telefon"]})["status"], "OK")
r = jj({"192.168.50.30": YES}, second="192.168.50.30")
check("drugi gość dostępny", (r["status"], r["second_reached"]), ("BŁĄD", True))
r = jj(second="192.168.50.30")
check("drugi gość milczy", (r["status"], r["second_reached"], len(r["notes"])), ("OK", False, 1))
print("\nwszystko dobrze" if not bad else f"\nbłędów: {bad}")
sys.exit(bool(bad))
