#!/usr/bin/env python3
"""Udaje switch Cisco (CDP), Extreme (EDP) albo switch z PoE (LLDP) – do sprawdzania testera bez takiego sprzętu.

  sudo python3 testy/udawaj_switch.py cdp            (karta eno1, do Ctrl+C)
  sudo python3 testy/udawaj_switch.py edp -i eno1
  sudo python3 testy/udawaj_switch.py lldp --poe at  (PoE: at = 802.3at klasa 4, af = 802.3af, off = port PoE wyłączony,
                                                      bez = port bez PoE; w ramce też LLDP-MED, jak w Cisco/Aruba)
  sudo python3 testy/udawaj_switch.py lldp --mau kabel  (prędkości portu w LLDP: 1000 = port 1 Gb/s na 1000,
                                                      kabel = port 1 Gb/s pracuje na 100, 100 = port 100 Mb/s, bez = brak)

Co 5 s wysyła jedną ramkę ogłoszenia. Niczego w systemie nie zmienia.
"""
import argparse
import socket
import struct
import time


def checksum(b):
    b += b"\0" * (len(b) % 2)
    s = sum(struct.unpack(f">{len(b) // 2}H", b))
    while s >> 16:
        s = (s & 0xFFFF) + (s >> 16)
    return ~s & 0xFFFF


def cdp():
    def tlv(t, v):
        return struct.pack(">HH", t, len(v) + 4) + v
    version = (b"Cisco IOS Software, C2960X Software (C2960X-UNIVERSALK9-M), Version 15.2(7)E4, "
               b"RELEASE SOFTWARE (fc2)\nTechnical Support: http://www.cisco.com/techsupport")
    body = (tlv(0x01, b"SW-BIURO-1.firma.local")                             # nazwa
            + tlv(0x02, struct.pack(">IBBBH", 1, 1, 1, 0xCC, 4) + bytes([10, 20, 30, 2]))
            + tlv(0x03, b"GigabitEthernet1/0/12")
            + tlv(0x04, struct.pack(">I", 0x28))                             # switch, IGMP
            + tlv(0x05, version)
            + tlv(0x06, b"cisco WS-C2960X-48FPS-L")
            + tlv(0x0A, struct.pack(">H", 120))                              # natywny VLAN
            + tlv(0x0B, b"\x01"))                                            # pełny dupleks
    if len(body) % 2:                                    # Cisco liczy sumę nieparzystych ramek inaczej
        body += tlv(0x09, b"X")                                              # domena VTP
    pkt = struct.pack(">BBH", 2, 180, 0) + body
    pkt = pkt[:2] + struct.pack(">H", checksum(pkt)) + body
    return "01:00:0c:cc:cc:cc", b"\xaa\xaa\x03\x00\x00\x0c\x20\x00" + pkt


def edp(mac, seq):
    def tlv(t, v):
        return struct.pack(">BBH", 0x99, t, len(v) + 4) + v
    info = struct.pack(">HHH6s4B16s", 0, 11, 0, b"", 15, 3, 1, 4, b"")       # slot 1, port 12
    body = (tlv(0x02, info) + tlv(0x01, b"EXTREME-PIETRO-2\0")
            + tlv(0x05, struct.pack(">BBHI4s", 0, 0, 120, 0, bytes([10, 20, 30, 3])) + b"biuro\0")
            + tlv(0x00, b""))
    head = struct.pack(">BBHHHH6s", 1, 0, 16 + len(body), 0, seq, 0, mac)
    ck = checksum(head + body)
    return "00:e0:2b:00:00:00", (b"\xaa\xaa\x03\x00\xe0\x2b\x00\xbb" + head[:4]
                                 + struct.pack(">H", ck) + head[6:] + body)


