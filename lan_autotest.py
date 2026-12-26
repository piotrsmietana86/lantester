#!/usr/bin/env python3
"""
Autotest LAN – silnik testów dla testera na PocketTerm35 (Raspberry Pi 4).

Uruchomienie (wymaga roota: ethtool, nmap, tcpdump, arp-scan, SO_BINDTODEVICE):
    sudo python3 lan_autotest.py            # tabela wyników
    sudo python3 lan_autotest.py -v         # tabela + szczegóły każdego testu
    sudo python3 lan_autotest.py --json     # cały wynik w JSON
    sudo python3 lan_autotest.py --stream   # wyniki na bieżąco (używa tego lan_gui.py)

Wszystkie testy sieciowe są przypięte do interfejsu eth0, więc wynik jest
poprawny także wtedy, gdy tester jest równocześnie połączony przez Wi-Fi.
Tylko odczyt i pomiary: skrypt niczego nie zmienia w konfiguracji systemu.
"""

import argparse
import concurrent.futures as cf
import csv
import fcntl
import ipaddress
import json
import os
import random
import re
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field, asdict

import wiek

OK, WARN, FAIL, SKIP = "OK", "UWAGA", "BŁĄD", "POMINIĘTO"

# ---------------------------------------------------------------- ustawienia
INTERNET_PING = "1.1.1.1"
INTERNET_PING6 = "2606:4700:4700::1111"      # ten sam serwer po IPv6
DNS_TEST_NAME = "www.google.com"
TCP_TARGETS = [("1.1.1.1", 443), ("www.google.com", 443), ("www.google.com", 80)]
LLDP_WAIT_S = 35          # switche wysyłają LLDP zwykle co 30 s
VLAN_CAPTURE_S = 8
TRACE_HOPS = 20
# Zapytania DHCP: (kiedy [s], „czekam już od” [s]); dwa ostatnie tylko, gdy nikt nie odpowiedział
DHCP_SEND_AT = ((0, 0), (1.5, 4), (3, 12), (6, 20), (9, 30))
DHCP_LISTEN_S, DHCP_LISTEN_MAX_S = 5.5, 13
ARP_SCAN_MIN_PREFIX = 22  # większych podsieci nie skanujemy (za długo)


@dataclass
class Result:
    layer: str
    name: str
    status: str
    summary: str
    details: dict = field(default_factory=dict)
    duration_s: float = 0.0
    short: str = ""          # 1–2 krótkie linie na kafelek w interfejsie


# ---------------------------------------------------------------- narzędzia
def run(cmd, timeout=15):
    """Uruchamia polecenie, zwraca (kod, stdout+stderr). Nigdy nie rzuca wyjątku."""
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout + p.stderr
    except subprocess.TimeoutExpired as e:
        out = (e.stdout or b"")
        out = out.decode(errors="replace") if isinstance(out, bytes) else out
        return 124, out
    except FileNotFoundError:
        return 127, f"brak programu: {cmd[0]}"


def have(tool):
    return shutil.which(tool) is not None


def sysfs(path, default=None):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return default


def bound_socket(ifname, kind=socket.SOCK_DGRAM):
    s = socket.socket(socket.AF_INET, kind)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, ifname.encode())
    return s


def _skip_name(data, pos):
    """Przeskakuje nazwę DNS (etykiety i/lub wskaźnik kompresji)."""
    while True:
        n = data[pos]
        if n == 0:
            return pos + 1
        if n & 0xC0 == 0xC0:
            return pos + 2
        pos += n + 1


def dns_query(server, name, ifname, timeout=2.0, qtype=1):
    """Minimalne zapytanie DNS typu A (28 = AAAA) przez UDP, przypięte do interfejsu.
    Zwraca (czas_ms, [adresy]) albo rzuca wyjątek."""
    qid = random.randint(0, 0xFFFF)
    header = struct.pack("!HHHHHH", qid, 0x0100, 1, 0, 0, 0)
    qname = b"".join(bytes([len(p)]) + p.encode() for p in name.split(".")) + b"\0"
    packet = header + qname + struct.pack("!HH", qtype, 1)
    s = bound_socket(ifname)
    s.settimeout(timeout)
    try:
        t0 = time.monotonic()
        s.sendto(packet, (server, 53))
        data, _ = s.recvfrom(1500)
        ms = (time.monotonic() - t0) * 1000
    finally:
        s.close()
    rid, flags, qd, an = struct.unpack("!HHHH", data[:8])
    if rid != qid:
        raise ValueError("niezgodny identyfikator odpowiedzi")
    rcode = flags & 0x000F
    if rcode != 0:
        raise ValueError(f"serwer zwrócił kod błędu {rcode}")
    pos = 12
    for _ in range(qd):                      # pomiń sekcję pytań
        pos = _skip_name(data, pos) + 4
    addrs = []
    for _ in range(an):
        pos = _skip_name(data, pos)
        rtype, _, _, rdlen = struct.unpack("!HHIH", data[pos:pos + 10])
        pos += 10
        if rtype == 1 and rdlen == 4:
            addrs.append(socket.inet_ntoa(data[pos:pos + 4]))
        elif rtype == 28 and rdlen == 16:
            addrs.append(socket.inet_ntop(socket.AF_INET6, data[pos:pos + 16]))
        pos += rdlen
    return ms, addrs


def ping(target, ifname, count=20, interval=0.2):
    # Rozgrzewka (nie liczona): rozwiązanie ARP, nauka MAC w switchu, wybudzenie
    # łącza po świeżym podłączeniu kabla – inaczej pierwszy pakiet bywa gubiony.
    run(["ping", "-n", "-q", "-I", ifname, "-c", "2", "-i", "0.2", "-W", "1", target], timeout=4)
    rc, out = run(["ping", "-n", "-I", ifname, "-c", str(count),
                   "-i", str(interval), "-W", "1", target], timeout=count * interval + 5)
    loss = re.search(r"([\d.]+)% packet loss", out)
    rtt = re.search(r"= ([\d.]+)/([\d.]+)/([\d.]+)/([\d.]+) ms", out)
    res = {"loss_pct": float(loss.group(1)) if loss else 100.0, "sent": count}
    if rtt:
        res.update(min_ms=float(rtt.group(1)), avg_ms=float(rtt.group(2)),
                   max_ms=float(rtt.group(3)), jitter_ms=float(rtt.group(4)))
    got = {int(x) for x in re.findall(r"icmp_seq=(\d+)", out)}
    lost = sorted(set(range(1, count + 1)) - got)
    if lost and loss:
        res["lost_seq"] = ", ".join(map(str, lost[:10])) + (" …" if len(lost) > 10 else "")
    return res


def fmt_ms(v):
    return f"{v:.1f}".replace(".", ",") + " ms"


# ---------------------------------------------------------------- kontekst
class Ctx:
    """Wspólne dane zebrane raz na początku (adres, brama, DNS)."""

    def __init__(self, ifname):
        self.ifname = ifname
        self.ip = self.prefix = self.gateway = None
        self.dns = []
        self.dhcp_opts = {}
        self.partner_1000 = None               # wynik cable_probe()
        self.port_limit = None                 # 100, gdy port na pewno nie umie więcej (ustala t_link)
        rc, out = run(["ip", "-4", "-o", "addr", "show", "dev", ifname])
        m = re.search(r"inet (\d+\.\d+\.\d+\.\d+)/(\d+)", out)
        if m:
            self.ip, self.prefix = m.group(1), int(m.group(2))
        rc, out = run(["ip", "-4", "route", "show", "default", "dev", ifname])
        m = re.search(r"default via (\S+)", out)
        if m:
            self.gateway = m.group(1)
        if have("nmcli"):
            rc, out = run(["nmcli", "-t", "-f", "IP4.DNS,DHCP4", "device", "show", ifname])
            for line in out.splitlines():
                if line.startswith("IP4.DNS"):
                    self.dns.append(line.split(":", 1)[1])
                elif line.startswith("DHCP4.OPTION"):
                    kv = line.split(":", 1)[1]
                    if " = " in kv:
                        k, v = kv.split(" = ", 1)
                        self.dhcp_opts[k.strip()] = v.strip()
        self.dns_link = list(self.dns)         # tylko z tej karty; resolv.conf może być z Wi-Fi
        if not self.dns:
            self.dns = re.findall(r"^nameserver\s+(\S+)", sysfs("/etc/resolv.conf", "") or "", re.M)


# ---------------------------------------------------------------- testy L1
    @property
    def no_uplink(self):
        """Dlaczego nie ma czego sprawdzać za tą siecią (2026-12-24): „adres” = tester nie ma adresu IPv4, „brama” = sieć działa,
        ale nie podaje bramy (np. zamknięta sieć automatyki). None = brama jest albo powinna być, więc jej brak to błąd."""
        if not self.ip or self.ip.startswith("169.254."):
            return "adres"
        if self.gateway or self.dhcp_opts.get("routers"):
            return None
        net = ipaddress.ip_network(f"{self.ip}/{self.prefix}", strict=False)
        for d in self.dns_link:                # DNS spoza sieci bez bramy jest nieosiągalny – to błąd ustawień, nie sieć zamknięta
            try:
                if ipaddress.ip_address(d) not in net:
                    return None
            except ValueError:
                pass
        return "brama"


def not_checked(ctx, layer, name):
    """Szary kafelek (Brama, Internet, DNS i porty) w sieci bez bramy albo bez adresu; None = normalny test."""
    why = ctx.no_uplink
    if why == "adres":
        return Result(layer, name, SKIP, "nie sprawdzono – tester nie ma adresu IP", {"_short": "nie sprawdzono\ntester nie ma\nadresu IP"})
    if why == "brama":
        return Result(layer, name, SKIP, "sieć zamknięta – nie podaje bramy", {
            "_short": "sieć zamknięta\nbez bramy\ni internetu", "_closed": True,
            "note": "Ta sieć nie podaje bramy, więc nie ma z niej wyjścia do internetu. W sieci automatyki, kamer albo sterowania "
                    "budynkiem tak zwykle ma być. Jeśli internet powinien tu działać, w serwerze DHCP albo w stałym adresie "
                    "brakuje bramy."})
    return None


def t_link(ctx):
    rc, out = run(["ethtool", ctx.ifname])
    get = lambda k: (re.search(rf"{k}:\s*(.+)", out) or [None, None])[1]
    speed, duplex, link = get("Speed"), get("Duplex"), get("Link detected")
    det = {"speed": speed, "duplex": duplex, "link": link,
           "auto_negotiation": get("Auto-negotiation"), "mdix": get("MDI-X")}
    if link != "yes":
        return Result("L1", "Link", FAIL, "brak linku – sprawdź kabel i port", det)
    sp = int(re.sub(r"\D", "", speed or "0") or 0)
    summary = f"{sp} Mb/s · {'Full' if duplex == 'Full' else duplex} duplex"
    if duplex != "Full":
        return Result("L1", "Link", FAIL, summary + " (half duplex!)", det)
    if sp < 1000:
        mine = _speeds(out, r"Advertised link modes")
        partner = _speeds(out, r"Link partner advertised link modes")
        if 1000 in mine and (1000 in partner or ctx.partner_1000):
            # Tryb uzgadniają pary 1-2 i 3-6, a 1 Gb/s wymaga wszystkich czterech. Obie strony
            # oferują 1000, a link stanął niżej = karty zeszły z prędkości przez kabel.
            det["_cable_suspect"] = True
            det["note"] = (f"port switcha umie 1000 Mb/s, a link działa na {sp} – ogranicza go kabel: "
                           "przerwana lub źle zarobiona para 4-5 albo 7-8 (niebieska / brązowa), kabel "
                           "na 2 parach albo uszkodzone gniazdo. Sprawdź innym kablem krosowym.")
            return Result("L1", "Link", WARN, f"{sp} Mb/s, a switch umie 1000 – kabel", det)
        if mine and 1000 not in mine:              # pozostałość po przerwanym mruganiu portem
            restore_speed(ctx.ifname)
            det["note"] = "karta testera miała wyłączone 1000 Mb/s – przywrócone, powtórz test"
            return Result("L1", "Link", WARN, f"{sp} Mb/s – ustawienie testera, powtórz test", det)
        if ctx.partner_1000 is False and partner and sp == max(partner) == 100:
            # Port od początku nie oferuje więcej (sprawdził cable_probe) – działa tak szybko, jak umie (Piotr 2026-12-24)
            det["_port_limit"] = ctx.port_limit = 100
            det["port_note"] = "port po drugiej stronie umie najwyżej 100 Mb/s (albo tak go ustawiono) i na tyle działa"
            det["cable_note"] = ("sprawdzone tylko pary 1-2 i 3-6. Pary 4-5 i 7-8 przy 100 Mb/s nie pracują – przed wymianą "
                                 "switcha na 1 Gb/s sprawdź kabel")
            return Result("L1", "Link", OK, summary + " · port 100 Mb/s", det)
        if partner and 1000 not in partner:
            det["note"] = (f"druga strona oferuje najwyżej {max(partner)} Mb/s – to port lub urządzenie "
                           "bez 1 Gb/s albo port z ręcznie ograniczoną prędkością. Kabel sprawdzony "
                           "tylko na parach 1-2 i 3-6: 100 Mb/s nie używa par 4-5 i 7-8, więc ich "
                           "przerwy tu nie widać – sprawdź kabel na porcie 1 Gb/s")
            det["_port_limit"] = max(partner)
            return Result("L1", "Link", WARN, summary + f" (partner max {max(partner)})", det)
        return Result("L1", "Link", WARN, summary + " (poniżej 1 Gb/s)", det)
    return Result("L1", "Link", OK, summary, det)


def _speeds(ethtool_out, header):
    """Prędkości z listy trybów ethtool, np. {10, 100, 1000}."""
    m = re.search(rf"^\s*{header}:(.*(?:\n\s+\d+base.*)*)", ethtool_out, re.M)
    return {int(x) for x in re.findall(r"(\d+)base", m.group(1))} if m else set()


BLINK_MAX_S, BLINK_OFF_S = 120, 0.1
# (prędkość, ile sekund świeci): 3 szybkie błyski 100 Mb/s, potem dłuższy 1 Gb/s. Wiele switchy
# pokazuje prędkość kolorem diody, więc port mruga np. 3× pomarańczowo i 1× zielono.
BLINK_PATTERN = ((100, 0.8), (100, 0.8), (100, 0.8), (1000, 2.5))


PHY_BROADCOM, PHY_REALTEK = 0x600D, 0x001C


class Mii:
    """Odczyt / zapis rejestrów układu PHY: mii(rejestr) albo mii(rejestr, wartość). Wymaga roota."""

    def __init__(self, ifname):
        self.name = ifname.encode()
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.phy = 0
        self.phy = self._io(0x8947, 0)[0]                      # SIOCGMIIPHY
        self.maker = self(2)                                   # początek numeru układu: 0x600D Broadcom (Pi), 0x001C Realtek

    def _io(self, cmd, reg, val=0):
        req = struct.pack("16s4H", self.name, self.phy, reg, val, 0) + b"\0" * 8
        return struct.unpack_from("4H", fcntl.ioctl(self.sock, cmd, req), 16)

    def __call__(self, reg, val=None):
        return self._io(0x8948 if val is None else 0x8949, reg, val or 0)[3]

    def sleep(self):
        """Uśpienie układu – link znika od razu. Karta USB Realtek (RTL8153) uśpiona w trakcie nadawania zawiesza się
        razem ze złączem USB (2026-12-25), więc tam nic nie robimy: link gasi samo ponowne uzgodnienie (0x1200)."""
        if self.maker != PHY_REALTEK:
            self(0, 0x0800)

    def shadow(self, sel, val=None):
        """Rejestr „cień” 0x1C układu Broadcom (np. 0x0A = automatyczne uśpienie, 0x05 = SCR3): 10 bitów danych."""
        if val is not None:
            self(0x1C, 0x8000 | (sel << 10) | (val & 0x3FF))
            return val
        self(0x1C, sel << 10)
        return self(0x1C) & 0x3FF


# Automatyczne uśpienie portu bez kabla (APD): BCM54213PE ma je włączone po starcie (rejestr 0x0A = 0x021: APD + budzenie
# co 84 ms; SCR3 pozwala uśpić DLL) – sprawdzone 2026-12-19 na prośbę Piotra. Reset układu w pomiarze kabla (TDR) mógłby je
# skasować, dlatego tdr() zapisuje oba rejestry przed pomiarem i przywraca po nim.
APD_SHADOWS = (0x0A, 0x05)



# ---------------------------------------------------------------- TDR (długość kabla, przerwy, zwarcia)
# Sekwencja rejestrów BCM54213PE z uLAN-Cable-Tester (gali-master, MIT), sprawdzona na testerze 2026-12-16:
# kabel 8,1 m z wolnym końcem → 7,6 / 8,4 m (krok ok. 0,84 m). Z włączonym urządzeniem na końcu wynik bezużyteczny,
# dlatego tylko bez linku.
TDR_PER_M = 93.8                                       # 97,4 z uLAN dawało 7,8 m na kablu 8,1 m (2026-12-16)
TDR_ROUNDS = 5
TDR_PAIRS = ("1,2", "3,6", "4,5", "7,8")
TDR_CODES = {0x1: "ok", 0x2: "open", 0x3: "short", 0x4: "cross", 0x9: "busy"}


def tdr_round(mii, wait=0.5):
    """Jeden pomiar: (kody 4 par, surowe długości 4 par)."""
    mii(0, 0x8000)                                     # reset PHY
    time.sleep(0.2)
    for reg, val in ((0, 0x1140), (4, 0x0001), (9, 0x0000), (0x1E, 0x0087), (0x1F, 0x8000), (0x17, 0x0FC0), (0x15, 0x9000)):
        mii(reg, val)
    time.sleep(wait)

    def exp(reg):
        mii(0x17, reg)
        return mii(0x15)
    fault = exp(0x0FC1)
    return [(fault >> (4 * i)) & 0xF for i in range(4)], [exp(0x0FC2 + i) for i in range(4)]


def tdr_summary(rounds):
    """Wynik z kilku pomiarów: pary (stan, długość w m) i jedno zdanie dla człowieka."""
    pairs = []
    for i, name in enumerate(TDR_PAIRS):
        codes = [r[0][i] for r in rounds]
        code = max(set(codes), key=codes.count)
        st = TDR_CODES.get(code, "invalid")
        raw = [r[1][i] for r in rounds if r[0][i] == code and r[1][i] not in (0, 0xFFFF)]
        m = round(sum(raw) / len(raw) / TDR_PER_M, 1) if raw and st in ("open", "short", "cross") else None
        zero = st == "open" and sum(1 for r in rounds if r[0][i] == code and r[1][i] == 0) * 2 > len(rounds)
        pairs.append({"pair": name, "status": st, "length_m": m, "sure": codes.count(code) * 2 > len(codes), "zero": zero})
    fmt = lambda v: f"{v:.1f}".replace(".", ",")          # noqa: E731
    lens = [p["length_m"] for p in pairs if p["status"] == "open" and p["length_m"] is not None]
    longest = max(lens) if lens else None
    faults = [p for p in pairs if p["status"] in ("short", "cross") or
              (p["status"] == "open" and p["length_m"] is not None and longest - p["length_m"] > 1.5)]
    for p in faults:
        p["fault"] = True
    if all(p["status"] == "ok" for p in pairs):
        text, status = "Na końcu kabla jest włączone urządzenie – długości nie da się zmierzyć", "POMINIĘTO"
    elif all(p.get("zero") for p in pairs):            # pusty port (2026-12-16): 4 × OPEN, długość 0 w każdym pomiarze
        text, status = "Nic nie jest wpięte w tester (albo kabel przerwany tuż przy gnieździe)", "UWAGA"
    elif not lens and not faults:
        text, status = "Brak wyniku – na końcu kabla jest pewnie włączone urządzenie; wypnij je i zmierz jeszcze raz", "POMINIĘTO"
    elif longest is not None and longest < 1.0 and not faults:
        text, status = "Nic nie jest wpięte w tester albo kabel jest przerwany tuż przy gnieździe", "UWAGA"
    elif faults:
        what = {"short": "zwarcie w parze", "cross": "zwarcie z inną parą", "open": "przerwana"}
        p = faults[0]
        text = f"Para {p['pair']}: {what[p['status']]} po ok. {fmt(p['length_m'] or 0)} m"
        if len(faults) > 1:
            text += f" (i {len(faults) - 1} więcej)"
        if longest:
            text += f" · kabel ok. {fmt(longest)} m"
        status = "BŁĄD"
    else:
        text, status = f"Kabel ok. {fmt(sum(lens) / len(lens))} m, na końcu nic nie jest wpięte", "OK"
        if len(lens) < 4:
            text += f" · zmierzone pary: {len(lens)} z 4"
    return {"pairs": pairs, "text": text, "status": status}


