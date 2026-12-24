#!/usr/bin/env python3
"""Zgodność czasu (czas.py), zegar urządzenia i wiek oprogramowania (wiek.py) – bez sprzętu i roota, na udawanych serwerach:
python3 testy/test_czas.py"""
import http.server
import os
import socket
import struct
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import czas  # noqa: E402
import producenci  # noqa: E402
import uslugi  # noqa: E402
import wiek  # noqa: E402

bad = 0


def check(name, got, want):
    global bad
    bad += got != want
    print("ok " if got == want else "ŹLE", name, "" if got == want else f"– jest {got!r}, ma być {want!r}")


def ntp(off=0.0, stratum=2, leap=0, echo=True):
    """Udawany serwer czasu odchylony o `off` s; zwraca port."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))

    def loop():
        while True:
            d, a = s.recvfrom(512)
            t = time.time() + off + czas.NTP_EPOCH
            b = struct.pack(">II", int(t) & 0xFFFFFFFF, int(t % 1 * 2**32))
            s.sendto(bytes([leap << 6 | 4 << 3 | 4, stratum]) + bytes(22) + (d[40:48] if echo else bytes(8)) + b + b, a)
    threading.Thread(target=loop, daemon=True).start()
    return s.getsockname()[1]


ask = lambda **k: czas.query("127.0.0.1", ntp(**k), timeout=0.3)          # noqa: E731
r = {k: ask(off=v) for k, v in (("ok", 0.0), ("plus", 90.0), ("minus", -3600.0), ("1970", -time.time() + 100))}
check("serwer zgodny", abs(r["ok"]["offset"]) < 0.02, True)
check("serwer +90 s", abs(r["plus"]["offset"] - 90) < 0.02, True)
check("serwer −1 godz.", abs(r["minus"]["offset"] + 3600) < 0.02, True)
check("serwer z 1970 r.", abs(r["1970"]["offset"] + time.time() - 100) < 10, True)     # czas biegnie między próbami
check("cudza odpowiedź odrzucona", ask(echo=False), None)
check("cisza", czas.query("127.0.0.1", 1, timeout=0.2), None)
check("era po 2036 r.", round(czas._ts(struct.pack(">II", 10, 0))), 2**32 + 10 - czas.NTP_EPOCH)
unsync, kod = ask(stratum=16, leap=3), ask(stratum=0)
check("serwer bez czasu", (czas.good(unsync), czas.good(kod), czas.good(r["ok"])), (False, False, True))

pub = [("a", "a", r["ok"]), ("b", "b", r["ok"]), ("c", "c", None)]
none = [("a", "a", None)]
J = lambda local, p=pub, clk=True: czas.judge(local, p, clk)               # noqa: E731
st = lambda x: (x["status"], len(x["warnings"]), len(x["rows"]))           # noqa: E731
check("dobry serwer z DHCP", st(J([("1", "z DHCP", True, r["ok"])])), ("OK", 0, 4))
check("spieszy się", J([("1", "brama", False, r["plus"])])["warnings"], ["serwer czasu 1 spieszy się o 90,0 s"])
check("spóźnia się", J([("1", "brama", False, r["minus"])])["warnings"], ["serwer czasu 1 spóźnia się o 60 min"])
check("DHCP podaje martwy", st(J([("1", "z DHCP", True, None)])), ("UWAGA", 1, 4))
check("brama nie jest serwerem", st(J([("1", "brama", False, None)])), ("OK", 0, 3))
check("serwer przyznaje, że nie ma czasu", st(J([("1", "brama", False, unsync)])), ("UWAGA", 1, 4))
check("jeden zły publiczny nie psuje wzorca", J([("1", "", True, r["ok"])], [("a", "a", r["ok"]), ("b", "b", r["minus"]), ("c", "c", r["ok"])])["status"], "OK")
check("zły zegar testera nie szkodzi", J([("1", "", True, r["plus"])], [("a", "a", r["plus"])], False)["status"], "OK")
check("…i jest pokazany", round(J([], [("a", "a", r["plus"])], False)["tester_s"]), -90)
check("bez internetu, serwer lokalny dobry", (J([("1", "", True, r["ok"])], none)["status"], len(J([("1", "", True, r["ok"])], none)["notes"])), ("OK", 1))
check("bez internetu i bez wzorca", J([("1", "", True, r["plus"])], none, False)["rows"][0]["text"], "odpowiada, brak wzorca do porównania")
check("nie ma skąd wziąć czasu", st(J([], none)), ("UWAGA", 1, 1))

yr = time.localtime().tm_year
check("data świeża", wiek.old((yr - 1, 1, 1)), None)
check("data stara", "ponad" in (wiek.old((yr - 6, 1, 1)) or ""), True)
check("data z przyszłości", wiek.old((yr + 1, 1, 1)), None)
check("data bzdurna", wiek.old((2015, 19, 77)), None)
check("UniFi AP", wiek.ubnt_date("BZ.mt7621.v6.5.28.14491.230127.2313"), (2023, 1, 27))
check("UniFi bez daty", wiek.ubnt_date("UDR.ipq5322.v4.0.6"), None)
check("RouterOS z datą", "2020" in (wiek.routeros("6.47 (stable) 2020-06-02 07:38:00") or ""), True)
check("RouterOS Winbox", "CVE-2018-14847" in (wiek.routeros("6.40.5 (stable)") or ""), True)
check("RouterOS 6.45", "2022" in (wiek.routeros("6.45.9 (long-term)") or ""), True)
check("RouterOS 6.49.18, 7.16, 6.48.7", [wiek.routeros(x) for x in ("6.49.18 (stable)", "7.16.1 (stable)", "6.48.7", "", None)], [None] * 5)
check("Cisco", "z 2013 r." in (wiek.from_descr("Cisco IOS Software, C2960 …\nCompiled Tue 14-May-13 12:57 by prod_rel_team") or ""), True)
check("jądro Linuksa", "z 2016 r." in (wiek.from_descr("Linux NVR 3.10.0 #1 SMP Thu Mar 3 11:07:33 CST 2016 armv7l") or ""), True)
check("opis bez daty", wiek.from_descr("USW-Flex-Mini, 2.1.6"), None)
S = lambda **k: len(wiek.from_service({"port": 1, **k}))                   # noqa: E731
check("Dropbear 2012 / 2024", (S(info="SSH-2.0-dropbear_2012.55"), S(info="SSH-2.0-dropbear_2024.86")), (1, 0))
check("OpenSSH 5.3 / 8.4 / 10.0", (S(info="SSH-2.0-OpenSSH_5.3"), S(info="SSH-2.0-OpenSSH_8.4p1 Debian"), S(info="SSH-2.0-OpenSSH_10.0")), (1, 0, 0))
check("IIS 7.5 / 10", (S(server="Microsoft-IIS/7.5"), S(server="Microsoft-IIS/10.0")), (1, 0))
check("Apache 2.2 / 2.4", (S(server="Apache/2.2.15 (CentOS)"), S(server="Apache/2.4.6")), (1, 0))
check("TLS 1.0 / 1.2", (S(cert={"tls": "TLSv1"}), S(cert={"tls": "TLSv1.2"})), (1, 0))
hik = producenci.hik_parse(b"<IPv4Address>10.0.0.9</IPv4Address><DeviceDescription>DS-1</DeviceDescription><SoftwareVersion>V5.4.5build 170124</SoftwareVersion>")
check("Hikvision jak dotąd", any("z 2017 r." in w for w in hik["warnings"]), True)


class H(http.server.BaseHTTPRequestHandler):
    off = 0

    def do_GET(self):
        self.wfile.write(b"HTTP/1.0 200 OK\r\nServer: Boa/0.94.13\r\nDate: " + time.strftime("%a, %d %b %Y %H:%M:%S GMT", time.gmtime(time.time() + H.off)).encode()
                         + b"\r\n\r\n<title>Kamera</title>")

    def log_message(self, *a):
        pass


web = http.server.HTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=web.serve_forever, daemon=True).start()
czas.CLOCK_OK = "/"                                                        # udajemy ustawiony zegar testera
for off, want in ((0, ("zgodny", False, False)), (-86400 * 400, ("spóźnia się o 400 dni", True, False)), (7200, ("spieszy się o 2 godz.", False, True)),
                  (30, ("spieszy się o 30,0 s", False, True))):
    H.off = off
    x = uslugi.probe_http("127.0.0.1", web.server_port)
    x["clock_off"] = off if off and abs(x["clock_off"] - off) <= 2 else x["clock_off"]      # nagłówek jest co do sekundy
    t, w, n = uslugi.device_clock([x])
    check(f"zegar kamery {off} s", (t, bool(w), bool(n)), want)
czas.CLOCK_OK = "/nie-ma"
check("zegar testera nieustawiony – bez oceny", uslugi.device_clock([x])[0], None)
check("Boa", len(wiek.from_service({**x, "port": 80})), 1)
print("wszystko dobrze" if not bad else f"błędów: {bad}")
sys.exit(bool(bad))
