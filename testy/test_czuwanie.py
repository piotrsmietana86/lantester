#!/usr/bin/env python3
"""Czuwanie bez sprzętu i bez roota: przysypiające urządzenie Wi-Fi nie „znika”, prawdziwy brak nadal jest zgłaszany.

2026-12-26: 6 h czuwania w spokojnej sieci dało 143 fałszywe zniknięcia, bo szybki skan nie doczekał się odpowiedzi.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import czuwanie as c                                                        # noqa: E402

GW, SLEEPY, WIRED, PHONE = ("10.0.0.1", "00:00:00:00:00:01"), ("10.0.0.2", "00:00:00:00:00:02"), \
    ("10.0.0.3", "00:00:00:00:00:03"), ("10.0.0.4", "02:00:00:00:00:04")
ALL = {GW, SLEEPY, WIRED, PHONE}
here, asked = set(ALL), []


def run(cmd, timeout=0):
    asked.append(cmd)
    patient = any(a.startswith("--retry") for a in cmd)
    ips = None if "--localnet" in cmd else [a for a in cmd if a[:1].isdigit()]
    rows = [d for d in here if (patient or d != SLEEPY) and (ips is None or d[0] in ips)]
    return 0, "\n".join(f"{ip}\t{mac}\tX" for ip, mac in sorted(rows))


def main():
    bad = []

    def check(name, ok):
        print(("ok   " if ok else "ŹLE  ") + name)
        if not ok:
            bad.append(name)

    c.lan.run, c.lan.sysfs, c.dp.gateway, c.dp.carrier = run, lambda p: "00:00:00:00:00:99", lambda i: GW[0], lambda i: True
    ev = []
    w = c.Watch("eth0", ev.append)

    def scans(n):
        ev.clear()
        for _ in range(n):
            w.arp_scan(False)
        return [(e["kind"], e.get("ip")) for e in ev]
    w.arp_scan(True)
    check("przysypiające widać od początku", "4 urządzenia" in ev[-1]["text"])
    check("przysypiające nie znika i nie jest nowe", scans(6) == [])
    here.discard(PHONE)
    asked.clear()
    check("telefon z losowym adresem znika po cichu", scans(3) == [])
    check("o telefon nie pytamy drugi raz", not any(PHONE[0] in a for a in asked))
    here.discard(WIRED)
    check("jeden brak to jeszcze nie zniknięcie", scans(1) == [])
    check("prawdziwy brak zgłoszony raz", scans(4) == [("gone", WIRED[0])])
    here.discard(SLEEPY)
    check("prawdziwy brak przysypiającego też zgłoszony", scans(2) == [("gone", SLEEPY[0])])
    here.add(WIRED)
    check("powrót zgłoszony", scans(2) == [("back", WIRED[0])])
    print("ŹLE: " + ", ".join(bad) if bad else "wszystko dobrze")
    return bool(bad)


if __name__ == "__main__":
    sys.exit(main())