def tdr(ifname, emit, rounds=TDR_ROUNDS):
    """Pomiar kabla bez linku. Zawsze przywraca zwykłe uzgadnianie 10/100/1000."""
    if sysfs(f"/sys/class/net/{ifname}/carrier", "0") == "1":
        emit({"type": "tdr_done", "error": "link jest – pomiar kabla tylko bez linku (wolny albo przerwany kabel)"})
        return
    got, keep = [], {}
    try:
        mii = Mii(ifname)
        if mii.maker != PHY_BROADCOM:                          # rejestry pomiaru są tylko w układzie Raspberry Pi
            emit({"type": "tdr_done", "error": "ta karta sieciowa nie umie mierzyć kabla – umie to tylko karta wbudowana w Raspberry Pi"})
            return
        keep = {sel: mii.shadow(sel) for sel in APD_SHADOWS}
        for n in range(rounds):
            got.append(tdr_round(mii))
            emit({"type": "tdr_progress", "n": n + 1, "of": rounds})
    except OSError as e:
        emit({"type": "tdr_done", "error": f"rejestry karty niedostępne ({e.strerror})"})
        return
    finally:
        try:
            for sel, val in keep.items():
                mii.shadow(sel, val)
        except OSError:
            pass
        restore_speed(ifname)
    emit({"type": "tdr_done", **tdr_summary(got), "raw": got})

def stable_link(ifname, limit, hold=2.5):
    """Czeka, aż link będzie trwał nieprzerwanie `hold` sekund. Po ponownym uzgodnieniu potrafi
    wstać, zniknąć po ok. 1 s i wrócić – bez tego test trafia w przerwę i widzi „brak linku”."""
    path = f"/sys/class/net/{ifname}/carrier"
    end, since = time.monotonic() + limit, None
    while time.monotonic() < end:
        if sysfs(path, "0") != "1":
            since = None
        elif since is None:
            since = time.monotonic()
        elif time.monotonic() - since >= hold:
            return True
        time.sleep(0.05)
    return sysfs(path, "0") == "1"


CABLE_FILE = "/run/lantester-cable.json"


def cable_probe(ctx, event):
    """Link wolniejszy niż 1 Gb/s, a switch nie oferuje 1000: wolny port czy zły kabel?
    Na kablu bez 4 sprawnych par switch po kilku nieudanych próbach sam przestaje oferować
    1000 i po fakcie wygląda jak port 100 Mb/s. Uzgadniamy więc łącze od nowa i patrzymy,
    czy na początku ogłasza 1000. Zwraca True (umie 1000) / False / None (nie sprawdzono)."""
    ifname = ctx.ifname
    rc, out = run(["ethtool", ifname])
    sp = re.search(r"Speed: (\d+)", out)
    mine, partner = (_speeds(out, h) for h in ("Advertised link modes", "Link partner advertised link modes"))
    if not sp or int(sp.group(1)) >= 1000 or 1000 not in mine or not partner or 1000 in partner:
        return None
    changes = lambda: int(sysfs(f"/sys/class/net/{ifname}/carrier_changes", "0") or 0)  # noqa: E731
    try:
        with open(CABLE_FILE) as f:                            # ten sam link już sprawdzony
            c = json.load(f)
        if c["ifname"] == ifname and c["carrier_changes"] == changes():
            return c["partner_1000"]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    event({"type": "probe", "active": True})
    seen, mii = False, None
    try:
        mii = Mii(ifname)
        mii.sleep()
        time.sleep(0.3)
        mii(9, 0x0300)
        mii(0, 0x1200)
        end = time.monotonic() + 8
        while time.monotonic() < end:
            mii(1)
            up = mii(1) & 0x0004
            if mii(10) & 0x0C00:                               # partner ogłasza 1000BASE-T
                seen = True
                break
            if up:
                break
            time.sleep(0.02)
        if seen:                                               # nie czekaj na kolejne próby 1 Gb/s
            mii.sleep()
            time.sleep(0.1)
            mii(9, 0)
            mii(0, 0x1200)
        time.sleep(1.2)                                        # system zauważa zmianę do 1 s później
        stable_link(ifname, 20)
    except OSError:
        return None
    finally:
        if mii:
            mii(9, 0x0300)                                     # na przyszłe uzgodnienia, bez zrywania linku
        event({"type": "probe", "active": False})
    time.sleep(0.8)                                            # GUI zapisuje nowy punkt odniesienia liczników
    if ctx.ip:
        end = time.monotonic() + 12
        while time.monotonic() < end and not Ctx(ifname).gateway:
            time.sleep(0.5)
    try:
        with open(CABLE_FILE, "w") as f:
            json.dump({"ifname": ifname, "carrier_changes": changes(), "partner_1000": seen}, f)
    except OSError:
        pass
    return seen


def restore_speed(ifname):
    """Z powrotem wszystkie prędkości 10/100/1000 (mruganie chwilowo ogranicza do 100)."""
    run(["ethtool", "-s", ifname, "autoneg", "on", "advertise", "0x03f"])


def blink(ifname, emit):
    """Mruganie diodą portu w switchu: karta na przemian wyłączana i włączana.
    Kończy się na „stop” lub zamknięcie wejścia (np. aplikacja padła), najpóźniej po 2 min.
    Łącze zawsze zostaje włączone."""
    import select
    import signal
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))      # sys.exit → finally

    def carrier():
        return sysfs(f"/sys/class/net/{ifname}/carrier", "0") == "1"

    def stopped(wait):
        if select.select([0], [], [], wait)[0]:
            data = os.read(0, 64)
            return not data or b"stop" in data
        return False

    def wait_link(limit, check_stop=True):
        """Czeka na link; zwraca (jest link, prośba o koniec)."""
        end = time.monotonic() + limit
        while time.monotonic() < end and not carrier():
            if check_stop:
                if stopped(0.1):
                    return carrier(), True
            else:
                time.sleep(0.1)
        return carrier(), False

    if not carrier():
        emit({"type": "blink_done", "link": False, "count": 0, "error": "brak linku – podłącz kabel"})
        return
    mii = Mii(ifname)

    def phy_link(limit):
        """Link prosto z PHY – system zauważa go nawet sekundę później. (jest link, prośba o koniec)"""
        end = time.monotonic() + limit
        while time.monotonic() < end:
            mii(1)                                             # bit linku jest zatrzaskiwany
            if mii(1) & 0x0004:
                return True, False
            if stopped(0.03):
                return False, True
        return False, False

    t0, n, stop, gigabit = time.monotonic(), 0, False, True
    try:
        while not stop and time.monotonic() - t0 < BLINK_MAX_S:
            for speed, on_s in BLINK_PATTERN:
                if speed == 1000 and not gigabit:
                    continue
                n += 1
                emit({"type": "blink", "on": False, "count": n, "speed": speed, "gigabit": gigabit})
                mii.sleep()                                    # PHY uśpiony: dioda gaśnie od razu
                stop = stopped(BLINK_OFF_S)
                mii(9, 0x0300 if speed == 1000 else 0)         # co oferujemy: z 1 Gb/s albo bez
                mii(0, 0x1200)                                 # autonegocjacja od nowa
                if stop:
                    break
                up, stop = phy_link(7)
                if stop:
                    break
                if not up:
                    if speed == 1000:                          # np. przerwana para 4-5 / 7-8
                        gigabit = False
                        continue
                    stop = True                                # kabel wypięty w trakcie
                    break
                emit({"type": "blink", "on": True, "count": n, "speed": speed, "gigabit": gigabit})
                stop = stopped(on_s)
                if speed == 1000 and not stop and carrier() \
                        and int(sysfs(f"/sys/class/net/{ifname}/speed", "0") or 0) < 1000:
                    gigabit = False                            # link wstał, ale wolniej
                if stop:
                    break
    finally:
        # na słabym kablu od razu 100 Mb/s – inaczej link wraca dopiero po kilkunastu sekundach
        mii(9, 0x0300 if gigabit else 0)
        mii(0, 0x1200)
        time.sleep(1.2)
        up = stable_link(ifname, 15)
        mii(9, 0x0300)                                         # na przyszłe uzgodnienia
    emit({"type": "blink_done", "link": up, "count": n, "gigabit": gigabit})


def t_autoneg(ctx):
    rc, out = run(["ethtool", ctx.ifname])
    m = re.search(r"Link partner advertised link modes:\s*(.+?)\n\s*Link partner advertised pause",
                  out, re.S)
    if not m:
        return Result("L1", "Autonegocjacja", OK, "partner nie raportuje swoich trybów",
                      {"note": "sterownik bcmgenet może nie pokazywać trybów partnera"})
    modes = m.group(1).split()
    speeds = sorted({int(re.match(r"\d+", x).group()) for x in modes if re.match(r"\d+", x)})
    summary = "partner: " + "/".join(str(s) for s in speeds)
    status = OK if 1000 in speeds or ctx.port_limit else WARN
    det = {"partner_modes": modes}
    if ctx.partner_1000 and 1000 not in speeds:
        summary = f"partner umie 1000, zszedł na {speeds[-1]} (kabel)"
        det["_fell_back"] = True
        det["note"] = ("switch na początku ogłaszał 1000 Mb/s, ale po nieudanych próbach przestał – "
                       "lista trybów pokazuje już tylko to, co działa na tym kablu")
    det.update(eee_info(ctx.ifname))
    if det.get("eee_local") == "włączone – aktywne":
        if status == OK:            # łącze jest dobre, ostrzeżenie dotyczy samego testera
            summary = "EEE włączone na testerze (gubi pakiety)"
            det["_eee_only"] = True
        status = WARN
        det["note"] = ("EEE aktywne na karcie testera – Raspberry Pi 4 gubi wtedy pojedyncze "
                       "pakiety po podłączeniu kabla (uruchom install.sh, wyłączy EEE)")
    return Result("L1", "Autonegocjacja", status, summary, det)


def eee_info(ifname):
    """EEE (802.3az): co oferuje switch i jaki jest stan po stronie testera."""
    rc, out = run(["ethtool", "--show-eee", ifname])
    if rc != 0 or "EEE status" not in out:
        return {}
    st = re.search(r"EEE status:\s*(.+)", out)
    partner = re.search(r"Link partner advertised EEE link modes:\s*(.+?)(?:\n\S|\Z)", out, re.S)
    st = st.group(1).strip() if st else ""
    local = ("wyłączone" if st.startswith(("disabled", "not supported")) else   # „not supported” = dtparam=eee=off
             "włączone – aktywne" if "- active" in st else "włączone – nieaktywne")
    pm = partner.group(1).split() if partner else []
    pm = [m for m in pm if re.match(r"\d+base", m)]
    if pm:
        partner_txt = ", ".join(pm)
    elif local == "wyłączone":
        # przy wyłączonym EEE karta nie wymienia informacji o EEE ze switchem
        partner_txt = "nieznane (EEE wyłączone na testerze)"
    else:
        partner_txt = "switch nie oferuje EEE"
    return {"eee_local": local, "eee_partner": partner_txt}


COUNTER_KEYS = ["rx_crc_errors", "rx_errors", "rx_dropped", "rx_frame_errors",
                "rx_length_errors", "tx_errors", "tx_dropped", "collisions"]
BASELINE_FILE = "/tmp/lantester-linkup.json"     # zapisuje GUI w chwili wykrycia linku


def _baseline(ifname, carrier_changes):
    """Stan liczników z chwili podłączenia kabla – ważny tylko, jeśli od tamtej
    pory link się nie zmienił (ta sama wartość carrier_changes)."""
    try:
        if os.path.getsize(BASELINE_FILE) > 4096:
            return None
        with open(BASELINE_FILE) as f:
            b = json.load(f)
        if b.get("ifname") != ifname or int(b.get("carrier_changes", -1)) != carrier_changes:
            return None
        cnt = {k: int(b["counters"][k]) for k in COUNTER_KEYS}
        return {"counters": cnt, "t": float(b.get("t", 0)), "label": str(b.get("label", ""))[:60]}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def t_counters(ctx):
    base = f"/sys/class/net/{ctx.ifname}/statistics/"
    now = {k: int(sysfs(base + k, "0") or 0) for k in COUNTER_KEYS}
    flaps = int(sysfs(f"/sys/class/net/{ctx.ifname}/carrier_changes", "0") or 0)
    bl = _baseline(ctx.ifname, flaps)
    if bl:
        vals = {k: max(0, now[k] - bl["counters"][k]) for k in COUNTER_KEYS}
        since = time.strftime("%H:%M:%S", time.localtime(bl["t"])) if bl["t"] else "?"
        vals["period"] = f"{bl['label'] or 'od podłączenia kabla'} ({since})"
        short_lbl = "od startu aplikacji" if "aplikacji" in (bl["label"] or "") else "od podłączenia"
        vals["_short_period"] = short_lbl
        summary = f"CRC {vals['rx_crc_errors']} · drop {vals['rx_dropped']} · {short_lbl}"
    else:
        vals = dict(now)
        vals["carrier_changes"] = flaps
        vals["period"] = "od startu systemu"
        vals["note"] = "brak punktu odniesienia z chwili podłączenia kabla; zmiany linku liczą też wpięcia kabla"
        summary = f"CRC {vals['rx_crc_errors']} · drop {vals['rx_dropped']} · zmiany linku {flaps}"
    status = OK
    if vals["rx_crc_errors"] or vals["rx_frame_errors"] or vals["collisions"]:
        status = WARN
    if vals.get("rx_dropped"):
        vals["drop_note"] = ("„odrzucone rx” to zwykle ramki protokołów, których system nie obsługuje "
                             "(rozgłoszenia innych urządzeń) – to nie są błędy łącza")
    return Result("L1", "Błędy karty", status, summary, vals)


# ---------------------------------------------------------------- testy L2
STP_WAIT_S = 5          # BPDU przychodzą co ~2 s


def stp_info(ifname, wait_s=STP_WAIT_S):
    """Podsłuch jednej ramki STP/RSTP/MSTP (także PVST+). Zwraca MAC mostu,
    numer portu, z którego wyszła ramka, i dane mostu głównego – albo None."""
    if not have("tcpdump"):
        return None
    rc, out = run(["timeout", "-s", "INT", str(wait_s), "tcpdump", "-l", "-i", ifname,
                   "-nn", "-vv", "-c", "1", "stp or ether dst 01:00:0c:cc:cc:cd"],
                  timeout=wait_s + 5)
    m = re.search(r"bridge-id ([0-9a-f]{4})\.([0-9a-f:]{17})\.([0-9a-f]{4})", out)
    if not m:
        return None
    pid = int(m.group(3), 16)
    root = re.search(r"root-id ([0-9a-f]{4})\.([0-9a-f:]{17})", out)
    role = re.search(r"port-role (\w+)", out)
    ver = re.search(r"STP (802\.1\w)", out)
    return {"bridge_mac": m.group(2), "bridge_prio": int(m.group(1), 16),
            "port": pid & 0x0FFF, "root_mac": root.group(2) if root else None,
            "role": role.group(1) if role else None, "version": ver.group(1) if ver else None}


def _same_device(mac_a, mac_b):
    """Ten sam przełącznik? MAC mostu STP bywa o kilka większy niż MAC z LLDP."""
    try:
        a, b = int(mac_a.replace(":", ""), 16), int(mac_b.replace(":", ""), 16)
    except (AttributeError, ValueError):
        return False
    return abs(a - b) < 64


L2_LISTEN_S = 6            # nasłuch rozgłoszeń i 802.1X w teście Switch
EAPOL_START_AFTER_S = 2.5  # bez pytania switcha o tożsamość – jedno EAPOL-Start (prośba Piotra 2026-12-20)
STORM_WARN, STORM_FAIL = 300, 1500      # rozgłoszenia + multicast na sekundę
LOOP_REPEATS = 20          # ta sama ramka rozgłoszeniowa tyle razy w czasie nasłuchu = krąży w pętli


def l2_listen(ifname, secs=L2_LISTEN_S, eapol_start=True):
    """Nasłuch ramek do wszystkich (rozgłoszenia, multicast) i 802.1X. Tylko słucha; wyjątek: gdy switch sam nie zapytał
    o tożsamość, po EAPOL_START_AFTER_S jedno EAPOL-Start (pytanie „czy ten port wymaga logowania”, nic się nie loguje).

    Zwraca {"bcast", "mcast": ramek/s, "top": [(mac, ramek/s)], "repeat": najczęstsza powtórzona ramka, "eap": [...]}.
    Własne ramki testera (sonda DHCP, skan ARP) się nie liczą."""
    own = bytes.fromhex(sysfs(f"/sys/class/net/{ifname}/address").replace(":", ""))
    s = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(0x0003))
    try:
        s.bind((ifname, 0))
        idx = socket.if_nametoindex(ifname)
        # multicast z każdej grupy (karta inaczej je odfiltrowuje); zdejmuje się samo z zamknięciem gniazda
        s.setsockopt(263, 1, struct.pack("IHH8s", idx, 2, 0, b""))     # SOL_PACKET, PACKET_ADD_MEMBERSHIP, PACKET_MR_ALLMULTI
        s.settimeout(0.2)
        t0 = time.monotonic()
        bc = mc = 0
        senders, frames, eap = {}, {}, []
        sent = not eapol_start
        while (el := time.monotonic() - t0) < secs:
            if not sent and el > EAPOL_START_AFTER_S and not eap:
                sent = True
                try:
                    s.send((b"\x01\x80\xc2\x00\x00\x03" + own + b"\x88\x8e" + b"\x01\x01\x00\x00").ljust(60, b"\0"))
                except OSError:
                    pass
            try:
                f, addr = s.recvfrom(2048)
            except (TimeoutError, socket.timeout):
                continue
            if addr[2] == socket.PACKET_OUTGOING or f[6:12] == own or len(f) < 14:
                continue
            if f[12:14] == b"\x88\x8e" and len(f) >= 18:
                typ = f[15]
                code = f[18] if typ == 0 and len(f) > 22 else None
                etype = f[22] if code == 1 and len(f) > 22 else None
                eap.append({"src": f[6:12].hex(":"), "eapol_type": typ, "code": code, "type": etype,
                            "t": round(el, 1), "text": f[23:23 + max(0, struct.unpack(">H", f[20:22])[0] - 5)].decode("utf-8", "replace")
                            if etype == 1 else ""})
                continue
            if not f[0] & 1:
                continue
            if f[0:6] == b"\xff" * 6:
                bc += 1
            else:
                mc += 1
            src = f[6:12].hex(":")
            senders[src] = senders.get(src, 0) + 1
            if f[0:6] == b"\xff" * 6:
                h = hash(f[:200])
                frames[h] = frames.get(h, 0) + 1
    except OSError:
        return None
    finally:
        s.close()
    dur = max(1.0, secs)
    top = sorted(senders.items(), key=lambda kv: -kv[1])[:3]
    return {"bcast": bc / dur, "mcast": mc / dur, "secs": secs, "sent_start": sent and eapol_start,
            "top": [(m, n / dur) for m, n in top], "repeat": max(frames.values(), default=0), "eap": eap}


