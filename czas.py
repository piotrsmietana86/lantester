"""Zgodność czasu w sieci (bez roota, na żądanie: DNS i porty · X; prośba Piotra 2026-12-24).

Kamery, rejestratory i centrale alarmowe z błędnym zegarem mają nagrania i zdarzenia ze złą godziną. Tester pyta (NTP, UDP 123):
  - serwery czasu z internetu – wzorzec (mediana, żeby jeden zły serwer go nie przesunął),
  - serwer podany przez DHCP (opcja 42), bramę i DNS z tej samej podsieci – czy podają czas i czy jest dobry.
Różnice są liczone między serwerami, więc zegar testera (bez baterii, bywa zły) nie ma na nie wpływu.

  python3 czas.py [ADRES…]     wynik jako JSON; adresy = serwery w sieci lokalnej
"""
import concurrent.futures as cf
import json
import os
import socket
import statistics
import struct
import sys
import time

PUBLIC = [("162.159.200.1", "Cloudflare"), ("tempus1.gum.gov.pl", "GUM, polski wzorzec"), ("pool.ntp.org", "pool.ntp.org")]
CLOCK_OK = "/run/systemd/timesync/synchronized"
NTP_EPOCH = 2208988800
WARN_S = 1.0                        # serwer w sieci odchylony bardziej = uwaga


def fmt_off(s):
    """Różnica czasu słowami: „12 ms”, „3,4 s”, „5 min”, „2 godz.”, „20 dni”; bez znaku."""
    s = abs(s)
    if s < 0.9995:
        return f"{s * 1000:.0f} ms"
    if s < 120:
        return f"{s:.1f} s".replace(".", ",")
    if s < 7200:
        return f"{s / 60:.0f} min"
    if s < 172800:
        return f"{s / 3600:.1f}".replace(".0", "").replace(".", ",") + " godz."
    if s < 730 * 86400:
        return f"{s / 86400:.0f} dni"
    return f"{s / 86400 / 365.25:.0f} lat"


def _ts(b):
    sec, frac = struct.unpack(">II", b)
    return sec + (1 << 32 if sec < 1 << 31 else 0) - NTP_EPOCH + frac / 2**32      # po 2036 r. licznik zaczyna od zera


def query(host, port=123, count=4, timeout=1.5):
    """Jeden serwer: {"offset": serwer − tester [s], "delay_ms", "stratum", "leap"} z najszybszej odpowiedzi albo None."""
    best = None
    try:
        ip = socket.gethostbyname(host)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(timeout)
            s.connect((ip, port))
            for i in range(count):
                cookie = os.urandom(8)                # zamiast prawdziwego czasu testera; serwer odsyła go w odpowiedzi
                wall, t0 = time.time(), time.monotonic()
                s.send(b"\x23" + bytes(39) + cookie)
                while True:
                    try:
                        d = s.recv(512)
                    except TimeoutError:
                        d = None
                        break
                    rtt = time.monotonic() - t0
                    if len(d) >= 48 and d[0] & 7 == 4 and d[24:32] == cookie:
                        break
                if d is None:
                    if best is None and i:            # dwa razy cisza – nie jest serwerem czasu
                        break
                    continue
                t2, t3 = _ts(d[32:40]), _ts(d[40:48])
                r = {"ip": ip, "offset": ((t2 - wall) + (t3 - wall - rtt)) / 2, "delay_ms": round(max(0.0, rtt - (t3 - t2)) * 1000, 1),
                     "stratum": d[1], "leap": d[0] >> 6}
                if best is None or r["delay_ms"] < best["delay_ms"]:
                    best = r
                if not d[1]:                          # stopień 0 = serwer prosi, żeby nie pytać
                    break
                time.sleep(0.1)
    except OSError:
        pass
    return best


def good(r):
    """Serwer sam ma ustawiony czas (inaczej podaje byle co i to przyznaje)."""
    return bool(r) and r["leap"] != 3 and 0 < r["stratum"] < 16


def judge(local, public, clock_ok):
    """Ocena bez sieci. local: [(adres, opis, z DHCP?, wynik)], public: [(nazwa, opis, wynik)]."""
    ref = [r["offset"] for _, _, r in public if good(r)]
    warn, notes, rows = [], [], []
    if ref:
        base, base_txt = statistics.median(ref), f"internet, serwery: {len(ref)}"
    elif clock_ok:
        base, base_txt = 0.0, "zegar testera, ustawiony wcześniej z internetu"
    else:
        base, base_txt = None, None
    usable = False
    for addr, what, dhcp, r in local:
        row = {"server": addr, "name": what, "local": True, "dhcp": dhcp}
        if not r:
            if not dhcp:
                continue                              # brama nie musi być serwerem czasu
            row["text"] = "nie odpowiada"
            warn.append(f"DHCP podaje serwer czasu {addr}, ale on nie odpowiada")
        elif not good(r):
            row["text"] = "odpowiada, ale sam nie ma ustawionego czasu"
            warn.append(f"serwer czasu {addr} sam nie ma ustawionego czasu – urządzenia mogą go nie przyjąć")
        elif base is None:
            usable = True
            row["text"] = "odpowiada, brak wzorca do porównania"
        else:
            off = r["offset"] - base
            row["offset_s"] = round(off, 4)
            if abs(off) > WARN_S:
                row["text"] = f"{'spieszy się' if off > 0 else 'spóźnia się'} o {fmt_off(off)}"
                warn.append(f"serwer czasu {addr} {row['text']}")
            else:
                usable = True
                row["text"] = f"zgodny, różnica {fmt_off(off)}"
        rows.append(row)
    for name, what, r in public:
        row = {"server": name, "name": what, "local": False}
        if good(r):
            row.update(offset_s=round(r["offset"] - base, 4), text=f"odpowiada, {r['delay_ms']:.0f} ms")
        else:
            row["text"] = "nie odpowiada"
        rows.append(row)
    if not ref:
        if usable:
            notes.append("serwery czasu z internetu nie odpowiadają, ale działa serwer w sieci – w urządzeniach ustawić właśnie jego")
        else:
            warn.append("urządzenia nie mają skąd wziąć czasu: internetowe serwery nie odpowiadają (UDP 123), a w sieci nie ma dobrego")
    tester = round(-statistics.median(ref), 3) if ref else None
    return {"rows": rows, "warnings": warn, "notes": notes, "base": base_txt, "tester_s": tester, "status": "UWAGA" if warn else "OK"}


def check(local):
    """local: [(adres, opis, z DHCP?)]"""
    t0 = time.monotonic()
    with cf.ThreadPoolExecutor(len(local) + len(PUBLIC)) as ex:
        lo = [(a, d, dh, ex.submit(query, a)) for a, d, dh in local]
        pu = [(a, d, ex.submit(query, a)) for a, d in PUBLIC]
        r = judge([(a, d, dh, f.result()) for a, d, dh, f in lo], [(a, d, f.result()) for a, d, f in pu], os.path.exists(CLOCK_OK))
    return {**r, "time": time.strftime("%Y-%m-%d %H:%M:%S"), "duration_s": round(time.monotonic() - t0, 1)}


if __name__ == "__main__":
    print(json.dumps(check([(a, "podany", True) for a in sys.argv[1:]]), ensure_ascii=False, indent=1))
