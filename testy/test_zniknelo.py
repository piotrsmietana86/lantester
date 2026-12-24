#!/usr/bin/env python3
"""„Co zniknęło?” (zniknelo.py). Bez roota: sama logika. Jako root także prawdziwa próba w osobnych przestrzeniach sieciowych
(switch z trzema urządzeniami, nic nie wychodzi do prawdziwej sieci): sudo python3 testy/test_zniknelo.py"""
import ipaddress
import json
import os
import queue
import subprocess
import sys
import threading
import time

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
import zniknelo as Z  # noqa: E402

bad = 0


def check(name, got, want):
    global bad
    bad += got != want
    print("ok " if got == want else "ŹLE", name, "" if got == want else f"– jest {got!r}, ma być {want!r}", flush=True)


A, B, OWN = "00:11:22:00:00:01", "00:11:22:00:00:02", "00:11:22:00:00:99"
f = Z.frame(bytes.fromhex(OWN.replace(":", "")), "10.0.0.9", "10.0.0.1", A)
check("ramka: długość i odczyt", (len(f), Z.parse(f)), (60, (OWN, "10.0.0.9")))
check("ramka z tagiem VLAN", Z.parse(f[:12] + b"\x81\x00\x00\x00" + f[12:]), (OWN, "10.0.0.9"))
check("śmieci", (Z.parse(b""), Z.parse(b"\0" * 60)), (None, None))
check("próg: zwykłe, śpiące, bardzo śpiące", (Z.threshold(1), Z.threshold(4), Z.threshold(60)), (5.0, 12.0, 40.0))
t = Z.Table(ipaddress.ip_network("10.0.0.0/24"), OWN)
t.heard(A, "10.0.0.1", 0, 0, True)
t.heard(B, "10.0.0.2", 0, 0, True)
t.heard(OWN, "10.0.0.9", 0, 0, True)
t.heard("00:11:22:00:00:03", "192.168.7.7", 0, 0, True)
check("własna karta i obca adresacja pominięte", sorted(t.dev), [A, B])
t.known = {A, B}
for s in range(1, 11):
    t.heard(A, "10.0.0.1", s, s, False)
    if s % 4 == 0:
        t.heard(B, "10.0.0.2", s, s, False)
check("nic nie zniknęło", t.lost(12), [])
check("B śpi po 4 s, więc czekamy dłużej", (t.lost(16), t.lost(21)), ([A], [B]))
check("nieznane po zapamiętaniu się nie liczy", t.heard("00:11:22:00:00:05", "10.0.0.5", 22, 22, False), None)
check("powrót z nowym adresem", (t.heard(A, "10.0.0.77", 30, 30, False), t.dev[A].ips), ("back", ["10.0.0.77"]))
t.resume(500)
check("po powrocie linku testera nic nie znika", t.lost(503), [])
check("losowy MAC = chwiejne", (t.heard("02:11:22:00:00:05", "10.0.0.6", 1, 1, True), t.unsteady("02:11:22:00:00:05")), (None, True))