def l2_live(ifname, out, stop_ev, max_s=24 * 3600):
    """Rozgłoszenia i multicast na żywo (L w szczegółach Switch, 2026-12-20): co sekundę linia JSON {"type": "l2", ...}.
    Tylko słucha. Pętla = ta sama ramka rozgłoszeniowa ≥ 5 razy w ciągu sekundy."""
    own = bytes.fromhex(sysfs(f"/sys/class/net/{ifname}/address").replace(":", ""))
    s = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(0x0003))
    s.bind((ifname, 0))
    s.setsockopt(263, 1, struct.pack("IHH8s", socket.if_nametoindex(ifname), 2, 0, b""))
    s.settimeout(0.1)
    oui = threading.Thread(target=oui_vendor, args=("00:00:00:00:00:00",), daemon=True)   # baza producentów: ok. 3 s
    oui.start()
    t0 = nxt = time.monotonic()
    nxt += 1
    bc = mc = eap = 0
    senders, frames, names = {}, {}, {}
    try:
        while not stop_ev.is_set() and time.monotonic() - t0 < max_s:
            try:
                f, addr = s.recvfrom(256)
                if addr[2] != socket.PACKET_OUTGOING and f[6:12] != own and len(f) >= 14:
                    if f[12:14] == b"\x88\x8e":
                        eap += 1
                    elif f[0] & 1:
                        b = f[0:6] == b"\xff" * 6
                        bc += b
                        mc += not b
                        src = f[6:12]
                        senders[src] = senders.get(src, 0) + 1
                        if b:
                            h = hash(f[:200])
                            frames[h] = frames.get(h, 0) + 1
            except (TimeoutError, socket.timeout):
                pass
            if time.monotonic() >= nxt:
                top = []
                for m, n in sorted(senders.items(), key=lambda kv: -kv[1])[:3]:
                    mac = m.hex(":")
                    if mac not in names and not oui.is_alive():
                        names[mac] = oui_vendor(mac) or ""
                    top.append([mac, names.get(mac, ""), n])
                out({"type": "l2", "t": round(time.monotonic() - t0), "bcast": bc, "mcast": mc,
                     "repeat": max(frames.values(), default=0), "eap": eap, "top": top})
                bc = mc = eap = 0
                senders, frames = {}, {}
                nxt = max(nxt + 1, time.monotonic() + 0.5)
    finally:
        s.close()
    out({"type": "l2_done"})


def _l2_apply(r, l2):
    """Dopisuje do wyniku Switch: 802.1X i rozgłoszenia. Ostrzeżenie zmienia stan, ale nie zasłania nazwy switcha."""
    if not l2:
        return r
    d = r.details
    eap = l2["eap"]
    req = [e for e in eap if e["code"] == 1]
    if eap:
        who = eap[0]["src"]
        txt = "port wymaga logowania 802.1X – switch " + ("zapytał o tożsamość" if req else "odpowiada na ramki 802.1X")
        if any(e["code"] == 4 for e in eap):
            txt += "; odmówił dostępu (tester nie ma loginu)"
        d["dot1x"] = txt + f" ({who})"
        if req and req[0]["text"].strip():
            d["dot1x_text"] = req[0]["text"].strip()[:120]
        d["dot1x_note"] = ("Bez zalogowania switch nie wpuszcza do sieci albo daje osobną sieć dla gości. Jeśli tester ma adres, "
                           "port wpuścił go warunkowo (sieć awaryjna, wpis MAC-a) – sprawdź, czy to właściwa sieć. "
                           "Brak adresu to wtedy nie usterka kabla ani DHCP – do sprawdzenia z administratorem.")
        r.summary = "802.1X · " + r.summary
        if r.status == OK:
            r.status = WARN
    elif l2.get("sent_start"):
        d["dot1x"] = "nie (switch nie odpowiedział na pytanie o logowanie)"
    rate = l2["bcast"] + l2["mcast"]
    d["l2_rate"] = (f"rozgłoszenia {_n(l2['bcast'], 0)}/s, multicast {_n(l2['mcast'], 0)}/s "
                    f"(nasłuch {l2['secs']} s; w zwykłej sieci biurowej kilka–kilkadziesiąt na sekundę)")
    l2["top"] = [(m, n) for m, n in l2["top"] if n >= 1]
    if l2["top"]:
        d["l2_top"] = ", ".join(f"{m} {oui_vendor(m) or ''} {_n(n, 0)}/s".replace("  ", " ") for m, n in l2["top"])
    loop = l2["repeat"] >= LOOP_REPEATS
    if loop:
        d["l2_loop"] = (f"ta sama ramka rozgłoszeniowa przyszła {l2['repeat']} razy w {l2['secs']} s – krąży w kółko, "
                        "prawdopodobnie pętla (kabel wpięty dwoma końcami w ten sam switch albo dwa połączenia między switchami)")
    if loop or rate >= STORM_FAIL:
        r.status = FAIL
        r.summary = ("pętla? " if loop else "") + f"burza rozgłoszeń {_n(rate, 0)}/s · " + r.summary
        d["_l2_short"] = "PĘTLA?" if loop else f"burza {_n(rate, 0)}/s"
    elif rate >= STORM_WARN:
        if r.status == OK:
            r.status = WARN
        r.summary = f"dużo rozgłoszeń {_n(rate, 0)}/s · " + r.summary
        d["_l2_short"] = f"rozgł. {_n(rate, 0)}/s"
    if eap:
        d["_dot1x_short"] = "802.1X: logowanie"
    return r


def t_lldp(ctx, wait_s):
    if not have("lldpctl"):
        return Result("L2", "Switch (LLDP)", SKIP, "brak lldpd (sudo apt install lldpd)")
    with cf.ThreadPoolExecutor(max_workers=2) as ex:      # STP, rozgłoszenia i 802.1X słuchamy równolegle
        stp_f = ex.submit(stp_info, ctx.ifname)
        l2_f = ex.submit(l2_listen, ctx.ifname)
        res = _lldp_wait(ctx, wait_s)
        stp = stp_f.result()
        l2 = l2_f.result()
    return _l2_apply(_lldp_result(ctx, wait_s, res, stp), l2)


def _since_link_up(ifname):
    """Ile sekund temu wstał obecny link (wg GUI); None, gdy nie wiadomo."""
    bl = _baseline(ifname, int(sysfs(f"/sys/class/net/{ifname}/carrier_changes", "0") or 0))
    return time.time() - bl["t"] if bl and bl["t"] else None


_PORT_SHORT = (("TwentyFiveGigE", "Twe"), ("HundredGigE", "Hu"), ("FortyGigabitEthernet", "Fo"),
               ("TenGigabitEthernet", "Te"), ("GigabitEthernet", "Gi"), ("FastEthernet", "Fa"),
               ("Ethernet", "Eth"))


def short_port(p):
    """GigabitEthernet1/0/12 → Gi1/0/12 (zapis jak w Cisco), Port 5 bez zmian."""
    for full, short in _PORT_SHORT:
        if str(p).startswith(full):
            return short + str(p)[len(full):]
    return str(p)


def _neighbours(iface, ifname):
    """lldpctl: jeden sąsiad = słownik, kilku = lista. Zwraca listę opisów."""
    res = []
    for x in iface if isinstance(iface, list) else [iface]:
        if isinstance(x, dict):
            res.append(x.get(ifname, x))
    return [x for x in res if isinstance(x, dict) and "chassis" in x]


def _sysname(n):
    ch = n.get("chassis")
    return next(iter(ch), "?") if isinstance(ch, dict) else "?"


def _lldp_wait(ctx, wait_s):
    up = _since_link_up(ctx.ifname)
    if up is not None:
        # lldpd słucha od wpięcia kabla: po minucie ciszy (CDP co 60 s) nie ma już na co czekać
        wait_s = min(wait_s, max(2, 65 - up))
    deadline = time.monotonic() + wait_s
    while True:
        rc, out = run(["lldpctl", "-f", "json", ctx.ifname])
        try:
            data = json.loads(out)
            iface = data.get("lldp", {}).get("interface")
        except (json.JSONDecodeError, AttributeError):
            iface = None
        if iface:
            return iface
        if time.monotonic() > deadline:
            return None
        time.sleep(2)


def _stp_det(stp):
    if not stp:
        return {}
    return {"stp_bridge": stp["bridge_mac"], "stp_port": stp["port"],
            "stp_root": "ten przełącznik" if stp["root_mac"] == stp["bridge_mac"] else stp["root_mac"],
            "stp_role": stp["role"], "stp_version": stp["version"]}


def _w(mw):
    try:
        return f"{int(mw) / 1000:.1f} W".replace(".", ",")
    except (TypeError, ValueError):
        return None


def _poe(n):
    """PoE z LLDP (IEEE 802.3 Power via MDI i LLDP-MED), tak jak go podaje lldpd. (krótko, opis) albo (None, None).
    To deklaracja switcha o porcie – tester nie pobiera prądu i napięcia na parach nie mierzy."""
    p = (n.get("port") or {}).get("power")
    med = (n.get("lldp-med") or {}).get("poe")
    p = p if isinstance(p, dict) else {}
    med = med if isinstance(med, dict) else {}
    if not p and not med:
        return None, None
    yes = lambda v: v is True or str(v).lower() in ("yes", "true", "1")    # noqa: E731
    if p.get("device-type") and p["device-type"] != "PSE":
        return "switch: PoE PD", f"ten port switcha sam jest zasilany z PoE ({p['device-type']}), nie zasila"
    if not p and med.get("device-type") and med["device-type"] != "PSE":
        # LLDP-MED opisuje całe urządzenie, nie port: tak robi np. USW-Flex zasilany z PoE (2026-12-15)
        w = _w(med.get("power"))
        return None, (f"switch sam jest zasilany z PoE{f' ({w})' if w and w != '0,0 W' else ''}; "
                      "o PoE na porcie testera nic nie podaje")
    if p and not yes(p.get("supported")):
        return "port bez PoE", "switch podaje, że ten port nie ma PoE"
    on = yes(p.get("enabled")) if p else bool(med.get("power"))
    alloc = _w(p.get("allocated")) or _w(med.get("power"))
    L = ["zasilanie włączone" if on else "PoE wyłączone na porcie"]
    std = {"2": "802.3at (PoE+)", "1": "802.3af"}.get(str(p.get("power-type") or ""))
    if std:
        L.append(std)
    if p.get("class"):
        L.append(str(p["class"]).replace("class", "klasa"))
    pairs = {"signal": "pary danych 1-2/3-6 (tryb A)", "spare": "pary wolne 4-5/7-8 (tryb B)"}.get(str(p.get("pairs") or ""))
    if pairs:
        L.append(pairs)
    if alloc and alloc != "0,0 W":
        L.append(f"moc dla portu {alloc}")
    prio = {"critical": "krytyczny", "high": "wysoki", "low": "niski"}.get(str(p.get("priority") or med.get("priority") or "").lower())
    if prio:
        L.append(f"priorytet {prio}")
    short = ("PoE " + (alloc if alloc and alloc != "0,0 W" else "włączone")) if on else "PoE wyłączone"
    return short, " · ".join(L)


def _mbps(text):
    """„1000Base-T” → 1000, „100BaseTXFD - …” → 100, „10GigBaseT…” → 10000; None, gdy nieznane."""
    m = re.match(r"(\d+)(Gig)?Base", str(text or ""), re.I)
    return int(m.group(1)) * (1000 if m.group(2) else 1) if m else None


def _port_speed(n):
    """Prędkości portu z LLDP (IEEE 802.3 MAC/PHY): ([proponowane], obecna). Nie każdy switch to wysyła."""
    an = (n.get("port") or {}).get("auto-negotiation")
    if not isinstance(an, dict):
        return [], None
    adv = an.get("advertised") or []
    adv = [adv] if isinstance(adv, dict) else adv
    return sorted({v for v in (_mbps(a.get("type")) for a in adv if isinstance(a, dict)) if v}), _mbps(an.get("current"))


def check_port_speed(link, autoneg, lldp):
    """Porównuje link wolniejszy niż 1 Gb/s z tym, co switch pisze o porcie w LLDP (2026-12-24). Zmienia wyniki Link
    i Autonegocjacja; True = coś dopisano. Prosty switch bywa, że przepuszcza LLDP z dalszego urządzenia, dlatego samo LLDP
    nie wystarcza, żeby obwinić kabel – rozstrzyga to, co port proponuje na kablu (cable_probe)."""
    d = link.details
    sp = int(re.sub(r"\D", "", d.get("speed") or "") or 0)
    adv, now = lldp.details.get("_port_adv") or [], lldp.details.get("_port_now")
    if not adv or not 0 < sp < 1000:
        return False
    if now and now != sp:
        d["lldp_check"] = (f"switch podaje, że jego port działa na {now} Mb/s, a tester ma {sp} – opis pochodzi z dalszego "
                           "urządzenia, po drodze jest prosty switch")
    elif d.get("_cable_suspect"):
        if max(adv) < 1000:
            return False                       # po nieudanych próbach switch przestaje oferować 1000 także w LLDP
        d["lldp_check"] = f"potwierdza: port umie {max(adv)} Mb/s, a działa na {sp}"
    elif max(adv) >= 1000:
        d["lldp_check"] = f"switch podaje, że port umie {max(adv)} Mb/s, ale na kablu proponuje najwyżej {sp}"
        d["note"] = ("Switch i kabel mówią co innego. Możliwe: prosty switch 100 Mb/s po drodze, port ograniczony w ustawieniach "
                     "albo uszkodzony kabel. Sprawdź innym kablem prosto do switcha.")
        if d.pop("port_note", None):
            link.status, link.summary = WARN, f"{sp} Mb/s, a wg LLDP port umie {max(adv)}"
            d["_lldp_more"] = max(adv)
            if autoneg.status == OK:
                autoneg.status = WARN
                autoneg.summary += f" · wg LLDP port umie {max(adv)}"
    else:
        d["lldp_check"] = f"potwierdza: port umie najwyżej {max(adv)} Mb/s"
    return True


def _lldp_result(ctx, wait_s, iface, stp):
    if iface is None:
        det = {"note": "switch niezarządzalny albo ma wyłączone LLDP, CDP i EDP. CDP (Cisco) wysyłane jest "
                       "co 60 s – jeśli to może być Cisco, powtórz test minutę po wpięciu kabla"}
        det.update(_stp_det(stp))
        if stp:
            det["port_label"] = f"port {stp['port']} (STP)"
            return Result("L2", "Switch (LLDP)", WARN,
                          f"brak LLDP · STP: most {stp['bridge_mac']}, port {stp['port']}", det)
        return Result("L2", "Switch (LLDP)", WARN, "brak ramek LLDP/CDP/EDP", det)
    # Prosty switch przepuszcza CDP i EDP dalej (LLDP nie powinien), więc słychać czasem także dalsze
    # urządzenia – najbliższe jest to z LLDP.
    nb = sorted(_neighbours(iface, ctx.ifname), key=lambda n: n.get("via") != "LLDP")
    iface = nb[0] if nb else {}
    others = [f"{_sysname(n)} ({n.get('via')})" for n in nb[1:] if _sysname(n) != _sysname(iface)]
    chassis = iface.get("chassis", {})
    sysname = next(iter(chassis), "?") if isinstance(chassis, dict) else "?"
    ch = chassis.get(sysname, {}) if isinstance(chassis, dict) else {}
    port = iface.get("port", {})
    pid = port.get("id", {})
    port_id = pid.get("value", "?")
    port_descr = port.get("descr")
    # UniFi i część innych switchy wysyła jako ID portu adres MAC – wtedy opis
    # portu mówi więcej niż ID.
    port_label = port_descr if pid.get("type") == "mac" and port_descr else port_id
    cid = ch.get("id", {}) if isinstance(ch, dict) else {}
    chassis_mac = cid.get("value") if cid.get("type") == "mac" else None
    # Część switchy (np. UniFi USW-Flex) wysyła jako ID portu MAC całego urządzenia,
    # a jako opis portu „eth0” na każdym porcie – wtedy LLDP nie mówi, który to port.
    generic = (pid.get("type") == "mac" and str(port_id).lower() == str(chassis_mac).lower()
               and (not port_descr or re.fullmatch(r"(eth|port)\d*", port_descr, re.I)))
    port_src = iface.get("via") or "LLDP"
    stp_note = None
    if generic:
        if stp and chassis_mac and _same_device(stp["bridge_mac"], chassis_mac):
            port_label, port_src = f"port {stp['port']}", "STP"
        else:
            port_label, port_src = "port nieznany", "–"
            stp_note = ("switch nie podaje numeru portu w LLDP" +
                        (f"; ramki STP pochodzą z innego przełącznika ({stp['bridge_mac']}, "
                         f"jego port {stp['port']}) – ten switch nie uczestniczy w STP"
                         if stp else "; brak ramek STP"))
    vlan = iface.get("vlan", {})
    if isinstance(vlan, list):
        vlans = vlan
    else:
        vlans = [vlan] if vlan else []
    vlan = next((v for v in vlans if v.get("pvid")), {})
    vlan_names = [f"{v.get('vlan-id')} {v.get('value') or ''}".strip() for v in vlans if not v.get("pvid")]
    mgmt = ch.get("mgmt-ip")
    caps = ch.get("capability", [])
    caps = [caps] if isinstance(caps, dict) else [c for c in caps if isinstance(c, dict)]
    det = {
        "protocol": iface.get("via"),
        "system_name": sysname,
        "chassis_mac": chassis_mac,
        "system_description": ch.get("descr"),
        "port_id": port_id,
        "port_id_type": pid.get("type"),
        "port_description": port_descr,
        "pvid": (vlan.get("vlan-id") if isinstance(vlan, dict) and vlan.get("vlan-id")
                 else "switch nie podaje"),
        "mgmt_ip": mgmt if not isinstance(mgmt, list) else ", ".join(mgmt),
        "capabilities": [c.get("type") for c in caps if c.get("enabled")],
        "ttl": port.get("ttl") or iface.get("ttl"),
        "port_label": port_label,
        "port_source": port_src,
    }
    aged = wiek.from_descr(ch.get("descr"))
    if aged:
        det["firmware_age"] = aged
    poe_short, poe = _poe(iface)
    if poe:
        det["poe"], det["_poe_short"] = poe, poe_short
    adv, now = _port_speed(iface)
    if adv or now:
        det["port_speed"] = " · ".join(x for x in (f"działa na {now} Mb/s" if now else "",
                                                   f"proponuje {'/'.join(map(str, adv))}" if adv else "") if x)
        det["_port_adv"], det["_port_now"] = adv, now
    det.update(_stp_det(stp))
    if vlan_names:
        det["switch_vlans"] = vlan_names
    if others:
        det["also_heard"] = others
    if stp_note:
        det["note"] = stp_note
    return Result("L2", "Switch (LLDP)", OK, f"{sysname} · {port_label}", det)


def t_vlan(ctx):
    if not have("tcpdump"):
        return Result("L2", "VLAN", SKIP, "brak tcpdump")
    rc, out = run(["timeout", "-s", "INT", str(VLAN_CAPTURE_S),
                   "tcpdump", "-l", "-i", ctx.ifname, "-nn", "-e", "-c", "300", "vlan"],
                  timeout=VLAN_CAPTURE_S + 5)
    ids, own = set(), set()
    for line in out.splitlines():
        m = re.search(r"> ([0-9a-f:]{17}),.*?\bvlan (\d+)", line)
        if not m or m.group(2) == "0":                         # 0 = sam priorytet, bez VLAN-u
            continue
        # LLDP, STP i inne ramki tylko do sąsiada (01:80:c2:00:00:0x) oraz CDP: switch przedstawia
        # się sam, a np. USW-Flex-Mini taguje je VLAN-em 1 na zwykłym porcie – to nie ruch VLAN-u.
        # PVST+ (…cc:cd) zostaje: to naprawdę osobna ramka na każdy VLAN trunka.
        link_local = m.group(1).startswith("01:80:c2:00:00:0") or m.group(1) == "01:00:0c:cc:cc:cc"
        (own if link_local else ids).add(int(m.group(2)))
    ids = sorted(ids)
    det = {"tagged_vlans_seen": ids}
    if own - set(ids):
        det["own_frames"] = ("switch oznacza własne ramki (np. LLDP) jako VLAN "
                             + ", ".join(map(str, sorted(own))) + " – nie liczone jako ruch VLAN-u")
    if not ids:
        return Result("L2", "VLAN", OK, f"brak tagów w {VLAN_CAPTURE_S} s (port access)", det)
    det["note"] = "port przenosi ruch tagowany (trunk albo VLAN głosowy)"
    return Result("L2", "VLAN", OK, "widoczne tagi: " + ", ".join(map(str, ids)), det)


def _checksum(b):
    b += b"\0" * (len(b) % 2)
    t = sum(struct.unpack(f">{len(b) // 2}H", b))
    while t >> 16:
        t = (t & 0xFFFF) + (t >> 16)
    return ~t & 0xFFFF


