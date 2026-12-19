#!/usr/bin/env python3
"""
Nagrywanie ruchu z kabla do pliku .pcap (otwiera go Wireshark) i podsumowanie: co to za ruch i kto nadaje.

    python3 nagrywanie.py -i eth0          (bez roota; JSON Lines, koniec: SIGTERM albo zamknięcie stdin)

Pakiety zapisuje tcpdump uruchomiony dokładnie jednym dozwolonym poleceniem sudo (TCPDUMP); po otwarciu karty
sam przechodzi na zwykłego użytkownika (-Z), więc można go zatrzymać bez roota. Niczego nie wysyła w sieć.
Nagrania zawierają cudzy ruch: zostają na testerze w ~/nagrania (tylko do odczytu właściciela), nie trafiają na GitHub.
"""
import argparse
import getpass
import json
import os
import resource
import select
import shutil
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
from collections import Counter

DIR = os.path.expanduser("~/nagrania")
LIMIT = 1_000_000_000                  # największe nagranie
MIN_FREE = 3_000_000_000               # tyle miejsca ma zostać na karcie
MAX_S = 24 * 3600
STORM = 500                            # rozgłoszeń na sekundę – znacznie więcej niż w zdrowej sieci
UDP = {53: "DNS", 67: "DHCP", 68: "DHCP", 123: "NTP (zegar)", 137: "NetBIOS", 138: "NetBIOS", 443: "HTTPS (QUIC)",
       546: "DHCPv6", 547: "DHCPv6", 1900: "SSDP (UPnP)", 5353: "mDNS", 5355: "LLMNR", 5678: "MikroTik (MNDP)",
       10001: "Ubiquiti (wykrywanie)"}
TCP = {22: "SSH", 53: "DNS", 80: "HTTP", 443: "HTTPS", 445: "Pliki Windows (SMB)", 3389: "Pulpit zdalny", 5201: "iperf3"}
ETH = {0x0806: "ARP", 0x88cc: "LLDP", 0x8863: "PPPoE", 0x8864: "PPPoE", 0x888e: "802.1X", 0x8809: "LACP", 0x9000: "Test pętli"}


def tcpdump_cmd(ifname):
    """Musi być identyczne z regułą sudoers w install.sh."""
    return ["sudo", "-n", "/usr/bin/tcpdump", "-i", ifname, "-Z", getpass.getuser(), "-B", "65536", "-n", "-U", "-w", "-"]


def classify(p):
    """Rodzaj ruchu jednej ramki Ethernet."""
    off, et = 12, int.from_bytes(p[12:14], "big")
    while et in (0x8100, 0x88a8) and len(p) >= off + 6:
        off += 4
        et = int.from_bytes(p[off:off + 2], "big")
    ip = off + 2
    if et == 0x0800 and len(p) >= ip + 20:
        proto, l4 = p[ip + 9], ip + (p[ip] & 15) * 4
        if (p[ip + 6] & 0x1F) or p[ip + 7]:            # dalszy fragment – nie ma w nim portów
            return "Fragmenty IP"
    elif et == 0x86dd and len(p) >= ip + 40:
        proto, l4 = p[ip + 6], ip + 40
        if proto == 0 and len(p) >= l4 + 8:            # nagłówek hop-by-hop (MLD)
            proto, l4 = p[l4], l4 + 8 + p[l4 + 1] * 8
    elif et < 1536:
        if p[:6] in (b"\x01\x80\xc2\0\0\0", b"\x01\0\x0c\xcc\xcc\xcd"):
            return "STP"
        return "CDP i podobne" if p[:5] == b"\x01\0\x0c\xcc\xcc" else "Inne"
    else:
        return ETH.get(et, "Inne")
    if proto in (6, 17):
        a, b = int.from_bytes(p[l4:l4 + 2], "big"), int.from_bytes(p[l4 + 2:l4 + 4], "big")
        names = TCP if proto == 6 else UDP
        return names.get(b) or names.get(a) or ("Inne TCP" if proto == 6 else "Inne UDP")
    return {1: "Ping (ICMP)", 2: "IGMP", 58: "ICMPv6"}.get(proto, "Inne")


