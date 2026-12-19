#!/usr/bin/env python3
"""Długi ping: co sekundę brama i internet naraz, do wyłapania przerw typu „czasem rwie”.

Działa bez roota (gniazda ICMP DGRAM). Wypisuje JSON Lines, jedna próbka na sekundę:
  python3 dlugi_ping.py [-i eth0] [-n LICZBA] [-t ADRES]      -t: jedno urządzenie zamiast bramy i internetu
Statystyki i lista przerw (Stats) są tutaj, rysuje je aplikacja.
"""
import argparse
import json
import os
import re
import select
import signal
import socket
import struct
import subprocess
import sys
import time

INTERNET = "1.1.1.1"
INTERVAL = 1.0                 # s; odpowiedź po tym czasie liczy się jako zgubiona
MAX_S = 24 * 3600              # po dobie pomiar kończy się sam
MIN_OUTAGE = 2                 # tyle kolejnych sekund bez odpowiedzi to już „przerwa”, jedna to zgubiony pakiet
MAX_BUCKETS = 560              # tyle kolumn ma najwyżej wykres całości (potem łączone po dwie)
MAX_OUTAGES = 500
SO_TIMESTAMPNS = 35
CAUSES = {"link": "brak linku (kabel lub port)", "lan": "brak odpowiedzi bramy (sieć lokalna)",
          "net": "brak internetu (brama działa)", "dev": "urządzenie nie odpowiada"}


# ---------------------------------------------------------------- statystyki
def bucket(ms):
    """[min, maks, suma, odebrane, zgubione] – jedna kolumna wykresu."""
    return [ms, ms, ms, 1, 0] if ms is not None else [None, None, 0.0, 0, 1]


def merge(a, b):
    lo, hi = [x for x in (a[0], b[0]) if x is not None], [x for x in (a[1], b[1]) if x is not None]
    return [min(lo, default=None), max(hi, default=None), a[2] + b[2], a[3] + b[3], a[4] + b[4]]


class Track:
    """Jeden cel (brama albo internet): liczby i wykres o stałym zużyciu pamięci."""

    def __init__(self):
        self.ok = self.lost = 0
        self.sum = self.jsum = 0.0
        self.jn = 0
        self.min = self.max = self.prev = None
        self.per = 1                          # ile sekund mieści jedna kolumna wykresu całości
        self.all, self.part, self.part_n = [], None, 0
        self.recent = []                      # ostatnie 5 min, sekunda po sekundzie

    def add(self, ms):
        if ms is None:
            self.lost += 1
        else:
            self.ok += 1
            self.sum += ms
            self.min = ms if self.min is None else min(self.min, ms)
            self.max = ms if self.max is None else max(self.max, ms)
            if self.prev is not None:
                self.jsum += abs(ms - self.prev)
                self.jn += 1
        self.prev = ms                        # jitter liczony tylko między sąsiednimi odpowiedziami
        b = bucket(ms)
        self.recent.append(b)
        del self.recent[:-300]
        self.part = merge(self.part, b) if self.part else b
        self.part_n += 1
        if self.part_n >= self.per:
            self.all.append(self.part)
            self.part, self.part_n = None, 0
            if len(self.all) >= MAX_BUCKETS:
                self.all = [merge(*self.all[i:i + 2]) for i in range(0, len(self.all), 2)]
                self.per *= 2

    def columns(self, whole):
        if not whole:
            return self.recent, 1
        return self.all + ([self.part] if self.part else []), self.per

    @property
    def sent(self):
        return self.ok + self.lost

    def numbers(self):
        def r(v):
            return None if v is None else round(v, 2)
        return {"sent": self.sent, "lost": self.lost,
                "loss_pct": round(100 * self.lost / self.sent, 2) if self.sent else 0.0,
                "min_ms": r(self.min), "avg_ms": r(self.sum / self.ok) if self.ok else None,
                "max_ms": r(self.max), "jitter_ms": r(self.jsum / self.jn) if self.jn else None}