# IEEE 802.3 MAC/PHY: bity prędkości proponowanych (RFC 3636, bit 0 = najstarszy) i typ MAU, na którym port pracuje
ADV = {10: 0x4000 | 0x2000, 100: 0x0800 | 0x0400, 1000: 0x0001}
MAU = {"1000": ((10, 100, 1000), 30), "kabel": ((10, 100, 1000), 16), "100": ((10, 100), 16)}


def lldp(mac, poe, mau="bez"):
    def tlv(t, v):
        return struct.pack(">H", (t << 9) | len(v)) + v

    def org(oui, sub, v):
        return tlv(127, bytes.fromhex(oui) + bytes([sub]) + v)
    body = (tlv(1, b"\x04" + mac) + tlv(2, b"\x05GigabitEthernet1/0/7") + tlv(3, struct.pack(">H", 120))
            + tlv(4, b"Biuro gniazdo 7") + tlv(5, b"SW-POE-TEST")
            + tlv(6, b"Udawany switch PoE (testy/udawaj_switch.py)")
            + tlv(7, struct.pack(">HH", 0x0004, 0x0004)))                        # most
    if poe != "bez":
        # IEEE 802.3 Power via MDI (+ rozszerzenie 802.3at): obsługa, para, klasa, typ/źródło/priorytet, moc 0,1 W
        on = poe != "off"
        sup = 0x01 | 0x02 | (0x04 if on else 0) | 0x08                       # PSE, obsługuje, włączone, wybór pary
        cls, typ, mw = {"at": (5, 0x00, 255), "af": (4, 0x80, 154), "off": (1, 0x00, 0)}[poe]
        body += org("00120f", 2, bytes([sup, 1, cls, typ | 0x10 | 0x03]) + struct.pack(">HH", mw, mw))
        # LLDP-MED: możliwości (sieć, PSE) i Extended Power-via-MDI (PSE, źródło główne, priorytet niski)
        body += org("0012bb", 1, struct.pack(">HB", 0x0009, 4))
        body += org("0012bb", 4, bytes([0x00 | 0x10 | 0x03]) + struct.pack(">H", mw))
    if mau != "bez":
        speeds, oper = MAU[mau]
        body += org("00120f", 1, bytes([0x03]) + struct.pack(">HH", sum(ADV[x] for x in speeds), oper))
    return "01:80:c2:00:00:0e", body + tlv(0, b"")


def main():
    ap = argparse.ArgumentParser(description="Udaje switch Cisco (CDP) lub Extreme (EDP)")
    ap.add_argument("protokol", choices=["cdp", "edp", "lldp"])
    ap.add_argument("--poe", choices=["at", "af", "off", "bez"], default="at", help="tylko lldp")
    ap.add_argument("--mau", choices=["1000", "kabel", "100", "bez"], default="bez", help="tylko lldp")
    ap.add_argument("-i", "--interface", default="eno1")
    a = ap.parse_args()
    s = socket.socket(socket.AF_PACKET, socket.SOCK_RAW)
    s.bind((a.interface, 0))
    mac = s.getsockname()[4]
    n = 0
    print(f"Udaję switch ({a.protokol.upper()}) na {a.interface}. Ctrl+C kończy.", flush=True)
    try:
        while True:
            if a.protokol == "lldp":
                dst, pkt = lldp(mac, a.poe, a.mau)
                head = struct.pack(">H", 0x88CC)
            else:
                dst, pkt = cdp() if a.protokol == "cdp" else edp(mac, n & 0xFFFF)
                head = struct.pack(">H", len(pkt))
            try:
                s.send(bytes.fromhex(dst.replace(":", "")) + mac + head + pkt)
                n += 1
                print(f"\rwysłane ramki: {n} ", end="", flush=True)
            except OSError as e:                         # np. kabel jeszcze niewpięty
                print(f"\rczekam na kabel ({e.strerror}) ", end="", flush=True)
            time.sleep(5)
    except KeyboardInterrupt:
        print("\nKoniec.")


if __name__ == "__main__":
    main()
