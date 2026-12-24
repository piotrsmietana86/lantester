"""Usługi urządzenia i porty wychodzące (bez roota, na żądanie – prośba Piotra 2026-12-19, funkcje Nmapa).

  scan(ip)   – jakie usługi ma urządzenie: kilkadziesiąt portów typowych dla instalatora (WWW, kamery, rejestratory,
               automatyka budynku, drukarki, zdalny dostęp), do tego to, co usługa sama mówi o sobie: tytuł strony,
               nazwa serwera, certyfikat, baner SSH/FTP, serwer RTSP, identyfikacja Modbus, SNMP z hasłem „public”,
               nazwa BACnet. Z tego proste uwagi bezpieczeństwa (Telnet, SMB 1, wygasły certyfikat, panel bez
               szyfrowania, SNMP „public”…). Tylko czytanie – żadnych haseł, żadnych zmian w urządzeniu.
               Na porty drukarek (9100, 515, 631) nic nie wysyłamy – samo połączenie, żeby niczego nie wydrukować.
  egress()   – które porty wychodzące do internetu przepuszcza zapora klienta: połączenie z prawdziwą usługą na danym
               porcie (poczta Microsoft/Google, GitHub, MQTT, SIP…), reszta przez portquiz.net; czas NTP z pool.ntp.org.

  python3 uslugi.py ADRES        wynik skanu jako JSON
  python3 uslugi.py --porty      porty wychodzące jako JSON
"""
import concurrent.futures as cf
import email.utils
import json
import os
import re
import socket
import ssl
import struct
import subprocess
import sys
import time

import czas
import wiek

CONNECT_S = 1.2
# (port, nazwa, sonda); sonda None = tylko sprawdzenie, czy port przyjmuje połączenie
PORTS = [
    (21, "FTP", "banner"), (22, "SSH", "ssh"), (23, "Telnet", "telnet"), (25, "poczta SMTP", "banner"),
    (53, "DNS", None), (80, "WWW", "http"), (81, "WWW", "http"), (102, "Siemens S7 (PLC)", None),
    (135, "Windows RPC", None), (139, "NetBIOS (udziały Windows)", None), (443, "WWW szyfrowane", "https"),
    (445, "SMB (udziały Windows)", "smb"), (502, "Modbus TCP", "modbus"), (515, "drukarka LPD", None),
    (554, "RTSP (obraz z kamery)", "rtsp"), (631, "drukarka IPP", None), (1883, "MQTT", None),
    (1911, "Niagara Fox (BMS)", None), (3389, "pulpit zdalny Windows (RDP)", None), (4911, "Niagara Fox TLS", None),
    (5000, "WWW / UPnP", "http"), (5001, "WWW szyfrowane", "https"), (5900, "VNC (zdalny pulpit)", "banner"),
    (7547, "TR-069 (zarządzanie przez operatora)", None), (8000, "WWW / Hikvision SDK", "http"),
    (8008, "WWW", "http"), (8080, "WWW", "http"), (8081, "WWW", "http"), (8443, "WWW szyfrowane", "https"),
    (8554, "RTSP (obraz z kamery)", "rtsp"), (8883, "MQTT szyfrowany", None), (8888, "WWW", "http"),
    (9000, "WWW / usługa", "http"), (9100, "drukarka RAW", None), (10000, "Webmin / usługa", None),
    (20000, "DNP3 (automatyka)", None), (34567, "rejestrator XMeye", None), (37777, "Dahua (rejestrator/kamera)", None),
    (44818, "EtherNet/IP (PLC)", None),
]
AUTOMATION = {102, 502, 1911, 4911, 20000, 44818}


def _connect(ip, port, timeout=CONNECT_S):
    try:
        return socket.create_connection((ip, port), timeout=timeout)
    except OSError:
        return None


