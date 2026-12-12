#!/usr/bin/env python3
"""Udaje switch Cisco (CDP) albo Extreme (EDP) – do sprawdzania testera bez takiego sprzętu.

  sudo python3 testy/udawaj_switch.py cdp            (karta eno1, do Ctrl+C)
  sudo python3 testy/udawaj_switch.py edp -i eno1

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


def main():
    ap = argparse.ArgumentParser(description="Udaje switch Cisco (CDP) lub Extreme (EDP)")
    ap.add_argument("protokol", choices=["cdp", "edp"])
    ap.add_argument("-i", "--interface", default="eno1")
    a = ap.parse_args()
    s = socket.socket(socket.AF_PACKET, socket.SOCK_RAW)
    s.bind((a.interface, 0))
    mac = s.getsockname()[4]
    n = 0
    print(f"Udaję switch ({a.protokol.upper()}) na {a.interface}. Ctrl+C kończy.", flush=True)
    try:
        while True:
            dst, pkt = cdp() if a.protokol == "cdp" else edp(mac, n & 0xFFFF)
            try:
                s.send(bytes.fromhex(dst.replace(":", "")) + mac + struct.pack(">H", len(pkt)) + pkt)
                n += 1
                print(f"\rwysłane ramki: {n} ", end="", flush=True)
            except OSError as e:                         # np. kabel jeszcze niewpięty
                print(f"\rczekam na kabel ({e.strerror}) ", end="", flush=True)
            time.sleep(5)
    except KeyboardInterrupt:
        print("\nKoniec.")


if __name__ == "__main__":
    main()
