#!/usr/bin/env python3
"""„Co zniknęło?” (prośba Piotra 2026-12-24): tester zapamiętuje, kto jest w sieci, Piotr coś odłącza (bezpiecznik, switch, Wi-Fi),
a tu po kilku sekundach widać, co przestało odpowiadać, i co potem wróciło.

Najpierw trzy przejścia ARP po własnej podsieci i kilkanaście sekund nauki (jak długie przerwy robi każde urządzenie – telefony
i czujniki śpią), potem co sekundę pytanie ARP wprost do każdego zapamiętanego urządzenia (nie do wszystkich, więc bez zalewu).
Urządzenie zniknęło, gdy milczy dłużej niż jego zwykła przerwa, najmniej GONE_MIN sekund. Rozpoznawane po MAC-u, więc nowy adres
z DHCP po powrocie nie przeszkadza. Zanik linku testera wstrzymuje liczenie – inaczej „zniknęłoby” wszystko.

Wymaga roota (gniazdo pakietowe) – reguła w install.sh. JSON Lines:
  {"type": "base", "new": [{"mac", "ip", "vendor", "unsteady"}], "n"}     zapamiętane (po starcie i po „round”)
  {"type": "gone"|"back", "mac", "ip", "t"}                                t = ostatnia odpowiedź / powrót
  {"type": "link", "up"}   {"type": "status", "secs", "phase", "n", "gone"}   {"type": "error", "text"}   {"type": "done"}
Wejście: „round” = nowa próba (dopisuje też nowe urządzenia), „stop” albo koniec wejścia = koniec. Najwyżej 4 h.
Ograniczenie: punkt dostępowy albo router z „proxy ARP” odpowiada za urządzenia, więc ich zniknięcia nie widać od razu.
"""
import ipaddress
import json
import os
import re
import select
import socket
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lan_autotest as lan         # noqa: E402

IF = "eth0"
MAX_S = 4 * 3600
SWEEPS, SWEEP_GAP, RATE = 3, 2.0, 500      # przejścia po podsieci, odstęp między nimi, zapytań na sekundę
LEARN_S = 12                               # nauka przerw po ostatnim przejściu
PROBE_S = 1.0
GONE_MIN, GONE_MAX = 5.0, 40.0
MAX_HOSTS = 4096                           # większa podsieć: tylko /22 wokół testera
SETTLE_S = 45                              # po powrocie linku: tyle czekamy na pierwszą odpowiedź (STP w switchu)


def threshold(gap):
    """Po ilu sekundach ciszy urządzenie uznać za zniknięte; gap = najdłuższa dotąd przerwa między odpowiedziami."""
    return min(GONE_MAX, max(GONE_MIN, 2.5 * gap + 2))


def frame(own, ip, target, mac=None):
    """Pytanie ARP: do wszystkich albo wprost do karty mac."""
    dst = bytes.fromhex(mac.replace(":", "")) if mac else b"\xff" * 6
    return (dst + own + b"\x08\x06" + struct.pack("!HHBBH", 1, 0x0800, 6, 4, 1) + own + socket.inet_aton(ip) + b"\0" * 6
            + socket.inet_aton(target)).ljust(60, b"\0")


def parse(f):
    """(MAC, IP) nadawcy z ramki ARP (także z tagiem VLAN 0) albo None. IP None = zapytanie z 0.0.0.0."""
    if f[12:14] == b"\x81\x00":
        f = f[:12] + f[16:]
    if len(f) < 42 or f[12:20] != b"\x08\x06\x00\x01\x08\x00\x06\x04":
        return None
    mac, ip = f[22:28], socket.inet_ntoa(f[28:32])
    if mac[0] & 1 or mac == b"\0" * 6:
        return None
    return mac.hex(":"), None if ip == "0.0.0.0" else ip


class Device:
    __slots__ = ("ips", "last", "wall", "gap", "gone", "miss")

    def __init__(self, now, wall):
        self.ips, self.last, self.wall, self.gap, self.gone, self.miss = [], now, wall, 0.0, False, 0


class Table:
    """Kto jest i kto zniknął – bez sieci, żeby dało się sprawdzić testem."""

    def __init__(self, net, own):
        self.net, self.own, self.dev, self.known = net, own, {}, set()

    def heard(self, mac, ip, now, wall, add):
        """Odpowiedź urządzenia. Zwraca „back”, gdy wróciło. add = wolno dopisać nieznane (tylko w czasie zapamiętywania)."""
        if mac == self.own:
            return None
        ok_ip = ip and ipaddress.ip_address(ip) in self.net
        d = self.dev.get(mac)
        if d is None:
            if not add or not ok_ip:
                return None
            d = self.dev[mac] = Device(now, wall)
        back = d.gone
        if not back:
            d.gap = max(d.gap, now - d.last)
        elif ok_ip and ip not in d.ips:
            d.ips = []                             # wróciło z nowym adresem z DHCP
        d.last, d.wall, d.gone, d.miss = now, wall, False, 0
        if ok_ip and ip not in d.ips:
            d.ips = (d.ips + [ip])[-4:]            # komputer z dwiema kartami albo kilkoma adresami
        return "back" if back else None

    def lost(self, now):
        out = []
        for mac, d in self.dev.items():
            if mac in self.known and not d.gone and now - d.last > threshold(d.gap):
                d.gone = True
                out.append(mac)
        return out

    def unsteady(self, mac):
        """Telefon albo śpiący czujnik: znika też sam z siebie."""
        return self.dev[mac].gap > GONE_MIN or bool(int(mac[1], 16) & 2)

    def resume(self, now):
        """Po przerwie w linku testera cisza sprzed powrotu się nie liczy."""
        for d in self.dev.values():
            if not d.gone:
                d.last = now


