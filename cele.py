"""Własne cele testu: urządzenia i strony wpisane przez użytkownika, sprawdzane przy każdym gnieździe (bez roota).

Adres może mieć postać:
  192.168.1.50  albo  nazwa.pl        ping
  192.168.1.50:554                    czy port jest otwarty
  http://… albo https://…             czy strona odpowiada (i czy certyfikat jest ważny)
Lista: ~/.config/lantester/cele.json. Cel wyłączony zostaje na liście, ale nie jest sprawdzany.

  python3 cele.py [eth0]              sprawdza włączone cele i wypisuje wynik (JSON)
"""
import concurrent.futures as cf
import ipaddress
import json
import os
import re
import socket
import ssl
import sys
import time
from urllib.parse import urlsplit

import lan_autotest as lan

CONF = os.path.expanduser("~/.config/lantester/cele.json")
CLOCK_OK = "/run/systemd/timesync/synchronized"
NAME, LAYER, MAX = "Własne cele", "L3-7", 12
PORTS = {"http": 80, "https": 443, "rtsp": 554, "ftp": 21, "ssh": 22}
COUNT = 5                              # pingów na cel
OK, WARN, FAIL, SKIP = "OK", "UWAGA", "BŁĄD", "POMINIĘTO"


# ---------------------------------------------------------------- lista
def load():
    try:
        with open(CONF) as f:
            d = json.load(f)
        return [{"name": str(t["name"]), "addr": str(t["addr"]), "on": bool(t.get("on", True))} for t in d][:MAX]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def save(items):
    os.makedirs(os.path.dirname(CONF), exist_ok=True)
    path = os.path.realpath(CONF)              # dowiązanie do sejfu ma zostać dowiązaniem
    with open(path + ".tmp", "w") as f:
        json.dump(items, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(path + ".tmp", path)


def parse(addr):
    """Adres → {kind: ping|tcp|http, host, port, …}; ValueError z komunikatem dla użytkownika."""
    addr = addr.strip()
    if not addr:
        raise ValueError("Wpisz adres")
    m = re.match(r"([a-zA-Z][a-zA-Z0-9+.-]*)://", addr)
    scheme = m.group(1).lower() if m else ""
    if scheme and scheme not in PORTS:
        raise ValueError(f"Nie znam adresów „{scheme}://”")
    try:
        u = urlsplit(addr if scheme else "//" + addr)
        host, port = u.hostname or "", u.port
    except ValueError:
        raise ValueError("Port musi być liczbą od 1 do 65535") from None
    if port == 0:
        raise ValueError("Port musi być liczbą od 1 do 65535")
    if "@" in u.netloc:
        raise ValueError("Wpisz adres bez użytkownika i hasła")
    if ":" in host:
        raise ValueError("Na razie tylko adresy IPv4 i nazwy")
    if not scheme and (u.path not in ("", "/") or u.query):
        raise ValueError("Adres strony zacznij od http:// albo https://")
    if re.fullmatch(r"[\d.]+", host):
        try:
            ipaddress.IPv4Address(host)
        except ValueError:
            raise ValueError(f"Niepoprawny adres IP: {host}") from None
    else:
        try:
            host = host.encode("idna").decode()
        except UnicodeError:
            host = ""
        if not re.fullmatch(r"[a-z0-9_]([a-z0-9_-]*[a-z0-9_])?(\.[a-z0-9_]([a-z0-9_-]*[a-z0-9_])?)*", host):
            raise ValueError("Niepoprawny adres")
    kind = "http" if scheme in ("http", "https") else "tcp" if scheme or port else "ping"
    path = re.sub(r"[^\x21-\x7e]", lambda c: "".join(f"%{b:02X}" for b in c.group().encode()), u.path or "/")
    query = re.sub(r"[^\x21-\x7e]", lambda c: "".join(f"%{b:02X}" for b in c.group().encode()), u.query)
    return {"kind": kind, "host": host, "port": port or PORTS.get(scheme), "tls": scheme == "https",
            "path": path + ("?" + query if query else "")}


# ---------------------------------------------------------------- sprawdzanie
class Bad(Exception):
    """Cel nie działa; komunikat dla użytkownika."""


def ms_text(v):
    return f"{v:.1f} ms".replace(".", ",")


def resolve(ctx, host):
    if re.fullmatch(r"[\d.]+", host):
        return host
    if not host.endswith(".local"):
        for srv in ctx.dns[:2]:
            try:
                _, addrs = lan.dns_query(srv, host, ctx.ifname)
            except (OSError, ValueError, IndexError, lan.struct.error):
                continue
            if addrs:
                return addrs[0]
    try:                                       # nazwy lokalne (.local, krótkie nazwy z domeną sieci)
        return socket.getaddrinfo(host, None, socket.AF_INET, socket.SOCK_STREAM)[0][4][0]
    except OSError:
        raise Bad("nazwa nieznana (DNS)") from None


def in_arp(ctx, ip):
    """Czy urządzenie z tej samej podsieci odpowiada na ARP, choć milczy na ping."""
    if not ctx.ip or ipaddress.ip_address(ip) not in ipaddress.ip_interface(f"{ctx.ip}/{ctx.prefix}").network:
        return False
    for _ in range(18):                        # stary wpis jądro sprawdza na nowo przez kilka sekund
        _, out = lan.run(["ip", "-4", "neigh", "show", ip, "dev", ctx.ifname])
        if "REACHABLE" in out:
            return True
        if "FAILED" in out or not out.strip():
            return False
        time.sleep(0.5)
    return False


def connect(ctx, ip, port):
    err = None
    for _ in range(2):
        s = lan.bound_socket(ctx.ifname, socket.SOCK_STREAM)
        s.settimeout(3)
        t0 = time.monotonic()
        try:
            s.connect((ip, port))
            return s, (time.monotonic() - t0) * 1000
        except ConnectionRefusedError:
            s.close()
            raise Bad(f"urządzenie odpowiada, ale port {port} jest zamknięty") from None
        except OSError as e:
            s.close()
            err = e
    raise Bad(f"brak odpowiedzi na porcie {port}" if isinstance(err, TimeoutError) else "nieosiągalny") from None


def check_ping(ctx, ip):
    p = lan.ping(ip, ctx.ifname, count=COUNT)
    if "avg_ms" not in p:
        if in_arp(ctx, ip):
            return WARN, "jest w sieci, ale nie odpowiada na ping"
        raise Bad("nie odpowiada")
    if p["loss_pct"]:
        return WARN, f"ping {ms_text(p['avg_ms'])}, zgubione {p['loss_pct']:.0f}%"
    return OK, f"ping {ms_text(p['avg_ms'])}"


def tls(ctx, t, ip, verify):
    s, _ = connect(ctx, ip, t["port"])
    s.settimeout(6)
    c = ssl.create_default_context()
    if not verify:                             # stare rejestratory i drukarki: własny certyfikat, dawne szyfry
        c.check_hostname, c.verify_mode = False, ssl.CERT_NONE
        c.minimum_version = ssl.TLSVersion.TLSv1
        c.set_ciphers("ALL:@SECLEVEL=0")
    try:
        return c.wrap_socket(s, server_hostname=t["host"])
    except OSError:
        s.close()
        raise


class Silent(Bad):
    """Port otwarty, ale cisza – warto spróbować drugi raz (wolne urządzenie, zgubiony pakiet)."""


def check_http(ctx, t, ip):
    try:
        return http_once(ctx, t, ip)
    except Silent:
        return http_once(ctx, t, ip)


def http_once(ctx, t, ip):
    note, t0 = "", time.monotonic()
    private = ipaddress.ip_address(ip).is_private
    try:
        if not t["tls"]:
            s, _ = connect(ctx, ip, t["port"])
        else:
            # bez ustawionego zegara albo w sieci lokalnej certyfikat nic nie mówi
            verify = not private and os.path.exists(CLOCK_OK)
            try:
                s = tls(ctx, t, ip, verify)
            except ssl.SSLCertVerificationError as e:
                note = "certyfikat wygasł" if e.verify_code == 10 else "certyfikat nieprawidłowy"
                s = tls(ctx, t, ip, False)
        with s:
            host = t["host"] + ("" if t["port"] == (443 if t["tls"] else 80) else f":{t['port']}")
            s.settimeout(5)
            s.sendall(f"GET {t['path']} HTTP/1.1\r\nHost: {host}\r\nUser-Agent: Mozilla/5.0\r\nAccept: */*\r\n"
                      "Connection: close\r\n\r\n".encode())
            head, end = b"", time.monotonic() + 8
            while b"\n" not in head and len(head) < 4096 and time.monotonic() < end:
                d = s.recv(1024)
                if not d:
                    break
                head += d
    except OSError:
        raise Silent("port otwarty, ale strona nie odpowiada") from None
    ms = (time.monotonic() - t0) * 1000
    m = re.match(rb"HTTP/\d(?:\.\d)? (\d{3})", head)
    if not m:
        raise Bad("port otwarty, ale to nie jest strona WWW")
    code = int(m.group(1))
    text = f"strona działa, {ms:.0f} ms"
    if code >= 500:
        raise Bad(f"błąd serwera strony ({code})")
    if code >= 400 and code not in (401, 403):     # 401/403 = działa, tylko chce hasła
        return WARN, f"serwer działa, ale zwraca błąd {code}"
    return (WARN, f"{text}, {note}") if note else (OK, text)


def check_one(ctx, target):
    try:
        t = parse(target["addr"])
        ip = resolve(ctx, t["host"])
        if t["kind"] == "ping":
            st, text = check_ping(ctx, ip)
        elif t["kind"] == "tcp":
            s, ms = connect(ctx, ip, t["port"])
            s.close()
            st, text = OK, f"port {t['port']} otwarty, {ms_text(ms)}"
        else:
            st, text = check_http(ctx, t, ip)
    except (Bad, ValueError) as e:
        st, text = FAIL, str(e)
    except Exception as e:  # noqa: BLE001 – jeden dziwny cel nie może zepsuć reszty
        st, text = FAIL, f"błąd: {e}"
    return {"name": target["name"], "addr": target["addr"], "status": st, "text": text}


def check(targets, ifname="eth0", link=True):
    """Wynik w tym samym kształcie co testy silnika; „targets” = lista po jednym na cel."""
    t0, base = time.monotonic(), {"layer": LAYER, "name": NAME}
    if not link:
        return {**base, "status": SKIP, "summary": "brak linku", "short": "brak linku", "details": {}, "targets": [],
                "duration_s": 0}
    ctx = lan.Ctx(ifname)
    with cf.ThreadPoolExecutor(MAX) as ex:
        res = list(ex.map(lambda t: check_one(ctx, t), targets))
    bad, warn = [[r["name"] for r in res if r["status"] == s] for s in (FAIL, WARN)]
    n = len(res) - len(bad)
    parts = [f"{n}/{len(res)} działa"] + ["nie działa: " + ", ".join(bad)] * bool(bad) + ["uwaga: " + ", ".join(warn)] * bool(warn)
    return {**base, "status": FAIL if bad else WARN if warn else OK, "summary": " · ".join(parts),
            "short": "\n".join([parts[0]] + ["✗ " + x for x in bad] + ["! " + x for x in warn]),
            "details": {r["name"]: f"{r['status']} · {r['text']}\n{r['addr']}" for r in res}, "targets": res,
            "duration_s": round(time.monotonic() - t0, 2)}


if __name__ == "__main__":
    print(json.dumps(check([t for t in load() if t["on"]], *sys.argv[1:2]), ensure_ascii=False, indent=1))
