"""Nazwy urządzeń z listy „Sąsiedzi” (bez roota, ok. 2 s, wszystko naraz):

  - DNS odwrotny (PTR) w routerze/serwerze DNS z tej samej podsieci – zwykle zna nazwy z DHCP. Publicznym serwerom DNS
    (np. 8.8.8.8) listy adresów klienta nie wysyłamy, a i tak by ich nie znały.
  - mDNS (224.0.0.251:5353): drukarki, Apple, Android TV, kamery, Linux – pytanie o nazwę adresu, odpowiedź na nasz port.
  - NetBIOS (UDP 137): komputery z Windows i serwery plików – pytanie o listę nazw.
  - Ubiquiti (UDP 10001, to samo pytanie co aplikacja UniFi): router, rejestrator, kamery, punkty dostępowe podają
    nazwę nadaną w UniFi. Pytanie rozgłoszeniowe i do każdego adresu, odpowiedzi na stały port 10002 (reguła w zaporze).
    Przełączniki UniFi po adopcji nie odpowiadają (2026-12-15) – najbliższy zna się z LLDP.
  - UPnP/SSDP (239.255.255.250:1900): routery, telewizory, dyski sieciowe, rejestratory, część kamer – nazwa i model
    z opisu urządzenia (XML pod adresem z odpowiedzi). Odpowiedzi na stały port 10003 (reguła w zaporze).
  - WS-Discovery (239.255.255.250:3702): kamery ONVIF (nazwa i model z „scopes”), drukarki i komputery z Windows.
    Odpowiedzi na stały port 10004 (reguła w zaporze). UPnP i WS-Discovery: prośba Piotra 2026-12-19 (funkcje Nmapa).
Tester tylko pyta – niczego o sobie nie ogłasza.

  python3 nazwy.py [eth0]     nazwy urządzeń z ostatniej tablicy ARP (do prób)
"""
import ipaddress
import random
import re
import select
import socket
import struct
import subprocess
import sys
import time
import urllib.parse
import uuid

import lan_autotest as lan
import producenci
import wiek

WAIT_S = 2.0
MDNS = ("224.0.0.251", 5353)
JUNK = re.compile(r"^(\d+[-.]){3}\d+$|^ip-|^host-?\d|^dhcp|^unknown|^localhost$|^[0-9a-f]{12}$|^[0-9a-f]{16,}$|^[0-9a-f]{2}([-:][0-9a-f]{2}){5}$", re.I)


def _rev(ip):
    return ".".join(reversed(ip.split("."))) + ".in-addr.arpa"


def _qname(name):
    return b"".join(bytes([len(p)]) + p.encode() for p in name.split(".")) + b"\0"


def _name(data, pos, depth=0):
    """Nazwa DNS spod `pos` (z kompresją) → (tekst, pozycja za nazwą)."""
    labels, end = [], None
    while depth < 20:
        n = data[pos]
        if n == 0:
            pos += 1
            break
        if n & 0xC0 == 0xC0:
            if end is None:
                end = pos + 2
            pos = ((n & 0x3F) << 8) | data[pos + 1]
            depth += 1
            continue
        labels.append(data[pos + 1:pos + 1 + n].decode(errors="replace"))
        pos += 1 + n
    return ".".join(labels), (end if end is not None else pos)


def _answers(data):
    """[(nazwa pytania, typ, rdata-nazwa)] z odpowiedzi DNS/mDNS – tylko PTR."""
    qd, an = struct.unpack("!HH", data[4:8])
    pos, out = 12, []
    for _ in range(qd):
        _, pos = _name(data, pos)
        pos += 4
    for _ in range(an):
        owner, pos = _name(data, pos)
        rtype, _, _, rdlen = struct.unpack("!HHIH", data[pos:pos + 10])
        pos += 10
        if rtype == 12:
            out.append((owner.lower(), _name(data, pos)[0]))
        pos += rdlen
    return out


