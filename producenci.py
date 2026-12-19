"""Protokoły wyszukiwania producentów – urządzenie samo mówi, czym jest (bez roota; prośba Piotra 2026-12-19).

Każdy producent ma własny „kim jesteś?”, którego używa jego program do wyszukiwania (SADP, ConfigTool…). Odpowiedzi idą
rozgłoszeniem albo multicastem, więc dochodzą także od urządzeń z inną adresacją niż tester – tak znajdują je programy
instalatorów. Wysyłamy wyłącznie pytania „kto tu jest” – nigdy polecenia zmiany adresu, hasła ani aktywacji.

  Hikvision (SADP)     239.255.255.250:37020, odpowiedź multicastem na 37020  – kamery, rejestratory, wideodomofony
  Dahua (DHIP)         239.255.255.251:37810, odpowiedź na 37810              – Dahua i ich marki (np. Imou, Lorex)
  XMeye (Xiongmai)     rozgłoszenie :34569, odpowiedź rozgłoszeniem na 34569   – tanie kamery i rejestratory „chińskie”
  Netgear (NSDP)       rozgłoszenie :63322/:63324, odpowiedzi na 63321/63323   – switche zarządzalne Netgear
  MikroTik (MNDP)      rozgłoszenie :5678, odpowiedź rozgłoszeniem na 5678      – routery i switche MikroTik

Porty odpowiedzi są stałe – reguły w zaporze testera (system/firewall.nft). Ubiquiti, UPnP, ONVIF, mDNS i NetBIOS są
w nazwy.py. Bez pewnego opisu (nie dopisane): TP-Link Easy Smart (szyfrowane), Hanwha, Synology i QNAP (te ostatnie
i tak odpowiadają na UPnP/mDNS).

  python3 producenci.py [karta]     wynik jako JSON
"""
import json
import re
import select
import socket
import struct
import sys
import time
import uuid

WAIT_S = 2.5
OLD_YEARS = 3                       # oprogramowanie starsze = uwaga „sprawdź aktualizację”


def _sock(ifname, port, group=None):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, ifname.encode())
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
    s.bind(("", port))
    if group:
        idx = socket.if_nametoindex(ifname)
        s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, socket.inet_aton(group) + bytes(4) + struct.pack("=i", idx))
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton("0.0.0.0") * 2 + struct.pack("=i", idx))
    return s


def _tag(xml, name):
    m = re.search(rf"<{name}>([^<]{{0,200}})</{name}>", xml)
    return m.group(1).strip() if m else ""


def _mac(v):
    h = re.sub(r"[^0-9a-fA-F]", "", v or "")
    return ":".join(h[i:i + 2] for i in range(0, 12, 2)).lower() if len(h) == 12 else ""


def _old(date):
    """Uwaga o starym oprogramowaniu; data (RRRR, MM, DD). Bez ustawionego zegara (data w przyszłości) nic nie mówimy."""
    try:
        t = time.mktime((*date, 0, 0, 0, 0, 0, -1))
    except (OverflowError, ValueError):
        return None
    age = (time.time() - t) / (365.25 * 86400)
    if 0 < age < 40 and age > OLD_YEARS:
        n = int(age)
        word = "lata" if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else "lat"
        return f"oprogramowanie z {date[0]} r. (ponad {n} {word}) – sprawdź aktualizację u producenta"
    return None


# ---------------------------------------------------------------- Hikvision SADP
def hik_probe():
    return (f'<?xml version="1.0" encoding="utf-8"?><Probe><Uuid>{str(uuid.uuid4()).upper()}</Uuid>'
            f'<Types>inquiry</Types></Probe>').encode()


