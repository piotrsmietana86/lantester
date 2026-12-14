#!/usr/bin/env python3
"""Pomiar prędkości (bez roota), JSON Lines na wyjściu:
  python3 predkosc.py --internet [-i eth0]   pobieranie i wysyłanie do serwerów Cloudflare + opóźnienie pod obciążeniem
  python3 predkosc.py --lan [-i eth0]        iperf3 do urządzenia w tej samej sieci (sam je znajduje: otwarty port 5201)

Liczone są bajty danych (bez nagłówków), więc pełne łącze 1 Gb/s to ok. 940 Mb/s.
"""
import argparse
import concurrent.futures as cf
import ipaddress
import json
import os
import re
import signal
import socket
import ssl
import subprocess
import sys
import threading
import time

import dlugi_ping

HOST = "speed.cloudflare.com"           # najbliższy, ale po ok. 1,5 GB odmawia pobierania na godzinę (429)
# (serwer, ścieżka, ile połączeń naraz, MB na jedno żądanie); zapasowe dopuszczają najwyżej 2 połączenia i mało żądań
DOWN = ((HOST, "/__down?bytes={size}", 4, 50), ("fsn1-speed.hetzner.com", "/1GB.bin", 2, 1000),
        ("proof.ovh.net", "/files/1Gb.dat", 2, 1000))
UP = (HOST, "/__up", 4, 50)
WARMUP_S, MEASURE_S = 2, 6     # rozpęd (nie liczony) i właściwy pomiar
STEP_S = 0.5                   # co tyle punkt na wykresie
IPERF_PORT, IPERF_S = 5201, 6


class Fail(Exception):
    """Błąd z komunikatem dla użytkownika."""


class Refused(Fail):
    """Serwer odmawia albo nie odpowiada – warto spróbować następnego."""


# ---------------------------------------------------------------- internet
def connect(ifname, host):
    try:
        addr = socket.getaddrinfo(host, 443, socket.AF_INET, socket.SOCK_STREAM)[0][4]
    except OSError:
        raise Refused("Nie udało się znaleźć serwera pomiaru (DNS lub brak internetu).") from None
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, ifname.encode())
    s.settimeout(5)
    ctx = ssl.create_default_context()
    # procesor Pi 4 nie ma sprzętowego AES; ChaCha20 jest na nim kilka razy szybszy
    ctx.maximum_version = ssl.TLSVersion.TLSv1_2
    ctx.set_ciphers("ECDHE+CHACHA20")
    try:
        s.connect(addr)
        return ctx.wrap_socket(s, server_hostname=host)
    except OSError as e:
        s.close()
        raise Refused(f"Brak połączenia z serwerem pomiaru ({e.strerror or e}).") from None


def read_head(s):
    """Nagłówek odpowiedzi → (kod, długość treści, początek treści)."""
    buf = b""
    while b"\r\n\r\n" not in buf:
        d = s.recv(4096)
        if not d:
            raise OSError("serwer zamknął połączenie")
        buf += d
    head, rest = buf.split(b"\r\n\r\n", 1)
    n = re.search(rb"(?i)content-length: *(\d+)", head)
    return int(head.split()[1]), int(n.group(1)) if n else 0, rest