def _printable(b, n=120):
    t = b.decode("utf-8", "replace")
    t = re.sub(r"[^\x20-\x7e -￿]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()[:n]


def _recv(s, n=4096, wait=1.5):
    s.settimeout(wait)
    out, end = b"", time.monotonic() + wait
    try:
        while len(out) < n and time.monotonic() < end:
            c = s.recv(n - len(out))
            if not c:
                break
            out += c
            if b"\n" in out and n <= 512:
                break
    except OSError:
        pass
    return out


def probe_banner(ip, port):
    s = _connect(ip, port)
    if not s:
        return {}
    with s:
        b = _recv(s, 256)
    return {"info": _printable(b)} if b else {}


def probe_telnet(ip, port):
    s = _connect(ip, port)
    if not s:
        return {}
    with s:
        b = _recv(s, 512, 2.0)
    b = re.sub(rb"\xff[\xfb-\xfe].|\xff\xfa.*?\xff\xf0|\xff.", b"", b, flags=re.S)     # negocjacja Telnetu
    return {"info": _printable(b) or "odpowiada"}


def _http_get(ip, port, tls, path="/", depth=0):
    """Stan, serwer, tytuł strony, realm, czy jest pole hasła; jedno przekierowanie w obrębie urządzenia."""
    raw = _connect(ip, port, 2)
    if not raw:
        return {}
    try:
        if tls:
            ctx = ssl.create_default_context()
            ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
            ctx.set_ciphers("DEFAULT:@SECLEVEL=0")                      # stare kamery mają słabe szyfry
            ctx.minimum_version = ssl.TLSVersion.MINIMUM_SUPPORTED
            raw = ctx.wrap_socket(raw, server_hostname=None)
        raw.sendall(f"GET {path} HTTP/1.0\r\nHost: {ip}\r\nUser-Agent: lantester\r\nAccept: */*\r\nConnection: close\r\n\r\n".encode())
        data = _recv(raw, 65536, 3.0)
    except (OSError, ssl.SSLError):
        return {}
    finally:
        raw.close()
    head, _, body = data.partition(b"\r\n\r\n")
    hs = head.decode("latin-1", "replace")
    m = re.match(r"HTTP/\d\.\d (\d{3})", hs)
    if not m:
        return {"info": "usługa nie-WWW"} if data else {}
    st = int(m.group(1))
    hdr = {k.lower(): v.strip() for k, v in re.findall(r"(?m)^([\w-]+):(.*)$", hs)}
    loc = hdr.get("location", "")
    if 300 <= st < 400 and loc and depth < 2:
        lm = re.match(r"(?:(https?)://([^/:]+)(?::(\d+))?)?(/\S*)?$", loc)
        if lm and (not lm.group(2) or lm.group(2) == ip):
            sch = lm.group(1)
            ntls = tls if not sch else sch == "https"
            nport = int(lm.group(3)) if lm.group(3) else (port if not sch else 443 if ntls else 80)
            path = lm.group(4) or "/"
            r = _http_get(ip, nport, ntls, path, depth + 1)
            if r:
                if not r.get("redirect"):              # przy kilku przekierowaniach pokazujemy ostatnie
                    r["redirect"] = f"{'https' if ntls else 'http'}://{ip}:{nport}{path}"[:80]
                return r
    text = body.decode("utf-8", "replace")
    t = re.search(r"<title[^>]*>(.*?)</title>", text, re.I | re.S)
    realm = re.search(r'realm="([^"]+)"', hdr.get("www-authenticate", ""))
    clock = {}
    try:                                               # nagłówek Date = zegar urządzenia (co do sekundy)
        clock = {"clock_off": round(email.utils.parsedate_to_datetime(hdr["date"]).timestamp() - time.time())}
    except (KeyError, ValueError, TypeError, OverflowError):
        pass
    return {**clock, "status": st, "server": hdr.get("server", "")[:60], "title": _printable(t.group(1).encode(), 70) if t else "",
            "realm": realm.group(1)[:60] if realm else "",
            "login": st == 401 or bool(re.search(r'type\s*=\s*["\']?password', text, re.I))}


def _http_info(r):
    parts = [f"„{r['title']}”" if r.get("title") else "", r.get("server", ""), f"logowanie: {r['realm']}" if r.get("realm") else "",
             "panel logowania" if r.get("login") and not r.get("realm") else "", f"→ {r['redirect']}" if r.get("redirect") else "",
             f"kod {r['status']}" if r.get("status") and r["status"] >= 400 and r["status"] != 401 else ""]
    return " · ".join(p for p in parts if p) or "strona WWW"


def probe_http(ip, port):
    r = _http_get(ip, port, False)
    if r and "status" in r:
        r["info"] = _http_info(r)
    return r


def _cert(ip, port):
    """Certyfikat: dla kogo, kto wystawił, do kiedy ważny (openssl, bo moduł ssl bez weryfikacji go nie rozbiera)."""
    raw = _connect(ip, port, 2)
    if not raw:
        return {}
    try:
        ctx = ssl.create_default_context()
        ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
        ctx.set_ciphers("DEFAULT:@SECLEVEL=0")
        ctx.minimum_version = ssl.TLSVersion.MINIMUM_SUPPORTED
        with ctx.wrap_socket(raw, server_hostname=None) as s:
            der, ver = s.getpeercert(binary_form=True), s.version()
    except (OSError, ssl.SSLError):
        return {}
    try:
        out = subprocess.run(["openssl", "x509", "-inform", "DER", "-noout", "-subject", "-issuer", "-enddate",
                              "-nameopt", "oneline,-esc_msb"], input=der, capture_output=True, timeout=5).stdout.decode("utf-8", "replace")
    except (OSError, subprocess.SubprocessError):
        return {"tls": ver}
    subj = re.search(r"subject=.*?CN\s*=\s*([^,\n]+)", out)
    iss = re.search(r"issuer=.*?(?:CN|O)\s*=\s*([^,\n]+)", out)
    end = re.search(r"notAfter=(.+)", out)
    c = {"tls": ver, "cn": subj.group(1).strip() if subj else "", "issuer": iss.group(1).strip() if iss else "",
         "self_signed": bool(re.search(r"subject=(.*)\n", out) and re.search(r"issuer=(.*)\n", out)
                             and re.search(r"subject=(.*)\n", out).group(1) == re.search(r"issuer=(.*)\n", out).group(1))}
    if end:
        try:
            t = time.mktime(time.strptime(end.group(1).strip().replace(" GMT", ""), "%b %d %H:%M:%S %Y"))
            c["expires"], c["expired"] = time.strftime("%d.%m.%Y", time.localtime(t)), t < time.time()
        except ValueError:
            pass
    return c


def probe_https(ip, port):
    r = _http_get(ip, port, True)
    c = _cert(ip, port)
    if not r and not c:
        return {}
    r = r or {}
    r["cert"] = c
    parts = [_http_info(r) if "status" in r else "", c.get("tls", "")]
    if c.get("expires"):
        parts.append(("certyfikat WYGASŁ " if c.get("expired") else "certyfikat do ") + c["expires"])
    if c.get("self_signed"):
        parts.append("certyfikat własny urządzenia")
    r["info"] = " · ".join(p for p in parts if p)
    return r


def probe_rtsp(ip, port):
    s = _connect(ip, port)
    if not s:
        return {}
    with s:
        try:
            s.sendall(f"OPTIONS rtsp://{ip}:{port}/ RTSP/1.0\r\nCSeq: 1\r\nUser-Agent: lantester\r\n\r\n".encode())
        except OSError:
            return {}
        b = _recv(s, 2048, 2.0).decode("latin-1", "replace")
    srv = re.search(r"(?im)^server:\s*(.+)$", b)
    return {"info": (srv.group(1).strip()[:60] if srv else "odpowiada") if b.startswith("RTSP/") else "usługa nie-RTSP"}


def probe_ssh(ip, port):
    """Baner i sposoby logowania (2026-12-20): klient ssh pyta tylko „jak mogę się zalogować” (metoda none, użytkownik
    „lantester”), serwer odpowiada listą – nic nie jest próbowane. Urządzenie zapisze to u siebie jako nieudane logowanie."""
    d = probe_banner(ip, port)
    try:
        p = subprocess.run(["timeout", "6", "ssh", "-N", "-o", "BatchMode=yes", "-o", "PreferredAuthentications=none",
                            "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null", "-o", "ConnectTimeout=4",
                            "-o", "LogLevel=ERROR", "-p", str(port), f"lantester@{ip}"],
                           capture_output=True, text=True, timeout=8, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return d
    m = re.search(r"Permission denied \(([^)]*)\)", p.stderr)
    if m:
        d["auth"] = [x for x in m.group(1).split(",") if x]
    elif p.returncode == 124:                 # wpuszczony bez żadnego hasła – połączenie wisiało do końca czasu
        d["auth"] = ["none"]
    if d.get("auth"):
        names = {"publickey": "klucz", "password": "hasło", "keyboard-interactive": "hasło", "none": "BEZ HASŁA"}
        d["info"] = " · ".join(x for x in (d.get("info"), "logowanie: " + ", ".join(dict.fromkeys(names.get(a, a) for a in d["auth"]))) if x)
    return d


def smb_shares(ip):
    """Udziały widoczne i otwarte bez hasła (smbclient, gość/anonim). Tylko lista i odczyt spisu – nic nie zapisujemy,
    nazw plików nie zapamiętujemy. {"listed": [...], "open": [...]} albo None, gdy lista wymaga logowania."""
    def smb(*args):
        try:
            return subprocess.run(["smbclient", "-N", "-t", "4", *args], capture_output=True, text=True, timeout=10,
                                  stdin=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            return None
    p = smb("-g", "-L", f"//{ip}")
    if not p or p.returncode != 0:
        return None
    disks = [ln.split("|")[1] for ln in p.stdout.splitlines() if ln.startswith("Disk|") and len(ln.split("|")) > 1]
    listed = [x for x in disks if not x.endswith("$")]
    opened = []
    for name in listed[:10]:
        q = smb(f"//{ip}/{name}", "-c", "ls")
        if q and q.returncode == 0:
            opened.append(name)
    return {"listed": listed, "open": opened}


def probe_smb(ip, port):
    """Czy urządzenie zgadza się na SMB w wersji 1 (przestarzałe, podatne): samo powitanie, bez logowania."""
    dialects = b"\x02NT LM 0.12\x00"
    hdr = (b"\xffSMB\x72" + bytes(4) + b"\x18" + struct.pack("<H", 0xC853) + bytes(12) + bytes(2)
           + struct.pack("<H", 0xFEFF) + bytes(4))
    msg = hdr + b"\x00" + struct.pack("<H", len(dialects)) + dialects
    s = _connect(ip, port)
    if not s:
        return {}
    with s:
        try:
            s.sendall(b"\x00" + struct.pack(">I", len(msg))[1:] + msg)
        except OSError:
            return {"smb1": False}
        b = _recv(s, 512, 2.0)
    # odmowa też przychodzi w SMB 1: 1 słowo i numer dialektu 0xFFFF (dysk Ugreen, 2026-12-19) – liczy się tylko zgoda (17 słów)
    v1 = (len(b) > 38 and b[4:8] == b"\xffSMB" and b[9:13] == bytes(4) and b[36] >= 13
          and struct.unpack("<H", b[37:39])[0] != 0xFFFF)
    return {"smb1": v1, "info": "przyjmuje SMB 1 (przestarzały)" if v1 else "SMB 2/3"}


def probe_modbus(ip, port):
    """Modbus: odczyt identyfikacji urządzenia (funkcja 43/14) – tylko czytanie."""
    for unit in (0xFF, 1):
        s = _connect(ip, port)
        if not s:
            return {}
        with s:
            try:
                s.sendall(struct.pack(">HHHBBBBB", 0x4C54, 0, 5, unit, 0x2B, 0x0E, 0x01, 0x00))
            except OSError:
                return {}
            b = _recv(s, 512, 1.5)
        if len(b) >= 15 and b[7] == 0x2B and b[8] == 0x0E:
            n, i, obj = b[13], 14, {}
            for _ in range(n):
                if i + 2 > len(b):
                    break
                oid, ln = b[i], b[i + 1]
                obj[oid] = _printable(b[i + 2:i + 2 + ln], 40)
                i += 2 + ln
            txt = " ".join(obj.get(k, "") for k in (0, 1, 2) if obj.get(k))
            return {"info": txt or "odpowiada", "modbus": obj}
        if len(b) >= 9 and b[7] == 0xAB:
            return {"info": "odpowiada (bez identyfikacji urządzenia)"}
    return {"info": "przyjmuje połączenie"}


PROBES = {"banner": probe_banner, "telnet": probe_telnet, "http": probe_http, "https": probe_https,
          "rtsp": probe_rtsp, "smb": probe_smb, "modbus": probe_modbus, "ssh": probe_ssh}


# ---------------------------------------------------------------- SNMP (v2c/v1, hasło „public”, tylko odczyt)
SNMP_OIDS = {"1.3.6.1.2.1.1.5.0": "nazwa", "1.3.6.1.2.1.1.1.0": "opis", "1.3.6.1.2.1.1.6.0": "miejsce",
             "1.3.6.1.2.1.1.4.0": "kontakt", "1.3.6.1.2.1.1.3.0": "czas pracy"}


def _ber_len(n):
    if n < 128:
        return bytes([n])
    b = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(b)]) + b


def _tlv(tag, v):
    return bytes([tag]) + _ber_len(len(v)) + v


def _oid(s):
    p = [int(x) for x in s.split(".")]
    out = bytes([40 * p[0] + p[1]])
    for x in p[2:]:
        enc = [x & 0x7F]
        x >>= 7
        while x:
            enc.append(0x80 | (x & 0x7F))
            x >>= 7
        out += bytes(reversed(enc))
    return out


def _parse(b, i=0):
    """Lista (tag, wartość) z jednego poziomu BER."""
    out = []
    while i < len(b):
        tag, n = b[i], b[i + 1]
        i += 2
        if n & 0x80:
            k = n & 0x7F
            n = int.from_bytes(b[i:i + k], "big")
            i += k
        out.append((tag, b[i:i + n]))
        i += n
    return out


def _oid_str(v):
    p, x = [v[0] // 40, v[0] % 40], 0
    for c in v[1:]:
        x = (x << 7) | (c & 0x7F)
        if not c & 0x80:
            p.append(x)
            x = 0
    return ".".join(map(str, p))


def snmp(ip, community="public"):
    vb = b"".join(_tlv(0x30, _tlv(0x06, _oid(o)) + b"\x05\x00") for o in SNMP_OIDS)
    for ver in (1, 0):                                          # v2c, potem v1
        rid = 0x4C54 + ver
        pdu = _tlv(0xA0, _tlv(0x02, rid.to_bytes(2, "big")) + _tlv(0x02, b"\0") + _tlv(0x02, b"\0") + _tlv(0x30, vb))
        msg = _tlv(0x30, _tlv(0x02, bytes([ver])) + _tlv(0x04, community.encode()) + pdu)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(1.5)
            try:
                s.sendto(msg, (ip, 161))
                data, _ = s.recvfrom(4096)
            except OSError:
                continue
        try:
            top = _parse(_parse(data)[0][1])
            resp = _parse(top[2][1])
            out = {}
            for tag, v in _parse(resp[3][1]):
                o, val = _parse(v)
                name = SNMP_OIDS.get(_oid_str(o[1]))
                if not name or val[0] in (0x80, 0x81, 0x82, 0x05):
                    continue
                if val[0] == 0x43:                                  # czas w setnych sekundy
                    t = int.from_bytes(val[1], "big") // 100
                    out[name] = f"{t // 86400} d {t % 86400 // 3600} h"
                else:
                    out[name] = _printable(val[1], 160)
            if out:
                out["wersja"] = "v2c" if ver else "v1"
                return out
        except (IndexError, ValueError):
            continue
    return None


# ---------------------------------------------------------------- BACnet: nazwa, producent, model (ReadProperty)
def bacnet(ip):
    out = {}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(1.2)
        for inv, (prop, name) in enumerate(((77, "nazwa"), (121, "producent"), (70, "model")), 1):
            apdu = bytes([0x00, 0x05, inv, 0x0C, 0x0C, 0x02, 0x3F, 0xFF, 0xFF, 0x19, prop])     # urządzenie „dowolne” 4194303
            npdu = b"\x01\x04"
            msg = b"\x81\x0a" + struct.pack(">H", 4 + len(npdu) + len(apdu)) + npdu + apdu
            try:
                s.sendto(msg, (ip, 47808))
                data, _ = s.recvfrom(1500)
            except OSError:
                if not out:
                    return None
                continue
            k = data.find(b"\x3e")
            if k < 0 or k + 2 >= len(data):
                continue
            t = data[k + 1]
            if t >> 4 != 7:                                     # łańcuch znaków
                continue
            n, j = t & 7, k + 2
            if n == 5:
                n, j = data[j], j + 1
            out[name] = _printable(data[j + 1:j + n], 60)       # pierwszy bajt = kodowanie
    return out or None


def device_clock(found):
    """Zegar urządzenia ze strony WWW: (tekst, uwaga, do sprawdzenia). Tylko gdy zegar testera jest ustawiony z internetu."""
    off = next((x["clock_off"] for x in found if x.get("clock_off") is not None), None)
    if off is None or not os.path.exists(czas.CLOCK_OK):
        return None, None, None
    if abs(off) <= 5:
        return "zgodny", None, None
    txt = f"{'spieszy się' if off > 0 else 'spóźnia się'} o {czas.fmt_off(off)}"
    h = round(off / 3600)
    if h and abs(h) <= 14 and abs(off - h * 3600) <= 60:       # równe godziny = zwykle czas lokalny podany jako uniwersalny
        return txt, None, f"zegar {txt} – równa liczba godzin, więc może to tylko strefa czasowa; porównaj godzinę na obrazie"
    if abs(off) > 60:
        return txt, f"zegar urządzenia {txt} – zdarzenia i nagrania mają złą godzinę; ustaw serwer czasu NTP", None
    return txt, None, f"zegar {txt}"


# ---------------------------------------------------------------- skan urządzenia
def scan(ip):
    t0 = time.monotonic()
    with cf.ThreadPoolExecutor(48) as ex:
        sn, bn = ex.submit(snmp, ip), ex.submit(bacnet, ip)
        opened = []
        for p, sock in zip(PORTS, ex.map(lambda p: _connect(ip, p[0]), PORTS)):
            if sock:
                sock.close()
                opened.append(p)
        futs = [(p, ex.submit(PROBES[p[2]], ip, p[0]) if p[2] else None) for p in opened]
        found = []
        for (port, label, _), f in futs:
            d = {}
            if f:
                try:
                    d = f.result() or {}
                except (OSError, ValueError, ssl.SSLError):
                    d = {}
            found.append({"port": port, "label": label, **d})
        snm, bac = sn.result(), bn.result()
        shares = smb_shares(ip) if any(x["port"] in (139, 445) for x in found) else None
    warn, notes = [], []
    has_tls_web = any(x.get("cert") is not None for x in found)
    for x in found:
        p = x["port"]
        if p == 23:
            warn.append("Telnet: logowanie bez szyfrowania – hasło da się podsłuchać")
        elif p == 21:
            warn.append("FTP: hasła i pliki bez szyfrowania")
        elif p == 445 and x.get("smb1"):
            warn.append("SMB 1: przestarzały, podatny protokół udziałów Windows (np. WannaCry)")
        elif p == 34567:
            warn.append("usługa XMeye (port 34567): znana z luk bezpieczeństwa w starszych rejestratorach")
        elif x.get("cert", {}).get("expired"):
            warn.append(f"certyfikat HTTPS na porcie {p} wygasł ({x['cert']['expires']})")
        if x.get("login") and "cert" not in x and not has_tls_web:
            warn.append(f"panel logowania tylko bez szyfrowania (http, port {p})")
        if p in (3389, 5900):
            notes.append(f"{x['label']}: zdalny dostęp – sprawdź, czy jest potrzebny i zabezpieczony")
        elif p == 1883:
            notes.append("MQTT bez szyfrowania")
        elif p == 7547:
            notes.append("TR-069: urządzenie zarządzane przez operatora")
        elif p in AUTOMATION:
            notes.append(f"{x['label']}: protokół automatyki bez zabezpieczeń – nie powinien być osiągalny z sieci biurowej")
    if shares and shares["open"]:
        warn.append("foldery do odczytu bez hasła: " + ", ".join(shares["open"]))
    elif shares and shares["listed"]:
        notes.append("lista udostępnionych folderów widoczna bez hasła: " + ", ".join(shares["listed"][:8]))
    for x in found:
        if "none" in x.get("auth", []):
            warn.append(f"SSH (port {x['port']}) wpuszcza bez hasła")
        elif any(a in ("password", "keyboard-interactive") for a in x.get("auth", [])):
            notes.append(f"SSH (port {x['port']}) przyjmuje hasło – odporniejsze jest logowanie kluczem")
    if snm:
        warn.append("SNMP z domyślnym hasłem „public”: każdy w sieci odczyta opis i ustawienia urządzenia")
    for x in found:
        warn += wiek.from_service(x)
    aged = wiek.from_descr((snm or {}).get("opis"))
    clock, cw, cn = device_clock(found)
    warn += [w for w in (aged, cw) if w]
    notes += [cn] if cn else []
    seen = set()
    warn = [w for w in warn if not (w in seen or seen.add(w))]
    return {"ip": ip, "time": time.strftime("%Y-%m-%d %H:%M:%S"), "duration_s": round(time.monotonic() - t0, 1),
            "checked": len(PORTS), "open": sorted(found, key=lambda x: x["port"]), "snmp": snm, "bacnet": bac, "shares": shares, "clock": clock,
            "warnings": warn, "notes": notes, "status": "UWAGA" if warn else "OK"}


# ---------------------------------------------------------------- porty wychodzące
# Gdzie się da – prawdziwa usługa na tym porcie (wynik mówi wtedy wprost, że np. poczta Microsoft działa); samo połączenie
# TCP i zamknięcie. portquiz.net (słucha na każdym porcie) tylko dla portów bez publicznej usługi: po serii połączeń
# potrafi przestać odpowiadać (2026-12-19), więc najpierw próba portu 80, a bez niej te porty są „niesprawdzone”.
QUIZ = "portquiz.net"
OUT_PORTS = [(80, "WWW", "1.1.1.1"), (443, "WWW szyfrowane", "1.1.1.1"), (22, "SSH", "github.com"),
             (25, "poczta – serwer do serwera", "gmail-smtp-in.l.google.com"), (587, "poczta – wysyłka", "outlook.office365.com"),
             (465, "poczta SMTPS", "smtp.gmail.com"), (993, "poczta IMAPS", "outlook.office365.com"),
             (143, "poczta IMAP", "outlook.office365.com"), (995, "poczta POP3S", "outlook.office365.com"),
             (110, "poczta POP3", "outlook.office365.com"), (1883, "MQTT", "test.mosquitto.org"),
             (8883, "MQTT szyfrowany", "test.mosquitto.org"), (5060, "telefony SIP", "sip.linphone.org"),
             (5061, "telefony SIP szyfrowane", "sip.linphone.org"), (5222, "komunikatory XMPP", "jabber.org"),
             (853, "DNS szyfrowany (DoT)", "1.1.1.1"),
             (21, "FTP", QUIZ), (554, "RTSP (kamery)", QUIZ), (1194, "OpenVPN", QUIZ), (1723, "VPN PPTP", QUIZ),
             (3389, "pulpit zdalny (RDP)", QUIZ), (8000, "8000 (kamery, rejestratory)", QUIZ),
             (8080, "WWW alternatywny 8080", QUIZ), (8443, "WWW szyfrowane 8443", QUIZ), (9000, "9000", QUIZ)]


def _tcp_ok(host, port, timeout=3.0):
    t = time.monotonic()
    s = _connect(host, port, timeout)
    if not s:
        return None
    s.close()
    return round((time.monotonic() - t) * 1000, 1)


def _ntp():
    pkt = b"\x1b" + bytes(47)
    try:
        ip = socket.gethostbyname("pool.ntp.org")
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(2.5)
            t = time.monotonic()
            s.sendto(pkt, (ip, 123))
            data, _ = s.recvfrom(512)
            return round((time.monotonic() - t) * 1000, 1) if len(data) >= 48 else None
    except OSError:
        return None


def egress():
    t0 = time.monotonic()
    rows = [{"port": p, "label": lab, "host": h, "ms": None} for p, lab, h in OUT_PORTS]
    with cf.ThreadPoolExecutor(16) as ex:
        quiz_ok = ex.submit(_tcp_ok, QUIZ, 80)
        real = {id(r): ex.submit(_tcp_ok, r["host"], r["port"]) for r in rows if r["host"] != QUIZ}
        ntp = ex.submit(_ntp)
        for r in rows:
            if id(r) in real:
                r["ms"] = real[id(r)].result()
        qok = quiz_ok.result() is not None
    if qok:                                                   # serwer testowy: po 3 naraz, żeby go nie zalać
        with cf.ThreadPoolExecutor(3) as ex:
            q = {id(r): ex.submit(_tcp_ok, QUIZ, r["port"]) for r in rows if r["host"] == QUIZ}
            for r in rows:
                if id(r) in q:
                    r["ms"] = q[id(r)].result()
    for r in rows:
        if r["host"] == QUIZ and not qok:
            r["unknown"] = True
    rows.append({"port": 123, "label": "czas NTP (UDP)", "host": "pool.ntp.org", "ms": ntp.result(), "udp": True})
    web = any(r["ms"] is not None for r in rows if r["port"] in (80, 443))
    blocked = [r["port"] for r in rows if r["ms"] is None and not r.get("unknown")]
    return {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "duration_s": round(time.monotonic() - t0, 1), "rows": rows,
            "blocked": blocked, "unknown": [r["port"] for r in rows if r.get("unknown")],
            "error": None if web else "brak połączenia z internetem (porty 80 i 443)",
            "status": "BŁĄD" if not web else "UWAGA" if [p for p in blocked if p != 25] else "OK"}


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--porty":
        print(json.dumps(egress(), ensure_ascii=False, indent=1))
    elif len(sys.argv) > 1:
        print(json.dumps(scan(sys.argv[1]), ensure_ascii=False, indent=1))
    else:
        print(__doc__)


# ---------------------------------------------------------------- porównanie serwerów DNS (2026-12-20)
DNS_PUBLIC = [("1.1.1.1", "Cloudflare"), ("8.8.8.8", "Google"), ("9.9.9.9", "Quad9")]
DNS_NAMES = ["google.com", "youtube.com", "facebook.com", "wp.pl", "onet.pl", "allegro.pl", "microsoft.com", "wikipedia.org"]


def _dns_query(server, name, timeout=2.0):
    """Czas odpowiedzi w ms (A, z rekurencją) albo None. Wynik nas nie obchodzi – tylko czy i kiedy przyszedł."""
    import random
    qid = random.randrange(65536)
    q = struct.pack(">HHHHHH", qid, 0x0100, 1, 0, 0, 0) + b"".join(bytes([len(x)]) + x.encode() for x in name.split(".")) \
        + b"\0" + struct.pack(">HH", 1, 1)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sk:
        sk.settimeout(timeout)
        t0 = time.monotonic()
        try:
            sk.sendto(q, (server, 53))
            while True:
                b, _ = sk.recvfrom(1500)
                if len(b) >= 4 and struct.unpack(">H", b[:2])[0] == qid:
                    return round((time.monotonic() - t0) * 1000, 1) if b[3] & 15 in (0, 3) else None   # NOERROR / NXDOMAIN
        except OSError:
            return None


def dns_compare(local):
    """local: [(adres, opis)] – serwery DNS z sieci klienta. Dla każdego: znane nazwy (zwykle już w pamięci serwera)
    i nowe (losowa nazwa – serwer musi zapytać dalej). Mediany w ms; wolny DNS sieci = UWAGA."""
    import random
    import statistics as stt
    servers = [(a, d, True) for a, d in local] + [(a, d, False) for a, d in DNS_PUBLIC if a not in {x for x, _ in local}]
    t0 = time.monotonic()

    def one(srv):
        addr = srv[0]
        warm = [_dns_query(addr, n) for n in DNS_NAMES]
        cold = [_dns_query(addr, f"lt{random.getrandbits(40):x}.{n}") for n in DNS_NAMES[:4]]
        ok_w, ok_c = [x for x in warm if x is not None], [x for x in cold if x is not None]
        return {"server": addr, "name": srv[1], "local": srv[2], "lost": (len(warm) - len(ok_w)) + (len(cold) - len(ok_c)),
                "asked": len(warm) + len(cold), "warm": stt.median(ok_w) if ok_w else None, "cold": stt.median(ok_c) if ok_c else None}
    with cf.ThreadPoolExecutor(len(servers) or 1) as ex:
        rows = list(ex.map(one, servers))
    pub = [r for r in rows if not r["local"] and r["cold"] is not None]
    best = min((r["cold"] for r in pub), default=None)
    warn = []
    for r in rows:
        if not r["local"]:
            continue
        if r["warm"] is None and r["cold"] is None:
            warn.append(f"serwer DNS {r['server']} nie odpowiada")
        elif r["lost"]:
            warn.append(f"serwer DNS {r['server']} gubi zapytania ({r['lost']} z {r['asked']})")
        elif best is not None and r["cold"] is not None and r["cold"] > max(100, 2 * best):
            warn.append(f"serwer DNS {r['server']} wolny przy nowych nazwach ({r['cold']:.0f} ms, najlepszy publiczny {best:.0f} ms)")
        elif r["warm"] is not None and r["warm"] > 50:
            warn.append(f"serwer DNS {r['server']} wolny nawet przy znanych nazwach ({r['warm']:.0f} ms)")
    status = "BŁĄD" if any("nie odpowiada" in w for w in warn) else "UWAGA" if warn else "OK"
    return {"rows": rows, "warnings": warn, "status": status, "duration_s": round(time.monotonic() - t0, 1)}


# ---------------------------------------------------------------- wszystkie porty jednego urządzenia (2026-12-20)
PRINTER_PORTS = {515, 631, 9100}
UDP_PROBES = [(53, "DNS", b"\x12\x34\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00\x00\x00\x02\x00\x01"),
              (123, "NTP (czas)", b"\x1b" + bytes(47)),
              (161, "SNMP", None), (1900, "UPnP SSDP", b"M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: \"ssdp:discover\"\r\nMX: 1\r\nST: ssdp:all\r\n\r\n"),
              (47808, "BACnet", None), (5060, "SIP (telefony)", None), (69, "TFTP", None)]


def full_scan(ip, progress=None, stop=None, batch=800, wait=0.8):
    """Wszystkie porty TCP 1–65535 (samo połączenie, partiami po `batch` naraz) i kilka typowych UDP.
    Ok. 1 min. progress(procent, ile otwartych); stop() → True przerywa. Na porty drukarek nic nie wysyłamy."""
    import errno
    import selectors
    t0, opened = time.monotonic(), []
    for start in range(1, 65536, batch):
        if stop and stop():
            break
        socks = {}
        sel = selectors.DefaultSelector()
        for port in range(start, min(start + batch, 65536)):
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.setblocking(False)
            r = s.connect_ex((ip, port))
            if r in (0, errno.EINPROGRESS):
                socks[s] = port
                sel.register(s, selectors.EVENT_WRITE)
            else:
                s.close()
        end = time.monotonic() + wait
        while socks and (left := end - time.monotonic()) > 0:
            for key, _ in sel.select(left):
                s = key.fileobj
                if s.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR) == 0:
                    opened.append(socks[s])
                sel.unregister(s)
                s.close()
                socks.pop(s, None)
        for s in socks:
            s.close()
        sel.close()
        if progress:
            progress(min(100, round(100 * (start + batch) / 65536)), len(opened))
    known = {p: (lab, pr) for p, lab, pr in PORTS}
    found = []
    with cf.ThreadPoolExecutor(16) as ex:
        def info(port):
            if port in PRINTER_PORTS:
                return {}
            lab, pr = known.get(port, (None, None))
            try:
                if pr:
                    return PROBES[pr](ip, port) or {}
                for f in (probe_banner, probe_http, probe_https):     # nieznany port: baner, potem strona WWW
                    d = f(ip, port) or {}
                    if d.get("info") and d["info"] != "przyjmuje połączenie" and "HTTPS port" not in d["info"]:
                        return d
            except (OSError, ValueError, ssl.SSLError):
                pass
            return {}
        for port, d in zip(opened, ex.map(info, opened)):
            lab = known.get(port, (None,))[0]
            if not lab:
                try:
                    lab = socket.getservbyport(port, "tcp") + " (wg numeru portu)"
                except OSError:
                    lab = "nieznana usługa"
            found.append({"port": port, "label": lab, **d})
    udp = []
    for port, lab, payload in UDP_PROBES:
        if port == 161:
            ok = bool(snmp(ip))
        elif port == 47808:
            ok = bool(bacnet(ip))
        elif payload is None:
            continue
        else:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.settimeout(1.0)
                try:
                    s.sendto(payload, (ip, port))
                    ok = bool(s.recv(2048))
                except OSError:
                    ok = False
        if ok:
            udp.append({"port": port, "label": lab})
    return {"ip": ip, "open": found, "udp": udp, "complete": not (stop and stop()),
            "duration_s": round(time.monotonic() - t0, 1)}
