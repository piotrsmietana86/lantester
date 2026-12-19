#!/usr/bin/env python3
"""Stały adres IPv4 na eth0 dla sieci bez DHCP (root, przez sudo – tylko dokładne polecenia):

  sudo /usr/bin/python3 /opt/lantester/adres.py --apply   ustawia adres z /run/user/UID/lantester-adres.json
  sudo /usr/bin/python3 /opt/lantester/adres.py --clear   wraca do DHCP
  sudo /usr/bin/python3 /opt/lantester/adres.py --alias   DRUGI adres obok obecnego (ping urządzenia z inną adresacją),
                                                          prośba w /run/user/UID/lantester-alias.json: {"target", "taken"}
  sudo /usr/bin/python3 /opt/lantester/adres.py --alias-clear   zdejmuje drugi adres

Adres trzyma tymczasowy profil NetworkManagera zapisany tylko w pamięci (/run) i bez automatycznego łączenia:
po wypięciu kabla albo restarcie tester znów bierze adres z DHCP. Przed ustawieniem sprawdza (arping -D), czy nikt
tego adresu nie używa. Plik z prośbą pisze aplikacja (bez roota), więc każda wartość jest tu sprawdzana od nowa.
Wypisuje jedną linię JSON: {"ok": true/false, "msg": "..."}.
"""
import ipaddress
import json
import os
import stat
import subprocess
import sys

IFACE = "eth0"
NAME = "lantester-staly"
LABEL = IFACE + ":lt"           # drugi adres – po etykiecie łatwo go znaleźć i zdjąć (także po awarii aplikacji)


def out(ok, msg):
    print(json.dumps({"ok": ok, "msg": msg}, ensure_ascii=False), flush=True)
    sys.exit(0 if ok else 1)


def nm(*args, timeout=30):
    p = subprocess.run(["nmcli", *args], capture_output=True, text=True, timeout=timeout)
    return p.returncode, (p.stdout + p.stderr).strip()


def read_req(name, limit=2000):
    uid = int(os.environ.get("SUDO_UID") or os.getuid())
    path = f"/run/user/{uid}/{name}"
    # O_NOFOLLOW + sprawdzenie otwartego pliku: root nie pójdzie za dowiązaniem ani za podmienionym w międzyczasie plikiem
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)) as f:
        st = os.fstat(f.fileno())
        if st.st_uid != uid or not stat.S_ISREG(st.st_mode) or st.st_size > limit:
            raise ValueError("zły plik z prośbą")
        return json.load(f)


def request():
    req = read_req("lantester-adres.json")
    iface = ipaddress.IPv4Interface(f"{req['ip']}/{int(req['prefix'])}")
    net = iface.network
    if not 8 <= net.prefixlen <= 30:
        raise ValueError("maska spoza zakresu /8–/30")
    ip = iface.ip
    if ip in (net.network_address, net.broadcast_address) or ip.is_multicast or ip.is_loopback or ip.is_unspecified:
        raise ValueError(f"{ip} nie może być adresem urządzenia w {net}")
    gw = req.get("gateway") or None
    if gw:
        gw = ipaddress.IPv4Address(gw)
        if gw not in net or gw == ip:
            raise ValueError(f"brama {gw} musi być w sieci {net} i różna od adresu testera")
    dns = [ipaddress.IPv4Address(d) for d in (req.get("dns") or [])][:3]
    return iface, gw, dns