class Analysis:
    """Czyta plik .pcap na bieżąco, we własnym tempie – zapis na tym nie cierpi."""

    def __init__(self, path, own=b""):
        self.f, self.own, self.rest, self.head = open(path, "rb"), own, b"", False
        self.n = self.bytes = self.read = self.foreign = self.own_n = self.bcast = 0
        self.kinds, self.kind_bytes, self.dev, self.dev_bytes, self.sec = Counter(), Counter(), Counter(), Counter(), Counter()
        self.ips, self.first, self.last = {}, None, None

    def feed(self, until):
        """Przetwarza to, co już jest w pliku, najdłużej do chwili „until”. True = wszystko przeczytane."""
        while time.monotonic() < until:
            data = self.f.read(1 << 18)
            if not data:
                return True
            self.read += len(data)
            self._packets(self.rest + data)
        return False

    def _packets(self, b):
        pos, end = 0, len(b)
        if not self.head:
            if end < 24:
                self.rest = b
                return
            if b[:4] != b"\xd4\xc3\xb2\xa1":
                raise ValueError("nieznany format nagrania")
            pos, self.head = 24, True
        own = self.own
        while pos + 16 <= end:
            sec, us, cap, size = struct.unpack_from("<IIII", b, pos)
            if pos + 16 + cap > end:
                break
            p = b[pos + 16:pos + 16 + min(cap, 128)]
            pos += 16 + cap
            if cap < 14:
                continue
            self.last = sec + us / 1e6
            if self.first is None:
                self.first = self.last
            self.n += 1
            self.bytes += size
            dst, src = p[:6], p[6:12]
            kind = classify(p)
            self.kinds[kind] += 1
            self.kind_bytes[kind] += size
            self.dev[src] += 1
            self.dev_bytes[src] += size
            mine = src == own or dst == own
            self.own_n += mine
            if dst[0] & 1:
                if dst == b"\xff" * 6 and not mine:
                    self.bcast += 1
                    self.sec[sec] += 1
            elif not mine:
                self.foreign += 1
            if kind == "ARP" and cap >= 42:
                i = p.find(b"\x08\x06", 12, 22)
                ip = p[i + 16:i + 20]
                if i > 0 and len(ip) == 4 and any(ip):
                    self.ips[p[i + 10:i + 16]] = socket.inet_ntoa(ip)
        self.rest = b[pos:]

    def live(self, vendor):
        return {"packets": self.n, "bytes": self.bytes, "kinds": self.kinds.most_common(6),
                "devices": [[m.hex(":"), self.ips.get(m, ""), c, "ten tester" if m == self.own else vendor(m.hex(":"))] for m, c in self.dev.most_common(6)],
                "ndev": len(self.dev)}

    def summary(self, vendor):
        s = {"packets": self.n, "bytes": self.bytes, "own": self.own_n, "broadcast": self.bcast, "foreign": self.foreign,
             "broadcast_peak": max(self.sec.values(), default=0), "ndev": len(self.dev),
             "kinds": [[k, c, self.kind_bytes[k]] for k, c in self.kinds.most_common()],
             "devices": [{"mac": m.hex(":"), "ip": self.ips.get(m, ""), "vendor": "ten tester" if m == self.own else vendor(m.hex(":")),
                          "packets": c, "bytes": self.dev_bytes[m]} for m, c in self.dev.most_common(40)]}
        s["storm"] = s["broadcast_peak"] >= STORM
        s["mirror"] = self.foreign > 200 and self.foreign > self.n * 0.1
        return s


def emit(**m):
    print(json.dumps(m, ensure_ascii=False), flush=True)


def children(pid):
    try:
        with open(f"/proc/{pid}/task/{pid}/children") as f:
            kids = [int(x) for x in f.read().split()]
    except OSError:
        return []
    return kids + [g for k in kids for g in children(k)]


def stop_tcpdump(p):
    """tcpdump działa już jako zwykły użytkownik, sudo nad nim – jako root (kończy się samo)."""
    end = time.monotonic() + 5
    while p.poll() is None and time.monotonic() < end:
        for pid in children(p.pid):
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
        try:
            p.wait(0.3)
        except subprocess.TimeoutExpired:
            pass
    return p.poll() is not None