def clean(name):
    """„kamera-wejscie.lan.” → „kamera-wejscie”; śmieci (adresy w nazwie, MAC-i) → ''."""
    n = (name or "").strip().rstrip(".")
    n = re.sub(r"\.(local|lan|home|localdomain|home\.arpa|internal|fritz\.box|domain|router)$", "", n, flags=re.I)
    first = n.split(".")[0]
    if first.lower().startswith("xn--"):
        try:
            first = first.encode().decode("idna")      # „xn--gara-ebb” → „garaż”
        except UnicodeError:
            pass
    if not first or JUNK.search(first) or first.lower().endswith("in-addr"):
        return ""
    return first[:32]


def by_ptr(ips, servers, ifname):
    """DNS odwrotny: jedno gniazdo, wszystkie pytania naraz."""
    out = {}
    if not servers:
        return out
    s = lan.bound_socket(ifname)
    try:
        ids, qid = {}, random.randint(0, 0xFFFF)
        for ip in ips:
            for srv in servers:
                qid = (qid + 1) & 0xFFFF            # kolejne numery: losowe potrafiły się powtórzyć i nazwa szła do złego adresu
                ids[qid] = ip
                s.sendto(struct.pack("!HHHHHH", qid, 0x0100, 1, 0, 0, 0) + _qname(_rev(ip)) + struct.pack("!HH", 12, 1), (srv, 53))
        end = time.monotonic() + WAIT_S
        while time.monotonic() < end and len(out) < len(ips):
            r, _, _ = select.select([s], [], [], max(0.0, end - time.monotonic()))
            if not r:
                break
            data, _ = s.recvfrom(4096)
            try:
                ip = ids.get(struct.unpack("!H", data[:2])[0])
                if not ip or ip in out or data[3] & 0x0F or struct.unpack("!H", data[4:6])[0] < 1:
                    continue
                if _name(data, 12)[0].lower() != _rev(ip):     # odpowiedź na inne pytanie niż to o ten adres
                    continue
                for _, target in _answers(data):
                    if clean(target):
                        out[ip] = clean(target)
                        break
            except (struct.error, IndexError, UnicodeError):
                continue                                   # uszkodzona odpowiedź nie przerywa pozostałych
    except OSError:
        pass
    finally:
        s.close()
    return out


def by_avahi(ips):
    """mDNS przez systemowe Avahi (pakiet avahi-utils): pyta z portu 5353, który zapora przepuszcza.
    Avahi na testerze niczego nie ogłasza (install.sh), tylko pyta. None, gdy narzędzia nie ma."""
    import shutil
    import subprocess
    if not shutil.which("avahi-resolve-address"):
        return None
    try:
        p = subprocess.run(["avahi-resolve-address", *ips], capture_output=True, text=True, timeout=WAIT_S + 0.5)
        out_txt = p.stdout
    except subprocess.TimeoutExpired as e:
        out_txt = e.stdout.decode(errors="replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
    except OSError:
        return None
    out = {}
    for line in out_txt.splitlines():
        parts = line.split("\t")
        if len(parts) == 2 and parts[0] in ips and clean(parts[1]):
            out[parts[0]] = clean(parts[1])
    return out


def by_mdns(ips, ifname, own_ip):
    """mDNS: przez Avahi, a bez niego pytania PTR wprost (po 20 w pakiecie, odpowiedź na nasz port – zapora testera
    takich odpowiedzi nie przepuszcza, więc to tylko zapas na inne systemy)."""
    got = by_avahi(ips)
    if got is not None:
        return got
    out = {}
    s = lan.bound_socket(ifname)
    try:
        if own_ip:
            s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(own_ip))
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255)
        for i in range(0, len(ips), 20):
            part = ips[i:i + 20]
            q = b"".join(_qname(_rev(ip)) + struct.pack("!HH", 12, 0x8001) for ip in part)   # 0x8000 = odpowiedz mi wprost
            s.sendto(struct.pack("!HHHHHH", 0, 0, len(part), 0, 0, 0) + q, MDNS)
        want = {_rev(ip): ip for ip in ips}
        end = time.monotonic() + WAIT_S
        while time.monotonic() < end:
            r, _, _ = select.select([s], [], [], max(0.0, end - time.monotonic()))
            if not r:
                break
            data, (src, _) = s.recvfrom(9000)
            for owner, target in _answers(data):
                ip = want.get(owner)
                if ip and ip not in out and clean(target):
                    out[ip] = clean(target)
    except (OSError, struct.error, IndexError, UnicodeError):
        pass
    finally:
        s.close()
    return out