def _dhcp_discover(mac, xid, secs):
    """Cała ramka z zapytaniem DHCP DISCOVER. Adresu nie bierzemy – to tylko prośba o oferty."""
    opts = (b"\x35\x01\x01" + b"\x3d\x07\x01" + mac
            + bytes([55, 11, 1, 3, 6, 15, 42, 51, 54, 66, 67, 121, 150]) + b"\xff")
    bootp = (struct.pack(">BBBBIHH", 1, 1, 6, 0, xid, secs, 0x8000) + b"\0" * 16 + mac + b"\0" * 202
             + b"\x63\x82\x53\x63" + opts).ljust(300, b"\0")
    udp = struct.pack(">HHHH", 68, 67, 8 + len(bootp), 0) + bootp
    ip = struct.pack(">BBHHHBBH4s4s", 0x45, 0, 20 + len(udp), random.randrange(65536), 0, 64, 17, 0,
                     b"\0" * 4, b"\xff" * 4)
    ip = ip[:10] + struct.pack(">H", _checksum(ip)) + ip[12:]
    return b"\xff" * 6 + mac + b"\x08\x00" + ip + udp


def _dhcp_offer(frame):
    """(xid, oferta) z ramki DHCPOFFER albo None."""
    if len(frame) < 34 or frame[12:14] != b"\x08\x00" or frame[23] != 17:
        return None
    udp = frame[14 + (frame[14] & 15) * 4:]
    b = udp[8:]
    if udp[:2] != b"\0\x43" or len(b) < 240 or b[236:240] != b"\x63\x82\x53\x63":
        return None
    o, p = {}, b[240:]
    while len(p) >= 2 and p[0] != 255:
        if p[0] == 0:
            p = p[1:]
            continue
        o[p[0]] = p[2:2 + p[1]]
        p = p[2 + p[1]:]
    if o.get(53) != b"\x02":
        return None

    def ips(k):
        v = o.get(k, b"")
        return [socket.inet_ntoa(v[i:i + 4]) for i in range(0, len(v) - 3, 4)]

    def text(k):
        return o.get(k, b"").rstrip(b"\0").decode(errors="replace") or None
    mask, lease = o.get(1, b""), o.get(51, b"")
    return struct.unpack(">I", b[4:8])[0], {
        "server": (ips(54) or [socket.inet_ntoa(frame[26:30])])[0],
        "mac": frame[6:12].hex(":"),
        "offer": socket.inet_ntoa(b[16:20]),
        "prefix": sum(x.bit_count() for x in mask) if len(mask) == 4 else None,
        "gateway": ", ".join(ips(3)) or None, "dns": ips(6),
        "lease_s": struct.unpack(">I", lease)[0] if len(lease) == 4 else None,
        "domain": text(15), "ntp": ips(42), "tftp": text(66) or ", ".join(ips(150)) or None}


def dhcp_probe(ifname):
    """Pyta o oferty DHCP i zbiera odpowiedzi WSZYSTKICH serwerów. Zwraca (serwery, zapytania).

    Zawsze kilka zapytań: pojedyncza ramka łatwo ginie, a drugi serwer nie może przez to umknąć.
    Pole „secs” rośnie, bo serwery zapasowe odpowiadają dopiero klientowi, który czeka dłużej.
    """
    mac = bytes.fromhex(sysfs(f"/sys/class/net/{ifname}/address").replace(":", ""))
    found, asked = {}, {}
    threading.Thread(target=oui_vendor, args=("00:00:00:00:00:00",), daemon=True).start()   # wczytaj bazę w tle
    with socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(3)) as s:
        s.bind((ifname, 0))
        t0 = time.monotonic()
        todo = list(DHCP_SEND_AT)
        while True:
            now = time.monotonic() - t0
            # dalsze zapytania (po DHCP_LISTEN_S) tylko wtedy, gdy nikt się jeszcze nie odezwał
            if now > (DHCP_LISTEN_S if found else DHCP_LISTEN_MAX_S):
                break
            if todo and now >= todo[0][0] and (todo[0][0] < DHCP_LISTEN_S or not found):
                xid = random.getrandbits(32)
                asked[xid] = len(asked)
                s.send(_dhcp_discover(mac, xid, todo.pop(0)[1]))
            s.settimeout(0.1)
            try:
                r = _dhcp_offer(s.recv(2048))
            except TimeoutError:
                continue
            if r and r[0] in asked:
                # ten sam adres serwera z dwóch różnych kart to dwa różne urządzenia
                srv = found.setdefault((r[1]["server"], r[1]["mac"]), {**r[1], "_xids": set()})
                srv["_xids"].add(r[0])
    for srv in found.values():
        srv["answered"] = len(srv.pop("_xids"))
        srv["vendor"] = oui_vendor(srv["mac"])
    return list(found.values()), len(asked)


PPPOE_DISC = 0x8863


def pppoe_probe(ifname, wait=2.5):
    """Czy na kablu jest serwer PPPoE (łącze operatora z logowaniem): rozgłoszeniowe PADI, zbiera odpowiedzi PADO.
    Nie zestawia sesji (bez PADR), więc niczego nie zajmuje – jak sonda DHCP. (prośba Piotra 2026-12-19, z listy funkcji Nmapa)"""
    mac = bytes.fromhex(sysfs(f"/sys/class/net/{ifname}/address").replace(":", ""))
    uniq = os.urandom(4)
    tags = struct.pack("!HH", 0x0101, 0) + struct.pack("!HH", 0x0103, len(uniq)) + uniq   # dowolna usługa + nasz znacznik
    padi = b"\xff" * 6 + mac + struct.pack("!H", PPPOE_DISC) + struct.pack("!BBHH", 0x11, 0x09, 0, len(tags)) + tags
    found = {}
    with socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(PPPOE_DISC)) as s:
        s.bind((ifname, 0))
        t0, sent = time.monotonic(), 0
        while (left := wait - (time.monotonic() - t0)) > 0:
            if sent < 2 and time.monotonic() - t0 >= sent:
                sent += 1
                s.send(padi)
            s.settimeout(min(left, 0.2))
            try:
                fr = s.recv(1600)
            except (TimeoutError, OSError):
                continue
            if len(fr) < 20 or fr[0:6] != mac or fr[15] != 0x07:          # tylko PADO do nas
                continue
            ln = struct.unpack("!H", fr[18:20])[0]
            body, i, d = fr[20:20 + ln], 0, {"mac": fr[6:12].hex(":"), "services": []}
            ok = False
            while i + 4 <= len(body):
                t, n = struct.unpack("!HH", body[i:i + 4])
                v = body[i + 4:i + 4 + n]
                if t == 0x0102:
                    d["ac_name"] = v.decode("utf-8", "replace")[:40]
                elif t == 0x0101 and v:
                    d["services"].append(v.decode("utf-8", "replace")[:40])
                elif t == 0x0103 and v == uniq:
                    ok = True
                i += 4 + n
            if ok or uniq not in body:
                found.setdefault(d["mac"], d)
    for d in found.values():
        d["vendor"] = oui_vendor(d["mac"])
    return list(found.values())


def pppoe_text(p):
    return " · ".join(x for x in (p.get("ac_name") or "serwer bez nazwy", p.get("vendor"), p["mac"],
                                  ("usługa " + ", ".join(p["services"])) if p["services"] else "") if x)


def t_dhcp_servers(ctx):
    t0 = time.monotonic()
    with cf.ThreadPoolExecutor(1) as ex:                       # PPPoE równolegle z DHCP – test nie trwa dłużej
        pp = ex.submit(pppoe_probe, ctx.ifname)
        try:
            servers, asked = dhcp_probe(ctx.ifname)
        except OSError as e:
            return Result("L2", "Serwery DHCP", FAIL, f"nie udało się wysłać zapytania ({e.strerror})")
        try:
            pppoe = pp.result()
        except OSError:
            pppoe = []
    pp_det = {"pppoe": [pppoe_text(p) for p in pppoe]} if pppoe else {}
    lease = ctx.dhcp_opts.get("dhcp_server_identifier")
    for s in servers:
        s["ours"] = s["server"] == lease
    servers.sort(key=lambda s: (not s["ours"], socket.inet_aton(s["server"]), s["mac"]))
    det = {"dhcp_servers": servers, "probes": asked, "probe_s": round(time.monotonic() - t0, 1), **pp_det}
    if lease:
        det["lease_from"] = lease
    if not servers and pppoe:
        det["note"] = ("Na tym kablu nie ma DHCP, ale odpowiada serwer PPPoE – to łącze operatora, na którym router "
                       "loguje się nazwą i hasłem (zwykle kabel z modemu/ONT, który powinien iść do portu WAN routera).")
        return Result("L2", "Serwery DHCP", WARN, f"brak DHCP · łącze PPPoE: {pppoe[0].get('ac_name') or 'serwer'}", det)
    if pppoe:
        det["note"] = ("Oprócz DHCP odpowiada serwer PPPoE (łącze operatora z logowaniem). W zwykłej sieci LAN go nie ma – "
                       "możliwe, że modem operatora jest wpięty w ten sam switch.")
    if not servers:
        if lease:                              # adres mamy z DHCP, więc serwer w sieci jest
            det["note"] = (f"tester ma adres przydzielony przez {lease}, ale serwer nie odpowiedział "
                           f"na zapytania kontrolne ({asked})")
            return Result("L2", "Serwery DHCP", WARN, f"{lease} nie odpowiada na sondę", det)
        if ctx.no_uplink == "brama":           # stały adres w sieci zamkniętej – brak DHCP to jej cecha, nie usterka
            det["note"] = "Tester ma stały adres, a sieć nie ma bramy ani DHCP – urządzenia mają tu adresy ustawione ręcznie."
            det["_short"] = "brak DHCP\nsieć zamknięta,\nadresy stałe"
            return Result("L2", "Serwery DHCP", SKIP, "brak DHCP – sieć zamknięta, adresy stałe", det)
        return Result("L2", "Serwery DHCP", FAIL, f"żaden serwer nie odpowiedział (zapytania: {asked})", det)
    names = ", ".join(s["server"] + (f" ({s['vendor'].split()[0]})" if s["vendor"] else "") for s in servers)
    n = len(servers)
    if n > 1:
        det["note"] = ("urządzenia biorą adres od tego serwera, który odpowie pierwszy. To zwykle błąd (np. drugi "
                       "router wpięty portem LAN), chyba że to celowa para zapasowa: ta sama podsieć i brama")
        return Result("L2", "Serwery DHCP", WARN, f"{n} {_pl(n, 'serwer', 'serwery', 'serwerów')}: {names}", det)
    if pppoe:
        return Result("L2", "Serwery DHCP", WARN, f"1 serwer: {names} · jest też PPPoE", det)
    return Result("L2", "Serwery DHCP", OK, f"1 serwer: {names}", det)


HERE = os.path.dirname(os.path.abspath(__file__))
# Najpierw oficjalne rejestry IEEE (MA-L/MA-M/MA-S, CSV pobierane przez install.sh),
# potem baza Wiresharka (pobierana przez install.sh, rejestry IEEE MA-L/MA-M/MA-S,
# aktualizowana codziennie), potem bazy z pakietów jako zapas.
OUI_FILES = [os.path.join(HERE, "ieee", f) for f in ("oui.csv", "mam.csv", "oui36.csv")] + [
             os.path.join(HERE, "manuf"),                # "00:1B:C5:00:00:00/36\tKrótka\tPełna"
             "/usr/share/nmap/nmap-mac-prefixes",       # "001122 Producent"
             "/usr/share/ieee-data/oui.txt",            # "00-11-22   (hex)\t\tProducent"
             "/usr/share/arp-scan/ieee-oui.txt"]        # "001122\tProducent"
_oui = None
_oui_lock = threading.Lock()
_CORP = re.compile(r"[,.]?\s+(inc\.?|corporation|corp\.?|co\.?,?\s*ltd\.?|ltd\.?|limited|llc|"
                   r"gmbh|s\.?a\.?|ag|b\.?v\.?|technologies|technology|electronics)\s*$", re.I)


def _clean_vendor(v):
    v = v.strip().strip('"')
    if v.lower().startswith("routerboard"):              # pod tą nazwą MikroTik jest w rejestrze IEEE
        return "MikroTik"
    for _ in range(3):
        v = _CORP.sub("", v).strip(" ,.")
    return v


def _load_oui():
    db = {24: {}, 28: {}, 36: {}}
    for f in OUI_FILES:
        try:
            with open(f, encoding="utf-8", errors="replace", newline="") as fh:
                if f.endswith(".csv"):                           # IEEE: Registry,Assignment,Organization Name,...
                    for row in csv.reader(fh):
                        if len(row) < 3 or not re.fullmatch(r"[0-9A-Fa-f]{6,9}", row[1]):
                            continue
                        bits = len(row[1]) * 4
                        if bits in db and row[2].strip():
                            db[bits].setdefault(int(row[1], 16), _clean_vendor(row[2]))
                    continue
                for line in fh:
                    if not line.strip() or line.startswith("#"):
                        continue
                    if "\t" in line and ":" in line.split("\t", 1)[0]:          # Wireshark manuf
                        cols = line.rstrip("\n").split("\t")
                        pref, _, bits = cols[0].strip().partition("/")        # krótkie prefiksy są dopełnione spacjami
                        hexs = pref.replace(":", "").replace("-", "")
                        bits = int(bits) if bits else 24
                        if bits not in db or len(hexs) * 4 < bits:
                            continue
                        name = cols[2] if len(cols) > 2 and cols[2].strip() else cols[1]
                        key = int(hexs[:12].ljust(12, "0"), 16) >> (48 - bits)
                        db[bits].setdefault(key, _clean_vendor(name))
                        continue
                    m = re.match(r"([0-9A-Fa-f]{2})[-:]?([0-9A-Fa-f]{2})[-:]?([0-9A-Fa-f]{2})"
                                 r"(?:\s+\(hex\))?\s+(.+)", line)
                    if m and "(base 16)" not in m.group(4):
                        db[24].setdefault(int("".join(m.group(1, 2, 3)), 16),
                                          _clean_vendor(m.group(4)))
        except OSError:
            pass
    return db


def oui_vendor(mac):
    """Producent karty po prefiksie MAC: 24 bity (MA-L), 28 (MA-M) albo 36 (MA-S)."""
    global _oui
    with _oui_lock:                       # wczytanie trwa kilka sekund – tylko raz, choć pytają dwa testy
        if _oui is None:
            _oui = _load_oui()
    try:
        v = int(mac.replace(":", "").replace("-", ""), 16)
    except ValueError:
        return ""
    if (v >> 40) & 0x02:
        return "losowy MAC"
    for bits in (36, 28, 24):
        name = _oui[bits].get(v >> (48 - bits))
        if name:
            return name
    return ""


def multi_homed(macs_by_ip):
    """Adresy jednego komputera z kilkoma kartami w tej samej podsieci (kabel i Wi-Fi; Linux domyślnie, arp_ignore=0):
    odpowiada każdą kartą na każdy swój adres (laptop Piotra, 2026-12-15). Grupa = adresy połączone wspólnymi MAC-ami;
    jedno urządzenie, gdy ma co najmniej tyle adresów co kart (2–4) – także gdy jedna odpowiedź zginęła i na jednym
    adresie widać obie karty, a na drugim jedną (wtedy wcześniej wychodził fałszywy konflikt, 2026-12-16).
    Prawdziwy konflikt to więcej kart niż adresów: dwa urządzenia na jednym adresie."""
    macs = {ip: {m for m, _ in v} for ip, v in macs_by_ip.items()}
    out, done = set(), set()
    for start in macs:
        if start in done or len(macs[start]) < 2:
            continue
        ips, ms, todo = set(), set(), [start]
        while todo:
            ip = todo.pop()
            if ip in ips:
                continue
            ips.add(ip)
            ms |= macs[ip]
            todo += [o for o in macs if o not in ips and macs[o] & ms]
        done |= ips
        if 2 <= len(ms) <= len(ips) <= 4:
            out |= ips
    return out


def t_arp(ctx):
    if not have("arp-scan"):
        return Result("L2", "Sąsiedzi (ARP)", SKIP, "brak arp-scan")
    if ctx.prefix is None:
        return Result("L2", "Sąsiedzi (ARP)", SKIP, "brak adresu IP")
    if ctx.prefix < ARP_SCAN_MIN_PREFIX:
        return Result("L2", "Sąsiedzi (ARP)", SKIP, f"podsieć /{ctx.prefix} – za duża do skanu")
    rc, out = run(["arp-scan", "-I", ctx.ifname, "--localnet", "-x"], timeout=60)
    rows = [l.split("\t") for l in out.splitlines() if re.match(r"\d+\.\d+\.\d+\.\d+\t", l)]
    own = set(re.findall(r"inet (\d+\.\d+\.\d+\.\d+)", run(["ip", "-4", "-o", "addr"])[1]))
    # arp-scan oznacza „DUP”, gdy na ten sam IP przyjdzie więcej niż jedna odpowiedź.
    # Ta sama karta odpowiadająca dwa razy (repeater Wi-Fi, mesh, most) to nie konflikt –
    # konflikt jest dopiero, gdy jeden IP ma kilka RÓŻNYCH adresów MAC.
    seen, macs_by_ip = set(), {}
    for h in rows:
        mac = h[1].lower() if len(h) > 1 else ""
        if (h[0], mac) in seen:
            continue
        seen.add((h[0], mac))
        macs_by_ip.setdefault(h[0], []).append((mac, h))
    conflict_ips = {ip for ip, m in macs_by_ip.items() if len(m) > 1}
    conflict_ips -= (multi := multi_homed(macs_by_ip))
    lst = []
    for ip, entries in macs_by_ip.items():
        for mac, h in entries:
            vendor = oui_vendor(mac)
            if not vendor and len(h) > 2 and not h[2].startswith("(Unknown"):
                vendor = _clean_vendor(re.sub(r"\s*\(DUP: \d+\)", "", h[2]))
            vendor = vendor[:28]
            if ip in conflict_ips:
                vendor = "KONFLIKT IP · " + vendor
            elif ip in multi:
                vendor = (vendor + " · " if vendor else "") + "dwie karty jednego urządzenia"
            if ip in own:
                vendor = (vendor + " · " if vendor else "") + "ten tester"
            lst.append({"ip": ip, "mac": mac, "vendor": vendor})
    lst.sort(key=lambda x: (tuple(int(p) for p in x["ip"].split(".")), x["mac"]))
    n = len(macs_by_ip)
    det = {"hosts": lst, "duplicates": len(conflict_ips)}
    if multi:
        det["note"] = ("Adresy " + ", ".join(sorted(multi)) + " to jedno urządzenie z dwiema kartami (np. laptop po kablu i Wi-Fi): "
                       "odpowiada każdą kartą na oba adresy. To nie konflikt.")
    word = _pl(n, "urządzenie", "urządzenia", "urządzeń")
    if conflict_ips:
        return Result("L2", "Sąsiedzi (ARP)", WARN,
                      f"{n} {word} · konflikt IP: " + ", ".join(sorted(conflict_ips)), det)
    return Result("L2", "Sąsiedzi (ARP)", OK, f"{n} {word} w segmencie", det)


# ---------------------------------------------------------------- testy L3
LISTEN_NOIP_S = 10


def listen_ipv4(ifname, secs):
    """Bez wysyłania niczego: zbiera adresy IPv4 z ARP i z ramek rozgłoszeniowych/multicast (kamery, rejestratory,
    drukarki ogłaszają się same). {ip: ile razy nadawał}, {ip: ile razy ktoś o niego pytał w ARP}."""
    s = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(0x0003))
    s.bind((ifname, 0))
    s.settimeout(0.5)
    sent, asked = {}, {}
    end = time.monotonic() + secs
    try:
        while time.monotonic() < end:
            try:
                f, addr = s.recvfrom(2048)
            except socket.timeout:
                continue
            if addr[2] == socket.PACKET_OUTGOING or len(f) < 42:     # własne ramki testera się nie liczą
                continue
            et = struct.unpack("!H", f[12:14])[0]
            if et == 0x0806 and f[20] == 0 and f[21] in (1, 2):    # zapytanie / odpowiedź ARP
                src, dst = socket.inet_ntoa(f[28:32]), socket.inet_ntoa(f[38:42])
                sent[src] = sent.get(src, 0) + 1
                if f[21] == 1:
                    asked[dst] = asked.get(dst, 0) + 1
            elif et == 0x0800 and f[0] & 1:                    # tylko rozgłoszenia i multicast – unicast nie jest nasz
                src = socket.inet_ntoa(f[26:30])
                sent[src] = sent.get(src, 0) + 1
    finally:
        s.close()
    return sent, asked