def own_address(ifname):
    for ln in lan.run(["ip", "-4", "-o", "addr", "show", "dev", ifname])[1].splitlines():
        m = re.search(r"inet (\S+)/(\d+)", ln)
        if m and f"{ifname}:lt" not in ln:         # eth0:lt = dodatkowy adres do pingu
            return m[1], int(m[2])
    return None, None


def carrier(ifname):
    return lan.sysfs(f"/sys/class/net/{ifname}/carrier", "0") == "1"


def run(ifname, out):
    ip, prefix = own_address(ifname)
    if not ip:
        out({"type": "error", "text": "tester nie ma adresu IP"})
        return
    net = ipaddress.ip_network(f"{ip}/{prefix}", strict=False)
    if net.num_addresses > MAX_HOSTS:
        net = ipaddress.ip_network(f"{ip}/22", strict=False)
    mac = lan.sysfs(f"/sys/class/net/{ifname}/address")
    own = bytes.fromhex(mac.replace(":", ""))
    lan.oui_vendor("00:00:00:00:00:00")            # baza producentów wczytuje się kilka sekund – przed pomiarem, nie w trakcie
    s = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(0x0806))
    s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
    s.bind((ifname, 0x0806))
    s.setblocking(False)
    t = Table(net, mac)
    targets = [str(x) for x in net.hosts() if str(x) != ip]
    t0 = time.monotonic()
    sweep, sweep_no, sweep_at, learn_until = [], 0, t0, None     # zapamiętywanie: kolejka zapytań, numer przejścia
    phase, up, settle, last_probe, last_status, buf = "learn", True, None, {}, 0.0, b""

    def send(f):
        try:
            s.send(f)
        except OSError:                            # link właśnie zniknął albo kolejka karty pełna
            pass

    while True:
        now = time.monotonic()
        if now - t0 > MAX_S:
            break
        r, _, _ = select.select([s, 0], [], [], 0.02)
        if 0 in r:
            data = os.read(0, 4096)
            buf += data
            *cmds, buf = buf.split(b"\n")
            if not data or b"stop" in cmds:
                break
            if b"round" in cmds and phase == "watch":
                phase, sweep, sweep_no, sweep_at, learn_until = "learn", [], 0, now, None
        if s in r:
            for _ in range(500):
                try:
                    f = s.recv(200)
                except OSError:
                    break
                p = parse(f)
                if p:
                    if settle:                     # pierwsza odpowiedź po powrocie linku: sieć znów działa
                        settle = None
                        t.resume(time.monotonic())
                    if t.heard(p[0], p[1], time.monotonic(), time.time(), phase == "learn") == "back":
                        out({"type": "back", "mac": p[0], "ip": ", ".join(t.dev[p[0]].ips), "t": round(time.time())})
        link = carrier(ifname)
        if link != up:
            up = link
            settle = now + SETTLE_S if up else None
            out({"type": "link", "up": up})
        if up:
            # przejścia po podsieci (tylko w czasie zapamiętywania)
            if phase == "learn":
                if not sweep and sweep_no < SWEEPS and now >= sweep_at:
                    sweep, sweep_no = list(reversed(targets)), sweep_no + 1
                    next_send = now
                while sweep and next_send <= now:
                    send(frame(own, ip, sweep.pop()))
                    next_send += 1 / RATE
                    if not sweep:
                        sweep_at = now + SWEEP_GAP
                        if sweep_no == SWEEPS:
                            learn_until = now + LEARN_S
            for m, d in t.dev.items():
                if now - last_probe.get(m, 0) >= PROBE_S:
                    last_probe[m] = now
                    d.miss += 1
                    for a in d.ips:                # co trzecie pytanie bez odpowiedzi – do wszystkich (nowa karta, wymieniony port)
                        send(frame(own, ip, a, None if d.miss % 3 == 0 else m))
            if settle and now > settle:
                settle = None
                t.resume(now)
            if not settle:
                for m in t.lost(now):
                    d = t.dev[m]
                    out({"type": "gone", "mac": m, "ip": ", ".join(d.ips), "t": round(d.wall)})
            if phase == "learn" and learn_until and now >= learn_until:
                phase = "watch"
                new = [m for m in t.dev if m not in t.known]
                # kto odezwał się tylko raz na początku i zamilkł, tego nie ma czego pilnować
                for m in [m for m in new if now - t.dev[m].last > threshold(t.dev[m].gap)]:
                    new.remove(m)
                    del t.dev[m]
                t.known |= set(new)
                out({"type": "base", "n": len(t.known), "new": [
                    {"mac": m, "ip": ", ".join(t.dev[m].ips), "vendor": lan.oui_vendor(m) or "", "unsteady": t.unsteady(m)} for m in new]})
        if now - last_status >= 1:
            last_status = now
            left = 0 if phase == "watch" else round(learn_until - now) if learn_until else None
            out({"type": "status", "secs": round(now - t0), "phase": phase, "left": left, "link": up,
                 "n": len(t.dev), "gone": sum(d.gone for d in t.dev.values())})
    out({"type": "done", "secs": round(time.monotonic() - t0)})


def main():
    if os.geteuid() != 0:
        sys.exit("Uruchom przez sudo")

    def out(obj):
        print(json.dumps(obj, ensure_ascii=False), flush=True)
    try:
        run(IF, out)
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), 1)


if __name__ == "__main__":
    main()
