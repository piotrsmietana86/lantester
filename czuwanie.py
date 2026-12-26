#!/usr/bin/env python3
"""Czuwanie (prośba Piotra 2026-12-20): tester zostawiony w gnieździe na godziny pilnuje sieci i zapisuje zdarzenia z godziną.

Co sekundę: ping bramy i internetu (jak dlugi_ping), stan linku, ramki do wszystkich (burza, pętla), serwery DHCP słyszane na
kablu (odpowiedzi innym klientom – bez pytania). Co 2 min skan ARP (jak w teście Sąsiedzi): nowe urządzenia, znikające i wracające,
inny MAC bramy, konflikt adresów. Co 10 min sonda DHCP (jak w teście). Nic w sieci nie zmienia.

Wymaga roota (gniazdo pakietowe, arp-scan, sonda DHCP) – reguła w install.sh. JSON Lines na wyjściu:
  {"type": "event", "t", "level": OK|UWAGA|BŁĄD|INFO, "kind", "text", "ip"?, "mac"?}
  {"type": "status", "t", "secs", "link", "gw", "net", "devices", "rate"}  co 10 s
Linia „stop” na wejściu kończy. Najwyżej 24 h.
"""
import json
import os
import select
import socket
import struct
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dlugi_ping as dp            # noqa: E402
import lan_autotest as lan         # noqa: E402

IF = "eth0"
MAX_S = 24 * 3600
SCAN_S, DHCP_S, STATUS_S = 120, 600, 10
PATIENT = 5                        # tyle pytań do urządzeń, które milczą w szybkim skanie (Wi-Fi w uśpieniu)
GONE_SCANS = 2                     # tyle skanów z rzędu bez urządzenia = zniknęło (ok. 4 min)
OUTAGE_S = 2                       # przerwa = tyle sekund z rzędu bez odpowiedzi (jak w długim pingu)
LINK_GRACE_S = 15                  # tyle po powrocie linku karta może odzyskiwać adres – brak odpowiedzi jeszcze nic nie znaczy
STORM, STORM_S = lan.STORM_WARN, 3