def by_netbios(ips, ifname):
    """NetBIOS: pytanie o listę nazw („*”) – pierwsza nazwa komputera (typ 0x00, nie grupa)."""
    out = {}
    star = b"\x20" + b"CK" + b"A" * 30 + b"\0"                       # „*” w kodowaniu NetBIOS
    s = lan.bound_socket(ifname)
    try:
        for ip in ips:
            s.sendto(struct.pack("!HHHHHH", random.randint(0, 0xFFFF), 0, 1, 0, 0, 0) + star + struct.pack("!HH", 0x21, 1), (ip, 137))
        end = time.monotonic() + WAIT_S
        while time.monotonic() < end and len(out) < len(ips):
            r, _, _ = select.select([s], [], [], max(0.0, end - time.monotonic()))
            if not r:
                break
            data, (src, _) = s.recvfrom(2048)
            pos = 12 + len(star) + 4 + 4 + 2           # pytanie powtórzone w odpowiedzi, TTL, długość
            n = data[pos]
            pos += 1
            for k in range(n):
                raw, flags = data[pos + 18 * k:pos + 18 * k + 15], struct.unpack("!H", data[pos + 18 * k + 16:pos + 18 * k + 18])[0]
                if data[pos + 18 * k + 15] == 0 and not flags & 0x8000:
                    nm = clean(raw.decode("ascii", "replace").strip())
                    if nm and src in ips:
                        out[src] = nm
                        break
    except (OSError, struct.error, IndexError):
        pass
    finally:
        s.close()
    return out


UBNT_PORT = 10002          # stały port odpowiedzi – zapora testera wpuszcza tylko „udp sport 10001 dport 10002”


def by_ubnt(ips, ifname, models=None, devs=None):
    """Wykrywanie Ubiquiti: pole 0x06 = nazwa z UniFi (z polskimi znakami), 0x0B = nazwa hosta (bez nich).
    Kamery odpowiadają tylko na pytanie rozgłoszeniowe/grupowe, router i punkty dostępowe także na zwykłe."""
    out = {}
    s = lan.bound_socket(ifname)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("", UBNT_PORT))
        for dst in ("255.255.255.255", "233.89.188.1", *ips):
            s.sendto(b"\x01\x00\x00\x00", (dst, 10001))
        end = time.monotonic() + WAIT_S
        while time.monotonic() < end:
            r, _, _ = select.select([s], [], [], max(0.0, end - time.monotonic()))
            if not r:
                break
            data, (src, _) = s.recvfrom(4096)
            if len(data) < 4 or data[0] > 2 or src not in ips:
                continue
            tlv, i = {}, 4
            while i + 3 <= len(data):
                t, ln = data[i], struct.unpack("!H", data[i + 1:i + 3])[0]
                tlv.setdefault(t, data[i + 3:i + 3 + ln])
                i += 3 + ln
            fw = tlv.get(0x03, b"").decode("utf-8", "replace").strip("\0 ")
            if devs is not None and fw and src not in {d["ip"] for d in devs}:     # wersja z datą kompilacji (2026-12-24)
                date = wiek.ubnt_date(fw)
                w = wiek.old(date) if date else None
                devs.append({"proto": "Ubiquiti", "vendor": "Ubiquiti", "ip": src, "mac": tlv[1].hex(":") if len(tlv.get(1, b"")) == 6 else "",
                             "name": "", "model": (tlv.get(0x15) or tlv.get(0x0C) or b"").decode("utf-8", "replace").strip()[:32],
                             "firmware": fw[:80], "warnings": [w] if w else [], "info": {}})
            md = (tlv.get(0x15) or tlv.get(0x0C) or b"").decode("utf-8", "replace").strip()
            if models is not None and md and (0x15 in tlv or src not in models):     # 0x15 = model urządzenia głównego (UDR)
                models[src] = md[:32]
            for t in (0x06, 0x0B):
                nm = tlv.get(t, b"").decode("utf-8", "replace").strip()
                if nm and not JUNK.search(nm) and (t == 0x06 or src not in out):
                    out[src] = nm[:32]
                    break
    except (OSError, struct.error, IndexError):
        pass
    finally:
        s.close()
    return out