class Vendors:
    """Producent po MAC. Baza wczytuje się ok. 5 s, więc w tle od początku nagrywania."""

    def __init__(self):
        self.fn, self.known = None, {}
        self.thread = threading.Thread(target=self._load, daemon=True)
        self.thread.start()

    def _load(self):
        try:
            import lan_autotest
            lan_autotest.oui_vendor("00:00:00:00:00:00")
            self.fn = lan_autotest.oui_vendor
        except Exception:  # noqa: BLE001
            pass

    def __call__(self, mac):
        if not self.fn:
            return ""
        if mac not in self.known:
            self.known[mac] = self.fn(mac) or ""
        return self.known[mac]


def record(ifname, cmd=None):
    os.makedirs(DIR, mode=0o700, exist_ok=True)
    if shutil.disk_usage(DIR).free < MIN_FREE + 50_000_000:
        emit(type="error", text="Za mało miejsca na karcie – usuń stare nagrania")
        return 1
    stop = []
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, lambda *_: stop.append("zatrzymane"))
    path = os.path.join(DIR, time.strftime("nagranie_%Y-%m-%d_%H-%M-%S.pcap"))
    try:
        with open(f"/sys/class/net/{ifname}/address") as f:
            own = bytes.fromhex(f.read().strip().replace(":", ""))
    except (OSError, ValueError):
        own = b""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_APPEND, 0o600)
    cap = LIMIT + 200_000_000                          # gdyby ten program zginął, jądro i tak zatrzyma zapis
    p = subprocess.Popen(cmd or tcpdump_cmd(ifname), stdin=subprocess.DEVNULL, stdout=fd, stderr=subprocess.PIPE,
                         preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_FSIZE, (cap, cap)))
    os.close(fd)
    os.nice(10)                                        # analiza ustępuje zapisowi (tcpdump już działa)
    t0, an, vendor = time.monotonic(), Analysis(path, own), Vendors()
    started = time.strftime("%Y-%m-%d %H:%M:%S")
    emit(type="start", file=os.path.basename(path), limit=LIMIT)
    why, size0, t1 = "zatrzymane", 0, t0
    try:
        while not stop:
            if p.poll() is not None:
                why = "przerwane"
                break
            an.feed(time.monotonic() + 0.7)
            r, _, _ = select.select([0], [], [], max(0.05, 1 - (time.monotonic() - t1)))
            if r and not os.read(0, 100):              # aplikacja zniknęła
                break
            now, size = time.monotonic(), os.path.getsize(path)
            if now - t1 < 0.95:
                continue
            emit(type="stat", t=round(now - t0, 1), size=size, mbps=round((size - size0) * 8 / 1e6 / (now - t1), 2), **an.live(vendor))
            size0, t1 = size, now
            if size >= LIMIT:
                why = "osiągnęło 1 GB"
            elif now - t0 > MAX_S:
                why = "trwało 24 godziny"
            elif shutil.disk_usage(DIR).free < MIN_FREE:
                why = "kończy się miejsce na karcie"
            else:
                continue
            break
    finally:
        dur = time.monotonic() - t0
        ended = stop_tcpdump(p)
    err = p.stderr.read().decode(errors="replace") if ended else ""
    size = os.path.getsize(path)
    if size < 24:                                      # nie ruszyło
        os.unlink(path)
        emit(type="error", text="Nagrywanie nie ruszyło: " + (
            "brak uprawnień – uruchom ponownie install.sh" if "sudo" in err or "password" in err else err.strip()[-150:] or "brak odpowiedzi"))
        return 1
    emit(type="closing")
    full = an.feed(time.monotonic() + 15)
    vendor.thread.join(10)
    lost = [int(x.split()[0]) for x in err.splitlines() if "dropped by" in x and x.split()[0].isdigit()]
    s = {"file": os.path.basename(path), "time": started, "seconds": round(dur, 1), "size": size, "why": why,
         "lost": sum(lost), "analysed_pct": 100 if full else round(an.read * 100 / size), **an.summary(vendor)}
    with open(os.open(path[:-5] + ".json", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        json.dump(s, f, ensure_ascii=False, indent=1)
    emit(type="result", **s)
    return 0


# ---------------------------------------------------------------- lista, pendrive (używa aplikacja)
def load():
    """Nagrania od najnowszego."""
    res = []
    try:
        names = sorted((n for n in os.listdir(DIR) if n.endswith(".pcap")), reverse=True)
    except OSError:
        return res
    for n in names:
        path = os.path.join(DIR, n)
        try:
            with open(path[:-5] + ".json") as f:
                s = json.load(f)
        except (OSError, ValueError):
            s = {"why": "przerwane, bez podsumowania"}
        try:
            s.update(file=n, path=path, size=os.path.getsize(path))
        except OSError:
            continue
        s.setdefault("time", n[9:19] + " " + n[20:28].replace("-", ":"))
        res.append(s)
    return res


def delete(rec):
    for p in (rec["path"], rec["path"][:-5] + ".json"):
        try:
            os.unlink(p)
        except FileNotFoundError:
            pass


def usb_partition(tree=None):
    """Pierwsza partycja z systemem plików na nośniku USB: {path, mountpoint, label} albo None."""
    if tree is None:
        tree = json.loads(subprocess.run(["lsblk", "--json", "-o", "PATH,TRAN,FSTYPE,MOUNTPOINT,LABEL,PKNAME"],
                                         capture_output=True, text=True, timeout=5).stdout)
    # lsblk z Debiana 13 podaje listę płaską, a TRAN=usb ma tylko sam dysk, nie partycja (2026-12-19: pendrive niewidoczny);
    # starsze podawały drzewo z „children” – obsługujemy oba
    flat = []
    for d in tree["blockdevices"]:
        flat += [d, *[dict(c, pkname=c.get("pkname") or os.path.basename(d.get("path") or "")) for c in d.get("children", [])]]
    usb = {os.path.basename(d.get("path") or "") for d in flat if d.get("tran") == "usb"}
    for p in flat:
        if p.get("fstype") and (p.get("tran") == "usb" or p.get("pkname") in usb):
            return p
    return None


def copy_to_usb(rec, part=None):
    """Kopiuje nagranie na pendrive i go odłącza. Zwraca (kod, tekst)."""
    part = part or usb_partition()
    if not part:
        return 1, "Nie widzę pendrive’a\nwłóż go do portu USB testera i spróbuj ponownie"
    mnt, ours = part.get("mountpoint"), False
    if not mnt:
        r = subprocess.run(["udisksctl", "mount", "--no-user-interaction", "-b", part["path"]],
                           capture_output=True, text=True, timeout=30)
        if r.returncode or " at " not in r.stdout:
            return 1, "Nie udało się otworzyć pendrive’a\n" + r.stderr.strip()[-80:]
        mnt, ours = r.stdout.strip().split(" at ", 1)[1].rstrip("."), True
    err = None
    try:
        if shutil.disk_usage(mnt).free < rec["size"] + 1_000_000:
            err = "Za mało miejsca na pendrivie"
        else:
            dst = os.path.join(mnt, rec["file"])
            with open(rec["path"], "rb") as a, open(dst, "wb") as b:
                shutil.copyfileobj(a, b, 1 << 20)
                b.flush()
                os.fsync(b.fileno())
            if os.path.getsize(dst) != rec["size"]:
                err = "Kopia jest niepełna – spróbuj ponownie"
    except OSError as e:
        err = f"Nie udało się skopiować\n{e.strerror}"
    if ours:
        r = subprocess.run(["udisksctl", "unmount", "--no-user-interaction", "-b", part["path"]],
                           capture_output=True, text=True, timeout=60)
        if r.returncode and not err:
            return 0, "Skopiowane, ale pendrive jest jeszcze zajęty\npoczekaj chwilę przed wyjęciem"
    return (1, err) if err else (0, "Skopiowane na pendrive" + ("\nmożesz go wyjąć" if ours else ""))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("-i", default="eth0")
    sys.exit(record(ap.parse_args().i))