def hik_parse(data):
    x = data.decode("utf-8", "replace")
    if "<IPv4Address>" not in x or "<DeviceDescription>" not in x:     # nasze pytanie nie ma tych pól
        return None
    sw = _tag(x, "SoftwareVersion")
    d = {"proto": "Hikvision SADP", "vendor": "Hikvision", "ip": _tag(x, "IPv4Address"), "mac": _mac(_tag(x, "MAC")),
         "name": "", "model": _tag(x, "DeviceDescription"), "firmware": sw, "warnings": [],
         "info": {"Numer seryjny": _tag(x, "DeviceSN"), "Adres": ("z DHCP" if _tag(x, "DHCP") == "true" else "stały")
                  + f" · maska {_tag(x, 'IPv4SubnetMask')} · "
                  + (f"brama {_tag(x, 'IPv4Gateway')}" if _tag(x, "IPv4Gateway") not in ("", "0.0.0.0") else "bez bramy"),
                  "Porty": f"WWW {_tag(x, 'HttpPort')}, SDK {_tag(x, 'CommandPort')}",
                  "Kanały": _tag(x, "DigitalChannelNum") if _tag(x, "DigitalChannelNum") not in ("", "0", "1") else ""}}
    act = _tag(x, "Activated")
    if act == "false":
        d["warnings"].append("urządzenie nieaktywowane – nie ma hasła; pierwszy, kto się połączy, ustawi hasło administratora")
    d["info"]["Aktywacja"] = {"true": "aktywowane (hasło ustawione)", "false": "NIEAKTYWOWANE"}.get(act, "")
    boot = _tag(x, "BootTime")
    if boot.startswith("1970"):
        d["warnings"].append("zegar urządzenia nieustawiony (rok 1970) – nagrania z błędną datą, certyfikat HTTPS od razu wygasły; "
                             "ustaw serwer czasu NTP")
    m = re.search(r"build\s*(\d{2})(\d{2})(\d{2})", sw)
    if m:
        w = _old((2000 + int(m.group(1)), int(m.group(2)), int(m.group(3))))
        if w:
            d["warnings"].append(w)
    return d


# ---------------------------------------------------------------- Dahua DHIP
DAHUA_JSON = json.dumps({"method": "DHDiscover.search", "params": {"mac": "", "uni": 1}}).encode() + b"\n"


def dahua_probes():
    n = len(DAHUA_JSON)
    tail = b"DHIP" + bytes(8) + struct.pack("<IIII", n, 0, n, 0)
    # długość nagłówka (32) zapisywana różnie w opisach protokołu – wysyłamy oba warianty, urządzenie zignoruje zły
    return [b"\x20\x00\x00\x00" + tail + DAHUA_JSON, b"\x00\x00\x00\x20" + tail + DAHUA_JSON]


def dahua_parse(data):
    k = data.find(b"{")
    if b"DHIP" not in data[:8] or k < 0:
        return None
    try:
        j = json.loads(data[k:].decode("utf-8", "replace").strip().rstrip("\0"))
    except ValueError:
        return None
    if j.get("method") == "DHDiscover.search":          # własne pytanie (albo pytanie innego programu) – nie odpowiedź
        return None
    p = (j.get("params") or {}).get("deviceInfo") or j.get("params") or {}
    v4 = p.get("IPv4Address") or {}
    ip = v4.get("IPAddress") or p.get("IPAddress") or ""
    if not ip:
        return None
    ver = str(p.get("Version") or "")
    d = {"proto": "Dahua DHIP", "vendor": str(p.get("Vendor") or "Dahua"), "ip": ip, "mac": _mac(p.get("mac") or p.get("MAC") or j.get("mac") or ""),
         "name": str(p.get("MachineName") or p.get("DeviceName") or ""), "model": str(p.get("DeviceType") or p.get("DeviceClass") or ""),
         "firmware": ver, "warnings": [],
         "info": {"Numer seryjny": str(p.get("SerialNo") or ""),
                  "Adres": ("z DHCP" if v4.get("DhcpEnable") else "stały") + (f" · maska {v4['SubnetMask']}" if v4.get("SubnetMask") else "")
                  + (f" · brama {v4['DefaultGateway']}" if v4.get("DefaultGateway") else ""),
                  "Porty": f"WWW {p.get('HttpPort', '')}, TCP {p.get('Port', '')}".strip(", ")}}
    m = re.search(r"Build:\s*(\d{4})-(\d{2})-(\d{2})", ver) or re.search(r"\.(\d{2})(\d{2})(\d{2})$", ver)
    if m:
        y = int(m.group(1))
        w = _old((y if y > 1000 else 2000 + y, int(m.group(2)), int(m.group(3))))
        if w:
            d["warnings"].append(w)
    # stan inicjalizacji (hasło) Dahua podaje w polach, których znaczenia nie da się sprawdzić bez urządzenia – bez uwagi,
    # żeby nie było fałszywego alarmu (jak SMB 1 na dysku Ugreen, 2026-12-19)
    return d