SSDP_PORT, WSD_PORT = 10003, 10004      # stałe porty odpowiedzi – reguły w zaporze testera
MCAST = "239.255.255.250"


def _mcast_socket(ifname, own_ip, port):
    s = lan.bound_socket(ifname)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("", port))
    s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
    if own_ip:
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(own_ip))
    return s


def _tag(xml, name, n=120):
    m = re.search(rf"<(?:\w+:)?{name}(?:\s[^>]*)?>\s*([^<]{{1,{n}}}?)\s*</(?:\w+:)?{name}>", xml)
    return m.group(1).strip() if m else ""


def _upnp_desc(ip, url):
    """Opis urządzenia UPnP (XML) – tylko z adresu tego samego urządzenia, najwyżej 64 kB i 2 s."""
    import http.client
    u = urllib.parse.urlsplit(url)
    if u.scheme != "http" or u.hostname != ip:
        return {}
    c = http.client.HTTPConnection(ip, u.port or 80, timeout=2)
    try:
        c.request("GET", (u.path or "/") + (f"?{u.query}" if u.query else ""), headers={"User-Agent": "lantester"})
        xml = c.getresponse().read(65536).decode("utf-8", "replace")
    finally:
        c.close()
    mk, mn, no = _tag(xml, "manufacturer"), _tag(xml, "modelName"), _tag(xml, "modelNumber")
    model = " ".join(x for x in (mk.split()[0] if mk else "", mn, no if no and no not in mn else "") if x)
    return {"name": _tag(xml, "friendlyName"), "model": model, "type": _tag(xml, "deviceType")}


def by_ssdp(ips, ifname, own_ip):
    """UPnP: {ip: {"name", "model"}}."""
    locs, out = {}, {}
    s = _mcast_socket(ifname, own_ip, SSDP_PORT)
    try:
        for st in ("upnp:rootdevice", "ssdp:all"):
            s.sendto((f'M-SEARCH * HTTP/1.1\r\nHOST: {MCAST}:1900\r\nMAN: "ssdp:discover"\r\nMX: 1\r\nST: {st}\r\n\r\n').encode(),
                     (MCAST, 1900))
        end = time.monotonic() + WAIT_S
        while time.monotonic() < end:
            r, _, _ = select.select([s], [], [], max(0.0, end - time.monotonic()))
            if not r:
                break
            data, (src, _) = s.recvfrom(4096)
            m = re.search(rb"(?im)^location:\s*(\S+)", data)
            if src in ips and m:
                url = m.group(1).decode("ascii", "replace")
                if "rootdesc" in url.lower() or src not in locs:      # pierwszy adres, chyba że trafi się główny opis
                    locs[src] = url
    except OSError:
        pass
    finally:
        s.close()
    import concurrent.futures as cf
    with cf.ThreadPoolExecutor(8) as ex:
        futs = {ip: ex.submit(_upnp_desc, ip, url) for ip, url in locs.items()}
        for ip, f in futs.items():
            try:
                d = f.result()
            except (OSError, ValueError):
                d = {}
            d["name"] = clean(d.get("name", ""))
            if d.get("name") or d.get("model") or d.get("type"):
                out[ip] = d
    return out