class Stats:
    """Zbiera próbki {"t", "gw", "net", "link"}; przerwy = ≥ MIN_OUTAGE sekund z rzędu bez odpowiedzi."""

    def __init__(self, device=False):
        self.device = device                                       # ping jednego urządzenia: wynik w „gw”, „net” puste
        self.gw, self.net = Track(), Track()
        self.n = 0
        self.start = self.end = None
        self.outages, self.outages_n, self.outage_s = [], 0, 0     # zakończone: {"t", "s", "cause"}
        self.cur = None                                            # trwająca (także krótsza niż MIN_OUTAGE)

    def cause(self, s):
        """Co nie działa w tej sekundzie (None = wszystko w porządku)."""
        if not s["link"]:
            return "link"
        if self.device:                       # od początku cisza = może po prostu nie odpowiada na ping
            return "dev" if s["gw"] is None and self.gw.ok else None
        gw, net = s["gw"] is not None, s["net"] is not None
        if net:
            return None                       # internet odpowiada, więc droga przez bramę działa
        if not gw and (self.gw.ok or not self.net.ok):
            return "lan"
        # internet milczy: przerwą jest dopiero wtedy, gdy wcześniej odpowiadał (sieć może go nie mieć)
        return "net" if self.net.ok else None

    def add(self, s):
        """Dokłada próbkę; zwraca właśnie zakończoną przerwę albo None."""
        self.gw.add(s["gw"])
        self.net.add(s["net"])
        self.n += 1
        self.start, self.end = self.start or s["t"], s["t"]
        why, done = self.cause(s), None
        if why:
            if self.cur is None:
                self.cur = {"t": s["t"], "s": 0, "cause": why}
            self.cur["s"] += 1
            order = ("net", "dev", "lan", "link")    # jedna przerwa, najpoważniejsza przyczyna
            self.cur["cause"] = max(self.cur["cause"], why, key=order.index)
        elif self.cur:
            done = self.close()
        return done

    def close(self):
        o, self.cur = self.cur, None
        if not o or o["s"] < MIN_OUTAGE:
            return None
        self.outages_n += 1
        self.outage_s += o["s"]
        self.outages = (self.outages + [o])[-MAX_OUTAGES:]
        return o

    def ongoing(self):
        return self.cur if self.cur and self.cur["s"] >= MIN_OUTAGE else None

    def level(self):
        """Ocena całości: OK / UWAGA (pojedyncze straty) / BŁĄD (były przerwy)."""
        if self.outages_n or self.ongoing():
            return "BŁĄD"
        # cel, który nigdy nie odpowiedział, nie świadczy o stratach (brama bez pingu, sieć bez internetu)
        return "UWAGA" if any(t.ok and t.lost for t in (self.gw, self.net)) or not self.gw.ok + self.net.ok else "OK"

    def report(self):
        def when(t):
            return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t))
        cur = self.ongoing()
        return {"start": when(self.start) if self.start else None, "duration_s": self.n, "status": self.level(),
                "gateway": self.gw.numbers(), "internet": self.net.numbers(),
                "outages": [{"start": when(o["t"]), "seconds": o["s"], "cause": CAUSES[o["cause"]]}
                            for o in self.outages + ([cur] if cur else [])],
                "chart": {"seconds_per_column": self.gw.per, "fields": ["min", "max", "sum", "ok", "lost"],
                          "gateway": self.gw.columns(True)[0], "internet": self.net.columns(True)[0]}}


# ---------------------------------------------------------------- pomiar
def checksum(b):
    b += b"\0" * (len(b) % 2)
    s = sum(struct.unpack(f"!{len(b) // 2}H", b))
    while s >> 16:
        s = (s & 0xFFFF) + (s >> 16)
    return ~s & 0xFFFF


class Pinger:
    def __init__(self, ifname, family=socket.AF_INET):
        self.v6 = family == socket.AF_INET6        # IPv6: urządzenie znane tylko z adresu fe80 (2026-12-19)
        self.sock = socket.socket(family, socket.SOCK_DGRAM, socket.IPPROTO_ICMPV6 if self.v6 else socket.IPPROTO_ICMP)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, ifname.encode())
        self.sock.setsockopt(socket.SOL_SOCKET, SO_TIMESTAMPNS, 1)      # chwila odbioru z jądra, nie z Pythona
        self.sock.setblocking(False)
        self.token = os.urandom(8)

    def send(self, target, seq):
        body = self.token + struct.pack("!I", seq) + bytes(36)
        head = struct.pack("!BBHHH", 128 if self.v6 else 8, 0, 0, 0, seq & 0xFFFF)
        # ICMPv6: sumę liczy jądro (pseudo-nagłówek z adresami)
        pkt = head if self.v6 else head[:2] + struct.pack("!H", checksum(head + body)) + head[4:]
        pkt += body
        for _ in range(2):                    # pierwszy błąd może dotyczyć jeszcze poprzedniego pakietu
            try:
                t0 = time.time_ns()
                self.sock.sendto(pkt, target if isinstance(target, tuple) else (target, 0))
                return t0
            except OSError:
                continue
        return None

    def receive(self):
        """(seq, czas odbioru w ns) kolejnych odpowiedzi na nasze pakiety."""
        while True:
            try:
                data, anc, _, _ = self.sock.recvmsg(256, 128)
            except OSError:
                return
            now = time.time_ns()
            for lvl, typ, val in anc:
                if lvl == socket.SOL_SOCKET and typ == SO_TIMESTAMPNS and len(val) >= 16:
                    sec, ns = struct.unpack("qq", val[:16])
                    now = sec * 1_000_000_000 + ns
            if len(data) >= 20 and data[0] == (129 if self.v6 else 0) and data[8:16] == self.token:
                yield struct.unpack("!I", data[16:20])[0], now


