#!/usr/bin/env python3
"""Sprawdza ocenę linku 100 Mb/s (port czy kabel, LLDP) i sieci bez bramy – bez sprzętu i bez roota: python3 testy/test_port100.py"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import lan_autotest as L  # noqa: E402

ALL = {10: "10baseT/Half 10baseT/Full", 100: "100baseT/Half 100baseT/Full", 1000: "1000baseT/Full"}


def ethtool(speed, partner, duplex="Full"):
    modes = lambda s: "\n\t                        ".join(ALL[x] for x in s)      # noqa: E731
    return (f"Settings for eth0:\n\tAdvertised link modes:  {modes((10, 100, 1000))}\n\tAdvertised pause frame use: No\n"
            f"\tLink partner advertised link modes:  {modes(partner)}\n\tLink partner advertised pause frame use: No\n"
            f"\tSpeed: {speed}Mb/s\n\tDuplex: {duplex}\n\tAuto-negotiation: on\n\tLink detected: yes\n")


def ctx(**kw):
    c = L.Ctx.__new__(L.Ctx)
    c.__dict__.update(dict(ifname="eth0", ip="10.0.0.5", prefix=24, gateway="10.0.0.1", dns=[], dns_link=[], dhcp_opts={},
                           partner_1000=None, port_limit=None), **kw)
    return c


def port(speed, partner, probe, adv=(), now=None, duplex="Full"):
    """Wynik (Link, Autonegocjacja) dla podanego linku, próby kabla i LLDP switcha."""
    L.run = lambda cmd, timeout=15: (0, ethtool(speed, partner, duplex)) if cmd[1] == "eth0" else (1, "")
    c = ctx(partner_1000=probe)
    link, an = L.t_link(c), L.t_autoneg(c)
    L.check_port_speed(link, an, L.Result("L2", "Switch (LLDP)", L.OK, "", {"_port_adv": list(adv), "_port_now": now}))
    link.short = L.shorten(link)
    assert all(len(x) <= 20 for x in link.short.split("\n")), link.short
    return link, an


bad = 0


def check(name, got, want):
    global bad
    bad += got != want
    print("ok " if got == want else "ŹLE", name, "" if got == want else f"– jest {got}, ma być {want}")


st = lambda p: (p[0].status, p[1].status)      # noqa: E731
OK, WARN, FAIL, SKIP = L.OK, L.WARN, L.FAIL, L.SKIP
G, F = (10, 100, 1000), (10, 100)
check("1 Gb/s", st(port(1000, G, None)), (OK, OK))
check("port 100, bez LLDP", st(port(100, F, False)), (OK, OK))
check("port 100, LLDP potwierdza", st(port(100, F, False, F, 100)), (OK, OK))
check("port 100, próba kabla nieudana", st(port(100, F, None)), (WARN, WARN))
check("port 100, LLDP mówi 1000", st(port(100, F, False, G, 100)), (WARN, WARN))
check("LLDP z dalszego switcha", st(port(100, F, False, G, 1000)), (OK, OK))
check("zły kabel, LLDP 1000", st(port(100, F, True, G, 100)), (WARN, WARN))
check("zły kabel, LLDP potwierdza", "potwierdza" in port(100, F, True, G, 100)[0].details.get("lldp_check", ""), True)
check("zły kabel, LLDP po zejściu 100", st(port(100, F, True, F, 100)), (WARN, WARN))
check("zły kabel, bez sprzecznego dopisku", "lldp_check" in port(100, F, True, F, 100)[0].details, False)
check("10 Mb/s", st(port(10, (10,), False)), (WARN, WARN))
check("półdupleks", port(100, F, False, duplex="Half")[0].status, FAIL)

for t, w in (("10Base-T", 10), ("1000BaseTFD - Four-pair", 1000), ("10GigBaseT", 10000), ("unknown", None), (None, None)):
    check(f"prędkość z „{t}”", L._mbps(t), w)

check("brama jest", ctx().no_uplink, None)
check("sieć zamknięta", ctx(gateway=None).no_uplink, "brama")
check("sieć zamknięta z DNS w środku", ctx(gateway=None, dns_link=["10.0.0.2"]).no_uplink, "brama")
check("brak bramy, DNS z internetu", ctx(gateway=None, dns_link=["8.8.8.8"]).no_uplink, None)
check("DHCP podał bramę, trasy nie ma", ctx(gateway=None, dhcp_opts={"routers": "10.0.0.1"}).no_uplink, None)
check("bez adresu", ctx(ip=None, gateway=None).no_uplink, "adres")
check("adres 169.254", ctx(ip="169.254.3.4", prefix=16, gateway=None).no_uplink, "adres")
for fn in (L.t_gateway, L.t_internet, L.t_dns_tcp):
    check(f"{fn.__name__} w sieci zamkniętej", fn(ctx(gateway=None)).status, SKIP)
check("brak bramy to błąd, gdy powinna być", L.t_gateway(ctx(gateway=None, dns_link=["8.8.8.8"])).status, FAIL)
L.dhcp_probe, L.pppoe_probe = (lambda i: ([], 5)), (lambda i: [])
check("brak DHCP w sieci zamkniętej", L.t_dhcp_servers(ctx(gateway=None)).status, SKIP)
check("brak DHCP w zwykłej sieci", L.t_dhcp_servers(ctx()).status, FAIL)
check("brak DHCP i adresu", L.t_dhcp_servers(ctx(ip=None, gateway=None)).status, FAIL)
print("wszystko dobrze" if not bad else f"błędów: {bad}")
sys.exit(bool(bad))