WSD_TYPES = (("NetworkVideoTransmitter", "kamera ONVIF"), ("NetworkVideoDisplay", "rejestrator ONVIF"),
             ("PrintDevice", "drukarka"), ("ScanDevice", "skaner"), ("Computer", "komputer Windows"))


def _wsd_probe(types=""):
    return (f'<?xml version="1.0" encoding="UTF-8"?><e:Envelope xmlns:e="http://www.w3.org/2003/05/soap-envelope" '
            f'xmlns:w="http://schemas.xmlsoap.org/ws/2004/08/addressing" xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery" '
            f'xmlns:dn="http://www.onvif.org/ver10/network/wsdl"><e:Header><w:MessageID>uuid:{uuid.uuid4()}</w:MessageID>'
            f'<w:To e:mustUnderstand="true">urn:schemas-xmlsoap-org:ws:2005:04:discovery</w:To>'
            f'<w:Action e:mustUnderstand="true">http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</w:Action></e:Header>'
            f'<e:Body><d:Probe>{f"<d:Types>{types}</d:Types>" if types else ""}</d:Probe></e:Body></e:Envelope>').encode()


def by_wsd(ips, ifname, own_ip):
    """WS-Discovery: {ip: {"name", "model"}} – kamery ONVIF podają nazwę i model w „scopes”."""
    out = {}
    s = _mcast_socket(ifname, own_ip, WSD_PORT)
    try:
        for msg in (_wsd_probe("dn:NetworkVideoTransmitter"), _wsd_probe()):
            s.sendto(msg, (MCAST, 3702))
        end = time.monotonic() + WAIT_S
        while time.monotonic() < end:
            r, _, _ = select.select([s], [], [], max(0.0, end - time.monotonic()))
            if not r:
                break
            data, (src, _) = s.recvfrom(16384)
            if src not in ips:
                continue
            xml = data.decode("utf-8", "replace")
            scopes = _tag(xml, "Scopes", 4000)                 # odstęp dzieli zakresy, więc dekodować dopiero każdy z osobna
            types = _tag(xml, "Types", 1000)
            sc = {k.lower(): urllib.parse.unquote(v).strip() for k, v in re.findall(r"onvif://www\.onvif\.org/(\w+)/(\S+)", scopes)}
            kind = next((t for k, t in WSD_TYPES if k in types), "")
            name = clean(sc.get("name", "").replace("_", " "))
            model = sc.get("hardware", "")
            d = out.setdefault(src, {"name": "", "model": "", "kind": ""})
            d["kind"] = d["kind"] or kind
            d["name"] = d["name"] or name
            d["model"] = d["model"] or (f"{model} ({kind})" if model and kind else model or kind)
    except OSError:
        pass
    finally:
        s.close()
    return {ip: d for ip, d in out.items() if d["name"] or d["model"] or d["kind"]}


