#!/usr/bin/env python3
"""Stały adres IPv4 na eth0 dla sieci bez DHCP (root, przez sudo – tylko dokładne polecenia):

  sudo /usr/bin/python3 /opt/lantester/adres.py --apply   ustawia adres z /run/user/UID/lantester-adres.json
  sudo /usr/bin/python3 /opt/lantester/adres.py --clear   wraca do DHCP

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


def out(ok, msg):
    print(json.dumps({"ok": ok, "msg": msg}, ensure_ascii=False), flush=True)
    sys.exit(0 if ok else 1)


def nm(*args, timeout=30):
    p = subprocess.run(["nmcli", *args], capture_output=True, text=True, timeout=timeout)
    return p.returncode, (p.stdout + p.stderr).strip()


def request():
    uid = int(os.environ.get("SUDO_UID") or os.getuid())
    path = f"/run/user/{uid}/lantester-adres.json"
    # O_NOFOLLOW + sprawdzenie otwartego pliku: root nie pójdzie za dowiązaniem ani za podmienionym w międzyczasie plikiem
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)) as f:
        st = os.fstat(f.fileno())
        if st.st_uid != uid or not stat.S_ISREG(st.st_mode) or st.st_size > 2000:
            raise ValueError("zły plik z prośbą")
        req = json.load(f)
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


def main():
    if os.geteuid() != 0 or len(sys.argv) != 2 or sys.argv[1] not in ("--apply", "--clear"):
        out(False, "użycie: sudo adres.py --apply|--clear")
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
