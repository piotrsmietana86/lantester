#!/usr/bin/env python3
"""Czuwanie bez sprzętu i bez roota: przysypiające urządzenie Wi-Fi nie „znika”, prawdziwy brak nadal jest zgłaszany.

2026-12-26: 6 h czuwania w spokojnej sieci dało 143 fałszywe zniknięcia, bo szybki skan nie doczekał się odpowiedzi.
Z rootem dodatkowo prawdziwe zerwanie łącza w ip netns: adres wraca 4 s po linku, więc brak bramy nie może być zgłoszony od razu,
ale brama, która nie wróciła wcale, ma być zgłoszona.
"""
import json
import os
import subprocess
import sys
import time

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


def sh(cmd):
    subprocess.run(cmd, shell=True, check=True)


def link_test(back):
    """Rodzaje zdarzeń (bez startu i DHCP) po zerwaniu łącza na 6 s; back: brama po nim odpowiada."""
    n, m = "ltczuw", "ltczuwgw"
    here_ = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "czuwanie.py")
    try:
        sh(f"ip netns add {n}; ip netns add {m}; ip link add eth0 netns {n} type veth peer name gw0 netns {m};"
           f"ip -n {n} link set lo up; ip -n {n} link set eth0 up; ip -n {m} link set gw0 up; ip -n {m} addr add 10.9.0.1/24 dev gw0;"
           f"ip netns exec {n} sysctl -qw net.ipv4.ping_group_range='0 2147483647';"
           f"ip -n {n} addr add 10.9.0.2/24 dev eth0; ip -n {n} route add default via 10.9.0.1")
        p = subprocess.Popen(["ip", "netns", "exec", n, sys.executable, here_], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        time.sleep(5)
        sh(f"ip -n {m} link set gw0 down; ip -n {n} addr flush dev eth0")
        time.sleep(6)
        sh(f"ip -n {m} link set gw0 up")
        if not back:
            sh(f"ip -n {m} addr flush dev gw0")
        time.sleep(4)
        sh(f"ip -n {n} addr add 10.9.0.2/24 dev eth0; ip -n {n} route add default via 10.9.0.1")
        time.sleep(4 if back else 15)
        out = p.communicate("stop\n", timeout=30)[0]
    finally:
        subprocess.run(f"ip netns del {n}; ip netns del {m}", shell=True, stderr=subprocess.DEVNULL)
    ev = [json.loads(x) for x in out.splitlines()]
    return [e["kind"] for e in ev if e["type"] == "event" and e["kind"] in ("link", "gw")]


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
    if os.geteuid() == 0:
        for back in (True, False):
            kinds = link_test(back)
            want = ["link", "link"] + ([] if back else ["gw"])
            check("powrót łącza, brama " + ("wraca z opóźnieniem" if back else "nie wraca: zgłoszona"), kinds == want or print(kinds))
    else:
        print("     próba z zerwaniem łącza pominięta (wymaga roota)")
    print("ŹLE: " + ", ".join(bad) if bad else "wszystko dobrze")
    return bool(bad)


if __name__ == "__main__":
    sys.exit(main())