def by_services(ips):
    """Usługi ogłaszane przez mDNS (drukarka, Chromecast, HomeKit, Shelly…): {ip: [typy]}, do rozpoznania rodzaju urządzenia.
    avahi-browse, bo zapora wpuszcza tylko port 5353 (jak by_avahi)."""
    try:
        p = subprocess.run(["timeout", "3", "avahi-browse", "-a", "-t", "-r", "-p", "-k"], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return {}
    out, want = {}, set(ips)
    for line in p.stdout.splitlines():
        f = line.split(";")
        if len(f) > 7 and f[0] == "=" and f[2] == "IPv4" and f[7] in want:
            out.setdefault(f[7], set()).add(f[4])
    return {ip: sorted(v) for ip, v in out.items()}


def local_servers(dns, gateway, own_ip, prefix):
    """Serwery DNS z naszej podsieci + brama (routery zwykle odpowiadają na DNS). Publicznych nie pytamy."""
    try:
        net = ipaddress.ip_interface(f"{own_ip}/{prefix}").network
    except ValueError:
        return []
    out = []
    for x in list(dns or []) + [gateway]:
        try:
            if x and ipaddress.ip_address(x) in net and x not in out:
                out.append(x)
        except ValueError:
            pass
    return out


def find(hosts, ifname, own_ip, prefix, dns=None, gateway=None, models=None, devices=None, hints=None):
    """{ip: nazwa} dla urządzeń z listy; kolejność ważności: Ubiquiti (nazwa z UniFi), router (nazwa z DHCP), mDNS,
    protokoły producentów, WS-Discovery, UPnP, NetBIOS. models (słownik) dostaje {ip: model} z UPnP, WS-Discovery
    i protokołów producentów; devices (lista) – wszystkie urządzenia z protokołów producentów, także z innej adresacji;
    hints (słownik) – {ip: [usługi mDNS, typ UPnP, rodzaj z WS-Discovery]} do rozpoznania rodzaju (rodzaj.py, 2026-12-20)."""
    import concurrent.futures as cf
    ips = [h["ip"] for h in hosts if h.get("ip") and h["ip"] != own_ip]
    if not ips:
        return {}
    with cf.ThreadPoolExecutor(8) as ex:
        sv = ex.submit(by_services, ips)
        pr = ex.submit(producenci.probe, ifname)
        p = ex.submit(by_ptr, ips, local_servers(dns, gateway, own_ip, prefix), ifname)
        m = ex.submit(by_mdns, ips, ifname, own_ip)
        n = ex.submit(by_netbios, ips, ifname)
        ubm, ubd = {}, []
        u = ex.submit(by_ubnt, ips, ifname, ubm, ubd)
        sd = ex.submit(by_ssdp, ips, ifname, own_ip)
        wd = ex.submit(by_wsd, ips, ifname, own_ip)
        ssdp, wsd = sd.result(), wd.result()
        try:
            devs = pr.result()
        except OSError:
            devs = []
        vend = {d["ip"]: {"name": clean(d["name"]), "model": d["model"]} for d in devs if d["ip"] in ips}
        res = [n.result(), {ip: d["name"] for ip, d in ssdp.items() if d["name"]},
               {ip: d["name"] for ip, d in wsd.items() if d["name"]}, m.result(), p.result(),
               {ip: d["name"] for ip, d in vend.items() if d["name"]}, u.result()]
    out = {}
    for part in res:                                   # późniejsze nadpisują wcześniejsze
        out.update(part)
    if models is not None:
        for part in (ssdp, wsd, vend):                 # model z ONVIF dokładniejszy niż z UPnP, a producenta – od obu
            models.update({ip: d["model"] for ip, d in part.items() if d.get("model")})
        models.update(ubm)                             # Ubiquiti: „UVC G5 Bullet”, „UNVR” (2026-12-20)
    if devices is not None:
        devices.extend(devs + ubd)
    if hints is not None:
        for ip, v in sv.result().items():
            hints.setdefault(ip, []).extend(v)
        for ip, d in ssdp.items():
            if d.get("type"):
                hints.setdefault(ip, []).append(d["type"])
        for ip, d in wsd.items():
            if d.get("kind"):
                hints.setdefault(ip, []).append(d["kind"])
    return out


if __name__ == "__main__":
    ifn = sys.argv[1] if len(sys.argv) > 1 else "eth0"
    ctx = lan.Ctx(ifn)
    neigh = re.findall(r"^(\d+\.\d+\.\d+\.\d+) .*lladdr", lan.run(["ip", "-4", "neigh", "show", "dev", ifn])[1], re.M)
    t0 = time.monotonic()
    models = {}
    names = find([{"ip": ip} for ip in neigh], ifn, ctx.ip, ctx.prefix, ctx.dns, ctx.gateway, models)
    print(f"{len(names)} z {len(neigh)} w {time.monotonic() - t0:.1f} s, modele: {len(models)}")
    for ip in sorted(set(names) | set(models), key=lambda ip: tuple(map(int, ip.split(".")))):
        print(f"{ip:16} {names.get(ip, ''):32} {models.get(ip, '')}")