def propose(sent, asked):
    """Najczęstsza sieć /24 wśród nadających, kandydaci na wolny adres od .250 w dół (bez usłyszanych i tych, o które
    ktoś pytał) i brama (.1 albo .254, jeśli ją słychać albo ktoś o nią pyta)."""
    def ok(ip):
        a = [int(x) for x in ip.split(".")]
        return a[0] not in (0, 127, 169) and a[0] < 224 and a[3] not in (0, 255)
    nets = {}
    for ip in sent:
        if ok(ip):
            nets.setdefault(ip.rsplit(".", 1)[0], set()).add(ip)
    if not nets:
        return None
    heard = sorted(nets.items(), key=lambda kv: -len(kv[1]))
    base, ips = heard[0]
    taken = ips | set(asked)
    free = [f"{base}.{n}" for n in range(250, 1, -1) if f"{base}.{n}" not in taken]
    gws = [g for g in (f"{base}.1", f"{base}.254") if g in taken]
    gw = max(gws, key=lambda g: asked.get(g, 0) + sent.get(g, 0)) if gws else None
    return {"nets": [f"{b}.0/24 · {len(i)} {_pl(len(i), 'adres', 'adresy', 'adresów')}" for b, i in heard[:4]],
            "free": free, "prefix": 24, "gateway": gw}


def first_free(cands, ifname, tries=6):
    """Pierwszy adres, na który nikt nie odpowiada: zapytanie ARP z adresu 0.0.0.0 (jak przy wykrywaniu konfliktów –
    tester się nim nie przedstawia). Milczące urządzenie i tak by się znalazło dopiero przy ustawianiu adresu."""
    if not have("arping"):
        return cands[0] if cands else None
    for ip in cands[:tries]:
        rc, out = run(["arping", "-D", "-c", "1", "-w", "1", "-I", ifname, ip], timeout=5)
        if not (rc == 1 and "reply from" in out.lower()):
            return ip
    return None


# ---------------------------------------------------------------- szukanie adresacji w sieci bez DHCP (2026-12-18)
# W sieci ze stałymi adresami (BMS, automatyka, mierniki) urządzenia często same nic nie nadają – odpowiadają tylko na
# pytania. Po 10 s ciszy tester sam pyta (zgoda Piotra 2026-12-18), ale nie zajmuje żadnego adresu IPv4:
#   A) ping IPv6 do wszystkich (ff02::1, adres lokalny fe80 – urządzenia z Linuksem w środku odpowiadają MAC-iem),
#      mDNS i BACnet Who-Is z 0.0.0.0 (odpowiedzi idą multicastem/rozgłoszeniem, więc słychać adres nadawcy),
#   B) zapytania ARP z 0.0.0.0 („kto ma ten adres?”, jak arping -D) o typowe adresy w 192.168.x, 10.x, 172.16–31.x –
#      cała lista do końca, żeby znaleźć wszystkie adresacje, nie tylko pierwszą.
DISCOVER_PPS = 1000                     # zapytań ARP na sekundę (ok. 0,5 Mb/s – łagodnie także dla starych sterowników)
DISCOVER_HOSTS = (1, 2, 3, 5, 10, 11, 20, 50, 100, 101, 150, 200, 250, 253, 254)
DISCOVER_HOSTS_BIG = (1, 2, 10, 100, 254)


def discover_targets():
    """Typowe adresy, najczęstsze sieci najpierw. Ok. 12 tys. adresów."""
    nets = [(f"192.168.{b}", DISCOVER_HOSTS) for b in (1, 0, 2, 10, 100, 88, 178, 50, 8, 11, 20, 254)]
    nets += [(f"192.168.{b}", DISCOVER_HOSTS) for b in range(256)]
    ten = [(0, 0), (0, 1), (1, 1), (10, 10), (1, 0), (10, 0)]
    ten += [(a, 0) for a in range(256)] + [(0, b) for b in range(256)] + [(a, a) for a in range(256)]
    ten += [(a, b) for a in (1, 10, 20, 100) for b in range(256)]
    nets += [(f"10.{a}.{b}", DISCOVER_HOSTS_BIG) for a, b in ten]
    nets += [(f"172.{a}.{b}", DISCOVER_HOSTS_BIG) for a in range(16, 32) for b in range(16)]
    out, seen = [], set()
    for base, hosts in nets:
        if base in seen:
            continue
        seen.add(base)
        out += [f"{base}.{h}" for h in hosts]
    return out


def _arp_probe(mac, ip):
    return (b"\xff" * 6 + mac + b"\x08\x06" + struct.pack(">HHBBH", 1, 0x0800, 6, 4, 1)
            + mac + b"\0" * 4 + b"\0" * 6 + socket.inet_aton(ip))


def _udp_frame(mac, dst_mac, dst_ip, sport, dport, payload, ttl=64):
    """Ramka IPv4/UDP z adresu 0.0.0.0 (bez sumy UDP – w IPv4 dozwolone)."""
    udp = struct.pack(">HHHH", sport, dport, 8 + len(payload), 0) + payload
    ip = struct.pack(">BBHHHBBH4s4s", 0x45, 0, 20 + len(udp), random.randrange(65536), 0, ttl, 17, 0,
                     b"\0" * 4, socket.inet_aton(dst_ip))
    ip = ip[:10] + struct.pack(">H", _checksum(ip)) + ip[12:]
    return dst_mac + mac + b"\x08\x00" + ip + udp


MDNS_QUERY = (struct.pack(">HHHHHH", 0, 0, 1, 0, 0, 0)
              + b"\x09_services\x07_dns-sd\x04_udp\x05local\x00" + struct.pack(">HH", 12, 1))
BACNET_WHOIS = bytes.fromhex("810b000c0120ffff00ff1008")


def _mac_of(ifname):
    return bytes.fromhex((sysfs(f"/sys/class/net/{ifname}/address", "") or "").replace(":", ""))


def _ping6_all(ifname, count=3):
    """Echo ICMPv6 do ff02::1 (wszystkie urządzenia w segmencie). Odpowiedzi zbiera nasłuch."""
    try:
        s = socket.socket(socket.AF_INET6, socket.SOCK_RAW, socket.IPPROTO_ICMPV6)
    except OSError:
        return
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, ifname.encode())
        s.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_MULTICAST_HOPS, 1)
        idx = socket.if_nametoindex(ifname)
        for seq in range(count):
            try:
                s.sendto(struct.pack(">BBHHH", 128, 0, 0, os.getpid() & 0xFFFF, seq) + b"lantester", ("ff02::1", 0, 0, idx))
            except OSError:
                pass
            time.sleep(0.5)
    finally:
        s.close()


def discover(ifname, targets=None, pps=DISCOVER_PPS, tail=2.0, calls=True, progress=None, stop_ev=None, every=5000):
    """Szuka urządzeń bez własnego adresu IPv4. Zwraca {mac: {"ips": set, "how": set}}."""
    mac = _mac_of(ifname)
    if len(mac) != 6:
        return {}
    targets = discover_targets() if targets is None else targets
    found = {}
    stop = threading.Event()

    def note(m, ip, how, ip6=None):
        if m == mac or m[0] & 1:
            return
        d = found.setdefault(m.hex(":"), {"ips": set(), "how": set()})
        if ip6:                                             # adres lokalny fe80 – ping po IPv6 bez adresu IPv4 (2026-12-19)
            d.setdefault("ip6", set()).add(ip6)
        if ip and ip != "0.0.0.0" and not 224 <= int(ip.split(".")[0]) and not ip.startswith("127."):
            d["ips"].add(ip)
        d["how"].add(how)

    rx = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(0x0003))
    rx.bind((ifname, 0))
    rx.settimeout(0.2)

    def listen():
        while not stop.is_set():
            try:
                f, addr = rx.recvfrom(2048)
            except socket.timeout:
                continue
            except OSError:
                return
            if addr[2] == socket.PACKET_OUTGOING or len(f) < 34:
                continue
            src = f[6:12]
            et = struct.unpack("!H", f[12:14])[0]
            if et == 0x8100 and len(f) >= 38:               # ramka z tagiem VLAN
                et, f = struct.unpack("!H", f[16:18])[0], f[:12] + f[16:]
            if et == 0x0806 and len(f) >= 42 and f[21] in (1, 2):
                note(src, socket.inet_ntoa(f[28:32]), "ARP")
            elif et == 0x0800:
                # tylko rozgłoszenia/multicast z adresu prywatnego: zwykłe ramki do testera (np. odpowiedź 1.1.1.1 na ping)
                # przychodzą od routera z cudzym adresem – router wyglądał wtedy na urządzenie z „inną adresacją” (2026-12-19)
                if not f[0] & 1 or not ipaddress.IPv4Address(f[26:30]).is_private:
                    continue
                ihl = (f[14] & 15) * 4
                how = "IPv4"
                if f[23] == 17 and len(f) >= 14 + ihl + 4:
                    sport = struct.unpack("!H", f[14 + ihl:16 + ihl])[0]
                    how = {5353: "mDNS", 47808: "BACnet"}.get(sport, how)
                note(src, socket.inet_ntoa(f[26:30]), how)
            elif et == 0x86DD and len(f) >= 54:
                note(src, None, "IPv6", socket.inet_ntop(socket.AF_INET6, f[22:38]) if f[22:24] == b"\xfe\x80" else None)

    th = threading.Thread(target=listen, daemon=True)
    th.start()
    tx = socket.socket(socket.AF_PACKET, socket.SOCK_RAW)
    tx.bind((ifname, 0))
    try:
        if calls:
            _ping6_all(ifname)
        for _ in range(2 if calls else 0):
            for frame in (_udp_frame(mac, b"\x01\x00\x5e\x00\x00\xfb", "224.0.0.251", 5353, 5353, MDNS_QUERY, ttl=255),
                          _udp_frame(mac, b"\xff" * 6, "255.255.255.255", 47808, 47808, BACNET_WHOIS)):
                try:
                    tx.send(frame)
                except OSError:
                    pass
        gap, t0 = 1.0 / pps, time.monotonic()
        for i, ip in enumerate(targets):
            if i % 500 == 0:
                if stop_ev is not None and stop_ev.is_set():
                    break
                if progress and i % every == 0:
                    progress(i, found)
            try:
                tx.send(_arp_probe(mac, ip))
            except OSError:
                pass
            ahead = t0 + (i + 1) * gap - time.monotonic()
            if ahead > 0:
                time.sleep(ahead)
        time.sleep(tail)
    finally:
        stop.set()
        th.join(1)
        tx.close()
        rx.close()
    return found


def _net_of(ip):
    """(nazwa sieci, prefiks, baza do adresów) – 169.254 to jedna sieć /16."""
    if ip.startswith("169.254."):
        return "169.254.0.0/16", 16, "169.254.250"
    base = ip.rsplit(".", 1)[0]
    return f"{base}.0/24", 24, base


def found_summary(found, sent=None, asked=None):
    """Sieci z liczbą urządzeń (najliczniejsza pierwsza), lista urządzeń i liczba tych bez znanego IPv4."""
    sent, asked = sent or {}, asked or {}
    nets, hosts, v6_only = {}, [], 0
    for m, d in sorted(found.items()):
        vendor = oui_vendor(m)[:24]
        how = "/".join(sorted(d["how"]))
        ips = sorted(d["ips"], key=lambda x: tuple(int(p) for p in x.split(".")))
        if not ips:
            v6_only += 1
            hosts.append({"ip": "brak IPv4", "mac": m, "vendor": (vendor + " · " if vendor else "") + how})
        for ip in ips:
            nets.setdefault(_net_of(ip), set()).add(ip)
            hosts.append({"ip": ip, "mac": m, "vendor": (vendor + " · " if vendor else "") + how})
    for ip in sent:                                    # nasłuch bez MAC-ów (z listen_ipv4)
        a = [int(x) for x in ip.split(".")]
        if a[0] not in (0, 127) and a[0] < 224 and a[3] not in (0, 255):
            nets.setdefault(_net_of(ip), set()).add(ip)
    order = sorted(nets.items(), key=lambda kv: (-len(kv[1]), kv[0][0].startswith("169.254")))
    hosts.sort(key=lambda h: (h["ip"] == "brak IPv4", tuple(int(p) for p in h["ip"].split(".")) if h["ip"][0].isdigit() else ()))
    return order, hosts, v6_only


def propose_found(order, asked=None):
    """Wolny adres od .250 w dół w najliczniejszej sieci; brama .1/.254 tylko, gdy odpowiada."""
    if not order:
        return None
    (name, prefix, base), ips = order[0]
    taken = set(ips) | set(asked or {})
    free = [f"{base}.{n}" for n in range(250, 1, -1) if f"{base}.{n}" not in taken]
    gws = [g for g in (f"{base}.1", f"{base}.254") if g in ips]
    return {"nets": [f"{n} · {len(i)} {_pl(len(i), 'urządzenie', 'urządzenia', 'urządzeń')}" for (n, _, _), i in order[:4]],
            "free": free, "prefix": prefix, "gateway": gws[0] if gws else None}


def _merge(found, more):
    for m, d in more.items():
        e = found.setdefault(m, {"ips": set(), "how": set()})
        e["ips"] |= d["ips"]
        e["how"] |= d["how"]
        if d.get("ip6"):
            e.setdefault("ip6", set()).update(d["ip6"])


def sweep_found(ifname, found, swept, limit=4):
    """Znalezione sieci /24 (bez 169.254) przegląda w całości – 254 adresy, ok. 0,3 s każda. Zwraca liczbę adresów."""
    nets = sorted({ip.rsplit(".", 1)[0] for d in found.values() for ip in d["ips"] if not ip.startswith("169.254.")} - swept)
    full = [f"{b}.{h}" for b in nets[:limit] for h in range(1, 255)]
    if full:
        _merge(found, discover(ifname, full, tail=1.0, calls=False))
        swept.update(nets[:limit])
    return len(full)


def address_result(found, ifname, how, sent=None, asked=None):
    """Wynik kafelka Adres IP bez adresu: znalezione sieci, propozycja, urządzenia, opis szukania."""
    det = {"note": "brak odpowiedzi serwera DHCP – w sieci bez DHCP ustaw stały adres (A w szczegółach)"}
    order, hosts, v6_only = found_summary(found, sent, asked)
    prop = propose_found(order, asked)
    if prop:
        prop["ip"] = first_free(prop["free"], ifname)
    if v6_only:
        how += (f" {v6_only} {_pl(v6_only, 'urządzenie odpowiedziało', 'urządzenia odpowiedziały', 'urządzeń odpowiedziało')} "
                "tylko po IPv6 – adres IPv4 spoza przeszukanych zakresów (R w szczegółach: szukaj dalej).")
    if len(order) > 1:
        how += " Kilka adresacji w jednym segmencie – propozycja w najliczniejszej."
    det["found_note"] = how
    if hosts:
        det["found"] = hosts
    first = ("heard_nets", "proposal", "proposal_gw", "found", "found_note", "note")
    if prop:
        det["heard_nets"] = prop["nets"]
        det["proposal_gw"] = prop["gateway"] or "brak (sieć zamknięta?)"
        if prop["ip"]:
            det["proposal"] = f"{prop['ip']}/{prop['prefix']}"
        summary = f"brak adresu IPv4 · znaleziono sieć {prop['nets'][0].split(' ')[0]}"
    elif v6_only:
        det["heard_nets"] = f"{v6_only} {_pl(v6_only, 'urządzenie', 'urządzenia', 'urządzeń')} tylko po IPv6, adresu IPv4 nie znaleziono"
        summary = f"brak adresu IPv4 · {v6_only} urz. bez znanej adresacji"
    else:
        det["heard_nets"] = "nikt nie odpowiedział – ani na nasłuchu, ani na pytania"
        summary = "brak adresu IPv4 na " + ifname
    return Result("L3", "Adres IP", FAIL, summary, {k: det[k] for k in first if k in det})


# Etap C (2026-12-18, na żądanie: C w szczegółach DHCP / Adres IP): całe zakresy prywatne, po kolei, z postępem.
# Koniec: wszystkie zakresy, „stop” na wejściu albo gdy każde urządzenie z odpowiedzią IPv6 ma już adres IPv4.
FULL_RANGES = (
    ("192.168.x.x – całość", 256 * 254, lambda: (f"192.168.{b}.{h}" for b in range(256) for h in range(1, 255))),
    ("169.254.x.x – adresy awaryjne", 256 * 254, lambda: (f"169.254.{b}.{h}" for b in range(256) for h in range(1, 255))),
    ("10.x.x.x – typowe adresy w każdej sieci", 65536 * len(DISCOVER_HOSTS_BIG),
     lambda: (f"10.{a}.{b}.{h}" for a in range(256) for b in range(256) for h in DISCOVER_HOSTS_BIG)),
    ("172.16–31.x.x – całość", 16 * 256 * 254,
     lambda: (f"172.{a}.{b}.{h}" for a in range(16, 32) for b in range(256) for h in range(1, 255))),
)


def discover_full(ifname, emit, stop_ev):
    t0 = time.monotonic()
    found = discover(ifname, [], tail=2.0)                  # IPv6, mDNS, BACnet – kto w ogóle jest
    v6 = {m for m, d in found.items() if not d["ips"]}
    swept, done_n, ended, searched = set(), 0, "wszystkie zakresy przeszukane", []
    total = sum(n for _, n, _ in FULL_RANGES)
    for k, (name, n, gen) in enumerate(FULL_RANGES):
        if stop_ev.is_set():
            ended = "przerwane"
            break

        def prog(i, f, name=name, base=done_n, k=k):
            both = list(found.items()) + list(f.items())
            ips = {ip for _, d in both for ip in d["ips"]}
            emit({"type": "disc_progress", "range": name, "step": k + 1, "steps": len(FULL_RANGES),
                  "pct": round(100 * (base + i) / total, 1), "found": len({m for m, d in both if d["ips"]}),
                  "nets": sorted({_net_of(ip)[0] for ip in ips})[:4]})
        prog(0, found)
        searched.append(name)
        _merge(found, discover(ifname, gen(), tail=1.0, calls=False, progress=prog, stop_ev=stop_ev))
        sweep_found(ifname, found, swept, limit=8)
        done_n += n
        if stop_ev.is_set():
            ended = "przerwane"
            break
        if v6 and all(found[m]["ips"] for m in v6):
            ended = "każde urządzenie z IPv6 ma już adres IPv4"
            break
    else:
        if stop_ev.is_set():
            ended = "przerwane"
    mins = (time.monotonic() - t0) / 60
    how = ("Szukanie dalej (R): " + (", ".join(searched) or "–") + f" · {_n(mins, 0)} min, {ended}. "
           "Zapytania ARP z 0.0.0.0, ping IPv6 do wszystkich, mDNS, BACnet. 10.x.x.x w całości (ok. 4,5 h) – nie przeszukiwane.")
    r = address_result(found, ifname, how)
    r.short = shorten(r)
    emit({"type": "disc_done", "ended": ended, **asdict(r)})


def own_nets(ifname):
    """Sieci adresów testera na karcie (bez dodatkowego adresu do pingu, etykieta eth0:lt)."""
    nets = []
    for ln in run(["ip", "-4", "-o", "addr", "show", "dev", ifname])[1].splitlines():
        m = re.search(r"inet (\S+)", ln)
        if m and not re.search(r"\s\S+:lt\b", ln):
            try:
                nets.append(ipaddress.IPv4Interface(m.group(1)).network)
            except ValueError:
                pass
    return nets


