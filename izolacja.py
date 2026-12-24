#!/usr/bin/env python3
"""Izolacja sieci gości (bez roota, na żądanie; prośba Piotra 2026-12-24): do czego dostaje się gość połączony z Wi-Fi.

Tester jest gościem (połączony z badaną siecią) i sprawdza trzy rzeczy:
  1. inne urządzenia w podsieci gości: ping i ARP każdego adresu, potem próba połączenia z typowymi portami – każda odpowiedź
     (także odmowa połączenia) znaczy, że gość dosięga urządzenia,
  2. sieć główna: adresy z ostatniego testu po kablu (brama i urządzenia), wołane przez Wi-Fi,
  3. router: czy z sieci gości otwierają się jego porty do zarządzania.
Na porty tylko połączenie, bez danych. Cisza nie dowodzi izolacji, gdy nie wiadomo, czy ktoś w ogóle jest obok – stąd uwaga
o drugim urządzeniu (telefon w tej samej sieci); jego adres można wpisać, wtedy tester pyta go dłużej i mówi o nim wprost.
  4. ogłoszenia nazw (mDNS) urządzeń spoza podsieci gości, które router przekazuje gościom (nazwy i adresy, bez dostępu).
Izolacja w punkcie dostępowym zwykle działa tylko na jednym punkcie: goście na dwóch różnych się widzą (próba 2026-12-24).

  python3 izolacja.py KARTA [ADRES…]     wynik jako JSON; adresy = urządzenia z sieci głównej
"""
import concurrent.futures as cf
import errno
import ipaddress
import json
import re
import socket
import subprocess
import sys
import time

PORTS = (80, 443, 22, 445, 554, 8080)
ADMIN = {22: "SSH", 23: "Telnet", 80: "strona WWW", 443: "strona WWW (HTTPS)", 8080: "strona WWW (8080)", 8291: "WinBox", 8443: "strona WWW (8443)"}
MIN_PREFIX = 22                     # większej podsieci nie przeglądamy w całości
OTHER_MAX = 40                      # tylu urządzeń z sieci głównej wystarczy


def _run(*cmd, timeout=10):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def net_of(ifname):
    """{"ip", "prefix", "gw", "gw_mac"} karty albo None bez adresu."""
    try:
        a = next(x for d in json.loads(_run("ip", "-j", "-4", "addr", "show", "dev", ifname) or "[]") for x in d.get("addr_info", []))
        r = json.loads(_run("ip", "-j", "-4", "route", "show", "default", "dev", ifname) or "[]")
    except (StopIteration, ValueError):
        return None
    return {"ip": a["local"], "prefix": a["prefixlen"], "gw": r[0].get("gateway") if r else None}


def ping(ifname, ip, count=1):
    """Odpowiedź na choć jeden ping; urządzenia oszczędzające prąd (czujniki, telefony) budzą się dopiero po chwili."""
    return " bytes from " in _run("env", "LC_ALL=C", "ping", "-n", f"-c{count}", "-i0.4", f"-W{count}", "-I", ifname, ip, timeout=8)


def neigh(ifname):
    """{ip: (mac, czy na pewno świeże)} z tablicy ARP jądra; stare wpisy jądro sprawdza po naszym pingu przez kilka sekund."""
    return {m[1]: (m[2].lower(), m[3] == "REACHABLE") for m in
            re.finditer(r"^(\S+) .*?lladdr (\S+) .*?(REACHABLE|DELAY|PROBE|STALE)", _run("ip", "-4", "neigh", "show", "dev", ifname), re.M)}