# ---------------------------------------------------------------- XMeye / Xiongmai
XM_PROBE = struct.pack("<BB2xIIBBHI", 0xFF, 0, 0, 0, 0, 0, 1530, 0)


def xm_parse(data):
    if len(data) < 21 or data[0] != 0xFF or struct.unpack("<H", data[14:16])[0] != 1531:
        return None
    try:
        j = json.loads(data[20:].decode("utf-8", "replace").strip().rstrip("\0"))
    except ValueError:
        return None
    n = j.get("NetWork.NetCommon") or {}
    try:
        ip = socket.inet_ntoa(struct.pack("<I", int(n.get("HostIP", ""), 16)))
    except (ValueError, TypeError, struct.error):
        return None
    d = {"proto": "XMeye", "vendor": "Xiongmai (XMeye)", "ip": ip, "mac": _mac(n.get("MAC")), "name": str(n.get("HostName") or "") if n.get("HostName") != "LocalHost" else "",
         "model": str(n.get("DeviceType") or n.get("ChannelNum") and f"rejestrator {n.get('ChannelNum')} kan." or ""),
         "firmware": str(n.get("Version") or ""), "warnings": [
             "urządzenie XMeye (Xiongmai): znane z poważnych luk i haseł domyślnych – nie wystawiać do internetu, zmienić hasło"],
         "info": {"Numer seryjny": str(n.get("SN") or ""), "Porty": f"WWW {n.get('HttpPort', '')}, TCP {n.get('TCPPort', '')}"}}
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", str(n.get("BuildDate") or ""))
    if m:
        w = _old((int(m.group(1)), int(m.group(2)), int(m.group(3))))
        if w:
            d["warnings"].append(w)
    return d


# ---------------------------------------------------------------- Netgear NSDP
def nsdp_probe(mac, seq):
    hdr = struct.pack(">BBHI6s6sHH4sI", 1, 1, 0, 0, mac, bytes(6), 0, seq, b"NSDP", 0)
    return hdr + b"".join(struct.pack(">HH", t, 0) for t in (1, 3, 4, 6, 0x0d, 0x0b)) + b"\xff\xff\x00\x00"


def nsdp_parse(data):
    if len(data) < 36 or data[24:28] != b"NSDP" or data[1] != 2:
        return None
    tl, i = {}, 32
    while i + 4 <= len(data):
        t, n = struct.unpack(">HH", data[i:i + 4])
        if t == 0xFFFF:
            break
        tl[t] = data[i + 4:i + 4 + n]
        i += 4 + n
    if 6 not in tl or len(tl[6]) != 4:
        return None
    txt = lambda t: tl.get(t, b"").decode("utf-8", "replace").strip("\0 ")   # noqa: E731
    return {"proto": "Netgear NSDP", "vendor": "Netgear", "ip": socket.inet_ntoa(tl[6]),
            "mac": tl[4].hex(":") if len(tl.get(4, b"")) == 6 else data[14:20].hex(":"),
            "name": txt(3), "model": txt(1), "firmware": txt(0x0d), "warnings": [],
            "info": {"Adres": {b"\x01": "z DHCP", b"\x00": "stały"}.get(tl.get(0x0b, b""), "")}}