if os.geteuid() == 0:
    def sh(c, ok=False):
        r = subprocess.run(c, shell=True, capture_output=True, text=True)
        if r.returncode and not ok:
            sys.exit(f"{c}: {r.stderr}")
        return r.stdout

    def clean():
        for n in ("ltT", "ltS", "lt1", "lt2", "lt3"):
            sh(f"ip netns del {n}", True)
    clean()
    try:
        # ltS = switch (mostek), ltT = tester z kartą eth0, lt1–lt3 = urządzenia; lt2 i lt3 wiszą na drugim switchu br2
        for n in ("ltT", "ltS", "lt1", "lt2", "lt3"):
            sh(f"ip netns add {n}; ip -n {n} link set lo up")
        for br in ("br1", "br2"):
            sh(f"ip -n ltS link add {br} type bridge; ip -n ltS link set {br} up")
        sh("ip -n ltS link add u1 type veth peer name u2; ip -n ltS link set u1 master br1 up; ip -n ltS link set u2 master br2 up")
        for n, br, ip in (("ltT", "br1", 9), ("lt1", "br1", 1), ("lt2", "br2", 2), ("lt3", "br2", 3)):
            sh(f"ip -n ltS link add p{ip} type veth peer name eth0 netns {n}; ip -n ltS link set p{ip} master {br} up; "
               f"ip -n {n} addr add 10.77.0.{ip}/24 dev eth0; ip -n {n} link set eth0 up")
        time.sleep(2)
        p = subprocess.Popen(["ip", "netns", "exec", "ltT", sys.executable, os.path.join(ROOT, "zniknelo.py")],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
        q = queue.Queue()
        threading.Thread(target=lambda: [q.put(json.loads(x)) for x in p.stdout], daemon=True).start()

        def get(kinds, n, secs):
            res, end = [], time.monotonic() + secs
            while len(res) < n and time.monotonic() < end:
                try:
                    m = q.get(timeout=0.2)
                except queue.Empty:
                    continue
                if m["type"] in kinds:
                    res.append(m)
            return res

        def ips(ms):
            return sorted(m["ip"] for m in ms)
        t0 = time.monotonic()
        b = get(("base",), 1, 60)
        print(f"    zapamiętywanie {time.monotonic() - t0:.0f} s")
        check("zapamiętane", ips(b[0]["new"]) if b else None, ["10.77.0.1", "10.77.0.2", "10.77.0.3"])
        check("spokój: nic nie znika przez 10 s", get(("gone",), 1, 10), [])
        t0 = time.monotonic()
        sh("ip -n ltS link set u1 down")                                  # „bezpiecznik” drugiego switcha
        g = get(("gone",), 2, 20)
        print(f"    wykryte po {time.monotonic() - t0:.1f} s")
        check("zniknęły oba za drugim switchem", ips(g), ["10.77.0.2", "10.77.0.3"])
        check("pierwsze zostało", get(("gone",), 1, 5), [])
        sh("ip -n ltS link set u1 up; ip -n lt3 addr del 10.77.0.3/24 dev eth0; ip -n lt3 addr add 10.77.0.33/24 dev eth0; "
           "ip netns exec lt3 ping -c 1 -W 1 10.77.0.9")
        g = get(("back",), 2, 20)
        check("wróciły, jedno z nowym adresem", ips(g), ["10.77.0.2", "10.77.0.33"])
        sh("ip -n ltS link set p9 down")                                  # wypięty kabel testera
        ms = get(("link", "gone"), 3, 12)
        check("wypięty tester: tylko link, nic nie znika", [(m["type"], m.get("up")) for m in ms], [("link", False)])
        sh("ip -n ltS link set p9 up")
        ms = get(("link", "gone"), 3, 12)
        check("wpięty z powrotem", [(m["type"], m.get("up")) for m in ms], [("link", True)])
        sh("ip -n lt1 addr add 10.77.0.50/24 dev eth0; ip netns add lt4; ip -n ltS link add p4 type veth peer name eth0 netns lt4; "
           "ip -n ltS link set p4 master br1 up; ip -n lt4 addr add 10.77.0.4/24 dev eth0; ip -n lt4 link set eth0 up")
        p.stdin.write("round\n")
        b = get(("base",), 1, 60)
        check("nowa próba dopisuje nowe urządzenie", (ips(b[0]["new"]), b[0]["n"]) if b else None, (["10.77.0.4"], 4))
        p.stdin.write("stop\n")
        check("koniec", (len(get(("done",), 1, 5)), p.wait(5)), (1, 0))
    finally:
        sh("ip netns del lt4", True)
        clean()
else:
    print("(próba w przestrzeniach sieciowych pominięta – wymaga roota)")
print("\nwszystko dobrze" if not bad else f"\nbłędów: {bad}")
sys.exit(bool(bad))