class Flow(threading.Thread):
    """Jedno połączenie, które pobiera albo wysyła, aż dostanie „stop”."""

    def __init__(self, ifname, up, host, path, mb):
        super().__init__(daemon=True)
        self.up, self.host, self.path, self.size = up, host, path, mb * 1000000
        self.bytes, self.stop, self.error, self.refused = 0, False, None, False
        self.sock = connect(ifname, host)

    def run(self):
        try:
            while not self.stop:
                (self.upload if self.up else self.download)()
        except (OSError, ValueError, IndexError, Fail) as e:
            if not self.stop:
                self.error, self.refused = str(e), isinstance(e, Refused)
        finally:
            self.sock.close()

    def check(self, code):
        if code == 429:
            raise Refused("Serwer pomiaru chwilowo odmawia (za dużo pomiarów). Spróbuj za godzinę.")
        if code not in (200, 206):
            raise Refused(f"Serwer pomiaru odpowiedział błędem {code}.")

    def download(self):
        size = self.size
        self.sock.sendall(f"GET {self.path.format(size=size)} HTTP/1.1\r\nHost: {self.host}\r\nUser-Agent: lantester\r\n"
                          f"Range: bytes=0-{size - 1}\r\n\r\n".encode())
        code, left, rest = read_head(self.sock)
        self.check(code)
        left -= len(rest)
        self.bytes += len(rest)
        buf = bytearray(65536)
        while left > 0 and not self.stop:
            n = self.sock.recv_into(buf, min(left, len(buf)))
            if not n:
                raise OSError("serwer zamknął połączenie")
            left -= n
            self.bytes += n

    def upload(self):
        size, block = self.size, os.urandom(65536)
        self.sock.sendall(f"POST {self.path} HTTP/1.1\r\nHost: {self.host}\r\nContent-Type: application/octet-stream\r\n"
                          f"Content-Length: {size}\r\n\r\n".encode())
        while size > 0 and not self.stop:
            b = block[:size]
            self.sock.sendall(b)
            size -= len(b)
            self.bytes += len(b)
        if not self.stop:
            code, left, rest = read_head(self.sock)
            self.check(code)
            while left > len(rest):
                rest += self.sock.recv(4096) or bytes(left)