def in_use(ip):
    """arping -D: wysyła zapytania ARP z adresu 0.0.0.0 (nikogo nie myli) – odpowiedź = adres zajęty."""
    try:
        p = subprocess.run(["arping", "-D", "-c", "2", "-w", "3", "-I", IFACE, str(ip)],
                           capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return p.returncode == 1 and "reply from" in p.stdout.lower()


def back_to_dhcp():
    nm("connection", "delete", NAME)
    nm("-w", "10", "device", "connect", IFACE, timeout=20)


def alias_clear():
    subprocess.run(["ip", "-4", "addr", "flush", "dev", IFACE, "label", LABEL], capture_output=True, timeout=10)


def alias():
    """Drugi adres w sieci urządzenia (/24, a 169.254 = /16): wolny od .250 w dół – bez znanych z szukania
    i sprawdzony arping -D. Adres z DHCP, brama i trasa do internetu zostają bez zmian."""
    req = read_req("lantester-alias.json", 16000)
    target = ipaddress.IPv4Address(req["target"])
    if not target.is_private or target.is_loopback or target.is_multicast or target.is_unspecified:
        raise ValueError(f"{target} nie jest adresem prywatnym")
    prefix = 16 if target in ipaddress.IPv4Network("169.254.0.0/16") else 24
    net = ipaddress.IPv4Network(f"{target}/{prefix}", strict=False)
    if target in (net.network_address, net.broadcast_address):
        raise ValueError(f"{target} nie może być adresem urządzenia")
    p = subprocess.run(["ip", "-4", "-o", "addr", "show", "dev", IFACE], capture_output=True, text=True, timeout=10)
    for ln in p.stdout.splitlines():
        a = ln.split()
        if "inet" in a and LABEL not in a:
            mine = ipaddress.IPv4Interface(a[a.index("inet") + 1])
            if target in mine.network:
                raise ValueError(f"{target} jest w sieci testera ({mine.network}) – ping działa bez drugiego adresu")
    taken = {str(target)}
    for t in (req.get("taken") or [])[:4000]:
        try:
            taken.add(str(ipaddress.IPv4Address(t)))
        except ValueError:
            pass
    base = net.network_address + (250 * 256 if prefix == 16 else 0)
    cands = [ipaddress.IPv4Address(int(base) + n) for n in range(250, 1, -1)]
    cands = [c for c in cands if c in net and str(c) not in taken]
    alias_clear()
    for ip in cands[:8]:
        busy = in_use(ip)
        if busy is None:
            raise ValueError("brak arping – nie da się sprawdzić, czy adres jest wolny")
        if not busy:
            p = subprocess.run(["ip", "addr", "add", f"{ip}/{prefix}", "dev", IFACE, "label", LABEL],
                               capture_output=True, text=True, timeout=10)
            if p.returncode:
                raise ValueError("ip addr: " + (p.stderr or p.stdout).strip()[-150:])
            return ip, prefix
    raise ValueError(f"nie znalazłem wolnego adresu w {net} (sprawdzone {min(len(cands), 8)})")


def main():
    if os.geteuid() != 0 or len(sys.argv) != 2 or sys.argv[1] not in ("--apply", "--clear", "--alias", "--alias-clear"):
        out(False, "użycie: sudo adres.py --apply|--clear|--alias|--alias-clear")
    if sys.argv[1] == "--alias-clear":
        alias_clear()
        out(True, "drugi adres zdjęty")
    if sys.argv[1] == "--alias":
        try:
            ip, prefix = alias()
        except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError, subprocess.SubprocessError) as e:
            out(False, str(e))
        out(True, f"{ip}/{prefix}")
    if sys.argv[1] == "--clear":
        back_to_dhcp()
        out(True, "wrócono do DHCP")
    try:
        iface, gw, dns = request()
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as e:
        out(False, f"zły adres: {e}")
    if in_use(iface.ip):
        out(False, f"adres {iface.ip} jest już zajęty przez inne urządzenie")
    nm("connection", "delete", NAME)
    args = ["connection", "add", "save", "no", "type", "ethernet", "ifname", IFACE, "con-name", NAME,
            "autoconnect", "no", "ipv4.method", "manual", "ipv4.addresses", str(iface),
            "ipv4.dad-timeout", "2000", "ipv6.method", "auto", "ipv6.may-fail", "yes"]
    if gw:
        args += ["ipv4.gateway", str(gw)]
    if dns:
        args += ["ipv4.dns", ",".join(map(str, dns))]
    rc, msg = nm(*args)
    if rc:
        out(False, "NetworkManager nie przyjął adresu: " + msg[-200:])
    rc, msg = nm("-w", "20", "connection", "up", NAME, timeout=40)
    if rc:
        back_to_dhcp()
        out(False, "nie udało się ustawić adresu (możliwy konflikt): " + msg[-200:])
    out(True, f"ustawiono {iface}" + (f", brama {gw}" if gw else ", bez bramy"))


if __name__ == "__main__":
    main()