def port(ifname, ip, p, timeout=1.2):
    """„open”, „refused” (urządzenie żyje i odmawia) albo None – cisza lub blokada po drodze."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, ifname.encode())
            s.connect((ip, p))
            return "open"
        except OSError as e:
            return "refused" if e.errno == errno.ECONNREFUSED else None


def probe(ex, ifname, ips, ports=PORTS):
    """{ip: {"ping": bool, "open": [porty], "refused": bool}}"""
    pg = {ip: ex.submit(ping, ifname, ip, 3) for ip in ips}
    pt = {(ip, p): ex.submit(port, ifname, ip, p) for ip in ips for p in ports}
    return {ip: {"ping": pg[ip].result(), "open": [p for p in ports if pt[ip, p].result() == "open"],
                 "refused": any(pt[ip, p].result() == "refused" for p in ports)} for ip in ips}


def announced(ifname, secs=4):
    """{adres: [nazwy]} z ogłoszeń mDNS słyszanych na tej karcie (avahi-browse, bo zapora wpuszcza tylko jego port)."""
    out = {}
    for line in _run("timeout", str(secs), "avahi-browse", "-atrpk", timeout=secs + 3).splitlines():
        f = line.split(";")
        if len(f) > 7 and f[0] == "=" and f[1] == ifname and re.fullmatch(r"\d+(\.\d+){3}", f[7]):
            name = f[6].removesuffix(".local")
            if name and name not in out.setdefault(f[7], []):
                out[f[7]].append(name)
    return out


def reached(d):
    return d["ping"] or bool(d["open"]) or d["refused"]


def _pl(n, a, b, c):
    return a if n == 1 else b if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else c


def judge(net, seen, main, main_sub, gw_open, internet, swept=True, names=None, second=None):
    """Wynik z zebranych danych (osobno, żeby dało się sprawdzić bez sieci).
    seen = {ip: {"mac", "ping", "open", "refused"}} w podsieci gości bez bramy i testera; main = to samo dla sieci głównej;
    main_sub = podsieć główna („192.168.1.0/24”) albo None; gw_open = otwarte porty bramy; names = ogłoszenia {ip: [nazwy]};
    second = wpisany adres drugiego gościa."""
    warn, notes = [], []
    status = "OK"
    sub = str(ipaddress.ip_network(f"{net['ip']}/{net['prefix']}", strict=False))
    same = bool(main_sub) and ipaddress.ip_network(main_sub).overlaps(ipaddress.ip_network(sub))
    hit = sorted((ip for ip, d in seen.items() if reached(d)), key=ipaddress.ip_address)
    arp = sorted((ip for ip, d in seen.items() if not reached(d)), key=ipaddress.ip_address)
    mhit = sorted((ip for ip, d in main.items() if reached(d)), key=ipaddress.ip_address)
    inside = ipaddress.ip_network(sub)
    foreign = {ip: n for ip, n in (names or {}).items() if ipaddress.ip_address(ip) not in inside and ipaddress.ip_address(ip).is_private}
    if hit:
        status = "BŁĄD"
        warn.append(f"gość dosięga {len(hit)} {_pl(len(hit), 'urządzenia', 'urządzeń', 'urządzeń')} w swojej podsieci: brak izolacji albo niepełna. "
                    "Izolacja w punkcie dostępowym często nie obejmuje urządzeń na kablu i na innych punktach")
    if mhit:
        status = "BŁĄD"
        warn.append(f"gość dosięga {len(mhit)} {_pl(len(mhit), 'urządzenia', 'urządzeń', 'urządzeń')} z sieci głównej")
    if same:
        status = "BŁĄD" if status == "BŁĄD" else "UWAGA"
        warn.append("goście dostają adresy z tej samej podsieci co sieć główna – brak osobnej sieci (VLAN); chroni ich tylko izolacja w punkcie dostępowym")
    if gw_open:
        status = "BŁĄD" if status == "BŁĄD" else "UWAGA"
        warn.append("z sieci gości otwiera się router: " + ", ".join(f"{ADMIN[p]}" for p in gw_open) + " – to może być zarządzanie albo strona powitalna")
    if foreign:
        status = "BŁĄD" if status == "BŁĄD" else "UWAGA"
        warn.append(f"gość widzi nazwy i adresy {len(foreign)} {_pl(len(foreign), 'urządzenia', 'urządzeń', 'urządzeń')} z innej sieci: "
                    "router przekazuje ogłoszenia mDNS do sieci gości")
    if second and second not in hit:
        if second in arp:
            notes.append(f"drugi gość {second} odpowiada tylko na pytanie o adres MAC")
        else:
            notes.append(f"drugi gość {second} nie odpowiada: izolacja działa, o ile jest teraz połączony. "
                         "Powtórz, gdy będzie na innym punkcie dostępowym – izolacja często działa tylko w obrębie jednego")
    if arp:
        notes.append(f"{len(arp)} {_pl(len(arp), 'urządzenie odpowiada', 'urządzenia odpowiadają', 'urządzeń odpowiada')} tylko na pytanie o adres MAC, "
                     "a na ping i porty nie: gość wie, że są, ale się z nimi nie połączył")
    if not swept:
        status = "UWAGA" if status == "OK" else status
        notes.append("podsieć gości za duża do przejrzenia w całości")
    if not hit and not arp and swept and not second:
        notes.append("nie widać innych urządzeń w podsieci gości. To izolacja albo po prostu nikogo nie ma – dla pewności połącz z tą siecią telefon i wpisz jego adres w polu drugiego gościa")
    if not main_sub:
        notes.append("sieci głównej nie sprawdzono: najpierw zrób test LAN po kablu w sieci głównej, wtedy tester zna jej adresy")
    if internet is False:
        notes.append("internet z sieci gości nie odpowiada")
    summ = ("gość widzi inne urządzenia" if hit or mhit else "wspólna podsieć z siecią główną" if same
            else "router otwarty dla gości" if gw_open else "gość widzi nazwy urządzeń" if foreign else "nie widać innych urządzeń")
    return {"status": status, "summary": summ, "warnings": warn, "notes": notes, "subnet": sub, "main_subnet": main_sub, "same_subnet": same,
            "reached": [{"ip": ip, **seen[ip]} for ip in hit], "arp_only": [{"ip": ip, **seen[ip]} for ip in arp],
            "main_reached": [{"ip": ip, **main[ip]} for ip in mhit], "main_checked": len(main), "gw_open": gw_open, "internet": internet,
            "names": foreign, "second": second, "second_reached": second in hit if second else None}


def check(ifname, main_ips=(), main_sub=None, second=None):
    t0 = time.monotonic()
    net = net_of(ifname)
    if not net:
        return {"status": "BŁĄD", "summary": "Wi-Fi bez adresu IP", "warnings": ["tester nie jest połączony z siecią Wi-Fi albo nie dostał adresu"],
                "notes": [], "duration_s": round(time.monotonic() - t0, 1)}
    sub = ipaddress.ip_network(f"{net['ip']}/{net['prefix']}", strict=False)
    swept = net["prefix"] >= MIN_PREFIX
    skip = {net["gw"], *re.findall(r"inet (\d+\.\d+\.\d+\.\d+)", _run("ip", "-4", "-o", "addr"))}       # własne adresy (kabel) to nie sąsiedzi
    if second and (second in skip or ipaddress.ip_address(second) not in sub):
        return {"status": "BŁĄD", "summary": "zły adres drugiego gościa", "notes": [], "duration_s": round(time.monotonic() - t0, 1),
                "warnings": [f"{second} nie jest adresem innego urządzenia w podsieci gości {sub}"]}
    with cf.ThreadPoolExecutor(64) as ex:
        heard = ex.submit(announced, ifname)
        ips = [str(x) for x in sub.hosts() if str(x) not in skip] if swept else []
        alive = {ip for ip, ok in zip(ips, ex.map(lambda i: ping(ifname, i), ips)) if ok}
        near = sorted(alive | (set(neigh(ifname)) & set(ips)) | ({second} if second else set()))
        got = probe(ex, ifname, near)
        for ip in alive:
            got[ip]["ping"] = True
        macs = neigh(ifname)
        seen = {ip: {"mac": macs.get(ip, (None,))[0], **d} for ip, d in got.items() if reached(d) or macs.get(ip, (0, False))[1]}
        far = [i for i in main_ips if i not in skip and ipaddress.ip_address(i) not in sub][:OTHER_MAX]
        main = probe(ex, ifname, far)
        gw_open = [p for p, r in zip(ADMIN, ex.map(lambda p: port(ifname, net["gw"], p), ADMIN)) if r == "open"] if net["gw"] else []
        internet = port(ifname, "1.1.1.1", 443, 3) == "open"
        names = heard.result()
    r = judge(net, seen, main, main_sub, gw_open, internet, swept, names, second)
    r["duration_s"] = round(time.monotonic() - t0, 1)
    return r


if __name__ == "__main__":
    print(json.dumps(check(sys.argv[1], sys.argv[2:]), ensure_ascii=False, indent=1))