class Latency(threading.Thread):
    """Ping w tle: mediana opóźnienia w spoczynku i pod obciążeniem."""

    def __init__(self, ifname):
        super().__init__(daemon=True)
        self.rtt, self.stop = [], False
        self.p = dlugi_ping.Pinger(ifname)

    def run(self):
        seq, sent = 0, {}
        while not self.stop:
            seq += 1
            sent[seq] = self.p.send(dlugi_ping.INTERNET, seq)
            time.sleep(0.2)
            for n, at in self.p.receive():
                if sent.get(n):
                    self.rtt.append(max(0, at - sent.pop(n)) / 1e6)

    def median(self, a=0, b=None):
        v = sorted(self.rtt[a:b])
        return round(v[len(v) // 2], 1) if v else None


def transfer(ifname, up, emit, lat, server):
    name, (host, path, conns, mb) = "up" if up else "down", server
    emit({"type": "step", "id": name})
    with cf.ThreadPoolExecutor(conns) as ex:
        flows = list(ex.map(lambda _: Flow(ifname, up, host, path, mb), range(conns)))
    for f in flows:
        f.start()
    t0 = last = time.monotonic()
    prev = base = 0
    base_t = None
    mark = 0
    try:
        while last - t0 < WARMUP_S + MEASURE_S:
            time.sleep(STEP_S)
            now, total = time.monotonic(), sum(f.bytes for f in flows)
            emit({"type": "rate", "id": name, "t": round(now - t0, 2), "mbps": round((total - prev) * 8 / (now - last) / 1e6, 1)})
            prev, last = total, now
            if base_t is None and now - t0 >= WARMUP_S - 0.05:
                base, base_t, mark = total, now, len(lat.rtt)
            no = next((f for f in flows if f.refused), None)
            if no:                            # odmowa choćby jednemu połączeniu zaniża wynik
                raise Refused(no.error)
            if all(f.error for f in flows):
                raise Refused("Połączenie zerwane w czasie pomiaru.")      # następny serwer może działać
    finally:
        for f in flows:
            f.stop = True
    mbps = (prev - base) * 8 / (last - base_t) / 1e6
    if mbps < 0.01:
        raise Fail("Dane nie płyną: połączenie zestawione, ale nic nie przechodzi.")
    res = {"type": "result", "id": name, "mbps": round(mbps, 1), "server": host, "bytes": prev, "ping_ms": lat.median(mark)}
    for f in flows:
        f.join(3)
    emit(res)


def internet(ifname, emit):
    emit({"type": "start", "mode": "internet", "server": HOST, "link": link_speed(ifname)})
    lat = Latency(ifname)
    lat.start()
    time.sleep(2.2)
    emit({"type": "idle", "ping_ms": lat.median()})
    try:
        for i, server in enumerate(DOWN):
            try:
                transfer(ifname, False, emit, lat, server)
                break
            except Refused:
                if i == len(DOWN) - 1 or lat.median() is None:      # bez pingu nie ma internetu, zapas nie pomoże
                    raise
        time.sleep(1)
        transfer(ifname, True, emit, lat, UP)
    finally:
        lat.stop = True


# ---------------------------------------------------------------- sieć lokalna
def link_speed(ifname):
    try:
        with open(f"/sys/class/net/{ifname}/speed") as f:
            return max(0, int(f.read())) or None
    except (OSError, ValueError):             # np. Wi-Fi
        return None


def subnet(ifname):
    out = subprocess.run(["ip", "-4", "-o", "addr", "show", "dev", ifname], capture_output=True, text=True).stdout
    m = re.search(r"inet (\d+\.\d+\.\d+\.\d+)/(\d+)", out)
    if not m:
        raise Fail("Brak adresu IP na kablu.")
    ip = m.group(1)
    return ip, ipaddress.ip_network(f"{ip}/{max(22, int(m.group(2)))}", strict=False)      # dużej sieci tylko okolica


def find_iperf(ifname):
    """Urządzenia w sieci z otwartym portem iperf3."""
    me, net = subnet(ifname)

    def probe(ip):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, ifname.encode())
                s.settimeout(0.8)
                s.connect((ip, IPERF_PORT))
                return ip
            except OSError:
                return None
    # własne adresy testera (np. Wi-Fi w tej samej sieci) to nie drugie urządzenie
    own = set(re.findall(r"inet (\d+\.\d+\.\d+\.\d+)", subprocess.run(
        ["ip", "-4", "-o", "addr"], capture_output=True, text=True).stdout)) | {me}
    hosts = [str(h) for h in net.hosts() if str(h) not in own]
    with cf.ThreadPoolExecutor(128) as ex:
        return [x for x in ex.map(probe, hosts) if x]


def iperf(ifname, host, reverse, emit):
    name = "down" if reverse else "up"
    emit({"type": "step", "id": name})
    cmd = ["iperf3", "-c", host, "--bind-dev", ifname, "-t", str(IPERF_S), "-O", "1", "--json-stream",
           "--connect-timeout", "3000"] + (["-R"] if reverse else [])
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    except FileNotFoundError:
        raise Fail("Na testerze brakuje programu iperf3 (uruchom install.sh).") from None
    end, err = None, ""
    try:
        for ln in p.stdout:
            try:
                m = json.loads(ln)
            except ValueError:
                continue
            d = m.get("data")
            if m.get("event") == "interval" and not d["sum"].get("omitted"):
                emit({"type": "rate", "id": name, "t": round(d["sum"]["end"], 1),
                      "mbps": round(d["sum"]["bits_per_second"] / 1e6, 1)})
            elif m.get("event") == "error":
                err = str(d)
            elif m.get("event") == "end":
                end = d
    finally:
        p.kill()
        p.wait()
    if err or not end or "sum_received" not in end:
        raise Fail("Drugie urządzenie jest zajęte innym pomiarem." if "busy" in err else
                   f"iperf3: {err or 'pomiar przerwany'}")
    emit({"type": "result", "id": name, "mbps": round(end["sum_received"]["bits_per_second"] / 1e6, 1),
          "bytes": end["sum_received"]["bytes"], "retransmits": end["sum_sent"].get("retransmits")})


def lan(ifname, emit):
    emit({"type": "start", "mode": "lan", "server": None, "link": link_speed(ifname)})
    found = find_iperf(ifname)
    if not found:
        raise Fail("Nie znalazłem w sieci urządzenia z iperf3. Na drugim komputerze uruchom: iperf3 -s")
    emit({"type": "server", "server": found[0], "others": found[1:]})
    iperf(ifname, found[0], True, emit)
    time.sleep(0.5)                           # serwer potrzebuje chwili między pomiarami
    iperf(ifname, found[0], False, emit)


def main():
    ap = argparse.ArgumentParser(description="Pomiar prędkości (JSON Lines)")
    ap.add_argument("-i", "--interface", default="eth0")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--internet", action="store_true")
    g.add_argument("--lan", action="store_true")
    a = ap.parse_args()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))

    def emit(obj):
        print(json.dumps(obj, ensure_ascii=False), flush=True)
    try:
        (internet if a.internet else lan)(a.interface, emit)
        emit({"type": "done"})
    except Fail as e:
        emit({"type": "error", "text": str(e)})
        sys.exit(1)
    except (BrokenPipeError, KeyboardInterrupt):
        os._exit(0)


if __name__ == "__main__":
    main()
