#!/usr/bin/env python3
"""Mruganie i „kabel czy port” na dwóch układach (udawane rejestry, bez sprzętu i roota):
karta USB Realtek nigdy nie jest usypiana (zawiesza się przy nadawaniu, 2026-12-25), na Raspberry Pi nic się nie zmienia,
a pomiar długości kabla rusza tylko na układzie Raspberry Pi."""
import json
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import lan_autotest as L  # noqa: E402

ETHTOOL = """	Advertised link modes:  10baseT/Full
	                        100baseT/Full
	                        1000baseT/Full
	Link partner advertised link modes:  10baseT/Full
	                                     100baseT/Full
	Link partner advertised pause frame use: No
	Speed: 100Mb/s
"""
bad = 0


def check(name, ok):
    global bad
    bad += not ok
    print("OK  " if ok else "ŹLE ", name)


def fake(maker, partner_1000=True):
    log = []

    def io(self, cmd, reg, val=0):
        if cmd == 0x8947:
            return (1, 0, 0, 0)
        if cmd == 0x8949:
            log.append((reg, val))
            return (0, 0, 0, 0)
        return (0, 0, 0, {1: 0x0004, 2: maker, 10: 0x0800 if partner_1000 else 0}.get(reg, 0))
    L.Mii._io = io
    return log


L.time.sleep = lambda s, _r=time.sleep: _r(min(s, 0.005))
L.stable_link = lambda *a, **k: True
L.run = lambda c, *a, **k: (0, ETHTOOL)
real_sysfs = L.sysfs
L.sysfs = lambda p, d=None: "1" if p.endswith("/carrier") else "1000" if p.endswith("/speed") else "7" if "carrier_changes" in p else d


class C:
    ifname, ip = "eth0", None


for name, maker, sleeps in (("Raspberry Pi", L.PHY_BROADCOM, True), ("karta USB Realtek", L.PHY_REALTEK, False)):
    for umie in (True, False):
        L.CABLE_FILE = tempfile.mktemp()
        log = fake(maker, umie)
        check(f"{name}: port {'umie' if umie else 'nie umie'} 1000 – rozpoznany", L.cable_probe(C, lambda e: None) is umie)
        want = ([(0, 0x0800)] if sleeps else []) + [(9, 0x0300), (0, 0x1200)]
        if umie:
            want += ([(0, 0x0800)] if sleeps else []) + [(9, 0), (0, 0x1200)]
        check(f"{name}: kolejność zapisów do układu", log == want + [(9, 0x0300)])
        if os.path.exists(L.CABLE_FILE):
            os.unlink(L.CABLE_FILE)
    log, out = fake(maker), []
    rd, wr = os.pipe()                                         # „stop” na wejściu po kilku błyskach
    keep0 = os.dup(0)
    os.dup2(rd, 0)
    L.BLINK_PATTERN = ((100, 0.02), (1000, 0.02))
    L.blink("eth0", lambda o: (out.append(o), o.get("count") == 4 and o.get("on") and os.write(wr, b"stop\n")))
    os.dup2(keep0, 0)
    check(f"{name}: mruganie {'usypia' if sleeps else 'nie usypia'} układu", ((0, 0x0800) in log) is sleeps)
    check(f"{name}: mruganie kończy się pełną prędkością", out[-1]["type"] == "blink_done" and out[-1]["link"] and log[-1] == (9, 0x0300))

L.sysfs = lambda p, d=None: "0" if p.endswith("/carrier") else d
log, out = fake(L.PHY_REALTEK), []
L.tdr("eth0", out.append)
check("karta USB: pomiar kabla odmawia i niczego nie zapisuje", "error" in out[-1] and not log)
log, out = fake(L.PHY_BROADCOM), []
L.tdr("eth0", out.append, rounds=1)
check("Raspberry Pi: pomiar kabla rusza", "error" not in out[-1] and json.dumps(out[-1]) and (0, 0x8000) in log)
print("wszystko dobrze" if not bad else f"BŁĘDÓW: {bad}")
sys.exit(bool(bad))