def gateway(ifname):
    try:
        out = subprocess.run(["ip", "-4", "route", "show", "default", "dev", ifname],
                             capture_output=True, text=True, timeout=1).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r"default via (\S+)", out)
    return m.group(1) if m else None


def carrier(ifname):
    try:
        with open(f"/sys/class/net/{ifname}/carrier") as f:
            return f.read().strip() == "1"
    except OSError:                           # interfejs wyłączony = brak linku
        return False


def measure(ifname, count, emit, device=None):
    fam, dest = socket.AF_INET, None
    if device:
        fam = socket.AF_INET6 if ":" in device else socket.AF_INET
        try:                                  # nazwa → adres raz, na początku
            dest = socket.getaddrinfo(device, None, fam, socket.SOCK_DGRAM)[0][4]
        except OSError:
            emit({"type": "error", "text": "Nazwa nieznana (DNS)." if fam == socket.AF_INET else "Zły adres IPv6."})
            return 1
        device = dest[0]
        dest = dest if fam == socket.AF_INET6 else device
    try:
        pg, pn = Pinger(ifname, fam), Pinger(ifname)
    except PermissionError:
        emit({"type": "error", "text": "System nie pozwala na ping bez uprawnień roota."})
        return 1
    gw, up, inet = dest or gateway(ifname), carrier(ifname), None if device else INTERNET
    emit({"type": "start", "interface": ifname, "gateway": device or gw, "internet": inet})
    for target, p in ((gw, pg), (inet, pn)):      # rozgrzewka: ARP i nauka MAC w switchu, nie liczona
        if target:
            p.send(target, 0)
    time.sleep(0.5)
    nxt, missed, seq = time.monotonic(), 0, 0
    while seq < count:
        seq += 1
        link = carrier(ifname)
        if not device and link and (not up or not gw or (missed and missed % 5 == 0)):    # po wpięciu kabla brama może być inna
            new = gateway(ifname)
            if new and new != gw:
                gw = new
                emit({"type": "gateway", "gateway": gw})
        up, t = link, time.time()
        sent = {pg: pg.send(gw, seq) if gw else None, pn: pn.send(inet, seq) if inet else None}
        rtt = {pg: None, pn: None}
        nxt += INTERVAL
        while True:
            left = nxt - time.monotonic()
            if left <= 0:
                break
            for s in select.select([pg.sock, pn.sock], [], [], left)[0]:
                p = pg if s is pg.sock else pn
                for n, at in p.receive():
                    if n == seq and sent[p] and rtt[p] is None:
                        rtt[p] = round(max(0, at - sent[p]) / 1e6, 3)
        if nxt < time.monotonic() - 5:        # system stał (np. uśpienie) – nie nadrabiaj zaległych sekund
            nxt = time.monotonic()
        missed = 0 if rtt[pg] is not None else missed + 1
        emit({"type": "ping", "t": round(t, 2), "gw": rtt[pg], "net": rtt[pn], "link": link and carrier(ifname)})
    emit({"type": "done"})
    return 0


def main():
    ap = argparse.ArgumentParser(description="Długi ping bramy i internetu (JSON Lines)")
    ap.add_argument("-i", "--interface", default="eth0")
    ap.add_argument("-n", "--count", type=int, default=MAX_S, help="ile sekund mierzyć")
    ap.add_argument("-t", "--target", help="jedno urządzenie zamiast bramy i internetu")
    a = ap.parse_args()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))

    def emit(obj):
        print(json.dumps(obj, ensure_ascii=False), flush=True)
    try:
        sys.exit(measure(a.interface, a.count, emit, a.target))
    except (KeyboardInterrupt, BrokenPipeError):      # aplikacja zamknięta = koniec pomiaru
        os._exit(0)


if __name__ == "__main__":
    main()