def discover_quick(ifname, emit, stop_ev):
    """Szukanie na żądanie (S na liście Sąsiedzi, 2026-12-19): urządzenia z inną adresacją na tym samym kablu – także
    gdy tester ma adres z DHCP. To samo co bez DHCP (typowe adresy + znalezione sieci /24 w całości), bez własnej sieci."""
    t0 = time.monotonic()
    own = own_nets(ifname)
    mine = lambda ip: any(ipaddress.IPv4Address(ip) in n for n in own)
    targets = [ip for ip in discover_targets() if not mine(ip)]
    total = len(targets)

    def prog(i, f):
        ips = {ip for d in f.values() for ip in d["ips"] if not mine(ip)}
        emit({"type": "disc_progress", "range": "typowe adresy w 192.168.x, 10.x, 172.16–31.x", "step": 1, "steps": 2,
              "pct": round(90 * i / max(total, 1), 1), "found": len({m for m, d in f.items() if any(not mine(ip) for ip in d["ips"])}),
              "nets": sorted({_net_of(ip)[0] for ip in ips})[:4]})
    prog(0, {})
    found = discover(ifname, targets, progress=prog, stop_ev=stop_ev, every=1000)
    swept = {f"{n.network_address}".rsplit(".", 1)[0] for n in own if n.prefixlen >= 24}
    for n in own:                                           # własna sieć większa niż /24: jej /24 też pomijamy
        if 16 <= n.prefixlen < 24:
            swept |= {str(s.network_address).rsplit(".", 1)[0] for s in n.subnets(new_prefix=24)}
    if not stop_ev.is_set():
        emit({"type": "disc_progress", "range": "znalezione sieci – adres po adresie", "step": 2, "steps": 2, "pct": 92,
              "found": 0, "nets": []})
        sweep_found(ifname, found, swept)
    hosts, nets = [], {}
    for m, d in sorted(found.items()):
        ips = sorted((ip for ip in d["ips"] if not mine(ip)), key=lambda x: tuple(int(p) for p in x.split(".")))
        if not ips and d["ips"]:
            continue                                          # urządzenie z własnej sieci – jest już na liście
        vendor = oui_vendor(m)[:24]
        how = "/".join(sorted(d["how"]))
        for ip in ips or ["brak IPv4"]:
            hosts.append({"ip": ip, "mac": m, "vendor": vendor, "how": how, **({"ip6": min(d["ip6"])} if d.get("ip6") else {})})
            if ip[0].isdigit():
                nets.setdefault(_net_of(ip)[0], set()).add(ip)
    hosts.sort(key=lambda h: (h["ip"] == "brak IPv4", tuple(int(p) for p in h["ip"].split(".")) if h["ip"][0].isdigit() else ()))
    emit({"type": "disc_found", "ended": "przerwane" if stop_ev.is_set() else "koniec", "secs": round(time.monotonic() - t0),
          "asked": total, "nets": {k: len(v) for k, v in sorted(nets.items(), key=lambda kv: -len(kv[1]))},
          "own": [str(n) for n in own], "hosts": hosts})


def t_address(ctx):
    if not ctx.ip:
        try:
            sent, asked = listen_ipv4(ctx.ifname, LISTEN_NOIP_S)
        except OSError:
            sent, asked = {}, {}
        if re.search(r"inet \d", run(["ip", "-4", "-o", "addr", "show", "dev", ctx.ifname])[1]):
            return Result("L3", "Adres IP", WARN, "adres pojawił się dopiero po teście – powtórz test", {})
        heard = f" Wcześniej {LISTEN_NOIP_S} s nasłuchu: " + (f"słychać {len(sent)} adr." if sent else "cisza") + "."
        try:
            t0 = time.monotonic()
            targets = discover_targets()
            found = discover(ctx.ifname, targets)
            n = len(targets) + sweep_found(ctx.ifname, found, set())
            how = (f"{n} typowych adresów (192.168.x, 10.x, 172.16–31.x; znalezione sieci /24 w całości) zapytaniami ARP z 0.0.0.0, "
                   f"ping IPv6 do wszystkich, mDNS, BACnet · {_n(time.monotonic() - t0, 0)} s." + heard)
        except OSError as e:
            found, how = {}, f"szukanie się nie udało: {e}." + heard
        return address_result(found, ctx.ifname, how, sent, asked)
    o = ctx.dhcp_opts
    det = {"ip": ctx.ip, "prefix": ctx.prefix, "gateway": ctx.gateway, "dns": ctx.dns,
           "dhcp_server": o.get("dhcp_server_identifier"),
           "lease_s": o.get("dhcp_lease_time"), "domain": o.get("domain_name")}
    if o.get("ntp_servers"):
        det["ntp"] = o["ntp_servers"].replace(",", " ").split()
    src = "DHCP" if o else "statyczny"
    lease = o.get("dhcp_lease_time")
    tail = f" · dzierżawa {int(lease) // 3600} h" if lease and lease.isdigit() else ""
    status = WARN if ctx.ip.startswith("169.254.") else OK
    return Result("L3", "Adres IP", status, f"{ctx.ip}/{ctx.prefix} · {src}{tail}", det)


def t_gateway(ctx):
    if skip := not_checked(ctx, "L3", "Brama"):
        return skip
    if not ctx.gateway:
        return Result("L3", "Brama", FAIL, "brak bramy domyślnej na " + ctx.ifname)
    p = ping(ctx.gateway, ctx.ifname)
    p["target"] = ctx.gateway
    if "avg_ms" not in p:
        return Result("L3", "Brama", FAIL, f"{ctx.gateway} nie odpowiada", p)
    s = f"{ctx.gateway} · {fmt_ms(p['avg_ms'])} · {p['loss_pct']:.0f}% strat"
    st = OK if p["loss_pct"] == 0 and p["avg_ms"] < 10 else WARN
    return Result("L3", "Brama", st, s, p)


def t_dns(ctx):
    if not ctx.dns:
        return Result("L3", "DNS", FAIL, "brak serwerów DNS")
    det, times, okc = {}, [], 0
    for srv in ctx.dns:
        try:
            ms, addrs = dns_query(srv, DNS_TEST_NAME, ctx.ifname)
            det[srv] = {"ms": round(ms, 1), "answer": addrs}
            times.append(ms)
            okc += 1
        except Exception as e:  # noqa: BLE001
            det[srv] = {"error": str(e)}
    if okc == 0:
        return Result("L3", "DNS", FAIL, f"0/{len(ctx.dns)} serwerów odpowiada", det)
    s = f"{okc}/{len(ctx.dns)} serwery · {fmt_ms(sum(times) / len(times))}"
    return Result("L3", "DNS", OK if okc == len(ctx.dns) else WARN, s, det)


def dns_text(server, name, ifname, qtype=16, qclass=1, timeout=1.5):
    """Pierwsza odpowiedź TXT (16) albo PTR (12) jako tekst; None, gdy brak."""
    qid = random.getrandbits(16)
    qname = b"".join(bytes([len(x)]) + x.encode() for x in name.split(".")) + b"\0"
    try:
        with bound_socket(ifname) as s:
            s.settimeout(timeout)
            s.sendto(struct.pack("!HHHHHH", qid, 0x0100, 1, 0, 0, 0) + qname
                     + struct.pack("!HH", qtype, qclass), (server, 53))
            data = s.recv(2048)
        rid, flags, _, an = struct.unpack("!HHHH", data[:8])
        if rid != qid or flags & 15:
            return None
        pos = _skip_name(data, 12) + 4
        for _ in range(an):
            pos = _skip_name(data, pos)
            typ, _, _, n = struct.unpack("!HHIH", data[pos:pos + 10])
            pos += 10
            if typ == qtype == 16:
                return data[pos + 1:pos + 1 + data[pos]].decode(errors="replace")
            if typ == qtype == 12:
                labels, q, jumps = [], pos, 0
                while data[q] and jumps < 10:
                    if data[q] & 0xC0 == 0xC0:
                        q, jumps = struct.unpack("!H", data[q:q + 2])[0] & 0x3FFF, jumps + 1
                    else:
                        labels.append(data[q + 1:q + 1 + data[q]].decode(errors="replace"))
                        q += data[q] + 1
                return ".".join(labels)
            pos += n
    except (OSError, IndexError, struct.error):
        pass
    return None


def _first_text(servers, *a, **kw):
    return next((t for t in (dns_text(s, *a, **kw) for s in servers) if t), None)


def external_ip(ctx):
    """Adres, pod którym widać tę sieć z internetu, i operator, do którego należy.

    Adres podaje Cloudflare (zapytanie DNS „whoami” albo strona 1.1.1.1), nazwę operatora –
    publiczna baza Team Cymru, też przez DNS. Poza samym adresem nic tam nie trafia.
    """
    ip = dns_text("1.1.1.1", "whoami.cloudflare", ctx.ifname, qclass=3)
    if not ip or not re.fullmatch(r"\d+(\.\d+){3}", ip):         # np. router przechwytuje zapytania DNS
        ip = None
        try:
            with bound_socket(ctx.ifname, socket.SOCK_STREAM) as s:
                s.settimeout(2)
                s.connect(("1.1.1.1", 80))
                s.sendall(b"GET /cdn-cgi/trace HTTP/1.0\r\nHost: 1.1.1.1\r\n\r\n")
                data = b""
                while chunk := s.recv(4096):
                    data += chunk
            m = re.search(rb"^ip=(\d+(?:\.\d+){3})\s*$", data, re.M)
            ip = m.group(1).decode() if m else None
        except OSError:
            pass
    if not ip:
        return {}
    det = {"ext_ip": ip}
    srv = (ctx.dns[:2] + ["1.1.1.1"])[:3]
    rev = ".".join(reversed(ip.split(".")))
    org = _first_text(srv, f"{rev}.origin.asn.cymru.com", ctx.ifname)       # „5617 | 83.0.0.0/11 | PL | …”
    if org:
        asn = org.split("|")[0].split()[0]
        name = (_first_text(srv, f"AS{asn}.asn.cymru.com", ctx.ifname) or "").split("|")[-1].strip()
        name = re.sub(r",\s*[A-Z]{2}$", "", name)                          # kraj na końcu
        name = name.split(" - ", 1)[-1].strip()                            # „TPNET - Orange Polska…” → nazwa
        det["operator"] = f"{name or 'nieznany'} (AS{asn})"
    ptr = dns_text(srv[0], f"{rev}.in-addr.arpa", ctx.ifname, qtype=12)
    if ptr:
        det["ext_name"] = ptr
    return det


def _net_kind(ip):
    """Rodzaj adresu: „cgnat” (100.64/10), „lan” (prywatny) albo „” (publiczny)."""
    a, b = (int(x) for x in ip.split(".")[:2])
    if a == 100 and 64 <= b < 128:
        return "cgnat"
    return "lan" if a == 10 or (a == 172 and 16 <= b < 32) or (a, b) in ((192, 168), (169, 254)) else ""


def traceroute(ctx, target):
    """Droga pakietów do celu: ([{"hop", "ip", "ms"}…], czy_doszło); ip=None = router nie odpowiada na sondy."""
    ident, sent, hops, end = random.getrandbits(16), {}, {}, TRACE_HOPS
    with socket.socket(socket.AF_INET, socket.SOCK_RAW, socket.IPPROTO_ICMP) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, ctx.ifname.encode())
        t0 = time.monotonic()
        todo = [(rnd * 0.6 + ttl * 0.02, ttl, rnd) for rnd in range(3) for ttl in range(1, TRACE_HOPS + 1)]
        last_sent = t0
        while True:
            now = time.monotonic() - t0
            todo = [x for x in todo if x[1] <= end]           # dalej niż cel nie ma po co pytać
            if not todo and time.monotonic() - last_sent > 0.8:
                break
            if todo and now >= todo[0][0]:
                _, ttl, rnd = todo.pop(0)
                seq = rnd * 100 + ttl
                pkt = struct.pack("!BBHHH", 8, 0, 0, ident, seq) + b"lantester"
                pkt = pkt[:2] + struct.pack("!H", _checksum(pkt)) + pkt[4:]
                s.setsockopt(socket.IPPROTO_IP, socket.IP_TTL, ttl)
                sent[seq] = last_sent = time.monotonic()
                try:
                    s.sendto(pkt, (target, 0))
                except OSError:
                    pass
            s.settimeout(0.01 if todo else 0.1)
            try:
                data, (ip, _) = s.recvfrom(1500)
            except OSError:
                continue
            at = time.monotonic()
            p = data[(data[0] & 15) * 4:]
            if p[:1] == b"\x0b":                              # czas życia minął: w środku nasz pakiet
                inner = p[8:]
                p = inner[(inner[0] & 15) * 4:] if inner else b""
                final = False
            elif p[:1] == b"\0" and ip == target:
                final = True
            else:
                continue
            if len(p) < 8:
                continue
            pid, seq = struct.unpack("!HH", p[4:8])
            if pid != ident or seq not in sent:
                continue
            ttl = seq % 100
            if final:
                end = min(end, ttl)
            h = hops.setdefault(ttl, {"hop": ttl, "ip": ip, "ms": None})
            ms = round((at - sent[seq]) * 1000, 1)
            h["ms"] = ms if h["ms"] is None else min(h["ms"], ms)
    reached = any(h["ip"] == target for h in hops.values())
    last = end if reached else max(hops, default=0)
    return [hops.get(i, {"hop": i, "ip": None, "ms": None}) for i in range(1, last + 1)], reached


def mtr(ifname, out, stop_ev, target=None, rounds=60):
    """Trasa z jakością przeskoków (Internet · R, 2026-12-20): najpierw droga, potem co sekundę sonda do każdego przeskoku;
    straty i czasy na każdym. Linie {"type": "mtr", "round", "hops": [{hop, ip, sent, recv, last, avg, best, worst}]}."""
    ctx = Ctx(ifname)
    target = target or INTERNET_PING
    hops, _ = traceroute(ctx, target)
    st = [{"hop": h["hop"], "ip": h["ip"], "sent": 0, "recv": 0, "last": None, "sum": 0.0, "best": None, "worst": None} for h in hops]
    if not st:
        out({"type": "mtr_error", "text": "brak drogi do internetu"})
        return
    ident = random.getrandbits(16)
    with socket.socket(socket.AF_INET, socket.SOCK_RAW, socket.IPPROTO_ICMP) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, ifname.encode())
        for rnd in range(1, rounds + 1):
            if stop_ev.is_set():
                break
            sent = {}
            t0 = time.monotonic()
            for h in st:
                seq = (rnd * 64 + h["hop"]) & 0xFFFF
                pkt = struct.pack("!BBHHH", 8, 0, 0, ident, seq) + b"lantester"
                pkt = pkt[:2] + struct.pack("!H", _checksum(pkt)) + pkt[4:]
                s.setsockopt(socket.IPPROTO_IP, socket.IP_TTL, h["hop"])
                try:
                    s.sendto(pkt, (target, 0))
                    sent[seq] = (h, time.monotonic())
                    h["sent"] += 1
                except OSError:
                    pass
            while (left := t0 + 1.0 - time.monotonic()) > 0:
                s.settimeout(left)
                try:
                    data, (ip, _) = s.recvfrom(1500)
                except OSError:
                    break
                at = time.monotonic()
                p = data[(data[0] & 15) * 4:]
                if p[:1] == b"\x0b":
                    inner = p[8:]
                    p = inner[(inner[0] & 15) * 4:] if inner else b""
                elif p[:1] != b"\0":
                    continue
                if len(p) < 8:
                    continue
                pid, seq = struct.unpack("!HH", p[4:8])
                if pid != ident or seq not in sent:
                    continue
                h, t = sent.pop(seq)
                ms = round((at - t) * 1000, 1)
                h["recv"] += 1
                h["ip"] = h["ip"] or ip
                h["last"], h["sum"] = ms, h["sum"] + ms
                h["best"] = ms if h["best"] is None else min(h["best"], ms)
                h["worst"] = ms if h["worst"] is None else max(h["worst"], ms)
            out({"type": "mtr", "round": rnd, "target": target,
                 "hops": [{**{k: h[k] for k in ("hop", "ip", "sent", "recv", "last", "best", "worst")},
                           "avg": round(h["sum"] / h["recv"], 1) if h["recv"] else None} for h in st]})
    out({"type": "mtr_done"})


def _arp_alive(ifname, ip, wait=1.5):
    """Czy adres odpowiada na pytanie ARP z 0.0.0.0 (jak sprawdzanie wolnego adresu) – bez zajmowania adresu."""
    mac = _mac_of(ifname)
    with socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(0x0806)) as s:
        s.bind((ifname, 0))
        s.settimeout(0.2)
        want = socket.inet_aton(ip)
        end = time.monotonic() + wait
        for _ in range(2):
            s.send(_arp_probe(mac, ip))
            while time.monotonic() < end:
                try:
                    f = s.recv(128)
                except OSError:
                    break
                if len(f) >= 42 and f[20:22] == b"\x00\x02" and f[28:32] == want:
                    return f[22:28].hex(":")
    return None


def vlan_test(ifname, out, ids):
    """Test w wybranych VLAN-ach (VLAN · L, 2026-12-20): na chwilę karta wirtualna z tagiem, sonda DHCP (oferta, bez brania
    adresu) i czy brama z oferty odpowiada na ARP. Na koniec karta usunięta. Linie {"type": "vlan", "id", ...}."""
    def one(vid):
        dev = f"ltv{vid}"
        r = {"type": "vlan", "id": vid}
        try:
            run(["ip", "link", "del", dev])
            rc, msg = run(["ip", "link", "add", "link", ifname, "name", dev, "type", "vlan", "id", str(vid)])
            if rc:
                return {**r, "error": msg.strip()[:120]}
            run(["nmcli", "device", "set", dev, "managed", "no"], timeout=5)    # NetworkManager ma się nie wtrącać
            run(["ip", "link", "set", dev, "up"])
            time.sleep(0.5)
            srv, asked = dhcp_probe(dev)
            r["servers"] = [{k: x.get(k) for k in ("server", "mac", "vendor", "offer", "prefix", "gateway", "dns", "domain")} for x in srv]
            r["asked"] = asked
            gws = {g.split(",")[0].strip() for x in srv for g in [x.get("gateway") or ""] if g}
            r["gateways"] = {g: _arp_alive(dev, g) for g in sorted(gws)}
        except OSError as e:
            r["error"] = str(e)[:120]
        finally:
            run(["ip", "link", "del", dev])
        return r
    with cf.ThreadPoolExecutor(min(8, len(ids)) or 1) as ex:
        for r in ex.map(one, ids):
            out(r)
    out({"type": "vlan_done"})


def vlan_request():
    """Numery VLAN z /run/user/UID/lantester-vlan.json (pisze aplikacja); sprawdzone: 1–4094, najwyżej 16."""
    import stat
    uid = int(os.environ.get("SUDO_UID") or os.getuid())
    path = f"/run/user/{uid}/lantester-vlan.json"
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)) as f:
        st = os.fstat(f.fileno())
        if st.st_uid != uid or not stat.S_ISREG(st.st_mode) or st.st_size > 2000:
            raise ValueError("zły plik z prośbą")
        ids = json.load(f).get("ids") or []
    ids = sorted({int(x) for x in ids if 1 <= int(x) <= 4094})
    if not ids or len(ids) > 16:
        raise ValueError("od 1 do 16 numerów VLAN")
    return ids


def _trace_det(ctx):
    """Trasa z nazwami routerów i uwagą o NAT (drugi router, adres wspólny operatora)."""
    try:
        hops, reached = traceroute(ctx, INTERNET_PING)
    except OSError:
        return {}
    det = {"trace": hops, "trace_end": "cel osiągnięty" if reached else "dalej nikt nie odpowiada"}
    if ctx.dns and reached:
        with cf.ThreadPoolExecutor(max_workers=8) as ex:
            def name(h):
                if h["ip"] and not _net_kind(h["ip"]):
                    h["name"] = dns_text(ctx.dns[0], ".".join(reversed(h["ip"].split("."))) + ".in-addr.arpa",
                                         ctx.ifname, qtype=12, timeout=1)
            list(ex.map(name, hops))
    inner = []                                        # adresy niepubliczne za bramą, przed internetem
    for h in hops[1:]:
        if h["ip"]:
            if not _net_kind(h["ip"]):
                break
            inner.append(h["ip"])
    if any(_net_kind(x) == "cgnat" for x in inner):
        det["nat"] = ("operator używa adresów wspólnych (CGNAT) – z internetu zwykle nie da się połączyć "
                      "z urządzeniami w tej sieci")
    elif inner:
        det["nat"] = (f"za bramą jest jeszcze adres prywatny {inner[0]} – drugi router (podwójny NAT) "
                      "albo sieć wewnętrzna operatora")
    return det