# ---------------------------------------------------------------- MikroTik MNDP
def mndp_parse(data):
    if len(data) <= 8:
        return None                                      # nasze puste pytanie
    names = {1: "mac", 5: "name", 7: "version", 8: "platform", 12: "board", 17: "ip"}
    d, p = {}, data[4:]
    while len(p) >= 4:
        t, n = struct.unpack(">HH", p[:4])
        v, p = p[4:4 + n], p[4 + n:]
        if len(v) == n and t in names:
            d[names[t]] = v.hex(":") if t == 1 else socket.inet_ntoa(v) if t == 17 and n == 4 else v.decode("utf-8", "replace")
    if not d.get("ip") or not d.get("mac"):
        return None
    return {"proto": "MikroTik MNDP", "vendor": "MikroTik", "ip": d["ip"], "mac": d["mac"], "name": d.get("name", ""),
            "model": d.get("board", ""), "firmware": f"RouterOS {d.get('version', '').split(' ')[0]}".strip(), "warnings": [],
            "info": {}}


# ---------------------------------------------------------------- całość
def probe(ifname, wait=WAIT_S):
    """Lista urządzeń, które przedstawiły się protokołem producenta (także z innej adresacji)."""
    mac = bytes.fromhex(open(f"/sys/class/net/{ifname}/address").read().strip().replace(":", ""))
    plan = [  # (port, grupa, [(pakiet, adres)], parser)
        (37020, "239.255.255.250", [(hik_probe(), ("239.255.255.250", 37020))], hik_parse),
        (37810, "239.255.255.251", [(p, ("239.255.255.251", 37810)) for p in dahua_probes()], dahua_parse),
        (34569, None, [(XM_PROBE, ("255.255.255.255", 34569))], xm_parse),
        (63321, None, [(nsdp_probe(mac, 1), ("255.255.255.255", 63322))], nsdp_parse),
        (63323, None, [(nsdp_probe(mac, 2), ("255.255.255.255", 63324))], nsdp_parse),
        (5678, None, [(bytes(4), ("255.255.255.255", 5678))], mndp_parse),
    ]
    socks = {}
    try:
        for port, group, sends, parse in plan:
            try:
                s = _sock(ifname, port, group)
            except OSError:
                continue
            socks[s] = parse
            for pkt, dst in sends:
                try:
                    s.sendto(pkt, dst)
                except OSError:
                    pass
        found, end = {}, time.monotonic() + wait
        while socks and (left := end - time.monotonic()) > 0:
            r, _, _ = select.select(list(socks), [], [], left)
            for s in r:
                try:
                    data, _ = s.recvfrom(16384)
                    d = socks[s](data)
                except (OSError, ValueError, KeyError, TypeError, struct.error, UnicodeError):
                    continue
                if d and re.fullmatch(r"\d+\.\d+\.\d+\.\d+", d["ip"]) and d["ip"] != "0.0.0.0":
                    d["info"] = {k: v for k, v in d["info"].items() if v and v.strip(" ·,")}
                    found.setdefault((d["proto"], d["mac"] or d["ip"]), d)
    finally:
        for s in socks:
            s.close()
    return sorted(found.values(), key=lambda d: tuple(int(x) for x in d["ip"].split(".")))


def describe(d):
    """Wiersze szczegółów: etykieta → tekst."""
    out = {"Rozpoznane przez": d["proto"]}
    if d.get("model"):
        out["Model"] = d["model"]
    if d.get("firmware"):
        out["Oprogramowanie"] = d["firmware"]
    out.update(d.get("info") or {})
    return out


if __name__ == "__main__":
    print(json.dumps(probe(sys.argv[1] if len(sys.argv) > 1 else "eth0"), ensure_ascii=False, indent=1))