class Watch:
    def __init__(self, ifname, out):
        self.ifname, self.out = ifname, out
        self.stop = threading.Event()
        self.lock = threading.Lock()
        self.t0 = time.monotonic()
        self.own = bytes.fromhex(lan.sysfs(f"/sys/class/net/{ifname}/address").replace(":", ""))
        self.devices, self.missing, self.gone = {}, {}, set()      # mac → ip; mac → ile skanów brak; zgłoszone jako zniknięte
        self.gw_mac = None
        self.dhcp = set()                  # (adres, MAC) znanych serwerów
        self.rate = 0
        self.gw_rtt = self.net_rtt = None
        self.link = dp.carrier(ifname)

    def event(self, level, kind, text, **kw):
        self.out({"type": "event", "t": round(time.time()), "level": level, "kind": kind, "text": text, **kw})

    # --- ping, link, stan co 10 s
    def pinger(self):
        pg, pn = dp.Pinger(self.ifname), dp.Pinger(self.ifname)
        gw = dp.gateway(self.ifname)
        miss = {"gw": 0, "net": 0}
        down_at, grace = {}, {}            # grace: cel → do kiedy czekamy na pierwszą odpowiedź po powrocie linku
        seq, nxt, last_status = 0, time.monotonic(), 0
        while not self.stop.is_set() and time.monotonic() - self.t0 < MAX_S:
            seq += 1
            link = dp.carrier(self.ifname)
            if link != self.link:
                self.link = link
                grace = dict.fromkeys(miss, time.monotonic() + LINK_GRACE_S) if link else {}
                self.event("OK" if link else "BŁĄD", "link", "link wrócił" if link else "link zniknął (kabel, port switcha albo zasilanie)")
            if link and (not gw or seq % 30 == 0):
                gw = dp.gateway(self.ifname) or gw
            sent = {pg: pg.send(gw, seq) if gw and link else None, pn: pn.send(dp.INTERNET, seq) if link else None}
            rtt = {pg: None, pn: None}
            nxt += 1.0
            while (left := nxt - time.monotonic()) > 0:
                for s in select.select([pg.sock, pn.sock], [], [], left)[0]:
                    p = pg if s is pg.sock else pn
                    for n, at in p.receive():
                        if n == seq and sent[p] and rtt[p] is None:
                            rtt[p] = round(max(0, at - sent[p]) / 1e6, 1)
            if nxt < time.monotonic() - 5:
                nxt = time.monotonic()
            self.gw_rtt, self.net_rtt = rtt[pg], rtt[pn]
            for key, ok, name in (("gw", rtt[pg] is not None, "brama"), ("net", rtt[pn] is not None, "internet")):
                if not link or (key == "gw" and not gw):
                    miss[key] = 0
                    continue
                if key == "net" and "gw" in down_at:          # bez bramy internet też nie działa – jedna przyczyna
                    miss[key] = 0
                    continue
                if ok:
                    grace.pop(key, None)
                    if key in down_at:
                        self.event("OK", key, f"{name} odpowiada znów (przerwa {lan._n(time.monotonic() - down_at.pop(key), 0)} s)")
                    miss[key] = 0
                elif time.monotonic() < grace.get(key, 0):
                    miss[key] = 0
                else:
                    miss[key] += 1
                    if miss[key] == OUTAGE_S and key not in down_at:
                        down_at[key] = time.monotonic() - OUTAGE_S
                        self.event("BŁĄD", key, f"{name} nie odpowiada" + (f" ({gw})" if key == "gw" else " (1.1.1.1)"))
            if time.monotonic() - last_status >= STATUS_S:
                last_status = time.monotonic()
                self.out({"type": "status", "t": round(time.time()), "secs": round(time.monotonic() - self.t0), "link": link,
                          "gw": rtt[pg], "net": rtt[pn], "devices": len(self.devices), "rate": self.rate})

    # --- ramki do wszystkich i odpowiedzi DHCP słyszane na kablu
    def listener(self):
        s = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(0x0003))
        s.bind((self.ifname, 0))
        s.setsockopt(263, 1, struct.pack("IHH8s", socket.if_nametoindex(self.ifname), 2, 0, b""))
        s.settimeout(0.2)
        cnt, frames, nxt = 0, {}, time.monotonic() + 1
        storm_s = loop_s = 0
        storm = loop = False
        while not self.stop.is_set():
            try:
                f, addr = s.recvfrom(400)
                if addr[2] != socket.PACKET_OUTGOING and f[6:12] != self.own and len(f) >= 14:
                    if f[0] & 1:
                        cnt += 1
                        if f[0:6] == b"\xff" * 6:
                            h = hash(f[:200])
                            frames[h] = frames.get(h, 0) + 1
                    if f[12:14] == b"\x08\x00" and len(f) > 40 and f[23] == 17:
                        udp = 14 + (f[14] & 15) * 4
                        if f[udp:udp + 2] == b"\x00\x43" and f[udp + 2:udp + 4] == b"\x00\x44":
                            self.dhcp_heard(socket.inet_ntoa(f[26:30]), f[6:12].hex(":"))
            except (TimeoutError, socket.timeout):
                pass
            if time.monotonic() >= nxt:
                nxt = max(nxt + 1, time.monotonic() + 0.5)
                self.rate = cnt
                rep = max(frames.values(), default=0)
                cnt, frames = 0, {}
                storm_s = storm_s + 1 if self.rate >= STORM else 0
                loop_s = loop_s + 1 if rep >= 5 else 0
                if not storm and storm_s >= STORM_S:
                    storm = True
                    self.event("BŁĄD" if self.rate >= lan.STORM_FAIL else "UWAGA", "storm", f"burza rozgłoszeń: {self.rate}/s")
                elif storm and storm_s == 0:
                    storm = False
                    self.event("OK", "storm", "burza rozgłoszeń ustała")
                if not loop and loop_s >= STORM_S:
                    loop = True
                    self.event("BŁĄD", "loop", "pętla? ta sama ramka krąży w kółko")
                elif loop and loop_s == 0:
                    loop = False
                    self.event("OK", "loop", "pętla ustała")
        s.close()

    def dhcp_heard(self, ip, mac):
        with self.lock:
            if (ip, mac) in self.dhcp or not self.dhcp_ready:
                return
            self.dhcp.add((ip, mac))
        self.event("UWAGA", "dhcp", f"nowy serwer DHCP: {ip} ({lan.oui_vendor(mac) or mac})", ip=ip, mac=mac)

    dhcp_ready = False

    # --- skan ARP i sonda DHCP
    def scanner(self):
        last_dhcp = -DHCP_S
        first = True
        while not self.stop.is_set():
            if self.link:
                if time.monotonic() - last_dhcp >= DHCP_S:
                    last_dhcp = time.monotonic()
                    self.dhcp_probe(first)
                self.arp_scan(first)
                first = False
            self.stop.wait(SCAN_S)

    def dhcp_probe(self, first):
        try:
            srv, _ = lan.dhcp_probe(self.ifname)
        except OSError:
            return
        new = []
        with self.lock:
            for x in srv:
                k = (x["server"], x["mac"])
                if k not in self.dhcp:
                    self.dhcp.add(k)
                    new.append(x)
            self.dhcp_ready = True
        if first:
            self.event("INFO", "dhcp", "serwery DHCP: " + (", ".join(x["server"] for x in srv) or "brak odpowiedzi"))
        else:
            for x in new:
                self.event("UWAGA", "dhcp", f"nowy serwer DHCP: {x['server']} ({x.get('vendor') or x['mac']})", ip=x["server"], mac=x["mac"])

    def ask(self, *what):
        """Pytanie ARP; zwraca (czy się udało, wiersze [adres, MAC])."""
        rc, out = lan.run(["arp-scan", "-I", self.ifname, "-x", *what], timeout=60)
        rows = [ln.split("\t") for ln in out.splitlines() if ln[:1].isdigit() and "\t" in ln]
        return rc == 0 or bool(rows), rows

    def arp_scan(self, first):
        # pierwszy skan cierpliwy (ok. 7 s), żeby przysypiające urządzenia Wi-Fi nie wyszły potem na „nowe”
        ok, rows = self.ask(f"--retry={PATIENT}", "--localnet") if first else self.ask("--localnet")
        if not ok:
            return
        if not first:                     # kto nie zdążył odpowiedzieć, dostaje dłuższe pytanie – dopiero cisza liczy się jako brak
            heard = {r[1].lower() for r in rows if len(r) > 1}
            quiet = sorted({ip for mac, ips in self.devices.items() if mac not in heard and mac not in self.gone
                            and not int(mac[1], 16) & 2 for ip in ips})
            if quiet:
                rows += self.ask(f"--retry={PATIENT}", *quiet)[1]
        seen, by_ip = {}, {}
        for r in rows:
            if len(r) < 2:
                continue
            ip, mac = r[0], r[1].lower()
            seen.setdefault(mac, set()).add(ip)          # jedna karta bywa na dwóch adresach (komputer z kablem i Wi-Fi)
            by_ip.setdefault(ip, set()).add(mac)
        gw = dp.gateway(self.ifname)
        if first:
            self.devices = dict(seen)
            self.gw_mac = next(iter(by_ip.get(gw, ())), None)
            n = len(seen)
            word = "urządzenie" if n == 1 else "urządzenia" if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else "urządzeń"
            self.event("INFO", "start", f"na początku: {n} {word} w sieci" + (f", brama {gw}" if gw else ""))
            return
        for mac, ips in seen.items():
            ip = ", ".join(sorted(ips))
            if mac not in self.devices:
                self.event("UWAGA", "new", f"nowe urządzenie {ip} ({lan.oui_vendor(mac) or 'producent nieznany'})", ip=ip, mac=mac)
                self.devices[mac] = ips
            elif mac in self.gone:
                self.gone.discard(mac)
                self.event("OK", "back", f"wróciło {ip}", ip=ip, mac=mac)
            elif not ips & self.devices[mac]:
                self.event("INFO", "moved", f"zmiana adresu: {', '.join(sorted(self.devices[mac]))} na {ip}", ip=ip, mac=mac)
                self.devices[mac] = ips
            else:
                self.devices[mac] |= ips
            self.missing.pop(mac, None)
        for mac, ips in self.devices.items():
            ip = ", ".join(sorted(ips))
            if mac not in seen and mac not in self.gone and not int(mac[1], 16) & 2:   # losowe MAC (telefony) przychodzą i odchodzą
                self.missing[mac] = self.missing.get(mac, 0) + 1
                if self.missing[mac] >= GONE_SCANS:
                    self.gone.add(mac)
                    self.event("UWAGA", "gone", f"zniknęło {ip} ({lan.oui_vendor(mac) or 'producent nieznany'})", ip=ip, mac=mac)
        gmac = next(iter(by_ip.get(gw, ())), None)
        if gw and gmac and self.gw_mac and gmac != self.gw_mac:
            self.event("BŁĄD", "gwmac", f"brama {gw} ma inny MAC: {gmac} (był {self.gw_mac})", ip=gw, mac=gmac)
            self.gw_mac = gmac
        multi = lan.multi_homed({ip: [(m, None) for m in ms] for ip, ms in by_ip.items()})
        for ip, ms in by_ip.items():
            if len(ms) > 1 and ip not in multi:
                self.event("BŁĄD", "conflict", f"konflikt adresów: {ip} ma {len(ms)} urządzenia", ip=ip)

    def run(self):
        th = [threading.Thread(target=f, daemon=True) for f in (self.listener, self.scanner)]
        for t in th:
            t.start()
        try:
            self.pinger()
        finally:
            self.stop.set()
        self.out({"type": "done", "secs": round(time.monotonic() - self.t0)})


def main():
    if os.geteuid() != 0:
        sys.exit("Uruchom przez sudo")
    lock = threading.Lock()

    def out(obj):
        with lock:
            print(json.dumps(obj, ensure_ascii=False), flush=True)
    w = Watch(IF, out)

    def watch_stdin():
        for line in sys.stdin:
            if line.strip() == "stop":
                break
        w.stop.set()                      # koniec wejścia (aplikacja zamknięta) też kończy
    threading.Thread(target=watch_stdin, daemon=True).start()
    try:
        w.run()
    except BrokenPipeError:
        pass


if __name__ == "__main__":
    main()