def _df_ping(target, ifname, size, count=2):
    """Ping z zakazem dzielenia (DF) i polem danych `size` B (pakiet = size + 28). (doszedł?, MTU zgłoszone przez router)."""
    out = run(["ping", "-4", "-n", "-I", ifname, "-M", "do", "-s", str(size), "-c", str(count), "-i", "0.2", "-W", "1",
               target], timeout=count + 4)[1]
    m = re.search(r"mtu[ =:]+(\d+)", out, re.I)
    return "ttl=" in out, int(m.group(1)) if m else None


def big_packets4(ifname, target, gateway):
    """Czy pełne pakiety 1500 B przechodzą do internetu. Router z mniejszym MTU (PPPoE, VPN, LTE) powinien to zgłosić (ICMP) –
    wtedy jest dobrze. Gdy duże pakiety giną bez zgłoszenia („czarna dziura”), strony i VPN potrafią się zawieszać.
    {"big4": opis, "mtu4": największy pakiet, "_big_bad": czy źle}."""
    ok, mtu = _df_ping(target, ifname, 1472)
    if ok:
        return {"big4": "przechodzą (1500 B)", "mtu4": 1500}
    if mtu:
        ok2, _ = _df_ping(target, ifname, mtu - 28)
        return {"big4": f"do {mtu} B – router to zgłasza, jest dobrze" + ("" if ok2 else " (ale mniejsze też nie doszły)"),
                "mtu4": mtu}
    if not _df_ping(target, ifname, 500 - 28)[0]:
        return {}                                      # małe też nie dochodzą – to nie sprawa wielkości
    lo, hi = 500 - 28, 1472                            # lo dochodzi, hi nie
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if _df_ping(target, ifname, mid)[0]:
            lo = mid
        else:
            hi = mid
    where = ""
    if gateway:
        where = " · do bramy dochodzą" if _df_ping(gateway, ifname, 1472)[0] else " · giną już w sieci lokalnej"
    return {"big4": f"giną bez zgłoszenia powyżej {lo + 28} B{where} – strony i VPN mogą się zawieszać",
            "mtu4": lo + 28, "_big_bad": True}


def t_internet(ctx):
    if skip := not_checked(ctx, "L3", "Internet"):
        return skip
    with cf.ThreadPoolExecutor(max_workers=1) as ex:
        ext = ex.submit(external_ip, ctx)             # kilka małych zapytań w czasie pingów
        p = ping(INTERNET_PING, ctx.ifname)
        ext = ext.result()
    p["target"] = INTERNET_PING
    p.update(ext)
    if ctx.gateway:
        p.update(_trace_det(ctx))                     # dopiero po pingach, żeby im nie przeszkadzać
    if "avg_ms" not in p:
        where = [h["ip"] for h in p.get("trace") or [] if h["ip"]]
        if where:
            p["last_hop"] = where[-1] + (" (brama)" if where[-1] == ctx.gateway else "")
        return Result("L3", "Internet", FAIL, f"brak odpowiedzi od {INTERNET_PING}", p)
    p.update(big_packets4(ctx.ifname, INTERNET_PING, ctx.gateway))
    s = f"ping {fmt_ms(p['avg_ms'])} · jitter {fmt_ms(p['jitter_ms'])} · {p['loss_pct']:.0f}%"
    st = OK
    if p["loss_pct"] > 20:
        st = FAIL
    elif p["loss_pct"] > 0 or p["avg_ms"] > 100 or p.get("_big_bad"):
        st = WARN
    if p.get("_big_bad"):
        s += f" · duże pakiety giną (> {p['mtu4']} B)"
    elif p.get("mtu4", 1500) < 1500:
        s += f" · MTU {p['mtu4']}"
    return Result("L3", "Internet", st, s, p)


# ---------------------------------------------------------------- testy L4
def t_tcp(ctx):
    det, okc = {}, 0
    for host, port in TCP_TARGETS:
        key = f"{host}:{port}"
        try:
            ip = host
            if not re.match(r"^\d+\.\d+\.\d+\.\d+$", host):
                if not ctx.dns:
                    raise OSError("brak DNS")
                _, addrs = dns_query(ctx.dns[0], host, ctx.ifname)
                if not addrs:
                    raise OSError("nazwa nie rozwiązana")
                ip = addrs[0]
            s = bound_socket(ctx.ifname, socket.SOCK_STREAM)
            s.settimeout(3)
            t0 = time.monotonic()
            s.connect((ip, port))
            det[key] = {"ip": ip, "ms": round((time.monotonic() - t0) * 1000, 1)}
            s.close()
            okc += 1
        except Exception as e:  # noqa: BLE001
            det[key] = {"error": str(e)}
    n = len(TCP_TARGETS)
    st = OK if okc == n else (WARN if okc else FAIL)
    return Result("L4", "Porty TCP", st, f"{okc}/{n} połączeń otwartych", det)


def t_dns_tcp(ctx):
    """DNS i porty na jednym kafelku (tak samo w LAN i Wi-Fi, żeby zmieściło się IPv6)."""
    if skip := not_checked(ctx, "L4", "DNS i porty"):
        return skip
    with cf.ThreadPoolExecutor(2) as ex:
        d, t = ex.map(lambda f: f(ctx), (t_dns, t_tcp))
    st = max(d.status, t.status, key=(OK, WARN, FAIL).index)
    return Result("L4", "DNS i porty", st, f"DNS: {d.summary} · porty: {t.summary}",
                  {**d.details, **t.details, "_tcp": list(t.details)})


# ---------------------------------------------------------------- IPv6
RA_LISTEN_S = 4


def parse_ra(data, src):
    """Ogłoszenie routera IPv6 (Router Advertisement) → słownik."""
    r = {"ip": src, "lifetime": struct.unpack("!H", data[6:8])[0], "managed": bool(data[5] & 0x80),
         "prefixes": [], "dns": [], "mtu": None, "mac": None, "slaac": False}
    p = data[16:]
    while len(p) >= 8 and p[1]:
        t, o, p = p[0], p[:p[1] * 8], p[p[1] * 8:]
        if t == 1:
            r["mac"] = o[2:8].hex(":")
        elif t == 3 and len(o) >= 32:
            r["prefixes"].append(f"{socket.inet_ntop(socket.AF_INET6, o[16:32])}/{o[2]}")
            r["slaac"] |= bool(o[3] & 0x40)
        elif t == 5:
            r["mtu"] = struct.unpack("!I", o[4:8])[0]
        elif t == 25:
            r["dns"] += [socket.inet_ntop(socket.AF_INET6, o[i:i + 16]) for i in range(8, len(o) - 15, 16)]
    return r


def find_routers6(ifname):
    """Pyta, czy w sieci są routery IPv6 (zwykłe zapytanie każdego komputera), i zbiera ogłoszenia."""
    found = {}
    with socket.socket(socket.AF_INET6, socket.SOCK_RAW, socket.IPPROTO_ICMPV6) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, ifname.encode())
        s.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_MULTICAST_HOPS, 255)
        s.setsockopt(socket.IPPROTO_ICMPV6, 1, struct.pack("8I", *(~(1 << 6) & 0xFFFFFFFF if i == 4 else 0xFFFFFFFF
                                                                   for i in range(8))))      # tylko typ 134
        t0, sent = time.monotonic(), 0
        while (left := RA_LISTEN_S - (time.monotonic() - t0)) > 0:
            if sent < 3 and time.monotonic() - t0 >= sent:
                sent += 1
                try:
                    s.sendto(struct.pack("!BBHI", 133, 0, 0, 0), ("ff02::2", 0, 0, socket.if_nametoindex(ifname)))
                except OSError:
                    pass                               # adres lokalny jeszcze nie gotowy
            s.settimeout(min(left, 0.3))
            try:
                data, addr = s.recvfrom(2048)
            except OSError:
                continue
            if len(data) >= 16 and data[0] == 134:
                src = addr[0].split("%")[0]
                found[src] = parse_ra(data, src)
    return list(found.values())


def dhcp6_probe(ifname, wait=3.0):
    """Serwery DHCPv6: pytanie Solicit (jak każdy komputer), zbiera odpowiedzi Advertise. Bez Request – niczego nie bierze.
    Odpowiedzi idą na port 546; czytane z karty (AF_PACKET), więc nie przeszkadza klient DHCPv6 systemu. (2026-12-19)"""
    mac = bytes.fromhex(sysfs(f"/sys/class/net/{ifname}/address").replace(":", ""))
    xid = os.urandom(3)
    opts = (struct.pack("!HHHH", 1, 10, 3, 1) + mac                     # Client ID: DUID-LL z naszego MAC
            + struct.pack("!HHH", 8, 2, 0)                              # czas oczekiwania
            + struct.pack("!HH", 3, 12) + os.urandom(4) + bytes(8)       # IA_NA: prośba o adres
            + struct.pack("!HHHH", 6, 4, 23, 24))                       # chcemy DNS i domenę
    msg = b"\x01" + xid + opts
    found = {}
    idx = socket.if_nametoindex(ifname)
    with socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(0x86DD)) as rx, \
            socket.socket(socket.AF_INET6, socket.SOCK_DGRAM) as tx:
        rx.bind((ifname, 0))
        tx.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, ifname.encode())
        tx.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            tx.bind(("::", 546))                    # serwery odpowiadają na port nadawcy (dnsmasq) albo na 546
        except OSError:
            tx.bind(("::", 0))                      # 546 zajęty przez klienta systemu – odpowiedź i tak widać na karcie
        ports = {546, tx.getsockname()[1]}
        t0, sent, nxt = time.monotonic(), 0, 0.0
        while (left := wait - (time.monotonic() - t0)) > 0:
            if sent < 2 and time.monotonic() - t0 >= nxt:
                try:
                    tx.sendto(msg, ("ff02::1:2", 547, 0, idx))
                    sent, nxt = sent + 1, nxt + 1.0
                except OSError:
                    nxt += 0.3                                          # adres fe80 jeszcze nie gotowy – za chwilę
            rx.settimeout(min(left, 0.2))
            try:
                fr = rx.recv(2048)
            except (TimeoutError, OSError):
                continue
            if len(fr) < 66 or fr[20] != 17 or struct.unpack("!H", fr[56:58])[0] not in ports:
                continue
            p = fr[62:]
            if p[0] != 2 or p[1:4] != xid:                              # tylko Advertise na nasze pytanie
                continue
            d = {"ip": socket.inet_ntop(socket.AF_INET6, fr[22:38]), "mac": fr[6:12].hex(":"), "dns": [], "offer": None}
            i, sid = 4, ""
            while i + 4 <= len(p):
                t, n = struct.unpack("!HH", p[i:i + 4])
                v = p[i + 4:i + 4 + n]
                if t == 2:
                    sid = v.hex()
                elif t == 23:
                    d["dns"] = [socket.inet_ntop(socket.AF_INET6, v[k:k + 16]) for k in range(0, len(v) - 15, 16)]
                elif t == 3 and n >= 12:
                    j = 12
                    while j + 4 <= n:
                        tt, nn = struct.unpack("!HH", v[j:j + 4])
                        if tt == 5 and nn >= 16:
                            d["offer"] = socket.inet_ntop(socket.AF_INET6, v[j + 4:j + 20])
                        j += 4 + nn
                i += 4 + n
            found.setdefault((sid, d["mac"]), d)
    for d in found.values():
        d["vendor"] = oui_vendor(d["mac"])
    return list(found.values())


def dhcp6_text(d):
    return " · ".join(x for x in (d["ip"], d.get("vendor") or d["mac"],
                                  f"oferuje {d['offer']}" if d.get("offer") else "bez adresu (tylko DNS/ustawienia)",
                                  ("DNS " + ", ".join(d["dns"])) if d["dns"] else "") if x)


def addresses6(ifname):
    """Gotowe adresy publiczne IPv6 (bez lokalnych fe80 i prywatnych fc/fd)."""
    out = run(["ip", "-6", "-o", "addr", "show", "dev", ifname, "scope", "global"])[1]
    return [a for a in re.findall(r"inet6 (\S+)/\d+ (?!.*(?:tentative|dadfailed|deprecated))", out)
            if not a.startswith(("fc", "fd"))]


def big_packets6(ifname):
    """Czy przechodzą pełne pakiety 1500 B: (opis, czy źle). IPv6 nie dzieli ich po drodze, więc gubienie psuje strony."""
    out = run(["ping", "-6", "-n", "-I", ifname, "-M", "do", "-s", "1452", "-c", "4", "-i", "0.2", "-W", "1",
               INTERNET_PING6], timeout=5)[1]
    if "ttl=" in out:
        return "przechodzą (1500 B)", False
    m = re.search(r"mtu[ =:]+(\d+)", out, re.I)
    if m:
        return f"do {m.group(1)} B – router to zgłasza, jest dobrze", False
    return "giną bez zgłoszenia – część stron może się nie otwierać", True


def tcp6(ctx):
    """Połączenie po IPv6 z adresem z DNS – tak jak przeglądarka."""
    if not ctx.dns:
        return {"error": "brak DNS"}
    try:
        _, addrs = dns_query(ctx.dns[0], DNS_TEST_NAME, ctx.ifname, qtype=28)
        if not addrs:
            return {"error": "DNS nie podaje adresu IPv6"}
        with socket.socket(socket.AF_INET6, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, ctx.ifname.encode())
            s.settimeout(3)
            t0 = time.monotonic()
            s.connect((addrs[0], 443))
            return {"ip": addrs[0], "ms": round((time.monotonic() - t0) * 1000, 1)}
    except (OSError, ValueError, struct.error, IndexError) as e:
        return {"error": str(e)}


def t_ipv6(ctx):
    """Brak IPv6 jest w porządku. Źle, gdy sieć je ogłasza, a ono nie działa – programy próbują wtedy najpierw IPv6."""
    def res(st, summary, short, **det):
        return Result("L3", "IPv6", st, summary, {**det, "_short": short})
    if sysfs(f"/proc/sys/net/ipv6/conf/{ctx.ifname}/disable_ipv6", "0") == "1":
        return res(SKIP, "IPv6 wyłączone na testerze", "wyłączone\nna testerze")
    with cf.ThreadPoolExecutor(1) as ex:               # DHCPv6 równolegle z nasłuchem ogłoszeń routerów
        d6 = ex.submit(dhcp6_probe, ctx.ifname)
        routers = find_routers6(ctx.ifname)
        try:
            dhcp6 = d6.result()
        except OSError:
            dhcp6 = []
    active = [r for r in routers if r["lifetime"]]
    det = {"dhcp6": [dhcp6_text(d) for d in dhcp6]} if dhcp6 else {}
    if len(dhcp6) > 1:
        det["dhcp6_note"] = (f"Odpowiada {len(dhcp6)} serwerów DHCPv6 – urządzenia wezmą ustawienia od tego, który odpowie "
                             "pierwszy (jak dwa serwery DHCP w IPv4).")
    elif dhcp6 and not routers:
        det["dhcp6_note"] = "Jest serwer DHCPv6, ale żaden router nie ogłasza IPv6 – urządzenia zwykle go nie zapytają."
    if routers:
        det["v6_routers"] = "\n".join(
            f"{r['ip']} · {oui_vendor(r['mac']) if r['mac'] else 'MAC nieznany'}" + ("" if r["lifetime"] else " · nie prowadzi do internetu")
            for r in routers)
        det["v6_prefix"] = sorted({p for r in routers for p in r["prefixes"]})
        det["v6_dns"] = sorted({x for r in routers for x in r["dns"]})
        det["v6_mtu"] = next((r["mtu"] for r in routers if r["mtu"]), None)
    if active:                                         # adres powstaje chwilę po ogłoszeniu
        end = time.monotonic() + 3
        while not addresses6(ctx.ifname) and time.monotonic() < end:
            time.sleep(0.3)
    addrs = addresses6(ctx.ifname)
    if not active and not addrs:
        if routers:
            return res(OK, "tylko w sieci lokalnej, internet po IPv4", "tylko lokalnie\ninternet: IPv4", **det)
        if len(dhcp6) > 1:
            return res(WARN, f"sieć bez IPv6, ale {len(dhcp6)} serwery DHCPv6", f"bez IPv6, ale\n{len(dhcp6)} serwery\nDHCPv6!", **det)
        return res(OK, "sieć bez IPv6 (tylko IPv4)", "sieć bez IPv6\ntylko IPv4\n(to nie błąd)" + ("\njest DHCPv6" if dhcp6 else ""),
                   note="Żaden router nie ogłasza IPv6. To nie błąd: wszystko działa po IPv4.", **det)
    det["v6_addr"] = addrs
    if not addrs:
        dhcp6 = any(r["managed"] for r in active) and not any(r["slaac"] for r in active)
        return res(WARN, "router ogłasza IPv6, ale tester nie dostał adresu", "jest router,\nbrak adresu", **det,
                   note="Router każe wziąć adres z DHCPv6, ale nikt go nie przydzielił." if dhcp6 else
                        "Router ogłasza IPv6, ale nie podał publicznej puli adresów (np. operator jej nie przydzielił).")
    with cf.ThreadPoolExecutor(3) as ex:
        p, big, tcp = (ex.submit(ping, INTERNET_PING6, ctx.ifname, 10), ex.submit(big_packets6, ctx.ifname),
                       ex.submit(tcp6, ctx))
        p, (big_txt, big_bad), tcp = p.result(), big.result(), tcp.result()
    works = "avg_ms" in p
    det.update(p, target=INTERNET_PING6, v6_tcp=tcp)
    if works:
        det["v6_big"] = big_txt
    notes, short = [], []
    if not works and "ms" not in tcp:
        notes.append("Sieć ogłasza IPv6, ale internet po nim nie działa. Strony mogą otwierać się z opóźnieniem, "
                     "bo programy najpierw próbują IPv6.")
        st, summary, short = WARN, "ogłoszone, ale internet po IPv6 nie działa", ["ogłoszone, ale", "nie działa!", "strony mogą", "się zacinać"]
    else:
        st = OK
        ms = fmt_ms(p["avg_ms"]) if works else fmt_ms(tcp["ms"])
        summary, short = f"działa · {ms}", [f"działa · {ms}"]
        if works and p["loss_pct"]:
            st = WARN
            summary += f" · {p['loss_pct']:.0f}% strat"
            short.append(f"straty {p['loss_pct']:.0f}%")
        if "ms" not in tcp:
            st = WARN
            notes.append("Ping po IPv6 działa, ale połączenie ze stroną nie.")
            short.append("strona: ✗")
        if works and big_bad:
            st = WARN
            notes.append("Duże pakiety IPv6 giną po drodze: część stron może się nie otwierać do końca.")
            short.append("duże pakiety ✗")
    if len(dhcp6) > 1:
        st = WARN
        summary += f" · {len(dhcp6)} serwery DHCPv6"
        short.append(f"{len(dhcp6)} DHCPv6!")
    if len(active) > 1:
        st = WARN
        summary += f" · {len(active)} routery"
        short.append(f"{len(active)} routery!")
        notes.append("IPv6 ogłasza więcej niż jeden router – jeśli to nie jest zamierzone, któryś jest podłączony przypadkiem.")
    if len(short) < 4:
        short.append("router " + (oui_vendor(active[0]["mac"]) if active and active[0]["mac"] else "nieznany"))
    if notes:
        det["note"] = " ".join(notes)
    return res(st, summary, "\n".join(short), **det)


# ---------------------------------------------------------------- przebieg
def _n(v, dec=1):
    return f"{v:.{dec}f}".replace(".", ",")


def _ms(v):
    return _n(v, 2) if v < 1 else _n(v, 1)


def _pl(k, one, few, many):
    if k == 1:
        return one
    return few if k % 10 in (2, 3, 4) and k % 100 not in (12, 13, 14) else many


def _short_host(h):
    h = re.sub(r"^www\.", "", h)
    return h if re.match(r"\d+\.\d+\.\d+\.\d+$", h) else h.split(".")[0]


def _lease(sec):
    h = int(sec) // 3600
    return f"{h} h" if h else f"{int(sec) // 60} min"


def shorten(r):
    """Tekst na kafelek: do 5 linii po ok. 18 znaków (dłuższe GUI skraca „…”)."""
    d = r.details or {}
    if r.summary.startswith("brak adresu IPv4"):
        hn = d.get("heard_nets")
        if isinstance(hn, list) and hn:
            net, _, cnt = str(hn[0]).partition(" · ")
            return f"brak adresu IP\nznaleziono sieć\n{net}\n{cnt}\nStart: propozycja"
        if "tylko po IPv6" in str(hn):
            return "brak adresu IP\n" + str(hn).split(" tylko")[0] + "\ntylko po IPv6\nStart, potem R"
        return "brak adresu IP\nnikt nie odpowiada\nStart, potem R"
    if r.summary.startswith("brak bramy domy"):
        return "brak bramy"
    if r.status == SKIP or (r.status == FAIL and not d):
        return d.get("_short") or r.summary
    n = r.name
    L = []
    try:
        if n == "Link":
            if d.get("link") != "yes":
                return "brak linku\nsprawdź kabel\ni port switcha"
            sp = re.sub(r"\D", "", d.get("speed") or "")
            L = [f"{sp} Mb/s", f"{d.get('duplex')} duplex",
                 "autoneg. " + ("wł." if d.get("auto_negotiation") == "on" else "wył.")]
            if d.get("_port_limit"):
                L = [f"{sp} Mb/s · {d.get('duplex')}", f"port umie max {d['_port_limit']}",
                     "pary 4-5 i 7-8:", "nie sprawdzono"]
            if d.get("_lldp_more"):
                L = [f"{sp} Mb/s", f"LLDP: port {d['_lldp_more']}", "sprawdź kabel", "albo switch", "po drodze"]
            if d.get("_cable_suspect"):
                L = [f"{sp} Mb/s", "switch umie 1000", "→ sprawdź kabel", "(pary 4-5, 7-8)"]
        elif n == "Autonegocjacja":
            modes = d.get("partner_modes")
            if not modes:
                return "partner nie\nraportuje trybów"
            sp = sorted({int(re.match(r"\d+", m).group()) for m in modes if re.match(r"\d+", m)})
            if d.get("_fell_back"):
                return f"partner umie 1000\nale zszedł na {sp[-1]}\n→ patrz Link"
            if d.get("_eee_only"):
                return "łącze dobre, ale\nEEE włączone\nna testerze:\nmożliwe straty"
            half = any("Half" in m for m in modes)
            L = ["partner max", f"{sp[-1]} Mb/s", "tryby:", "/".join(map(str, sp)),
                 "half: " + ("tak" if half else "nie")]
        elif n == "Błędy karty":
            L = [f"CRC {d.get('rx_crc_errors', 0)} · ramki {d.get('rx_frame_errors', 0)}",
                 f"drop rx {d.get('rx_dropped', 0)} tx {d.get('tx_dropped', 0)}",
                 f"błędy tx {d.get('tx_errors', 0)}",
                 f"kolizje {d.get('collisions', 0)}",
                 (f"zmiany linku {d['carrier_changes']}" if "carrier_changes" in d
                  else d.get("_short_period", "od podłączenia"))]
        elif n == "Switch (LLDP)":
            top = [d[k] for k in ("_l2_short", "_dot1x_short") if d.get(k)]
            if top:
                r2 = Result(r.layer, n, r.status, r.summary, {k: v for k, v in d.items() if k not in ("_l2_short", "_dot1x_short")})
                return "\n".join((top + shorten(r2).split("\n"))[:5])
            if "system_name" not in d:
                if d.get("stp_bridge"):
                    return (f"brak LLDP\n{d.get('port_label')}\nmost STP:\n{d['stp_bridge']}")
                return "brak LLDP/CDP/EDP\nswitch niezarządz.\nalbo wyłączone"
            pl = d.get("port_label")
            if not pl:
                port = d.get("port_description") if d.get("port_id_type") == "mac" else d.get("port_id")
                pl = f"port {port or '?'}"
            elif not pl.lower().startswith("port"):
                pl = f"port {short_port(pl)}"
            if str(d.get("protocol") or "LLDP") != "LLDP":
                pl = f"{pl.removeprefix('port ')} · {str(d['protocol'])[:3]}"     # ma się zmieścić w 18 znakach
            if d.get("port_source") == "STP":
                pl += " (STP)"
            L = [d["system_name"], pl]
            if d.get("_poe_short"):
                L.append(d["_poe_short"])
            if d.get("chassis_mac"):            # nazwa bywa nieaktualna, MAC wskazuje egzemplarz
                L.append(d["chassis_mac"])
            if d.get("system_description"):
                # CDP: „cisco WS-C2960X-48FPS-L running on⏎Cisco IOS…” → sam model
                m = str(d["system_description"]).split("\n")[0].split(",")[0]
                edp = re.search(r"EDP enabled device, version (\S+)", str(d["system_description"]))
                L.append(f"wersja {edp.group(1)}" if edp else
                         re.sub(r"^cisco\s+|\s+running on$", "", m, flags=re.I))
            ips = [x.strip() for x in str(d.get("mgmt_ip") or "").split(",") if "." in x]
            if ips:
                L.append(ips[0])
            if str(d.get("pvid", "")).isdigit():
                L.append(f"VLAN portu {d['pvid']}")
        elif n == "VLAN":
            ids = d.get("tagged_vlans_seen") or []
            if not ids:
                L = ["brak tagów", "port access", f"(nasłuch {VLAN_CAPTURE_S} s)"]
            else:
                L = [f"tagi: {len(ids)}"]
                for i in range(0, min(len(ids), 12), 4):
                    L.append(", ".join(map(str, ids[i:i + 4])))
        elif n == "Serwery DHCP":
            srv = d.get("dhcp_servers") or []
            if not srv and d.get("pppoe"):
                return "brak DHCP\nłącze PPPoE\n" + str(d["pppoe"][0]).split(" · ")[0][:18] + "\n(logowanie\noperatora)"
            if not srv:
                return ("adres z DHCP jest,\nale serwer nie\nodpowiada na sondę" if r.status == WARN
                        else "brak serwera")     # WARN: adres z DHCP jest, tylko sonda bez odpowiedzi

            def who(s):
                v = (s.get("vendor") or "").split()
                return v[0][:12] if v else s["mac"]
            if len(srv) == 1:
                s = srv[0]
                L = ["1 serwer", s["server"], who(s), "oferta ." + s["offer"].split(".")[-1]]
                if s.get("lease_s"):
                    L.append("dzierżawa " + _lease(s["lease_s"]))
            elif len(srv) == 2:
                L = ["2 serwery!"]
                for s in srv:
                    L += [s["server"], " " + who(s) + (" ←my" if s.get("ours") else "")]
            else:
                L = [f"{len(srv)} {_pl(len(srv), 'serwer', 'serwery', 'serwerów')}!"] + [s["server"] for s in srv]
            if d.get("pppoe"):
                L = L[:4] + ["+ PPPoE!"]
        elif n == "Sąsiedzi (ARP)":
            hosts = d.get("hosts") or []
            nip = len({h.get("ip") for h in hosts})
            L = [f"{nip} " + _pl(nip, "urządzenie", "urządzenia", "urządzeń")]
            if d.get("duplicates"):
                L.append(f"konflikt IP: {d['duplicates']}")
            cnt = {}
            for h in hosts:
                v = (h.get("vendor") or "").replace("ten tester", "").replace("KONFLIKT IP", "").strip(" ·")
                v = v.split()[0].strip(",.") if v and not v.startswith("losowy") else (v or "nieznany")
                cnt[v] = cnt.get(v, 0) + 1
            top = sorted(cnt.items(), key=lambda x: -x[1])
            slots = 5 - len(L)
            shown = top if len(top) <= slots else top[:slots - 1]
            L += [f"{name[:13]:<13}{c:>3}" for name, c in shown]
            rest = sum(c for _, c in top[len(shown):])
            if rest:
                L.append(f"{'inne':<13}{rest:>3}")
        elif n == "Adres IP":
            L = [str(d.get("ip")), f"/{d.get('prefix')} · {'DHCP' if d.get('dhcp_server') else 'statyczny'}"]
            if d.get("gateway"):
                L.append(f"GW {d['gateway']}")
            dns = d.get("dns") or []
            if dns:
                L.append(f"DNS {dns[0]}" + (f" +{len(dns) - 1}" if len(dns) > 1 else ""))
            lease = d.get("lease_s")
            if lease and str(lease).isdigit():
                L.append("dzierżawa " + _lease(lease))
        elif n in ("Brama", "Internet"):
            if "avg_ms" not in d:
                s = f"brak odpowiedzi\n{d.get('target', '')}"
                if d.get("last_hop"):
                    s += "\ndochodzi tylko do:\n" + d["last_hop"].replace(" (", "\n(")
                return s
            L = [f"{_ms(d['avg_ms'])} ms", f"straty {d['loss_pct']:.0f}%",
                 f"jitter {_ms(d['jitter_ms'])} ms",
                 f"min/max {_ms(d['min_ms'])}/{_ms(d['max_ms'])}"]
            if n == "Internet":
                L = [f"{_ms(d['avg_ms'])} ms · {d['loss_pct']:.0f}%", f"jitter {_ms(d['jitter_ms'])} ms"]
                if d.get("_big_bad"):
                    L.insert(0, f"duże giną >{d['mtu4']}")
                elif d.get("mtu4", 1500) < 1500:
                    L.append(f"MTU {d['mtu4']}")
                L.append(d.get("ext_ip") or f"→ {d.get('target')}")
                if d.get("operator"):
                    L.append(re.sub(r"\s*\(AS\d+\)$", "", d["operator"]))
                if d.get("trace") and d["trace"][-1]["ip"] == d.get("target"):
                    k = len(d["trace"])
                    L.append(f"{k} {_pl(k, 'skok', 'skoki', 'skoków')}" + ("" if not d.get("nat") else " · CGNAT" if "CGNAT" in d["nat"] else " · 2× NAT?"))
            elif d.get("target"):
                L.append(d["target"])
        elif n == "IPv6":
            return d.get("_short") or r.summary
        elif n == "DNS i porty":
            tcp = {k: d[k] for k in d["_tcp"]}
            srv = {k: v for k, v in d.items() if isinstance(v, dict) and k not in tcp}
            ok = [v["ms"] for v in srv.values() if "ms" in v]
            L = [f"DNS {len(ok)}/{len(srv)}" + (f" · {sum(ok) / len(ok):.0f} ms" if ok else " ✗") if srv else "DNS: brak",
                 f"porty {sum('ms' in v for v in tcp.values())}/{len(tcp)}"]
            for k, v in tcp.items():
                host, _, port = k.rpartition(":")
                L.append(f"{_short_host(host)}:{port} " + (f"{v['ms']:.0f} ms" if "ms" in v else "✗"))
        elif n == "DNS":
            srv = {k: v for k, v in d.items() if isinstance(v, dict)}
            ok = [v["ms"] for v in srv.values() if "ms" in v]
            L = [f"{len(ok)}/{len(srv)} odpowiada"]
            for k, v in list(srv.items())[:4]:
                L.append(f"{k} {v['ms']:.0f} ms" if "ms" in v else f"{k} ✗")
        elif n == "Porty TCP":
            ok = sum(1 for v in d.values() if isinstance(v, dict) and "ms" in v)
            L = [f"{ok}/{len(d)} otwarte"]
            for k, v in list(d.items())[:4]:
                host, _, port = k.rpartition(":")
                lab = f"{_short_host(host)}:{port}"
                L.append(f"{lab} {v['ms']:.0f} ms" if isinstance(v, dict) and "ms" in v
                         else f"{lab} ✗")
        else:
            return r.summary
        return "\n".join(str(x) for x in L[:5])
    except Exception:  # noqa: BLE001
        return r.summary


PLAN = [("L1", "Link"), ("L1", "Autonegocjacja"), ("L1", "Błędy karty"),
        ("L2", "Switch (LLDP)"), ("L2", "VLAN"), ("L2", "Serwery DHCP"),
        ("L2", "Sąsiedzi (ARP)"), ("L3", "Adres IP"), ("L3", "Brama"), ("L3", "Internet"),
        ("L3", "IPv6"), ("L4", "DNS i porty")]


def autotest(ifname, lldp_wait, on_result=None, on_event=None):
    """Wykonuje testy. on_result(idx, Result) jest wołane, gdy test się skończy
    (idx = pozycja w PLAN). Zwraca (lista wyników w kolejności PLAN, czas)."""
    t_start = time.monotonic()
    emit = on_result or (lambda i, r: None)

    def timed(fn, *a):
        t0 = time.monotonic()
        try:
            r = fn(*a)
        except Exception as e:  # noqa: BLE001
            r = Result("?", fn.__name__, FAIL, f"wyjątek: {e}")
        r.duration_s = round(time.monotonic() - t0, 2)
        r.short = shorten(r)
        return r

    ctx = Ctx(ifname)
    partner_1000 = cable_probe(ctx, on_event or (lambda e: None))
    if partner_1000 is not None:
        ctx = Ctx(ifname)                      # adres i trasy mogły wrócić dopiero po próbie
        ctx.partner_1000 = partner_1000
    if ctx.ip and not ctx.gateway:             # adres bywa ułamek sekundy przed bramą – bez niej sieć wyglądałaby na zamkniętą
        time.sleep(1.5)
        ctx = Ctx(ifname)
        ctx.partner_1000 = partner_1000
    link = timed(t_link, ctx)
    results = [link]
    emit(0, link)
    if link.status == FAIL:
        for i, (layer, name) in enumerate(PLAN[1:], start=1):
            r = Result(layer, name, SKIP, "brak linku")
            r.short = "brak linku"
            results.append(r)
            emit(i, r)
        return results, time.monotonic() - t_start

    jobs = [(t_autoneg, ctx), (t_counters, ctx), (t_lldp, ctx, lldp_wait), (t_vlan, ctx),
            (t_dhcp_servers, ctx), (t_arp, ctx), (t_address, ctx), (t_gateway, ctx),
            (t_internet, ctx), (t_ipv6, ctx), (t_dns_tcp, ctx)]
    # Testy „głośne” (skan ARP całej podsieci, sonda DHCP) zalewają sieć ramkami
    # rozgłoszeniowymi i potrafią zgubić kilka pingów albo zawyżyć czasy. Dlatego
    # najpierw idą pomiary opóźnień, a skany dopiero po nich. Testy pasywne
    # (LLDP/STP, VLAN) słuchają przez cały czas.
    NOISY = {t_dhcp_servers, t_arp}
    LATENCY = {t_gateway, t_internet, t_ipv6, t_dns_tcp}
    slots = [None] * len(jobs)
    with cf.ThreadPoolExecutor(max_workers=len(jobs)) as ex:
        def submit(i):
            fn, *args = jobs[i]
            return ex.submit(timed, fn, *args), i
        first = [i for i, j in enumerate(jobs) if j[0] not in NOISY]
        futs = dict(submit(i) for i in first)
        lat = [f for f, i in futs.items() if jobs[i][0] in LATENCY]
        noisy_started = speed_checked = False
        i_an, i_lldp = (next(i for i, j in enumerate(jobs) if j[0] is fn) for fn in (t_autoneg, t_lldp))
        pending = set(futs)
        while pending:
            done, pending = cf.wait(pending, return_when=cf.FIRST_COMPLETED)
            for f in done:
                i = futs[f]
                slots[i] = f.result()
                emit(i + 1, slots[i])
            if not speed_checked and slots[i_an] and slots[i_lldp]:
                speed_checked = True
                if check_port_speed(link, slots[i_an], slots[i_lldp]):
                    for i, r in ((0, link), (i_an + 1, slots[i_an])):      # drugi raz ten sam kafelek – z uzupełnieniem
                        r.short = shorten(r)
                        emit(i, r)
            if not noisy_started and all(f.done() for f in lat):
                noisy_started = True
                for i, j in enumerate(jobs):
                    if j[0] in NOISY:
                        f, _ = submit(i)
                        futs[f] = i
                        pending.add(f)
    return results + slots, time.monotonic() - t_start


COLORS = {OK: "\033[32m", WARN: "\033[33m", FAIL: "\033[31m", SKIP: "\033[90m"}


def print_table(results, total_s, ifname, verbose):
    tty = sys.stdout.isatty()
    c = (lambda st: COLORS[st]) if tty else (lambda st: "")
    rst = "\033[0m" if tty else ""
    print(f"Autotest LAN · {ifname} · {time.strftime('%Y-%m-%d %H:%M')}\n")
    for r in results:
        print(f" {c(r.status)}{r.status:<10}{rst}{r.layer} · {r.name:<17} {r.summary}")
        if verbose and r.details:
            for k, v in r.details.items():
                print(f"{'':16}{k}: {v}")
    counts = {s: sum(r.status == s for r in results) for s in (OK, WARN, FAIL)}
    print(f"\n {counts[OK]} OK · {counts[WARN]} uwag · {counts[FAIL]} błędów · "
          f"czas {total_s:.1f} s".replace(".", ","))


def main():
    ap = argparse.ArgumentParser(description="Autotest LAN (L1–L4)")
    ap.add_argument("-i", "--interface", default="eth0")
    ap.add_argument("-v", "--verbose", action="store_true", help="pokaż szczegóły testów")
    ap.add_argument("--json", action="store_true", help="wynik w JSON")
    ap.add_argument("--stream", action="store_true",
                    help="wyniki na bieżąco, jedna linia JSON na test (dla interfejsu)")
    ap.add_argument("--blink", action="store_true",
                    help="mrugaj diodą portu w switchu (link wł./wył.), Enter po „stop” kończy")
    ap.add_argument("--tdr", action="store_true", help="pomiar kabla bez linku (długość, przerwy, zwarcia)")
    ap.add_argument("--discover-full", action="store_true",
                    help="sieć bez DHCP: szukanie urządzeń w całych zakresach prywatnych (linia „stop” na wejściu przerywa)")
    ap.add_argument("--discover-quick", action="store_true",
                    help="szukanie urządzeń z inną adresacją na tym kablu, także przy adresie z DHCP (linia „stop” przerywa)")
    ap.add_argument("--vlan", action="store_true", help="test w VLAN-ach z /run/user/UID/lantester-vlan.json")
    ap.add_argument("--mtr", action="store_true", help="trasa z jakością przeskoków, 60 s (linia „stop” kończy)")
    ap.add_argument("--l2-live", action="store_true",
                    help="rozgłoszenia i multicast na żywo, co sekundę (linia „stop” na wejściu kończy)")
    ap.add_argument("--lldp-wait", type=int, default=LLDP_WAIT_S,
                    help=f"ile sekund czekać na LLDP (domyślnie {LLDP_WAIT_S})")
    args = ap.parse_args()

    if os.geteuid() != 0:
        sys.exit("Uruchom przez sudo: sudo python3 lan_autotest.py")
    if not os.path.exists(f"/sys/class/net/{args.interface}"):
        sys.exit(f"Nie ma interfejsu {args.interface}")

    def out(obj):
        print(json.dumps(obj, ensure_ascii=False), flush=True)

    if args.blink:
        blink(args.interface, out)
        return
    if args.vlan:
        try:
            ids = vlan_request()
        except (OSError, ValueError) as e:
            out({"type": "vlan_error", "text": str(e)[:120]})
            return
        vlan_test(args.interface, out, ids)
        return
    if args.tdr:
        tdr(args.interface, out)
        return
    if args.discover_full or args.discover_quick or args.l2_live or args.mtr:
        stop_ev = threading.Event()

        def watch_stdin():
            for line in sys.stdin:
                if line.strip() == "stop":
                    stop_ev.set()
                    return
        threading.Thread(target=watch_stdin, daemon=True).start()
        (discover_full if args.discover_full else discover_quick if args.discover_quick else l2_live if args.l2_live
         else mtr)(args.interface, out, stop_ev)
        return

    if args.stream:
        out({"type": "plan", "interface": args.interface,
             "tests": [{"layer": l, "name": n} for l, n in PLAN]})
        _, total = autotest(args.interface, args.lldp_wait,
                            lambda i, r: out({"type": "result", "idx": i, **asdict(r)}), out)
        out({"type": "done", "duration_s": round(total, 1)})
        return

    results, total = autotest(args.interface, args.lldp_wait)
    if args.json:
        print(json.dumps({"interface": args.interface, "duration_s": round(total, 1),
                          "results": [asdict(r) for r in results]},
                         ensure_ascii=False, indent=2))
    else:
        print_table(results, total, args.interface, args.verbose)


if __name__ == "__main__":
    main()
