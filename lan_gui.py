#!/usr/bin/env python3
"""
Tester sieci – interfejs graficzny (PySide6 / Qt 6) na ekran 640×480 PocketTerm35.

Uruchomienie:   python3 /opt/lantester/lan_gui.py            (pełny ekran)
                python3 /opt/lantester/lan_gui.py --window   (okno, do testów)

Sterowanie:
  ekran główny     1 / 2 / 3 albo dotyk   – LAN / Wi-Fi / Bluetooth, R – powtórz test LAN,
                   S – zapisz wynik pod nazwą gniazda, G – lista gniazd i wysyłka na GitHub,
                   P – długi ping bramy i internetu z wykresem (też na wynikach LAN),
                   T – prędkość: internet albo iperf3 w sieci lokalnej (też na wynikach LAN)
                   N – nagrywanie ruchu do pliku dla Wiresharka (też na wynikach LAN)
                   (po wpięciu kabla test LAN rusza sam, wynik jest na kafelku LAN)
  lista wyników    ↑ ↓ wybór, → lub Enter – szczegóły, R – powtórz, S – zapisz raport
  wszędzie         ← lub Esc – wstecz, Ctrl+Q – zamknij

Testy wykonuje lan_autotest.py jako root (przez regułę sudo z install.sh),
a ten program działa jako zwykły użytkownik i tylko wyświetla wyniki.
"""

import fcntl
import glob
import html
import ipaddress
import json
import os
import re
import select
import signal
import socket
import subprocess
import sys
import termios
import threading
import time

from PySide6.QtCore import QEvent, QLockFile, QObject, QProcess, QRectF, QSize, QSocketNotifier, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QKeyEvent, QKeySequence, QPainter, QPen, QShortcut
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
    QMainWindow, QProgressBar, QPushButton, QScrollArea, QScroller,
    QSizePolicy, QStackedWidget, QVBoxLayout, QWidget,
)

import aktualizacje
import cele
import czas
import izolacja
import dlugi_ping
import nagrywanie
import pomiary
import raport_pdf
import sejf
import nazwy
import spis
import uslugi
import producenci
import rodzaj
from pomiary import fmt_long

HERE = os.path.dirname(os.path.abspath(__file__))
IFNAME = "eth0"
AUTO_TEST = True                       # autotest sam startuje po podłączeniu kabla
BASELINE_FILE = "/tmp/lantester-linkup.json"
COUNTER_KEYS = ["rx_crc_errors", "rx_errors", "rx_dropped", "rx_frame_errors",
                "rx_length_errors", "tx_errors", "tx_dropped", "collisions"]
BAT_WARN, BAT_CRIT, BAT_CRIT_V = 26, 8, 3.40   # %, %, V surowo (przy 5% zasilanie padało, zanim system się zamknął)
# Ostrzeżenie przy 26% surowo = ok. 15% na ekranie: zostaje ok. 25 min z włączonym ekranem, 35 min ze zgaszonym
# (przy 15% surowo było tylko ok. 10 min).
# Rozładowywane ogniwo ma przy 15–30% 3,47–3,70 V (więcej przy zgaszonym ekranie), ładowane przy ≤ 20% ok. 3,72–3,95 V –
# progi się zazębiają, dlatego bat_state patrzy też na trend i skok napięcia.
# Procent z miernika i jego trend rosną dopiero po kilku minutach, a napięcie – od razu.
BAT_CHARGE_V, BAT_CHARGE_SOC = 3.60, BAT_WARN + 5      # w całym zakresie ostrzeżenia, żeby nie straszyć przy starcie na ładowarce
# Miernik zgaduje procent z samego napięcia i myli się do ok. 8 punktów (w środku skali za wolno, poniżej 30% za szybko).
# Poprawka z dwóch pełnych rozładowań 2026-12-14/15 (ekran włączony i zgaszony – wyszło prawie to samo):
# surowe wskazanie → ile zostało czasu pracy do wyłączenia przy 8%. ≥ 93% = pełna (ładowarka kończy na 4,18 V).
BAT_MAP = [(8, 0), (10, 1.9), (15, 5.6), (20, 9.8), (25, 14.2), (30, 19.1), (35, 24.1), (40, 29.7), (45, 35.5),
           (50, 41.4), (55, 48.1), (60, 55.4), (65, 64.6), (70, 72.8), (75, 80.1), (80, 86.2), (85, 91.2),
           (90, 95.4), (93, 100)]
BAT_JUMP_V = 0.10                      # podłączenie ładowarki podnosi napięcie o ok. 0,3 V, koniec testu najwyżej o 0,04 V
SHUTDOWN_COUNTDOWN_S = 30
UPDATE_REMIND_S = 14 * 86400            # po tylu dniach bez sprawdzenia kafelek Ustawienia przypomina o aktualizacjach
UPDATE_MIN_BAT = 60                    # % baterii potrzebny do instalacji bez ładowarki
WIFI_IDLE_OFF_S = 300                  # tyle bez dotykania na ekranach Wi-Fi i radio gaśnie (bateria 2026-12-20); Wi-Fi wraca samo przy teście/skanie
WALK_IDLE_OFF_S = 900                  # obchód z Wi-Fi: tyle bez dotykania i kończy się sam (radio nie może chodzić do pustej baterii)
WIFI_OFF_DELAY_S = 10                  # tyle po wyjściu z trybu Wi-Fi radio jeszcze działa
BT_OFF_DELAY_S = 10                    # tyle po skanie Bluetooth radio BT jeszcze działa
# Wyświetlacz pokazuje obraz ok. 3 s po włączeniu (zmierzone 2026-12-15: 5 s wygaszenia → obraz po ok. 8 s).
# Do tego czasu dotyk i klawisze tylko budzą – inaczej klika się w niewidoczny ekran.
WAKE_IGNORE_S = 4.0
IDLE_DARK_S = 180                      # na baterii ekran gaśnie po tylu sekundach bez dotykania (21% poboru)
SETTINGS = os.path.expanduser("~/.config/lantester/ustawienia.json")   # jawne: tylko ustawienia testera, bez danych klienta
DARK_CHOICES = (60, 180, 300, 600, 0)  # wygaszanie na baterii; 0 = nigdy
# Ekran (prośba Piotra 2026-12-19): jasność podstawowa, oszczędna i czas przejścia w tryb oszczędny (na baterii)
BRIGHT_CHOICES = (30, 40, 50, 60, 70, 80, 90, 100)
ECO_BRIGHT_CHOICES = (5, 10, 15, 20, 30, 40, 50)
ECO_CHOICES = (30, 60, 120, 180, 300, 0)              # 0 = nigdy
SETTINGS_DEFAULT = {"dark_s": IDLE_DARK_S, "bright": 80, "eco_bright": 20, "eco_s": 60}
SETTINGS_CHOICES = {"dark_s": DARK_CHOICES, "bright": BRIGHT_CHOICES, "eco_bright": ECO_BRIGHT_CHOICES, "eco_s": ECO_CHOICES}
KBD_TTY = "/dev/ttyACM0"               # port programu klawiatury (system/klawiatura): tam jest sterowanie podświetleniem


def load_settings():
    try:
        with open(SETTINGS) as f:
            d = json.load(f)
        if not isinstance(d, dict):
            d = {}
    except (OSError, ValueError):
        d = {}
    return {k: d[k] if d.get(k) in SETTINGS_CHOICES[k] else v for k, v in SETTINGS_DEFAULT.items()}


def kbd_backlight(percent):
    """Ustawia podświetlenie ekranu przez program klawiatury: „B<n>” → „PT35 B=<n>”. Zwraca ustawiony procent albo None
    (brak klawiatury, fabryczny program bez tej funkcji, port zajęty wgrywaniem). Najwyżej ok. 0,3 s."""
    try:
        fd = os.open(KBD_TTY, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)         # pt35-kbd trzyma blokadę w czasie wgrywania
        a = termios.tcgetattr(fd)
        a[0] = a[1] = a[3] = 0                                  # surowo, bez echa: echo zapycha klawiaturze bufor
        a[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
        a[4] = a[5] = termios.B115200                           # nigdy 1200 bodów (tryb wgrywania RP2040)
        termios.tcsetattr(fd, termios.TCSANOW, a)
        termios.tcflush(fd, termios.TCIFLUSH)
        os.write(fd, f"B{int(percent)}\n".encode())
        buf, end = b"", time.monotonic() + 0.3
        while time.monotonic() < end:
            m = re.search(rb"PT35 B=(\d+)\r?\n", buf)
            if m:
                return int(m.group(1))
            if select.select([fd], [], [], 0.05)[0]:
                buf += os.read(fd, 256)
        return None
    except OSError:
        return None
    finally:
        os.close(fd)


def save_settings(d):
    os.makedirs(os.path.dirname(SETTINGS), exist_ok=True)
    with open(SETTINGS + ".tmp", "w") as f:
        json.dump(d, f)
    os.replace(SETTINGS + ".tmp", SETTINGS)


def dark_text(sec):
    return "nigdy" if not sec else f"{sec} s" if sec < 60 else f"{sec // 60} min"
DARK_NOTICE_S, DARK_S = 4, 30          # komunikat, potem wygaszony ekran (skan Bluetooth)
DARK_WIFI_S = 60                       # test Wi-Fi: ekran wraca po pomiarach, najpóźniej po tym czasie
WIFI_L34 = range(7, 12)                # testy Wi-Fi czułe na zakłócenia: Adres IP … DNS i porty
EVENT_LOG = os.path.expanduser("~/.local/state/lantester/events.log")


def log_event(msg):
    """Krótki dziennik zdarzeń (bateria, link, wyłączenie) – trwały, z fsync."""
    try:
        os.makedirs(os.path.dirname(EVENT_LOG), exist_ok=True)
        with open(EVENT_LOG, "a") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
            f.flush()
            os.fsync(f.fileno())
        if os.path.getsize(EVENT_LOG) > 200_000:                 # przytnij do ~ostatnich wpisów
            with open(EVENT_LOG) as f:
                tail = f.readlines()[-1000:]
            with open(EVENT_LOG, "w") as f:
                f.writelines(tail)
    except OSError:
        pass
ENGINE = os.path.join(HERE, "lan_autotest.py")
RADIO = os.path.join(HERE, "radio_autotest.py")
GONE = os.path.join(HERE, "zniknelo.py")        # „Co zniknęło?” (root): kto przestał odpowiadać po odłączeniu czegoś
WATCH = os.path.join(HERE, "czuwanie.py")       # czuwanie (root): zdarzenia w sieci przez godziny
ADDR = os.path.join(HERE, "adres.py")          # stały adres w sieci bez DHCP (root, --apply / --clear)
ADDR_IDX = 7                                        # „Adres IP”
ARP_IDX = 6                                         # „Sąsiedzi (ARP)” w planie testu LAN
PINGER = os.path.join(HERE, "dlugi_ping.py")       # bez roota
SPEED = os.path.join(HERE, "predkosc.py")          # bez roota
RECORDER = os.path.join(HERE, "nagrywanie.py")     # bez roota (sam tcpdump przez sudo)
WIFI_IF = "wlan0"
TMP_CON = "lantester-tmp"
UPDATER = os.path.join(HERE, "aktualizacje.py")
ENGINE_CMD = {"lan": [ENGINE, "--stream"], "wifi": [RADIO, "--wifi-stream"]}
CLOCK_OK = "/run/systemd/timesync/synchronized"      # powstaje, gdy zegar ustawił się z internetu
REPORT_DIR = os.path.expanduser("~/raporty")

# ------------------------------------------------------------------ wygląd
BG, PANEL, PANEL2, LINE = "#0d1117", "#161b22", "#1b2430", "#262e38"
TEXT, MUTED, ACCENT = "#e6edf3", "#9aa7b4", "#4493f8"
STATUS_BG = {"OK": "#3fb950", "UWAGA": "#d29922", "BŁĄD": "#f85149",
             "POMINIĘTO": "#6e7b88", "…": "#30363d"}
MONO = "DejaVu Sans Mono"

QSS = f"""
* {{ color: {TEXT}; font-size: 14px; }}
QMainWindow, QWidget#page {{ background: {BG}; }}
QLabel#muted {{ color: {MUTED}; }}
QFrame#bar {{ background: {PANEL}; border-bottom: 1px solid {LINE}; }}
QFrame#foot {{ background: {PANEL}; border-top: 1px solid {LINE}; }}
QPushButton {{ background: {PANEL2}; border: 1px solid #2d3743; border-radius: 8px;
              padding: 6px 14px; }}
QPushButton:pressed {{ background: #243246; }}
QPushButton#back {{ background: transparent; border: none; color: {MUTED};
                   font-size: 16px; padding: 6px 10px 6px 14px; }}
QPushButton#tile {{ background: {PANEL}; border: 1px solid #2d3743; border-radius: 12px;
                   font-size: 26px; font-weight: 600; }}
QPushButton#tile:focus {{ border: 2px solid {ACCENT}; background: {PANEL2}; outline: none; }}
QPushButton {{ outline: none; }}
QListWidget {{ background: {BG}; border: none; outline: none; }}
QListWidget::item {{ border-bottom: 1px solid #212932; }}
QListWidget::item:selected {{ background: #1b2a3d; }}
QScrollArea {{ background: {BG}; border: none; }}
QToolTip {{ background: {PANEL}; color: {TEXT}; border: 1px solid #3a4552; padding: 4px 8px;
           font-size: 13px; }}
QScrollBar:vertical {{ width: 6px; background: {BG}; }}
QScrollBar::handle:vertical {{ background: #3a4552; border-radius: 3px; }}
"""

LABELS = {  # polskie nazwy pól w szczegółach
    "speed": "Prędkość", "duplex": "Dupleks", "link": "Link", "auto_negotiation": "Autonegocjacja",
    "mdix": "MDI-X", "partner_modes": "Tryby partnera", "note": "Uwaga",
    "rx_crc_errors": "Błędy CRC", "rx_errors": "Błędy odbioru", "rx_dropped": "Odrzucone (rx)",
    "rx_frame_errors": "Błędy ramek", "rx_length_errors": "Błędy długości",
    "tx_errors": "Błędy nadawania", "tx_dropped": "Odrzucone (tx)", "collisions": "Kolizje",
    "carrier_changes": "Zmiany linku", "protocol": "Protokół", "system_name": "Nazwa switcha", "chassis_mac": "MAC switcha",
    "own_frames": "Ramki switcha", "switch_vlans": "VLAN-y switcha",
    "also_heard": "Słychać też",
    "system_description": "Opis switcha", "port_id": "ID portu", "port_id_type": "Typ ID portu",
    "port_description": "Opis portu", "pvid": "VLAN portu (PVID)",
    "mgmt_ip": "Adres zarządzania", "capabilities": "Możliwości", "ttl": "TTL",
    "tagged_vlans_seen": "Widoczne tagi VLAN", "dhcp_servers": "Serwery DHCP",
    "lease_from": "Adres testera dał", "mikrotik": "Słychać MikroTika", "probes": "Wysłane zapytania", "probe_s": "Czas sondy [s]", "hosts": "Urządzenia",
    "duplicates": "Konflikty IP", "ip": "Adres IP", "prefix": "Maska (prefiks)",
    "gateway": "Brama", "dns": "Serwery DNS", "dhcp_server": "Serwer DHCP",
    "lease_s": "Dzierżawa [s]", "domain": "Domena", "loss_pct": "Straty [%]",
    "min_ms": "Min [ms]", "avg_ms": "Średnio [ms]", "max_ms": "Maks [ms]",
    "jitter_ms": "Jitter [ms]", "target": "Cel",
    "ext_ip": "Adres w internecie", "operator": "Operator", "ext_name": "Nazwa tego adresu", "nat": "NAT",
    "outages": "Przerwy od najnowszej", "trace": "Droga do internetu", "trace_end": "Koniec drogi", "last_hop": "Ostatni odpowiada",
    "poe": "PoE (wg switcha)", "port_speed": "Prędkość portu (wg switcha)", "port_note": "Port", "cable_note": "Kabel",
    "lldp_check": "Co mówi LLDP", "firmware_age": "Wiek oprogramowania", "ntp": "Serwery czasu (z DHCP)",
    "kinds": "Rodzaje urządzeń",
    "dot1x": "802.1X", "dot1x_text": "Komunikat switcha", "dot1x_note": "Co to znaczy",
    "l2_rate": "Ramki do wszystkich", "l2_top": "Najwięcej wysyła", "l2_loop": "Pętla",
    "heard_nets": "Znalezione sieci", "found": "Urządzenia (bez adresu testera)", "found_note": "Jak szukano", "proposal": "Proponowany adres", "proposal_gw": "Proponowana brama",
    "port_label": "Port", "port_source": "Źródło numeru portu", "stp_bridge": "Most STP (MAC)",
    "stp_port": "Port wg STP", "stp_root": "Most główny STP", "stp_role": "Rola portu STP",
    "stp_version": "Wersja STP", "period": "Okres liczenia",
    "sent": "Wysłano pakietów", "lost_seq": "Zgubione (nr pakietu)",
    "eee_local": "EEE na testerze", "eee_partner": "EEE oferowane przez switch",
    "v6_routers": "Routery IPv6", "v6_prefix": "Pula adresów", "v6_dns": "DNS z ogłoszenia", "v6_mtu": "MTU",
    "pppoe": "Łącze PPPoE (odpowiedź)", "dhcp6": "Serwery DHCPv6", "dhcp6_note": "Uwaga o DHCPv6",
    "v6_addr": "Adres testera", "v6_tcp": "Strona po IPv6", "v6_big": "Duże pakiety", "big4": "Duże pakiety (IPv4)", "mtu4": "Największy pakiet [B]",
    "rec_file": "Plik", "rec_len": "Czas", "rec_kinds": "Rodzaje ruchu", "rec_devs": "Kto nadaje", "rec_lost": "Zgubione pakiety",
    "rec_bcast": "Rozgłoszenia", "rec_own": "Ruch testera",
    # Wi-Fi
    "signal_dbm": "Sygnał [dBm]", "signal_avg_dbm": "Sygnał średni [dBm]", "quality": "Ocena",
    "tx_rate": "Nadawanie", "rx_rate": "Odbiór", "tx_retries": "Powtórzenia (tx)",
    "tx_failed": "Nieudane (tx)", "retry_pct": "Powtórzenia [%]", "channel": "Kanał",
    "band": "Pasmo", "freq_mhz": "Częstotliwość [MHz]", "width_mhz": "Szerokość [MHz]",
    "bssid": "BSSID (adres AP)", "ap_vendor": "Producent AP", "standard": "Standard",
    "beacon_int": "Interwał beacon [TU]", "dtim": "DTIM", "neighbours_same_channel": "Inne AP na kanale",
    "neighbours_strong": "…w tym silne (≥ −75 dBm)", "stations": "Klienci AP",
    "utilization_pct": "Zajętość kanału [%]", "security": "Zabezpieczenia", "pmf": "Ochrona ramek (PMF)",
    "tkip": "TKIP (stary szyfr)", "wps": "WPS", "warnings": "Ostrzeżenia", "suspects": "Podszywanie?",
    "other_aps": "Inne AP tej sieci", "roaming_kvr": "Roaming 802.11k/v/r",
    "ssid": "Nazwa sieci (SSID)", "signal": "Sygnał [dBm]", "freq": "Częstotliwość [MHz]",
    "width": "Szerokość [MHz]", "vendor": "Producent", "hidden": "Ukryta", "connected": "Połączony",
    "k": "802.11k", "v": "802.11v", "r": "802.11r", "connect_s": "Czas łączenia [s]",
    # Bluetooth
    "mac": "Adres", "name": "Nazwa", "rssi": "Sygnał [dBm]", "address_type": "Rodzaj adresu",
    "kind": "Typ urządzenia", "company": "Producent (z ogłoszenia)", "paired": "Sparowany",
    "screen": "Ekran podczas pomiaru", "bt_type": "Rodzaj Bluetooth", "tx_power": "Moc nadawania", "services": "Usługi",
    "power_save": "Oszczędzanie energii Wi-Fi", "bt_during_test": "Bluetooth", "drop_note": "Uwaga do „drop”",
}


WORDS = {"yes": "tak", "no": "nie", "on": "wł.", "off": "wył.", "unknown": "nieznany",
         "full": "pełny (full)", "half": "połówkowy (half)"}


def num(v, dec=1):
    """Liczba z polskim przecinkiem."""
    return f"{v:.{dec}f}".replace(".", ",") if isinstance(v, (int, float)) else str(v)


def fmt_dur(s):
    return "< 0,1 s" if not s or s < 0.1 else num(s) + " s"


def fmt_size(b):
    return f"{b / 1e9:.2f} GB".replace(".", ",") if b >= 1e9 else num(b / 1e6) + " MB" if b >= 1e5 else f"{b / 1e3:.0f} kB"


def fmt_count(n):
    return f"{n:,}".replace(",", " ")


def fmt_clock(s):
    s = int(s)
    return f"{s // 3600}:{s // 60 % 60:02}:{s % 60:02}" if s >= 3600 else f"{s // 60}:{s % 60:02}"


def record_status(r):
    return "UWAGA" if r.get("storm") or r.get("lost") or "packets" not in r else "OK"


def record_comment(r):
    """Co wynika z nagrania – prostymi słowami."""
    L = []
    if r["storm"]:
        L.append(f"Bardzo dużo rozgłoszeń: do {r['broadcast_peak']} na sekundę. Podejrzana pętla w sieci albo uszkodzone urządzenie.")
    if r["lost"]:
        L.append(f"Karta nie nadążyła i zgubiła {fmt_count(r['lost'])} pakietów – nagranie ma luki.")
    if not r["packets"]:
        L.append("Nic nie było słychać – kabel był odłączony albo port milczy.")
    elif r["mirror"]:
        L.append("Widać też rozmowy innych urządzeń: port dostaje kopię cudzego ruchu (mirror) albo switch go rozsyła.")
    else:
        L.append("Widać ruch testera i rozgłoszenia – tak działa zwykły port switcha. Rozmowy innych urządzeń "
                 "widać tylko na porcie z kopią ruchu (mirror).")
    if r["analysed_pct"] < 100:
        L.append(f"Podsumowanie obejmuje {r['analysed_pct']}% pliku; plik jest cały.")
    return " ".join(L)


def fmt_dhcp(s):
    """Opis jednego serwera DHCP: kto to i co proponuje."""
    head = f"{s['server']} · {s.get('device') or s.get('vendor') or 'producent nieznany'}"
    if s.get("ours"):
        head += "  ← stąd adres testera"
    sec = s.get("lease_s")
    lease = None if sec is None else "bez końca" if sec == 0xFFFFFFFF else (
        f"{sec // 3600} h" if sec >= 3600 else f"{sec // 60} min")
    rows = (("MAC", s["mac"]), ("oferta", s["offer"] + (f"/{s['prefix']}" if s.get("prefix") else "")),
            ("brama", s.get("gateway") or "nie podaje"), ("DNS", ", ".join(s.get("dns") or []) or "nie podaje"),
            ("dzierżawa", lease), ("domena", s.get("domain")), ("NTP", ", ".join(s.get("ntp") or [])),
            ("TFTP", s.get("tftp")), ("odpowiedzi", f"na {s['answered']} zapytania" if s["answered"] != 1
                                     else "na 1 zapytanie"))
    return "\n".join([head] + [f"  {k:<11}{v}" for k, v in rows if v])


def parse_mndp(data):
    """Ogłoszenie MikroTika (MNDP, UDP 5678) → słownik; None, gdy to nie ono."""
    names = {1: "mac", 5: "name", 7: "version", 8: "platform", 12: "model", 16: "port", 17: "ip"}
    d, p = {}, data[4:]
    while len(p) >= 4:
        t, n = int.from_bytes(p[:2], "big"), int.from_bytes(p[2:4], "big")
        v, p = p[4:4 + n], p[4 + n:]
        if len(v) == n and t in names:
            d[names[t]] = (v.hex(":") if t == 1 else ".".join(map(str, v)) if t == 17
                           else v.decode(errors="replace"))
    if not d.get("mac"):
        return None
    d["port"] = d.get("port", "").split("/")[-1]           # „bridge/ether2” → fizyczne gniazdo
    d["version"] = d.get("version", "").split(" ")[0]
    return d


def fmt_value(v):
    if v is None or v == "" or v == []:
        return "–"
    if isinstance(v, list):
        if v and isinstance(v[0], dict) and "ip" in v[0] and "hop" not in v[0]:   # lista sąsiadów
            return "\n".join(f"{h['ip']:<16}{h.get('mac', ''):<19}{h.get('vendor', '')}"
                             for h in v)
        if v and isinstance(v[0], dict) and "server" in v[0]:      # serwery DHCP
            return "\n\n".join(fmt_dhcp(s) for s in v)
        if v and isinstance(v[0], dict) and "hop" in v[0]:         # traceroute
            return "\n".join(f"{h['hop']:>2}  {h['ip'] or '(milczy)':<16}"
                             f"{num(h['ms']) + ' ms' if h['ms'] is not None else '':>9}  {h.get('name') or ''}".rstrip()
                             for h in v)
        return ", ".join(str(x) for x in v)
    if isinstance(v, dict):
        if "error" in v:
            return "błąd: " + v["error"]
        if "ms" in v:
            extra = f" → {v['ip']}" if "ip" in v else ""
            ans = f" · {len(v['answer'])} adr." if v.get("answer") else ""
            return f"{num(v['ms'])} ms{extra}{ans}"
        return ", ".join(f"{k}: {x}" for k, x in v.items())
    if isinstance(v, float):
        return f"{v:g}".replace(".", ",")
    return WORDS.get(str(v).strip().lower(), str(v))


# ------------------------------------------------------------------ elementy
def pill(status):
    lab = QLabel(status)
    lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lab.setFixedWidth(84)
    lab.setStyleSheet(f"background:{STATUS_BG.get(status, '#30363d')}; color:#0d1117;"
                      f"border-radius:4px; font:600 11px '{MONO}'; padding:3px 0;")
    return lab


def bat_show(soc):
    """Procent dla człowieka: 100 = pełna, 0 = tester się wyłącza, w środku równo z czasem pracy (BAT_MAP).
    Progi i dzienniki używają surowego wskazania."""
    if soc <= BAT_MAP[0][0]:
        return 0.0
    for (x0, y0), (x1, y1) in zip(BAT_MAP, BAT_MAP[1:]):
        if soc <= x1:
            return y0 + (y1 - y0) * (soc - x0) / (x1 - x0)
    return 100.0


def bat_state(soc, v, rate_avg, v_min=None):
    """„charging” / „critical” / „low” / „ok”.
    Napięcie świadczy o ładowarce tylko, gdy procent wyraźnie nie spada (po starcie na ładowarce miernik stoi
    minutami) albo napięcie skoczyło: przy małym poborze (zgaszony ekran) samo rozładowywane ogniwo ma przy
    15–20% ok. 3,60–3,63 V, a spada wtedy co najmniej ok. 12 %/h."""
    jump = rate_avg is None or rate_avg > -2 or v_min is None or v >= v_min + BAT_JUMP_V
    if (rate_avg is not None and rate_avg > 0.5) or (soc <= BAT_CHARGE_SOC and v >= BAT_CHARGE_V and jump):
        return "charging"
    if soc <= BAT_CRIT or v <= BAT_CRIT_V:
        return "critical"
    return "low" if soc <= BAT_WARN else "ok"


class SysStats:
    """CPU/RAM/temperatura/dławienie – czytane z /proc i /sys (bez roota),
    wspólne dla wszystkich pasków; odczyt co najwyżej raz na 1,5 s."""
    THROTTLED = "/sys/devices/platform/soc/soc:firmware/get_throttled"
    _prev = None
    _last = 0.0
    _cache = None

    @classmethod
    def _cpu(cls):
        with open("/proc/stat") as f:
            v = [int(x) for x in f.readline().split()[1:]]
        idle, total = v[3] + v[4], sum(v[:8])
        pct = None
        if cls._prev and total > cls._prev[1]:
            pct = 100.0 * (1 - (idle - cls._prev[0]) / (total - cls._prev[1]))
        cls._prev = (idle, total)
        return pct

    @staticmethod
    def _ram():
        m = {}
        with open("/proc/meminfo") as f:
            for line in f:
                k, v = line.split(":", 1)
                m[k] = int(v.split()[0])
        return 100.0 * (1 - m["MemAvailable"] / m["MemTotal"])

    @staticmethod
    def _temp():
        with open("/sys/class/thermal/thermal_zone0/temp") as f:
            return int(f.read()) / 1000

    @classmethod
    def _throttled(cls):
        with open(cls.THROTTLED) as f:
            return int(f.read().strip(), 16)

    # --- bateria: MAX17048 (Adafruit 5580) na I2C-1, adres 0x36 -----------------
    BAT_BUS, BAT_ADDR = "/dev/i2c-1", 0x36
    _bat, _bat_last, _bat_ok = None, 0.0, True
    _hist = []                                   # (czas, %, V) z ostatnich 20 min

    @classmethod
    def _reg16(cls, fd, reg):
        os.write(fd, bytes([reg]))
        b = os.read(fd, 2)
        return (b[0] << 8) | b[1]

    @classmethod
    def battery(cls):
        """{'soc': %, 'v': V, 'rate': %/h} albo None. Odczyt co 10 s; jeśli modułu
        nie ma, po pierwszej porażce próbuje już tylko co 60 s."""
        now = time.monotonic()
        if now - cls._bat_last < (10 if cls._bat_ok else 60):
            return cls._bat
        cls._bat_last = now
        try:
            import fcntl
            fd = os.open(cls.BAT_BUS, os.O_RDWR)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX)                 # ten sam układ czyta battery_log.py z crona
                fcntl.ioctl(fd, 0x0703, cls.BAT_ADDR)          # I2C_SLAVE
                vcell = cls._reg16(fd, 0x02) * 78.125e-6        # V
                soc = cls._reg16(fd, 0x04) / 256.0              # %
                crate = cls._reg16(fd, 0x16)
                crate = (crate - 0x10000 if crate & 0x8000 else crate) * 0.208   # %/h
            finally:
                os.close(fd)
            if not 2.5 < vcell < 4.5:
                raise OSError("odczyt bez sensu")
            soc = max(0.0, min(100.0, soc))
            # lekkie wygładzenie, żeby procent nie skakał przy zmianach obciążenia
            if cls._bat and abs(cls._bat["soc"] - soc) < 5:
                soc = cls._bat["soc"] * 0.7 + soc * 0.3
            # własne tempo z historii (stabilniejsze niż chwilowe CRATE z układu,
            # które przez pierwszą godzinę po podłączeniu mocno przesadza)
            cls._hist = [h for h in cls._hist if now - h[0] <= 1200] + [(now, soc, vcell)]
            t0, s0, _ = cls._hist[0]
            span = now - t0
            rate = (soc - s0) / span * 3600 if span >= 300 else None
            shown = (bat_show(soc) - bat_show(s0)) / span * 3600 if span >= 300 else None
            cls._bat, cls._bat_ok = {"soc": soc, "v": vcell, "rate": crate, "rate_avg": rate,
                                     "rate_show": shown, "v_min": min(h[2] for h in cls._hist)}, True
        except OSError:
            cls._bat, cls._bat_ok = None, False
        return cls._bat

    @classmethod
    def read(cls):
        now = time.monotonic()
        if cls._cache is None or now - cls._last >= 1.5:
            d = {}
            for k, fn in (("cpu", cls._cpu), ("ram", cls._ram), ("temp", cls._temp),
                          ("thr", cls._throttled)):
                try:
                    d[k] = fn()
                except (OSError, ValueError, KeyError, IndexError):
                    d[k] = None
            cls._cache, cls._last = d, now
        return cls._cache

    @classmethod
    def html(cls):
        d = cls.read()

        def col(v, warn, bad):
            if v is None:
                return MUTED
            return "#f85149" if v >= bad else "#d29922" if v >= warn else MUTED

        def pct(v):
            return "–" if v is None else f"{v:.0f}%"
        t = d["temp"]
        parts = [f"<span style='color:{col(d['cpu'], 70, 90)}'>CPU {pct(d['cpu'])}</span>",
                 f"<span style='color:{col(d['ram'], 75, 90)}'>RAM {pct(d['ram'])}</span>",
                 f"<span style='color:{col(t, 65, 75)}'>{'–' if t is None else f'{t:.0f}°C'}</span>"]
        b = cls.battery()
        if b:
            pc = bat_show(b["soc"])
            c = "#f85149" if pc < 10 else "#d29922" if pc < 25 else MUTED
            ra = b.get("rate_avg")
            arrow = " ↑" if (ra if ra is not None else b["rate"]) > 1 else ""
            parts.append(f"<span style='color:{c}'>BAT {pc:.0f}%{arrow}</span>")
        thr = d["thr"]
        if thr:
            if thr & 0x1:                     # podnapięcie teraz
                parts.append("<span style='color:#f85149'>⚡</span>")
            if thr & 0xE:                     # obniżone taktowanie / dławienie / limit temp. teraz
                parts.append("<span style='color:#f85149'>▼</span>")
        return "&nbsp;&nbsp;".join(parts)


class ElideLabel(QLabel):
    """Jeden wiersz, który za długi kończy się „…” – zwykły QLabel poszerzałby całe okno poza ekran."""

    def minimumSizeHint(self):
        return QSize(0, super().minimumSizeHint().height())

    def paintEvent(self, _):
        q, r = QPainter(self), self.contentsRect()
        q.drawText(r, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, r.width()))


class TopBar(QFrame):
    def __init__(self, title, on_back=None):
        super().__init__()
        self.setObjectName("bar")
        self.setFixedHeight(40)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0 if on_back else 6, 0, 14, 0)
        self.on_back = on_back
        if on_back:
            b = QPushButton("‹ Wstecz")
            b.setObjectName("back")
            b.setFixedHeight(40)                   # cała wysokość paska, do samego rogu ekranu
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.clicked.connect(on_back)
            lay.addWidget(b)
        self.title = ElideLabel(title)
        self.title.setStyleSheet("font-size:17px; font-weight:600;")
        lay.addWidget(self.title)
        lay.addStretch()
        self.sys = QLabel()
        self.sys.setTextFormat(Qt.TextFormat.RichText)
        self.sys.setStyleSheet(f"font-family:'{MONO}'; font-size:12px; color:{MUTED};")
        self.sys.setToolTip("CPU · RAM · temperatura · bateria (↑ ładowanie)\n⚡ podnapięcie  ▼ dławienie")
        lay.addWidget(self.sys)
        lay.addSpacing(10)
        self.clock = QLabel()
        self.clock.setObjectName("muted")
        self.clock.setStyleSheet(f"font-family:'{MONO}'; font-size:13px; color:{MUTED};")
        lay.addWidget(self.clock)
        t = QTimer(self)
        t.timeout.connect(self.tick)
        t.start(2_000)
        self.tick()

    def mousePressEvent(self, e):
        e.accept()

    def mouseReleaseEvent(self, e):
        """Tytuł obok „Wstecz” też cofa – sam przycisk jest mały na palec."""
        if self.on_back and not self.window().swiped and self.rect().contains(e.position().toPoint()) and e.position().x() < self.sys.x():
            self.on_back()

    def tick(self):
        if not self.isVisible() and self.clock.text():
            return                            # ukryte strony nie czytają /proc
        self.clock.setText(time.strftime("%H:%M"))
        self.sys.setText(SysStats.html())
        b = SysStats._bat
        if b:
            pc, r = bat_show(b["soc"]), b.get("rate_show")
            if r is None:
                tail = "tempo: liczę (ok. 5 min)…"
            elif r < -0.5:
                h = pc / -r
                tail = f"{r:+.0f} %/h · zostało ok. {int(h)} h {int(h % 1 * 60):02d} min"
            elif r > 0.5:
                tail = f"{r:+.0f} %/h · ładowanie"
            else:
                tail = "bez zmian"
            v = f"{b['v']:.2f}".replace(".", ",")
            self.sys.setToolTip(f"Bateria {v} V · {pc:.0f}%\n{tail}")

    def showEvent(self, e):
        super().showEvent(e)
        self.tick()


# Przyciski nad klawiaturą (program klawiatury z system/klawiatura): kod z jądra + 8 = nativeScanCode w Qt.
# L R X Y B A = F13–F18, Select = F21 (wstecz, jak Esc), Start = F22 (jak Enter) – decyzja Piotra 2026-12-19.
PAD_KEYS = {191: "L", 192: "R", 193: "X", 194: "Y", 195: "B", 196: "A", 199: "SELECT", 200: "START"}
KEY_BTN_QSS = "QPushButton { font-size:12px; padding:4px 12px; }" \
              "QPushButton:disabled { color:#4a5561; border-color:#2d3743; }"


class KeyButton(QPushButton):
    """Przycisk w stopce ze znaczkiem przycisku nad klawiaturą; ten przycisk go naciska."""
    PAD = "      "                                  # miejsce na znaczek

    def __init__(self, key, text):
        super().__init__(self.PAD + text)
        self.key = key
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setStyleSheet(KEY_BTN_QSS)

    def label(self, text):
        self.setText(self.PAD + text)

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        h = 18
        r = self.rect().adjusted(7, (self.height() - h) // 2, 0, 0)
        r.setWidth(h)
        r.setHeight(h)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(ACCENT if self.isEnabled() else "#4a5561"))
        p.drawRoundedRect(r, 4, 4)
        f = QFont(self.font())
        f.setBold(True)
        f.setPixelSize(12)
        p.setFont(f)
        p.setPen(QColor("#0d1117"))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, self.key)
        p.end()


class HintLabel(QLabel):
    """Podpowiedź w stopce: klawisze (Start, Select, strzałki) rysowane jak znaczki przycisków L R X Y A B – niebieskie
    tło (prośba Piotra 2026-12-19). Tekst jak dawniej: „↑↓ wybór   Start: szczegóły   ← / Select: kafelki”."""
    KEY = re.compile(r"^((?:Start|Select|Enter|Esc|Tab|[A-Z]|[↑↓←→]+)(?:\s*(?:/|lub)\s*(?:Start|Select|Enter|Esc|[A-Z]|[↑↓←→]+))*)(?::\s*|\s+)(.+)$")
    ARROW = re.compile(r"^([↑↓←→]+)\s+(.+)$")

    def __init__(self, text=""):
        super().__init__(text)
        self.setStyleSheet(f"font-size:11px; color:{MUTED};")
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def parts(self):
        out = []
        for item in re.split(r"\s{2,}|\s+·\s+", self.text().strip()):
            m = self.KEY.match(item) if (":" in item or self.ARROW.match(item)) else None
            if m and (":" in item or self.ARROW.match(item)):
                out.append(([k for k in re.split(r"\s*(?:/|lub)\s*", m.group(1)) if k], m.group(2)))
            elif item:
                out.append(([], item))
        return out

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        fk, ft = QFont(self.font()), QFont(self.font())
        fk.setBold(True)
        fk.setPixelSize(11)
        ft.setPixelSize(11)
        mk, mt = QFontMetrics(fk), QFontMetrics(ft)
        h, x, y = 18, 0, (self.height() - 18) // 2
        for keys, label in self.parts():
            for k in keys:
                w = max(h, mk.horizontalAdvance(k) + 10)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(ACCENT))
                p.drawRoundedRect(QRectF(x, y, w, h), 4, 4)
                p.setFont(fk)
                p.setPen(QColor("#0d1117"))
                p.drawText(QRectF(x, y, w, h), Qt.AlignmentFlag.AlignCenter, k)
                x += w + 3
            x += 3 if keys else 0
            p.setFont(ft)
            p.setPen(QColor(MUTED))
            p.drawText(QRectF(x, 0, self.width() - x, self.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, label)
            x += mt.horizontalAdvance(label) + 14
        p.end()


class Footer(QFrame):
    def __init__(self, text):
        super().__init__()
        self.setObjectName("foot")
        self.setFixedHeight(28)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 0, 14, 0)
        lab = HintLabel(text)
        lay.addWidget(lab, 1)
        self.keys = []

    def set_keys(self, keys):
        """Przyciski (litera, napis, funkcja) po prawej; bez nich stopka jest niska."""
        for b in self.keys:
            b.hide()
            b.deleteLater()
        self.keys = []
        for k, text, cb in keys:
            b = KeyButton(k, text)
            b.clicked.connect(lambda _=False, cb=cb: cb())
            self.layout().addWidget(b)
            b.show()
            self.keys.append(b)
        self.layout().setContentsMargins(14 if not keys else 10, 0, 14 if not keys else 10, 0)
        self.setFixedHeight(40 if keys else 28)


def page(*widgets, stretch_index=None):
    w = QWidget()
    w.setObjectName("page")
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(0)
    for i, x in enumerate(widgets):
        lay.addWidget(x, 1 if i == stretch_index else 0)
    return w


def button_footer(hint, *buttons):
    """Stopka z podpowiedzią i przyciskami (dla dotyku). Zwraca (stopka, [przyciski])."""
    foot = QFrame()
    foot.setObjectName("foot")
    foot.setFixedHeight(40)
    fl = QHBoxLayout(foot)
    fl.setContentsMargins(10, 4, 10, 4)
    fl.setSpacing(8)
    lab = HintLabel(hint)
    fl.addWidget(lab, 1)
    lab.setVisible(bool(hint))
    res = []
    for text, cb in buttons:
        if text[1:2] == "|":                           # „L|Ping” = przycisk nad klawiaturą L
            b = KeyButton(text[0], text[2:])
        else:
            b = QPushButton(text)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setStyleSheet(KEY_BTN_QSS)
        b.clicked.connect(lambda _=False, cb=cb: cb())
        fl.addWidget(b)
        res.append(b)
    return foot, res


def touch_scroll(widget):
    QScroller.grabGesture(widget.viewport() if hasattr(widget, "viewport") else widget,
                          QScroller.ScrollerGestureType.LeftMouseButtonGesture)


# ------------------------------------------------------------------ ekrany
# Szerokość tekstu na kafelkach (ekran 640 px minus marginesy i odstępy). Stała, bo test w tle wypełnia
# kafelki, zanim ich strona zostanie pokazana i pozna swoje wymiary.
TILE_TEXT_W, HOME_TEXT_W = 131, 166
SWIPE_PX = 90                                       # tyle w poziomie (i najwyżej połowa tego w pionie) = gest „wstecz”


class LanHomeTile(QPushButton):
    """Duży kafelek LAN na ekranie głównym: stan kabla i wynik autotestu bez wchodzenia w LAN."""

    MAX_LINES = 4                          # pół wysokości ekranu (pod nim kafelek „Kabel”)

    def __init__(self):
        super().__init__()
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 6, 10, 8)
        lay.setSpacing(2)
        self.key, self.title, self.big, self.text = QLabel("1"), QLabel("LAN"), QLabel(""), QLabel("")
        lay.addWidget(self.key)
        lay.addStretch(1)
        for w in (self.title, self.big):
            w.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lay.addWidget(w)
        lay.addSpacing(4)
        self.text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.text)
        lay.addStretch(2)
        for w in (self.key, self.title, self.big, self.text):
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            w.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            w.setTextFormat(Qt.TextFormat.PlainText)          # nazwa switcha z LLDP to tekst, nie HTML
        self._last = None
        self.set_view("…", "", [])

    def set_view(self, status, big, lines):
        if (status, big, lines) == self._last:
            return
        self._last = (status, big, list(lines))
        calm = status == "…"
        bg, edge = TILE_BG[status], TILE_EDGE[status]
        self.setStyleSheet(
            f"QPushButton {{ background:{PANEL if calm else bg}; border:1px solid {edge}; border-radius:12px; }}"
            f"QPushButton:focus {{ border:3px solid {ACCENT if calm else '#ffffff'}; }}"
            f"QPushButton:pressed {{ background:{edge}; }}"
            "QLabel { background: transparent; border: none; }")
        self.key.setStyleSheet(f"color:{MUTED if calm else '#c9d4df'}; font:12px '{MONO}';")
        self.title.setStyleSheet("font-size:19px; font-weight:600;")
        self.big.setStyleSheet("font-size:17px; font-weight:700;")
        self.big.setText(big)
        lines = [x for x in lines if x]                       # puste wiersze to odstępy – na pół kafelka brak miejsca
        bad = [x for x in lines if x.startswith(("✗ ", "! "))]  # problemy ważniejsze niż switch i port
        lines = (lines[:1] + bad + [x for x in lines[1:] if x not in bad])[:self.MAX_LINES]
        f = QFont(MONO)
        f.setPixelSize(12)
        fm, w = QFontMetrics(f), HOME_TEXT_W
        self.text.setStyleSheet(f"color:{MUTED if calm else '#ffffff'}; font:12px '{MONO}';")
        self.text.setText("\n".join(fm.elidedText(x, Qt.TextElideMode.ElideRight, w) for x in lines))


class HalfTile(QPushButton):
    """Pół kafelka na ekranie głównym: klawisz, nazwa, opis; kolor = stan (np. ostatni pomiar kabla)."""

    def __init__(self, key, title, sub):
        super().__init__()
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 6, 10, 8)
        lay.setSpacing(2)
        self.key, self.title, self.sub = QLabel(key), QLabel(title), QLabel(sub)
        lay.addWidget(self.key, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        lay.addStretch(1)
        for w in (self.title, self.sub):
            w.setAlignment(Qt.AlignmentFlag.AlignCenter)
            w.setWordWrap(True)
            w.setTextFormat(Qt.TextFormat.PlainText)
            w.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            lay.addWidget(w)
        self.key.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        lay.addStretch(2)
        self._last = None
        self.set_view(None, sub)

    def set_view(self, status, sub, dim=False):
        """status None = zwykły kafelek; dim = teraz nieczynny (np. pomiar kabla przy linku)."""
        if (status, sub, dim) == self._last:
            return
        self._last = (status, sub, dim)
        self.sub.setText(sub)
        if status and not dim:
            bg, edge, fg = TILE_BG[status], TILE_EDGE[status], "#ffffff"
        else:
            bg, edge, fg = PANEL, LINE, MUTED
        style = "dashed" if dim else "solid"
        self.setStyleSheet(
            f"QPushButton {{ background:{bg}; border:1px {style} {edge}; border-radius:12px; }}"
            f"QPushButton:focus {{ border:3px solid {ACCENT if not status or dim else '#ffffff'}; }}"
            f"QPushButton:pressed {{ background:{edge}; }}"
            "QLabel { background: transparent; border: none; }")
        self.key.setStyleSheet(f"color:{MUTED}; font:12px '{MONO}';")
        self.title.setStyleSheet(f"font-size:18px; font-weight:600; color:{'#4a5561' if dim else TEXT};")
        self.sub.setStyleSheet(f"font-size:11px; color:{'#4a5561' if dim else fg};")


class HomePage(QWidget):
    """Ekran główny: 3 kolumny po 2 kafelki (prośba Piotra 2026-12-16):
    LAN / Kabel (TDR), Wi-Fi skan / Wi-Fi test, Bluetooth / Ustawienia. Klawisze 1–3 górny rząd, 4–6 dolny."""

    def __init__(self, app):
        super().__init__()
        self.setObjectName("page")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.bar = TopBar("Tester sieci")
        lay.addWidget(self.bar)
        grid = QGridLayout()
        grid.setContentsMargins(14, 12, 14, 12)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(10)
        self.lan = LanHomeTile()
        self.lan.clicked.connect(app.open_lan)
        self.tdr = HalfTile("4  K", "Kabel (TDR)", "")
        self.tdr.clicked.connect(app.start_tdr)
        self.wifi_scan = HalfTile("2", "Wi-Fi skan", "sieci w okolicy, kanały,\nsygnał · połącz i testuj")
        self.wifi_scan.clicked.connect(app.home_wifi_scan)
        self.wifi_test = HalfTile("5", "Wi-Fi test", "bieżące połączenie:\nradio, adres, brama, internet")
        self.wifi_test.clicked.connect(app.home_wifi_test)
        self.bt = HalfTile("3", "Bluetooth", "skan urządzeń")
        self.bt.clicked.connect(app.start_bt_scan)
        self.settings = HalfTile("6", "Ustawienia", "")
        self.settings.clicked.connect(lambda *_: app.open_settings())
        self.tiles = [self.lan, self.wifi_scan, self.bt, self.tdr, self.wifi_test, self.settings]   # kolejność = klawisze 1–6
        for i, t in enumerate(self.tiles):
            grid.addWidget(t, i // 3, i % 3)
        for c in range(3):
            grid.setColumnStretch(c, 1)
        for r in range(2):
            grid.setRowStretch(r, 1)
        lay.addLayout(grid, 1)
        foot, (_, _, _, self.save_btn, _) = button_footer(
            "R: LAN  B: PIN\nW: wyślij", ("Ping (P)", app.open_ping), ("Prędkość (T)", app.open_speed),
            ("Nagraj (N)", app.open_record), ("Zapisz (S)", app.save_socket), ("Gniazda (G)", app.open_sockets))
        self.save_btn.setEnabled(False)
        foot.hide()                                       # ekran główny bez stopki – skróty literami działają dalej
        lay.addWidget(foot)


TILE_BG = {"OK": "#1d5c2e", "UWAGA": "#7a5a12", "BŁĄD": "#8e2a25",
           "POMINIĘTO": "#2a3038", "…": "#1b2430"}
TILE_EDGE = {"OK": "#3fb950", "UWAGA": "#d29922", "BŁĄD": "#f85149",
             "POMINIĘTO": "#3a4552", "…": "#2d3743"}


class Tile(QPushButton):
    """Kafelek jednego testu: warstwa, nazwa, krótki wynik, kolor = status."""

    def __init__(self, layer, name):
        super().__init__()
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 6, 10, 7)
        lay.setSpacing(1)
        top = QHBoxLayout()
        top.setSpacing(6)
        self.layer = QLabel(layer)
        self.status = QLabel("")
        top.addWidget(self.layer)
        top.addStretch()
        top.addWidget(self.status)
        lay.addLayout(top)
        self.name = QLabel(name)
        self.name.setWordWrap(True)
        lay.addWidget(self.name)
        lay.addStretch()
        self.value = QLabel("trwa…")
        self.value.setWordWrap(True)
        # treść nie może rozpychać kafelka (i całego okna) ponad szerokość ekranu
        self.value.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        lay.addWidget(self.value)
        for w in (self.layer, self.status, self.name, self.value):
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            w.setTextFormat(Qt.TextFormat.PlainText)          # opis z sieci (nazwy LLDP, DHCP) to tekst, nie HTML
        self.set_state("…", "trwa…")

    def set_state(self, status, short):
        bg, edge = TILE_BG.get(status, "#1b2430"), TILE_EDGE.get(status, "#2d3743")
        self.setStyleSheet(
            f"QPushButton {{ background:{bg}; border:1px solid {edge}; border-radius:10px; }}"
            f"QPushButton:focus {{ border:3px solid #ffffff; }}"
            f"QPushButton:pressed {{ background:{edge}; }}"
            "QLabel { background: transparent; border: none; }")
        dim = "#c9d4df" if status != "…" else MUTED
        self.layer.setStyleSheet(f"color:{dim}; font:600 11px '{MONO}';")
        self.status.setText("" if status in ("OK", "…") else status)
        self.status.setStyleSheet("color:#ffffff; font:700 11px 'DejaVu Sans';")
        self.name.setStyleSheet(f"color:{'#ffffff' if status != '…' else MUTED};"
                                " font-size:14px; font-weight:700;")
        f = QFont(MONO)
        f.setPixelSize(12)
        fm = QFontMetrics(f)
        w = TILE_TEXT_W
        self.value.setText("\n".join(fm.elidedText(l, Qt.TextElideMode.ElideRight, w)
                                      for l in str(short).split("\n")[:5]))
        self.value.setStyleSheet(f"color:{'#ffffff' if status != '…' else MUTED}; font:12px '{MONO}';")


class ResultsPage(QWidget):
    """Wyniki jako siatka kafelków: 4 kolumny, rzędy wg liczby testów
    (12 testów = 4 × 3, do 16 = 4 × 4)."""
    COLS = 4

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.setObjectName("page")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.bar = TopBar("LAN", on_back=app.go_home)
        self.state = QLabel("")
        self.state.setStyleSheet(f"color:{MUTED}; font-size:11px;")
        self.state.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.bar.layout().insertWidget(2, self.state, 1)
        lay.addWidget(self.bar)

        self.gridw = QWidget()
        self.grid = QGridLayout(self.gridw)
        self.grid.setContentsMargins(8, 8, 8, 8)
        self.grid.setSpacing(6)
        lay.addWidget(self.gridw, 1)

        foot = QFrame()
        foot.setObjectName("foot")
        foot.setFixedHeight(40)
        fl = QHBoxLayout(foot)
        fl.setContentsMargins(10, 4, 10, 4)
        fl.setSpacing(8)
        fl.addStretch(1)                  # bez podpowiedzi „Start: szczegóły” – sześć przycisków zajmuje całą szerokość
        # ping i prędkość są w szczegółach Bramy i Internetu (decyzja Piotra 2026-12-19)
        self.sockets_btn = KeyButton("L", "Gniazda")
        self.sockets_btn.clicked.connect(app.open_sockets)
        self.blink_btn = KeyButton("X", "Mrugaj")
        self.blink_btn.clicked.connect(app.start_blink)
        self.save_btn = KeyButton("Y", "Zapisz")
        self.save_btn.clicked.connect(app.save_report)
        self.again_btn = KeyButton("A", "Powtórz")
        self.again_btn.clicked.connect(lambda: app.start_test(app.kind))
        self.record_btn = KeyButton("R", "Nagraj")       # wcześniej tylko litera N (prośba Piotra 2026-12-19)
        self.record_btn.clicked.connect(app.open_record)
        self.tests_btn = KeyButton("B", "Testy")         # wszystkie testy na życzenie (prośba Piotra 2026-12-20)
        self.tests_btn.clicked.connect(app.open_tests)
        for b in (self.sockets_btn, self.record_btn, self.blink_btn, self.save_btn, self.again_btn, self.tests_btn):
            fl.addWidget(b)
        lay.addWidget(foot)
        self.tiles, self._plan = [], []

    def build(self, plan):
        """Tworzy kafelki od nowa, gdy zmienia się lista testów."""
        for t in self.tiles:
            self.grid.removeWidget(t)
            t.deleteLater()
        self.tiles, self._plan = [], list(plan)
        for i, (layer, name) in enumerate(plan):
            t = Tile(layer, name)
            t.clicked.connect(lambda _=False, i=i: self.app.open_detail(i))
            self.grid.addWidget(t, i // self.COLS, i % self.COLS)
            self.tiles.append(t)
        rows = (len(plan) + self.COLS - 1) // self.COLS
        for r in range(max(rows, self.grid.rowCount())):
            self.grid.setRowStretch(r, int(r < rows))
        for c in range(self.COLS):
            self.grid.setColumnStretch(c, 1)
        if self.tiles and self.isVisible():     # test w tle (np. przy PIN-ie po włączeniu) nie może zabrać kursora z pola (2026-12-19)
            self.tiles[0].setFocus()

    def set_rows(self, plan, results):
        if list(plan) != self._plan:
            self.build(plan)
        for i, t in enumerate(self.tiles):
            r = results.get(i)
            if r:
                t.set_state(r["status"], r.get("short") or r["summary"])
            else:
                t.set_state("…", "trwa…")

    def current_index(self):
        return next((i for i, t in enumerate(self.tiles) if t.hasFocus()), 0)

    def move(self, dx, dy):
        """Przesuwa zaznaczenie. Lewo/prawo po kolei jak przy czytaniu: z końca wiersza na początek następnego, stop na
        ostatnim kafelku (prośba Piotra 2026-12-19); góra/dół po kolumnie. False = lewo z pierwszego kafelka (wyjście)."""
        if not self.tiles:
            return True
        i = self.current_index()
        if dx < 0 and i == 0:
            return False
        j = i + dx + dy * self.COLS
        if 0 <= j < len(self.tiles):
            self.tiles[j].setFocus()
        return True


class DetailPage(QWidget):
    def __init__(self, app):
        super().__init__()
        self.setObjectName("page")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.app = app
        self.back_cb = app.go_results
        self.bar = TopBar("", on_back=lambda: self.back_cb())
        lay.addWidget(self.bar)
        self.head = QFrame()
        self.head.setFixedHeight(36)
        self.head.setStyleSheet(f"border-bottom:1px solid {LINE};")
        self.hl = QHBoxLayout(self.head)
        self.hl.setContentsMargins(14, 0, 14, 0)
        lay.addWidget(self.head)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        touch_scroll(self.scroll)
        lay.addWidget(self.scroll, 1)
        self.foot = Footer("↑↓ przewijanie   ← / Select: kafelki")
        lay.addWidget(self.foot)

    def show_result(self, layer, name, r, back=None, hint=None, header=None):
        self.back_cb = back or self.app.go_results
        self.foot.findChild(QLabel).setText(hint or "↑↓ przewijanie   ← / Select: kafelki")
        self.foot.set_keys([])                       # przyciski ustawia wołający (open_detail)
        self.bar.title.setText(name)
        while self.hl.count():
            w = self.hl.takeAt(0).widget()
            if w:
                w.deleteLater()
        self.hl.addWidget(pill(r["status"]))
        info = ElideLabel(header or f"Warstwa {layer[1:]} · {r['summary']} · {fmt_dur(r.get('duration_s'))}")
        info.setStyleSheet(f"color:{MUTED}; font-size:13px; border:none;")
        self.hl.addWidget(info, 1)

        body = QWidget()
        body.setObjectName("page")
        g = QGridLayout(body)
        g.setContentsMargins(14, 6, 14, 10)
        g.setHorizontalSpacing(14)
        g.setVerticalSpacing(8)
        g.setColumnMinimumWidth(0, 150)
        g.setColumnStretch(0, 0)
        g.setColumnStretch(1, 1)             # wartości zaraz za etykietami, nie od połowy ekranu
        row = 0
        for k, v in (r.get("details") or {}).items():
            if k.startswith("_"):
                continue                          # pola pomocnicze silnika
            kl = QLabel(LABELS.get(k, k))
            kl.setTextFormat(Qt.TextFormat.PlainText)
            kl.setStyleSheet(f"color:{MUTED};")
            kl.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            vl = QLabel(fmt_value(v))
            vl.setTextFormat(Qt.TextFormat.PlainText)             # nazwy z sieci to tekst, nie HTML
            vl.setWordWrap(True)
            vl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            vl.setStyleSheet(f"font:13px '{MONO}';")
            if k in ("hosts", "dhcp_servers", "trace", "outages", "rec_kinds", "rec_devs"):                       # długa lista: pod spodem, na całą szerokość
                g.addWidget(kl, row, 0, 1, 2)
                row += 1
                vl.setStyleSheet(f"font:12px '{MONO}';")
                g.addWidget(vl, row, 0, 1, 2)
            else:
                g.addWidget(kl, row, 0)
                g.addWidget(vl, row, 1)
            row += 1
        if row == 0:
            g.addWidget(QLabel("Brak szczegółów dla tego testu."), 0, 0)
        g.setRowStretch(row, 1)
        self.scroll.setWidget(body)
        self.scroll.verticalScrollBar().setValue(0)

    def scroll_by(self, dy):
        sb = self.scroll.verticalScrollBar()
        sb.setValue(sb.value() + dy)


class BigButtonsPage(QWidget):
    """Menu trybu: kilka dużych przycisków (jak ekran startowy) + linia stanu."""

    def __init__(self, app, title, buttons, foot):
        super().__init__()
        self.setObjectName("page")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.bar = TopBar(title, on_back=app.go_home)
        lay.addWidget(self.bar)
        self.state = QLabel("")
        self.state.setTextFormat(Qt.TextFormat.PlainText)
        self.state.setWordWrap(True)
        self.state.setStyleSheet(f"color:{MUTED}; font-size:13px; padding:8px 16px 0 16px;")
        lay.addWidget(self.state)
        row = QHBoxLayout()
        row.setContentsMargins(16, 12, 16, 16)
        row.setSpacing(14)
        self.tiles = []
        for key, name, sub, cb in buttons:
            b = QPushButton(name)
            b.setObjectName("tile")
            b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
            b.clicked.connect(cb)
            inner = QVBoxLayout(b)
            k = QLabel(key)
            k.setStyleSheet(f"color:{MUTED}; font:13px '{MONO}'; background:transparent;")
            inner.addWidget(k, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            inner.addStretch()
            sl = QLabel(sub)
            sl.setWordWrap(True)
            sl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            sl.setStyleSheet(f"color:{MUTED}; font-size:12px; background:transparent;")
            inner.addWidget(sl)
            row.addWidget(b)
            self.tiles.append(b)
        lay.addLayout(row, 1)
        lay.addWidget(Footer(foot))


class Row(QPushButton):
    """Wiersz listy (sieć Wi-Fi / urządzenie BT): tytuł + wartość z prawej, opis pod spodem."""

    def __init__(self, title, right, sub, color):
        super().__init__()
        self.setObjectName("row")
        self.setMinimumHeight(52)
        self.setStyleSheet(
            f"QPushButton#row {{ background:{PANEL2}; border:1px solid {LINE}; border-left:5px solid {color};"
            f" border-radius:6px; text-align:left; }}"
            f"QPushButton#row:focus {{ border:2px solid #ffffff; border-left:5px solid {color}; }}")
        g = QGridLayout(self)
        g.setContentsMargins(10, 4, 10, 4)
        g.setVerticalSpacing(1)
        t = QLabel(title)
        t.setStyleSheet(f"color:{TEXT}; font-size:14px; font-weight:700; background:transparent;")
        r = QLabel(right)
        r.setStyleSheet(f"color:{color}; font:bold 13px '{MONO}'; background:transparent;")
        sb = QLabel(sub)
        sb.setStyleSheet(f"color:{MUTED}; font-size:11px; background:transparent;")
        for w in (t, r, sb):
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            w.setTextFormat(Qt.TextFormat.PlainText)              # nazwa sieci / urządzenia to tekst, nie HTML
        g.addWidget(t, 0, 0)
        g.addWidget(r, 0, 1, Qt.AlignmentFlag.AlignRight)
        g.addWidget(sb, 1, 0, 1, 2)
        g.setColumnStretch(0, 1)


class LiteRow(QPushButton):
    """Wygląda jak Row, ale rysuje się sam: w dużej sieci bywa kilkaset wierszy, a etykiety ze stylami tworzą się wtedy sekundami."""

    def __init__(self, title, right, sub, color):
        super().__init__()
        self.texts, self.color = (title, right, sub), QColor(color)
        self.setFixedHeight(52)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def paintEvent(self, _):
        q, w, h = QPainter(self), self.width(), self.height()
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        q.setBrush(QColor(PANEL2))
        q.setPen(QPen(QColor("#ffffff"), 2) if self.hasFocus() else QPen(QColor(LINE), 1))
        q.drawRoundedRect(1, 1, w - 2, h - 2, 6, 6)
        q.fillRect(1, 4, 5, h - 8, self.color)
        title, right, sub = self.texts
        f = QFont(MONO)
        f.setPixelSize(13)
        f.setBold(True)
        rw = QFontMetrics(f).horizontalAdvance(right)
        q.setFont(f)
        q.setPen(QColor(TEXT))
        mid = Qt.AlignmentFlag.AlignVCenter
        q.drawText(w - 12 - rw, 5, rw + 2, 22, mid, right)
        for text, y, px, bold, color, room in ((title, 5, 14, True, TEXT, w - 36 - rw), (sub, 28, 11, False, MUTED, w - 26)):
            f = QFont("DejaVu Sans")
            f.setPixelSize(px)
            f.setBold(bold)
            q.setFont(f)
            q.setPen(QColor(color))
            q.drawText(14, y, room, 20, mid, QFontMetrics(f).elidedText(text, Qt.TextElideMode.ElideRight, room))


class ListPage(QWidget):
    """Przewijana lista wierszy (wyniki skanu Wi-Fi / Bluetooth)."""
    ROW = Row

    def __init__(self, app, title):
        super().__init__()
        self.app = app
        self.setObjectName("page")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.back_cb = app.go_home
        self.bar = TopBar(title, on_back=lambda: self.back_cb())
        lay.addWidget(self.bar)
        self.summary = QLabel("")
        self.summary.setWordWrap(True)
        self.summary.setStyleSheet(f"color:{TEXT}; font-size:12px; padding:5px 12px;"
                                   f" border-bottom:1px solid {LINE};")
        lay.addWidget(self.summary)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        touch_scroll(self.scroll)
        lay.addWidget(self.scroll, 1)
        self.foot = Footer("")
        lay.addWidget(self.foot)
        self.rows, self.payloads, self.on_open = [], [], None
        self.opened = None
        self.data = None

    def set_items(self, summary, items, on_open, hint, data=None):
        self.summary.setText(summary)
        self.foot.findChild(QLabel).setText(hint)
        self.on_open, self.data = on_open, data
        body = QWidget()
        body.setObjectName("page")
        v = QVBoxLayout(body)
        v.setContentsMargins(8, 6, 8, 6)
        v.setSpacing(5)
        self.rows, self.payloads = [], []
        for it in items:
            r = self.ROW(it["title"], it["right"], it["sub"], it["color"])
            r.clicked.connect(lambda _=False, p=it["payload"]: self.open_item(p))
            v.addWidget(r)
            self.rows.append(r)
            self.payloads.append(it["payload"])
        if not items:
            e = QLabel("Nic nie znaleziono.")
            e.setStyleSheet(f"color:{MUTED}; padding:20px;")
            v.addWidget(e)
        v.addStretch()
        self.scroll.setWidget(body)
        if self.rows:
            self.rows[0].setFocus()

    def update_items(self, *args):
        """Odświeżenie w trakcie skanu: zostaje wybrane urządzenie i miejsce na liście."""
        sel = next((p.get("mac") for r, p in zip(self.rows, self.payloads) if r.hasFocus()), self.opened)
        pos = self.scroll.verticalScrollBar().value()
        at_top = not self.payloads or sel in (None, self.payloads[0].get("mac"))
        self.set_items(*args)
        if pos > 0 or not at_top:         # nietknięta lista zostaje przy najsilniejszym
            i = next((i for i, p in enumerate(self.payloads) if p.get("mac") == sel), None)
            if i is not None:
                self.rows[i].setFocus()
            QTimer.singleShot(0, lambda: self.scroll.verticalScrollBar().setValue(pos))

    def current(self):
        return next((i for i, r in enumerate(self.rows) if r.hasFocus()), 0)

    def move(self, dy):
        if not self.rows:
            return
        i = max(0, min(len(self.rows) - 1, self.current() + dy))
        self.rows[i].setFocus()
        self.scroll.ensureWidgetVisible(self.rows[i], 0, 20)

    def open_current(self):
        if self.rows:
            self.open_item(self.payloads[self.current()])

    def open_item(self, payload):
        self.opened = payload.get("mac")       # po powrocie ze szczegółów wracamy do tego wiersza
        self.on_open(payload)


class SocketsPage(ListPage):
    """Zapisane pomiary gniazd i wysyłka na GitHub."""

    def __init__(self, app):
        super().__init__(app, "Gniazda")
        self.foot.hide()
        foot, (self.note_btn, self.pdf_btn, self.send_btn, self.usb_btn) = button_footer(
            "Start: szczegóły", ("L|Uwagi", app.ask_note), ("R|Raport PDF", app.ask_report), ("X|Na GitHub", app.send_sockets),
            ("Y|PDF na pendrive", app.copy_report))
        self.layout().addWidget(foot)

    def show_records(self, recs):
        today = time.strftime("%Y-%m-%d")
        n, wait = sum(r["time"].startswith(today) for r in recs), sum(not r["sent"] for r in recs)
        items = []
        for r in recs:
            more = [n for k, n in (("predkosc_internet", "internet"), ("predkosc_lan", "iperf3"), ("ping", "ping"))
                    if k in (r.get("extra") or {})]
            bad = [f"{len(x)} {w}" for x, w in ((r["fail"], "bł."), (r["warn"], "uw.")) if x]
            items.append({
                "title": r["name"], "color": TILE_EDGE[r["status"]], "payload": r,
                "right": " · ".join(([r["speed"] + " Mb/s"] if r["speed"] else []) + (bad or [f"{r['ok']} × OK"])),
                "sub": " · ".join(x for x in (
                    r["time"][11:16] if r["time"].startswith(today) else r["time"][8:10] + "." + r["time"][5:7]
                    + " " + r["time"][11:16], r["switch"], r["port"], r["ip"],
                    "+ " + ", ".join(more) if more else "",
                    r.get("note"),
                    "wysłane" if r["sent"] else "niewysłane") if x)})
        self.set_items(f"Dziś: <b>{n}</b> · razem: {len(recs)} · " +
                       (f"do wysłania: <b>{wait}</b>" if wait else "wszystko wysłane"),
                       items, self.app.open_socket, "")
        pdfs = len(pomiary.unsent_pdfs())
        self.send_btn.setEnabled(bool(wait or pdfs))
        for b in (self.note_btn, self.pdf_btn):
            b.setEnabled(bool(recs))


class TargetsPage(ListPage):
    """Wybrane urządzenia i strony: lista, włączanie, dodawanie i sprawdzenie od ręki."""

    def __init__(self, app):
        super().__init__(app, "Wybrane urządzenia")
        self.foot.hide()
        foot, (self.add_btn, self.del_btn, self.on_btn, self.test_btn) = button_footer(
            "Start: zmień", ("L|Dodaj", lambda: self.edit(None)), ("R|Usuń", self.remove),
            ("X|Wł./wył.", self.toggle), ("A|Sprawdź", self.check))
        self.layout().addWidget(foot)
        self.res, self.busy, self.del_at, self.net = {}, False, (None, 0.0), None

    def reload(self, i=0):
        items, on = cele.load(), 0
        for n, t in enumerate(items):
            on += t["on"]
            r, mine = self.res.get(t["name"]), cele.here(t, self.net)
            t["_i"] = n
            t["_row"] = {"title": t["name"], "payload": t, "sub": (r["addr"] + f" · {r['text']}") if r and t["on"] else t["addr"],
                         "right": "wyłączone" if not t["on"] else "inna sieć" if not mine else r["status"] if r else "włączone",
                         "color": "#8b98a5" if not t["on"] or not mine else TILE_EDGE[r["status"]] if r else ACCENT}
        self.set_items(f"Włączone: <b>{on}</b> z {len(items)} · sprawdzane przy każdym teście LAN" if items else
                       "Urządzenia i strony sprawdzane przy każdym gnieździe. Najłatwiej dodać je z listy: "
                       "kafelek „Sąsiedzi” → <b>D</b>. Adres wpiszesz tu, też klawiszem <b>D</b>.",
                       [t["_row"] for t in items], lambda t: self.edit(t["_i"]), "")
        if not items:
            empty = QWidget()
            empty.setObjectName("page")
            self.scroll.setWidget(empty)
        for b in (self.del_btn, self.on_btn):
            b.setEnabled(bool(items))
        self.test_btn.setEnabled(bool(on) and not self.busy)
        self.add_btn.setEnabled(len(items) < cele.MAX)
        if self.rows:
            self.rows[max(0, min(i, len(self.rows) - 1))].setFocus()

    def store(self, items, i=0):
        try:
            cele.save(items)
        except OSError as e:
            self.app.show_overlay(f"Nie udało się zapisać\n{e.strerror}", 4000)
        self.reload(i)

    def edit(self, i):
        items, app = cele.load(), self.app
        if i is None and len(items) >= cele.MAX:
            app.show_overlay(f"Najwyżej {cele.MAX} wybranych", 2500)
            return
        old = items[i] if i is not None else {"name": "", "addr": "", "on": True}

        def back(pos):
            app.stack.setCurrentWidget(self)
            self.reload(pos)

        def done(addr, name):
            name = name.lstrip("_") or addr
            try:
                cele.parse(addr)
                if any(t["name"].lower() == name.lower() for n, t in enumerate(items) if n != i):
                    raise ValueError("Taka nazwa już jest na liście")
            except ValueError as e:
                app.show_overlay(str(e), 2500)
                return
            new = {**old, "name": name, "addr": addr}
            if addr != old["addr"]:
                new["net"] = (old.get("net") or self.net) if cele.is_local(addr) else None
                if not old.get("mac") or cele.parse(addr)["host"] != cele.parse(old["addr"])["host"]:
                    new["mac"] = ""                # inne urządzenie niż to dodane z listy
                    new["net"] = self.net if cele.is_local(addr) else None
            pos = len(items) if i is None else i
            items[pos:pos + 1] = [new]
            app.stack.setCurrentWidget(self)
            self.store(items, pos)
        app.form_page.ask("Dodaj do wybranych" if i is None else "Zmień",
                          "<b>192.168.1.50</b> – ping · <b>192.168.1.50:554</b> – czy port jest otwarty<br>"
                          "<b>https://firma.pl</b> – czy strona działa",
                          [("Adres:", old["addr"], 120), ("Nazwa (np. rejestrator):", old["name"], 30)],
                          "Zapisz", done, lambda: back(i or 0))
        app.stack.setCurrentWidget(app.form_page)
        app.form_page.focus()

    def toggle(self):
        items, i = cele.load(), self.current()
        if items:
            items[i]["on"] = not items[i]["on"]
            self.store(items, i)

    def remove(self):
        items, i = cele.load(), self.current()
        if not items:
            return
        if self.del_at[0] != items[i]["name"] or time.monotonic() - self.del_at[1] > 4:
            self.del_at = (items[i]["name"], time.monotonic())
            self.app.show_overlay(f"Usunąć „{items[i]['name']}”?\nR jeszcze raz: usuń", 3500)
            return
        self.app.overlay.hide()
        del items[i]
        self.store(items, i)

    def check(self):
        on = [t for t in cele.load() if t["on"]]
        if self.busy or not on:
            return
        if not self.app.link_up:
            self.app.show_overlay("Brak kabla", 2000)
            return
        self.busy = True
        self.app.show_overlay("Sprawdzam…", 0)

        def done(res):
            self.busy = False
            self.app.overlay.hide()
            if isinstance(res, Exception):
                self.app.show_overlay(f"Błąd: {res}", 4000)
            else:
                self.res = {r["name"]: r for r in res["targets"]}
            if self.app.stack.currentWidget() is self:
                self.reload(self.current())
        hosts = self.app.lan_hosts()
        self.app.run_bg(lambda: cele.check(on, hosts=hosts), done)


class NeighborsPage(ListPage):
    """Urządzenia w sieci: Enter/dotknięcie = ping, D = do wybranych, na końcu wpisanie adresu z ręki."""
    ROW = LiteRow

    def __init__(self, app):
        super().__init__(app, "Sąsiedzi")
        self.back_cb = app.go_results
        self.foot.hide()
        foot, (self.add_btn, *_) = button_footer(
            "Start: ping", ("L|Dodaj/usuń", self.pick), ("R|Wpisz", self.type_addr), ("X|Wybrane", app.open_targets),
            ("Y|Szukaj", app.start_quick), ("A|Usługi", self.services), ("B|Opis", self.describe))
        self.layout().addWidget(foot)
        self.hint = foot.findChild(QLabel)           # podpowiedź zależy od zaznaczonego wiersza
        self.hint.hide()                             # sześć przycisków zajmuje całą szerokość (B Opis, 2026-12-20)
        self.net, self.del_at, self.keep = None, (None, 0.0), None
        self.query = ""                              # filtr listy (wiersz „Szukaj na liście…”, 2026-12-20)

    def hist(self, mac):
        """Historia i własna nazwa/notatka z spisu tej sieci (sejf)."""
        ch = (self.app.results.get(ARP_IDX) or {}).get("changes") or {}
        return (ch.get("history") or {}).get(mac or "", {})

    def describe(self):
        """B: opis zaznaczonego urządzenia – historia obecności, własna nazwa i notatka (2026-12-20)."""
        if self.rows:
            x = self.payloads[self.current()]
            if x.get("mac") or x.get("addr"):
                self.keep = x["key"]
                self.app.device_info(x)
            else:
                self.app.show_overlay("Wybierz urządzenie", 1500)

    def ask_query(self):
        app = self.app

        def done(q):
            self.query = q.strip()
            self.back_here(None)
        app.form_page.ask("Szukaj na liście", "Fragment nazwy, adresu, MAC-a, producenta albo rodzaju (np. „kamera”, „.50”, „brother”).",
                          [("Szukaj:", self.query, 40)], "Szukaj", done, lambda: self.back_here(None))
        app.stack.setCurrentWidget(app.form_page)
        app.form_page.focus()

    def entries(self):
        """Wiersze: najpierw problemy (konflikt IP, inny MAC, brak stałego, nowe), inna adresacja, potem wybrane, pozostałe ze skanu
        po adresach, wpisane z ręki, „Wpisz adres”."""
        arp = self.app.results.get(ARP_IDX) or {}
        hosts = [dict(h) for h in (arp.get("details") or {}).get("hosts") or []]
        gw = ((self.app.results.get(ARP_IDX + 1) or {}).get("details") or {}).get("gateway")
        res, out, used = {r["name"]: r for r in arp.get("targets") or []}, [], set()
        for t in cele.load():
            if not cele.here(t, self.net):
                continue
            r = res.get(t["name"])
            addr = r["addr"] if r else t["addr"]
            now = cele.parse(addr)["host"]
            h = next((h for h in hosts if h["ip"] == now and t["mac"] in ("", h["mac"])), None)
            if h and cele.parse(t["addr"])["kind"] == "ping":
                used.add((h["ip"], h["mac"]))
            st = r["status"] if r and t["on"] else None
            out.append({"key": "t" + t["name"], "addr": addr, "name": t["name"], "target": t["name"],
                        "right": addr if len(addr) <= 22 else now[:22],
                        "sub": " · ".join(x for x in ("★ wybrane" if t["on"] else "★ wybrane, wyłączone", r["text"] if st else "",
                                                      h["mac"] if h else t["mac"], h["vendor"] if h else "") if x),
                        "color": TILE_EDGE[st] if st else ACCENT})
        ch = arp.get("changes") or {}
        new = {x["mac"] for x in ch.get("new", [])}
        moved = {x["mac"]: x["old"] for x in ch.get("moved", [])}
        repl = {x["mac"]: x for x in ch.get("replaced", [])}
        for h in hosts:
            if (h["ip"], h["mac"]) in used:
                continue
            v = h.get("vendor") or ""
            own, clash = "ten tester" in v, "KONFLIKT" in v
            mark = (f"! inny MAC – był tu: {repl[h['mac']]['old_vendor'] or 'inne urządzenie'}" if h["mac"] in repl else
                    "● nowe" if h["mac"] in new else f"był {moved[h['mac']]}" if h["mac"] in moved else "")
            hs = self.hist(h["mac"])
            if hs.get("label"):
                h["name"] = hs["label"]
            if hs.get("note"):
                mark = " · ".join(x for x in (mark, "✎ " + hs["note"]) if x)
            vd = self.app.vendor_dev(h["ip"])
            if vd and vd["warnings"]:
                mark = " · ".join(x for x in (mark, f"! uwagi: {len(vd['warnings'])} (A)") if x)
            out.append({"key": h["ip"] + h["mac"], "addr": h["ip"], "name": h.get("name") or v or "producent nieznany", "mac": h["mac"], "own": own,
                        "right": h["ip"], "sub": " · ".join(x for x in (mark, h.get("kind") if h.get("kind") not in (None, "inne") and h["ip"] != gw else "",
                                                                         h.get("model") or (v if h.get("name") else ""), h["mac"],
                                                                         "router (brama)" if h["ip"] == gw else "") if x),
                        "rank": 0 if clash else 1 if h["mac"] in repl else 3 if h["mac"] in new else 9,
                        "color": TILE_EDGE["BŁĄD"] if clash else TILE_EDGE["UWAGA"] if h["mac"] in repl else
                        ACCENT if h["mac"] in new else TILE_EDGE["POMINIĘTO"] if own else "#8b98a5"})
        for x in ch.get("missing", []):
            out.append({"key": "x" + x["mac"], "addr": x["ip"] or "", "name": x.get("name") or x["vendor"] or "producent nieznany", "mac": x["mac"],
                        "right": x["ip"] or "", "missing": True, "rank": 2 if x["stable"] else 9,
                        "sub": " · ".join(("✗ brak – stałe urządzenie" if x["stable"] else "brak od poprzedniej wizyty",
                                           f"ostatnio {spis.date_text(x.get('last'))}", x["mac"])),
                        "color": TILE_EDGE["UWAGA"] if x["stable"] else TILE_EDGE["POMINIĘTO"]})
        # inna adresacja zaraz pod problemami i nowymi urządzeniami (prośba Piotra 2026-12-19; wcześniej na dole listy)
        out += [{**x, "rank": 4} for x in self.other_entries()]
        out.sort(key=lambda x: x.get("rank", 9))    # sortowanie stabilne: w grupie zostaje kolejność adresów
        if self.query:
            q = self.query.lower()
            out = [x for x in out if q in " ".join(str(x.get(k) or "") for k in ("name", "addr", "mac", "sub", "right")).lower()]
        if len(out) > 8 or self.query:
            out.insert(0, {"key": "f", "name": f"Szukaj: „{self.query}” – znaleziono {len(out)}" if self.query else "Szukaj na liście…",
                           "right": "", "color": ACCENT if self.query else LINE, "find": True,
                           "sub": "Start: pokaż wszystko" if self.query else "nazwa, adres, MAC, producent albo rodzaj"})
        for m in self.app.manual:
            out.append({"key": "m" + m["addr"], "addr": m["addr"], "name": m["addr"], "right": m.get("status", ""),
                        "sub": " · ".join(x for x in ("wpisane ręcznie", m.get("text")) if x),
                        "color": TILE_EDGE[m["status"]] if m.get("status") else "#8b98a5", "manual": m})
        if "inne_sieci" not in self.app.extra:
            out.append({"key": "s", "name": "Szukaj innych adresacji… (Y)", "right": "", "color": LINE, "search": True,
                        "sub": "urządzenia ze stałymi adresami z innej sieci na tym samym kablu, ok. 30 s"})
        out.append({"key": "+", "name": "Wpisz adres…", "right": "", "sub": "gdy urządzenia nie ma na liście: adres IP, nazwa, port albo strona",
                    "color": LINE, "type": True})
        if hosts:
            out.append({"key": "gone", "name": "Co zniknęło?…", "right": "", "color": LINE, "gone": True,
                        "sub": "odłącz bezpiecznik albo przełącznik i zobacz, co na nim wisi"})
            out.append({"key": "csv", "name": "Lista na pendrive (arkusz CSV)…", "right": "", "color": LINE, "csv": True,
                        "sub": "wszystkie urządzenia z rodzajem, nazwą, historią i usługami – do Excela"})
        return out

    def other_entries(self):
        """Wynik szukania S: urządzenia z inną adresacją – Enter = ping z dodatkowego adresu w ich sieci."""
        d = self.app.extra.get("inne_sieci") or {}
        mine = {h["mac"] for h in self.app.lan_hosts() or []}      # z IPv6 odpowiada też własna sieć – ta jest już wyżej
        hosts = [h for h in d.get("hosts") or [] if h["ip"][0].isdigit() or h["mac"] not in mine]
        nets = dict(d.get("nets") or {})
        # urządzenia, które przedstawiły się protokołem producenta (Hikvision, Dahua…) – słychać je z każdej adresacji
        known = {h["ip"] for h in hosts} | {h["ip"] for h in self.app.lan_hosts() or []}
        for v in self.app.extra.get("producenci") or []:
            if v.get("own") or v["ip"] in known:
                continue
            known.add(v["ip"])
            hosts.append({"ip": v["ip"], "mac": v["mac"], "vendor": v["vendor"], "how": v["proto"]})
            net = v["ip"].rsplit(".", 1)[0] + ".0/24"
            if not d.get("nets"):
                nets[net] = nets.get(net, 0) + 1
        if not hosts:
            return []
        n6 = sum(1 for h in hosts if not h["ip"][0].isdigit())
        n4 = len(hosts) - n6
        only6 = f"{n6} {'urządzenie odpowiada' if n6 == 1 else 'urządzenia odpowiadają' if 2 <= n6 % 10 <= 4 and not 12 <= n6 % 100 <= 14 else 'urządzeń odpowiada'} tylko po IPv6"
        head = ("Inna adresacja: " + ", ".join(f"{k} · {v}" for k, v in list(nets.items())[:3])
                + (f" i {len(nets) - 3} więcej" if len(nets) > 3 else "")) if nets else "Innej adresacji nie znaleziono"
        sub = [f"{n4} urz." if n4 else "", only6 if n6 else "",
               (f"szukanie {d.get('time', '')}, {d.get('secs', 0)} s" + (" (przerwane)" if d.get("ended") == "przerwane" else ""))
               if d else "rozpoznane protokołem producenta – Y: szukaj wszystkich"]
        # nagłówek tylko przy znalezionej innej sieci – „nic nie znaleziono” nad samymi urządzeniami IPv6 mylił (Piotr, 2026-12-19)
        out = [{"key": "o", "name": head, "right": "", "info": True, "color": "#a371f7", "sub": " · ".join(x for x in sub if x)}] if nets else []
        for h in hosts:
            v6 = not h["ip"][0].isdigit()
            a6 = f"{h['ip6']}%{IFNAME}" if v6 and h.get("ip6") else ""
            vd = None if v6 else self.app.vendor_dev(h["ip"], h["mac"])
            warn = f"! uwagi: {len(vd['warnings'])} (A)" if vd and vd["warnings"] else ""
            out.append({"key": "o" + h["ip"] + h["mac"], "addr": a6 if v6 else h["ip"],
                        "name": (vd and (vd["name"] or f"{vd['vendor']} {vd['model']}".strip())) or h.get("vendor") or "producent nieznany",
                        "mac": h["mac"], "other": True, "v6": v6, "right": "tylko IPv6" if v6 else h["ip"],
                        "sub": " · ".join(x for x in (warn, "inna sieć" if not v6 else "adres IPv4 nieznany" + (", ping po IPv6" if a6 else ""),
                                                      vd and vd["name"] and vd["model"], h["mac"], vd["proto"] if vd else h.get("how")) if x),
                        "color": "#a371f7"})
        return out

    def update_hint(self):
        """Podpowiedź w stopce dla zaznaczonego wiersza (wcześniej zawsze „Enter: ping”, także na nagłówku, 2026-12-19)."""
        if not self.rows:
            self.hint.setText("Y: szukaj")
            return
        x = self.payloads[self.current()]
        if x.get("csv"):
            t = "Start: zapisz"
        elif x.get("gone"):
            t = "Start: uruchom"
        elif x.get("find"):
            t = "Start: pokaż wszystko" if self.query else "Start: szukaj"
        elif x.get("search"):
            t = "Start: szukaj"
        elif x.get("type"):
            t = "Start: wpisz adres"
        elif x.get("info"):
            t = "Start: opis"
        elif x.get("v6"):
            t = "Start: ping IPv6" if x.get("addr") else "Start: opis"
        elif x.get("own"):
            t = "to ten tester"
        else:
            try:
                ping = x.get("other") or cele.parse(x.get("addr") or "")["kind"] == "ping"
            except ValueError:
                ping = True
            t = "Start: ping" if ping else "Start: sprawdź"
        self.hint.setText(t)

    def move(self, dy):
        super().move(dy)              # bez zapętlenia (ListPage zatrzymuje się na końcach)
        self.update_hint()

    def reload(self, keep=None):
        arp = self.app.results.get(ARP_IDX) or {}
        items = [{"title": x["name"], "right": x["right"], "sub": x["sub"], "color": x["color"], "payload": x} for x in self.entries()]
        kinds = (arp.get("details") or {}).get("kinds")
        self.set_items(html.escape(arp.get("summary") or "brak wyniku") + (f"<br>{html.escape(kinds)}" if kinds else "")
                       + (" · trwa sprawdzanie wybranych…" if self.app.targets_busy else ""),
                       items, self.open_row, "")
        first = 1 if len(self.payloads) > 1 and self.payloads[0].get("find") else 0     # wiersz szukania nad listą
        i = next((i for i, p in enumerate(self.payloads) if p["key"] == keep), first)
        self.rows[i].setFocus()
        self.update_hint()
        if i:
            QTimer.singleShot(0, lambda r=self.rows[i]: r in self.rows and self.scroll.ensureWidgetVisible(r, 0, 60))

    def key(self):
        return self.payloads[self.current()]["key"] if self.rows else None

    def back_here(self, keep=None):
        self.app.stack.setCurrentWidget(self)
        self.reload(keep or self.keep)

    def open_item(self, x):
        self.open_row(x)

    def open_row(self, x):
        self.keep = x["key"]
        if x.get("csv"):
            self.app.export_csv()
        elif x.get("gone"):
            self.app.start_gone()
        elif x.get("find"):
            if self.query:
                self.query = ""
                self.back_here(None)
            else:
                self.ask_query()
        elif x.get("type"):
            self.type_addr()
        elif x.get("search"):
            self.app.start_quick()
        elif x.get("info"):
            self.app.show_overlay("Urządzenia z inną adresacją niż tester.\nStart na urządzeniu = ping\n(tester dokłada na chwilę adres w jego sieci;\n"
                                  "„tylko IPv6” = ping po adresie IPv6)", 5000)
        elif x.get("v6") and x.get("addr"):
            self.app.open_ping({"addr": x["addr"], "name": f"{x['name']} (IPv6)"})
        elif x.get("v6"):
            self.app.show_overlay("Odpowiada tylko po IPv6\nadresu IPv4 nie znaleziono w typowych zakresach,\na adresu IPv6 nie zapamiętano – Y: szukaj od nowa", 4500)
        elif x.get("other"):
            self.app.ping_other(x)
        elif x.get("own"):
            self.app.show_overlay("To ten tester", 1500)
        elif cele.parse(x["addr"])["kind"] == "ping":
            self.app.open_ping({"addr": x["addr"], "name": x["name"]})
        else:
            self.check(x)

    def services(self):
        """A: jakie usługi ma zaznaczone urządzenie (porty, strona, certyfikat, SNMP…) – prośba Piotra 2026-12-19."""
        if self.rows:
            self.services_for(self.payloads[self.current()])

    def services_for(self, x):
        addr = x.get("addr") or ""
        if x.get("own"):
            self.app.show_overlay("To ten tester", 1500)
        elif x.get("v6") or not re.fullmatch(r"\d+\.\d+\.\d+\.\d+", addr):
            self.app.show_overlay("Usługi sprawdzam dla urządzeń z adresem IPv4" + ("\n(to urządzenie odpowiada tylko po IPv6)" if x.get("v6") else ""), 3000)
        elif x.get("other"):                       # inna adresacja: na czas sprawdzania drugi adres w jego sieci (jak przy pingu)
            self.keep = x["key"]
            self.app.with_alias(x, lambda: self.app.scan_services(addr, x["name"], alias=True))
        else:
            self.keep = x["key"]
            self.app.scan_services(addr, x["name"])

    def check(self, x):
        """Port albo strona: jedno sprawdzenie zamiast pingu."""
        if not self.app._can_measure():
            return
        self.app.show_overlay("Sprawdzam…", 0)

        def done(r):
            self.app.overlay.hide()
            if isinstance(r, Exception):
                r = {"status": "BŁĄD", "text": str(r)}
            if x.get("manual"):
                x["manual"].update(status=r["status"], text=r["text"])
            if self.app.stack.currentWidget() is self:
                self.app.show_overlay(f"{x['name']}\n{r['text']}", 4000, danger=r["status"] == "BŁĄD")
                self.reload(self.key())
        self.app.run_bg(lambda: cele.check_one(cele.lan.Ctx(IFNAME), {"name": x["name"], "addr": x["addr"]}), done)

    def type_addr(self):
        app = self.app

        def done(addr):
            try:
                kind = cele.parse(addr)["kind"]
            except ValueError as e:
                app.show_overlay(str(e), 2500)
                return
            m = next((m for m in app.manual if m["addr"] == addr), None)
            if not m:
                m = {"addr": addr}
                app.manual.append(m)
            self.back_here("m" + addr)
            x = self.payloads[self.current()]
            self.keep = x["key"]
            if kind == "ping":
                app.open_ping({"addr": addr, "name": addr})
            else:
                self.check(x)
        app.form_page.ask("Wpisz adres", "<b>192.168.1.50</b> – ping · <b>192.168.1.50:554</b> – czy port jest otwarty<br>"
                          "<b>https://firma.pl</b> – czy strona działa", [("Adres:", "", 120)], "Sprawdź", done,
                          lambda: self.back_here("+"))
        app.stack.setCurrentWidget(app.form_page)
        app.form_page.focus()

    def pick(self):
        """D: dodaje wiersz do wybranych albo (dwa razy D) usuwa."""
        app = self.app
        if not self.rows or not app.need_pin(self.pick):
            return
        x, items = self.payloads[self.current()], cele.load()
        self.keep = x["key"]
        if x.get("type"):
            self.type_addr()
            return
        if x.get("own"):
            app.show_overlay("To ten tester", 1500)
            return
        if x.get("target"):
            if self.del_at[0] != x["target"] or time.monotonic() - self.del_at[1] > 4:
                self.del_at = (x["target"], time.monotonic())
                app.show_overlay(f"Usunąć „{x['target']}” z wybranych?\nL jeszcze raz: usuń", 3500)
                return
            app.overlay.hide()
            self.store([t for t in items if t["name"] != x["target"]], None)
            return
        if len(items) >= cele.MAX:
            app.show_overlay(f"Najwyżej {cele.MAX} wybranych\nusuń któreś w „Wybrane” (X)", 3000)
            return
        maker = re.sub(r"^(KONFLIKT IP · )", "", x["name"]) if x.get("mac") and x["name"] != "producent nieznany" else ""
        taken = {t["name"].lower() for t in items}
        words = [v for v in maker.split() if v.lower() not in ("hangzhou", "shenzhen", "zhejiang", "guangdong", "beijing", "shanghai")] or ["?"]
        name = f"{words[0].strip(',.')} .{x['addr'].rsplit('.', 1)[1]}" if maker else x["addr"][:30]

        def done(name):
            name = name.lstrip("_")
            if not name or name.lower() in taken:
                app.show_overlay("Taka nazwa już jest na liście" if name else "Wpisz nazwę", 2500)
                return
            if x.get("manual"):
                app.manual.remove(x["manual"])
            self.store(items + [{"name": name, "addr": x["addr"], "on": True, "mac": x.get("mac", ""),
                                 "net": self.net if cele.is_local(x["addr"]) else None}], "t" + name)
            app.show_overlay(f"Dodano: {name}\nsprawdzane przy każdym teście w tej sieci"
                             if cele.is_local(x["addr"]) else f"Dodano: {name}\nsprawdzane przy każdym teście", 2500)
        app.form_page.ask("Dodaj do wybranych", f"<b>{html.escape(x['addr'])}</b> {x.get('mac', '')}<br>{html.escape(maker)}",
                          [("Nazwa (np. rejestrator):", name, 30)], "Dodaj", done, self.back_here)
        app.stack.setCurrentWidget(app.form_page)
        app.form_page.focus()

    def store(self, items, keep):
        try:
            cele.save(items)
        except OSError as e:
            self.app.show_overlay(f"Nie udało się zapisać\n{e.strerror}", 4000)
        self.back_here(keep or "")


class NamePage(QWidget):
    """Nazwa gniazda przed zapisaniem wyniku."""

    def __init__(self, app):
        super().__init__()
        self.setObjectName("page")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(TopBar("Zapisz gniazdo", on_back=app.name_cancel))
        box = QVBoxLayout()
        box.setContentsMargins(24, 24, 24, 24)
        box.setSpacing(12)
        self.label = QLabel("")
        self.label.setWordWrap(True)
        self.label.setStyleSheet(f"color:{TEXT}; font-size:15px;")
        box.addWidget(self.label)
        self.edit = QLineEdit()
        self.edit.setMaxLength(40)
        self.edit.setStyleSheet(f"font:20px '{MONO}'; padding:8px; background:{PANEL2};"
                                f" color:{TEXT}; border:1px solid {ACCENT}; border-radius:6px;")
        box.addWidget(self.edit)
        self.note = QLabel("")
        self.note.setWordWrap(True)
        self.note.setStyleSheet("color:#d29922; font-size:13px;")
        box.addWidget(self.note)
        box.addStretch()
        lay.addLayout(box, 1)
        foot, _ = button_footer("Start: zapisz  Select: rezygnuj", ("Zapisz", app.name_entered))
        lay.addWidget(foot)

    def ask(self, info, name, note=""):
        self.label.setText(info)
        self.note.setText(note)
        self.edit.setText(name)
        self.edit.selectAll()                     # pisanie od razu zastępuje podpowiedź
        self.edit.setFocus()


class FormPage(QWidget):
    """Kilka pól do wpisania; Enter przechodzi dalej, na ostatnim polu zatwierdza."""

    def __init__(self, app):
        super().__init__()
        self.setObjectName("page")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.bar = TopBar("", on_back=self.cancel)
        lay.addWidget(self.bar)
        box = QVBoxLayout()
        box.setContentsMargins(24, 16, 24, 8)
        box.setSpacing(8)
        self.info = QLabel("")
        self.info.setWordWrap(True)
        self.info.setStyleSheet(f"color:{MUTED}; font-size:13px;")
        box.addWidget(self.info)
        self.rows = []
        for _ in range(3):
            lab, ed = QLabel(""), QLineEdit()
            ed.setStyleSheet(f"QLineEdit {{ font:17px '{MONO}'; padding:7px; background:{PANEL2}; color:{TEXT};"
                             f" border:1px solid #2d3743; border-radius:6px; }} QLineEdit:focus {{ border-color:{ACCENT}; }}")
            box.addWidget(lab)
            box.addWidget(ed)
            self.rows.append((lab, ed))
        box.addStretch()
        lay.addLayout(box, 1)
        foot, (self.ok_btn,) = button_footer("Start: dalej  Select: rezygnuj", ("", self.submit))
        lay.addWidget(foot)
        self.on_ok = self.on_cancel = self.on_type = None
        self.secret = False
        for _, ed in self.rows:
            ed.textEdited.connect(lambda _t: self.on_type and self.on_type())

    def ask(self, title, info, fields, ok, on_ok, on_cancel, secret=False, on_type=None):
        """secret: pola z PIN-em (kropki, tekst bez poprawiania spacji); on_type: po każdym znaku."""
        self.secret, self.on_type = secret, on_type
        self.bar.title.setText(title)
        self.info.setText(info)
        self.ok_btn.setText(ok)
        self.on_ok, self.on_cancel = on_ok, on_cancel
        for i, (lab, ed) in enumerate(self.rows):
            show = i < len(fields)
            lab.setVisible(show)
            ed.setVisible(show)
            if show:
                lab.setText(fields[i][0])
                ed.setEchoMode(QLineEdit.EchoMode.Password if secret else QLineEdit.EchoMode.Normal)
                ed.setMaxLength(fields[i][2])
                ed.setText(fields[i][1])
        self.n = len(fields)

    def focus(self):
        self.rows[0][1].setFocus()
        self.rows[0][1].end(False)

    def enter(self):
        i = next((i for i, (_, ed) in enumerate(self.rows) if ed.hasFocus()), 0)
        if i + 1 < self.n:
            self.rows[i + 1][1].setFocus()
        else:
            self.submit()

    def submit(self):
        self.on_ok(*(ed.text() if self.secret else " ".join(ed.text().split()) for _, ed in self.rows[:self.n]))

    def cancel(self):
        self.on_cancel()


class PingChart(QWidget):
    """Wykres jednego celu: linia = średnia, jasny pas = min–maks, czerwone = zgubione pakiety."""
    LEFT, HEAD = 38, 20

    def __init__(self, name, color):
        super().__init__()
        self.name, self.color, self.target = name, QColor(color), ""
        self.track, self.whole = None, True

    @staticmethod
    def top(cols):
        """Góra skali: pojedynczy skok nie może spłaszczyć reszty wykresu."""
        tops = sorted(c[1] for c in cols if c[1] is not None)
        if not tops:
            return 1
        want = min(tops[-1], tops[int(len(tops) * 0.95)] * 3) * 1.1
        return next((m * 10 ** e for e in range(0, 5) for m in (1, 2, 5) if m * 10 ** e >= want), 10000)

    def paintEvent(self, _):
        q, tr = QPainter(self), self.track
        w, h = self.width() - 10, self.height()
        f = QFont(MONO)
        f.setPixelSize(12)
        q.setFont(f)
        n = tr.numbers() if tr else None
        q.setPen(self.color)
        q.drawText(8, 14, self.name)
        if n and n["sent"]:
            txt = (f"śr. {num(n['avg_ms'])}  maks {num(n['max_ms'])} ms" if tr.ok else "nie odpowiada")
            loss = f"straty {n['lost']} ({num(n['loss_pct'], 1 if n['loss_pct'] < 10 else 0)}%)"
            q.setPen(QColor("#f85149" if n["lost"] else MUTED))
            q.drawText(0, 0, w, 18, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, loss)
            q.setPen(QColor(TEXT))
            q.drawText(0, 0, w - 150, 18, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, txt)
        q.setPen(QColor(MUTED))
        q.drawText(80, 14, self.target)
        x0, y0, pw, ph = self.LEFT, self.HEAD, w - self.LEFT, h - self.HEAD - 6
        q.fillRect(x0, y0, pw, ph, QColor(PANEL))
        cols = tr.columns(self.whole)[0] if tr else []
        top = self.top(cols)
        f.setPixelSize(10)
        q.setFont(f)
        for frac in (0, 0.5, 1):
            y = int(y0 + ph * (1 - frac))
            q.setPen(QColor(LINE))
            q.drawLine(x0, y, x0 + pw, y)
            q.setPen(QColor(MUTED))
            q.drawText(0, y - (1 if frac == 1 else 7), x0 - 5, 14, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                       f"{top * frac:g}".replace(".", ","))
        if not cols:
            return
        slots = max(60, len(cols)) if self.whole else 300        # na początku nie rozciągaj paru próbek
        step = pw / slots

        def y_of(ms):
            return y0 + ph * (1 - min(ms, top) / top)
        band, red, spike = QColor(self.color), QColor("#f85149"), QColor("#d29922")
        band.setAlpha(90)
        prev = None
        for i, c in enumerate(cols):
            x = x0 + i * step
            cw = max(1, int(x0 + (i + 1) * step) - int(x))
            if c[4]:                                              # im więcej zgubionych, tym mocniejsza czerwień
                red.setAlpha(110 + int(145 * c[4] / (c[3] + c[4])))
                q.fillRect(int(x), y0, max(2, cw), ph, red)
            if not c[3]:
                prev = None
                continue
            lo, hi, avg = y_of(c[0]), y_of(c[1]), y_of(c[2] / c[3])
            if lo - hi >= 1:
                q.fillRect(int(x), int(hi), cw, int(lo - hi) + 1, band)
            if c[1] > top:                                        # skok poza skalę
                q.fillRect(int(x), y0, max(2, cw), 5, spike)
            mid = x + step / 2
            q.setPen(QPen(self.color, 1.5))
            if prev:
                q.drawLine(int(prev[0]), int(prev[1]), int(mid), int(avg))
            else:
                q.drawPoint(int(mid), int(avg))
            prev = (mid, avg)


class PingPage(QWidget):
    """Długi ping bramy i internetu. Pierwsze Esc kończy pomiar, drugie wychodzi."""

    def __init__(self, app):
        super().__init__()
        self.app, self.proc, self.buf, self.stats = app, None, b"", None
        self.dev = None                           # {"addr", "name"}: ping jednego urządzenia z listy sąsiadów
        # bez dev mierzone są zawsze brama i internet; view = co widać: "gw", "net" albo "both";
        # solo = widok, z którym ping otwarto ze szczegółów (X przełącza solo ↔ oba, pomiar trwa dalej)
        self.view, self.solo = "both", None
        self.reported = None                      # trwająca przerwa, o której początku już jest wpis w dzienniku
        self.setObjectName("page")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.bar = TopBar("Długi ping", on_back=self.back)
        lay.addWidget(self.bar)
        self.state = QLabel("")
        self.state.setFixedHeight(30)
        lay.addWidget(self.state)
        self.gw, self.net = PingChart("Brama", "#4493f8"), PingChart("Internet", "#3fb950")
        lay.addWidget(self.gw, 1)
        lay.addWidget(self.net, 1)
        self.axis = QLabel("")
        self.axis.setStyleSheet(f"font:11px '{MONO}'; color:{MUTED}; padding-left:38px;")
        self.axis.setFixedHeight(16)
        lay.addWidget(self.axis)
        self.list = QLabel("")
        self.list.setStyleSheet(f"font:12px '{MONO}'; padding:4px 10px;")
        self.list.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.list.setFixedHeight(86)
        lay.addWidget(self.list)
        foot, (self.list_btn, self.zoom_btn, self.both_btn, self.save_btn, self.run_btn) = button_footer(
            "", ("L|Przerwy", self.show_outages), ("R|5 min", self.zoom),
            ("X|Oba pingi", self.toggle_view), ("Y|Zapisz", app.save_socket), ("A|Zakończ", self.toggle))
        lay.addWidget(foot)

    def running(self):
        return self.proc is not None

    def set_view(self, view, solo=None):
        """Co widać; pomiar bramy i internetu idzie zawsze razem, więc przełączenie nie gubi historii."""
        self.view, self.solo = (view, solo) if not self.dev else ("gw", None)
        self.gw.setVisible(self.view != "net")
        self.net.setVisible(self.view != "gw" and not self.dev)
        self.bar.title.setText("Ping · " + self.dev["name"] if self.dev else
                               {"gw": "Ping · brama", "net": "Ping · internet"}.get(self.view, "Długi ping"))
        self.both_btn.setVisible(bool(self.solo))
        if self.solo:
            self.both_btn.label("Oba pingi" if self.view == self.solo else
                                "Tylko brama" if self.solo == "gw" else "Tylko internet")
        self.refresh()

    def toggle_view(self):
        if self.solo:
            self.set_view(self.solo if self.view == "both" else "both", self.solo)

    def start(self, dev=None):
        if self.proc:
            return
        self.dev = dev
        self.stats, self.buf, self.reported = dlugi_ping.Stats(bool(dev)), b"", None
        self.gw.name = "Ping" if dev else "Brama"
        self.save_btn.setVisible(not dev)
        for ch, tr in ((self.gw, self.stats.gw), (self.net, self.stats.net)):
            ch.track, ch.whole, ch.target = tr, True, ""
        self.zoom_btn.label("5 min")
        self.error = ""
        p = self.proc = QProcess(self)
        p.readyReadStandardOutput.connect(self.on_output)
        p.finished.connect(self.on_finished)
        p.errorOccurred.connect(lambda e: self.on_finished() if e == QProcess.ProcessError.FailedToStart else None)
        p.start("/usr/bin/python3", [PINGER, "-i", IFNAME] + (["-t", dev["addr"]] if dev else []))
        self.log("start")
        self.refresh()

    def log(self, text):
        log_event(("ping urządzenia: " if self.dev else "długi ping: ") + text)      # dziennik jest jawny: bez adresu

    def stop(self):
        """Kończy pomiar i zapisuje wynik. Wywoływane też przed wyłączeniem systemu."""
        p = self.proc
        if not p:
            return
        p.finished.disconnect()
        if not self.stats.n:
            self.error = "przerwany, zanim coś zmierzył"
        p.terminate()
        p.waitForFinished(1500)
        self.on_finished()

    def on_finished(self, *_):
        if not self.proc:
            return
        self.on_output()
        err = bytes(self.proc.readAllStandardError()).decode(errors="replace").strip()
        self.proc.deleteLater()
        self.proc = None
        st = self.stats
        if not st.n:
            self.error = self.error or err[-150:] or "pomiar nie ruszył"
        elif self.dev:                            # szybkie sprawdzenie – nie należy do wyniku gniazda
            st.close()
            self.log(f"koniec, {fmt_long(st.n)}, przerw {st.outages_n}, zgubione {st.gw.lost}")
        else:
            rep = st.report()
            st.close()                            # przerwa trwająca do końca pomiaru też się liczy
            rep.update(kind="ping", gateway_ip=self.gw.target, internet_ip=self.net.target)
            try:
                self.app._write_json("ping", rep)
            except OSError:
                self.error = "nie udało się zapisać wyniku"
            self.app.attach("ping", rep)
            log_event(f"długi ping: koniec, {fmt_long(st.n)}, przerw {st.outages_n}, "
                      f"zgubione: brama {st.gw.lost}, internet {st.net.lost}")
        self.refresh()

    def on_output(self):
        if not self.proc:
            return
        self.buf += bytes(self.proc.readAllStandardOutput())
        *lines, self.buf = self.buf.split(b"\n")
        for ln in lines:
            try:
                m = json.loads(ln)
            except json.JSONDecodeError:
                continue
            if m["type"] in ("start", "gateway"):
                self.gw.target = m["gateway"] or "brak bramy"
                self.net.target = m.get("internet") or self.net.target
            elif m["type"] == "error":
                self.error = m["text"]
            elif m["type"] == "ping":
                done = self.stats.add(m)
                cur = self.stats.ongoing()
                if cur and cur is not self.reported:              # od razu, bo prąd może się skończyć
                    self.reported = cur
                    self.log(dlugi_ping.CAUSES[cur["cause"]])
                if done:
                    self.log(f"wróciło po {done['s']} s")
        if self.isVisible():
            self.refresh()

    def refresh(self):
        st = self.stats
        if not st:
            return
        cur, lvl, n = st.ongoing(), st.level(), st.outages_n
        if self.error:
            text, bg = self.error, "#5c1e1b"
        elif not st.n:
            text, bg = "zaczynam…", PANEL2
        elif cur:
            text = f"TERAZ {fmt_long(cur['s'])}: {dlugi_ping.CAUSES[cur['cause']]}"
            bg = TILE_BG["BŁĄD"]
        else:
            lost = sum(t.lost for t in (st.gw, st.net) if t.ok)
            what = (f"{n} {'przerwa' if n == 1 else 'przerwy' if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else 'przerw'}"
                    f", razem {fmt_long(st.outage_s)}" if n else
                    "bez przerw, pojedyncze straty" if lost else "bez przerw i strat" if lvl == "OK" else
                    "nie odpowiada na ping" if self.dev else "nic nie odpowiada")
            text, bg = f"{'trwa' if self.proc else 'koniec,'} {fmt_long(st.n)} · {what}", TILE_BG[lvl]
        self.state.setText(text)
        self.state.setStyleSheet(f"background:{bg}; font-size:15px; font-weight:600; padding-left:10px;")
        if st.n:
            span = "cały pomiar" if self.gw.whole else "ostatnie 5 min"
            per = f", 1 kolumna = {fmt_long(st.gw.per)}" if self.gw.whole and st.gw.per > 1 else ""
            a = st.start if self.gw.whole else max(st.start, st.end - 299)
            self.axis.setText(f"{time.strftime('%H:%M:%S', time.localtime(a))} – "
                              f"{time.strftime('%H:%M:%S', time.localtime(st.end))} · {span}{per}")
        else:
            self.axis.setText("")
        last = list(reversed(st.outages))
        rows = [self.outage_text(o) for o in last[:4 if len(last) <= 4 else 3]]
        if len(last) > 4:
            rows.append(f"… i {n - 3} wcześniejszych (L)")
        if not rows:
            rows = ["Tu pojawią się przerwy: od 2 sekund bez odpowiedzi."] if not cur else []
            if self.dev and st.n >= 3 and not st.gw.ok and not cur:
                rows = ["Jest wyłączone, ma inny adres albo nie odpowiada na ping.", "Skan sieci pokazuje także takie, które milczą na ping."]
        self.list.setText("\n".join(rows))
        self.list_btn.setEnabled(bool(last))
        self.save_btn.setEnabled(not self.proc and self.app.can_save_socket())
        self.run_btn.label("Zakończ" if self.proc else "Od nowa")
        self.gw.update()
        self.net.update()

    @staticmethod
    def outage_text(o):
        return (time.strftime("%H:%M:%S", time.localtime(o["t"]))
                + f"  {fmt_long(o['s']):<12}{dlugi_ping.CAUSES[o['cause']]}")

    def zoom(self):
        whole = not self.gw.whole
        self.gw.whole = self.net.whole = whole
        self.zoom_btn.label("5 min" if whole else "Całość")
        self.refresh()

    def toggle(self):
        if self.proc:
            self.stop()
        else:
            self.app.open_ping(self.dev, self.view, self.solo)

    def back(self):
        if self.proc:
            self.stop()
            if self.dev:                          # z listy wchodzi się tu na chwilę – jedno Esc wystarczy
                self.app.leave_ping()
        else:
            self.app.leave_ping()

    def show_outages(self):
        if self.stats and self.stats.outages:
            self.app.open_outages([self.outage_text(o) for o in reversed(self.stats.outages)], self.stats)


def fmt_mbps(v):
    return num(v, 0 if v >= 100 else 1)


class SpeedChart(QWidget):
    """Prędkość w czasie: obie strony na jednym wykresie."""

    def __init__(self):
        super().__init__()
        self.data = {}

    def paintEvent(self, _):
        q, f = QPainter(self), QFont(MONO)
        f.setPixelSize(10)
        q.setFont(f)
        x0, y0, pw, ph = 44, 8, self.width() - 56, self.height() - 14
        q.fillRect(x0, y0, pw, ph, QColor(PANEL))
        top = max([v for pts in self.data.values() for _, v in pts] or [1]) * 1.05
        top = next((m * 10 ** e for e in range(0, 5) for m in (1, 2, 2.5, 4, 5, 6, 8, 10) if m * 10 ** e >= top), 100000)
        for frac in (0, 0.5, 1):
            y = int(y0 + ph * (1 - frac))
            q.setPen(QColor(LINE))
            q.drawLine(x0, y, x0 + pw, y)
            q.setPen(QColor(MUTED))
            q.drawText(0, y - 7, x0 - 5, 14, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                       f"{top * frac:g}".replace(".", ","))
        for k, pts in self.data.items():
            q.setPen(QPen(QColor(SpeedPage.COLOR[k]), 2))
            xy = [(int(x0 + pw * min(t, 8) / 8), int(y0 + ph * (1 - v / top))) for t, v in pts]
            for a, b in zip(xy, xy[1:]):
                q.drawLine(*a, *b)


class SpeedPage(QWidget):
    """Pomiar prędkości: internet (Cloudflare) albo sieć lokalna (iperf3). Rusza tylko na żądanie."""
    COLOR = {"down": "#4493f8", "up": "#3fb950"}
    NAMES = {"internet": {"down": "Pobieranie", "up": "Wysyłanie"}, "lan": {"down": "Odbiór", "up": "Nadawanie"}}

    def __init__(self, app):
        super().__init__()
        self.app, self.proc, self.buf, self.mode = app, None, b"", "internet"
        self.res, self.info, self.step, self.error = {}, {}, None, ""
        self.setObjectName("page")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.bar = TopBar("Prędkość", on_back=self.back)
        lay.addWidget(self.bar)
        self.state = QLabel("")
        self.state.setFixedHeight(30)
        lay.addWidget(self.state)
        row = QHBoxLayout()
        row.setContentsMargins(10, 10, 10, 4)
        row.setSpacing(10)
        self.cards = {}
        for k in ("down", "up"):
            fr = QFrame()
            fr.setStyleSheet(f"QFrame {{ background:{PANEL}; border-radius:10px; }}")
            cl = QVBoxLayout(fr)
            cl.setContentsMargins(12, 8, 12, 8)
            cl.setSpacing(2)
            labs = QLabel(""), QLabel(""), QLabel("")
            labs[0].setStyleSheet(f"color:{self.COLOR[k]}; font-size:14px; font-weight:600;")
            labs[1].setStyleSheet("font-size:34px; font-weight:700;")
            labs[2].setStyleSheet(f"color:{MUTED}; font-size:12px;")
            for x in labs:
                x.setAlignment(Qt.AlignmentFlag.AlignCenter)
                cl.addWidget(x)
            self.cards[k] = labs
            row.addWidget(fr, 1)
        lay.addLayout(row)
        self.chart = SpeedChart()
        lay.addWidget(self.chart, 1)
        self.text = QLabel("")
        self.text.setWordWrap(True)
        self.text.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.text.setStyleSheet("font-size:13px; padding:4px 12px;")
        self.text.setFixedHeight(96)
        lay.addWidget(self.text)
        # fixed = pomiar otwarty ze szczegółów Bramy (sieć lokalna) albo Internetu – bez wyboru, A powtarza
        self.fixed = None
        foot, self.btns = button_footer("Select: koniec / wstecz", ("L|Internet", lambda: self.start("internet")),
                                        ("R|Sieć lokalna", lambda: self.start("lan")), ("Y|Zapisz", app.save_socket),
                                        ("A|Zmierz ponownie", lambda: self.start(self.fixed or self.mode)))
        lay.addWidget(foot)
        self.refresh()

    def running(self):
        return self.proc is not None

    def start(self, mode):
        if self.proc:
            return
        if not self.app.link_up:
            self.app.show_overlay("Brak kabla\npodłącz kabel, żeby mierzyć", 3000)
            return
        self.mode, self.buf, self.res, self.info, self.step, self.error = mode, b"", {}, {}, None, ""
        self.chart.data = {}
        p = self.proc = QProcess(self)
        p.readyReadStandardOutput.connect(self.on_output)
        p.finished.connect(self.on_finished)
        p.errorOccurred.connect(lambda e: self.on_finished() if e == QProcess.ProcessError.FailedToStart else None)
        p.start("/usr/bin/python3", [SPEED, f"--{mode}", "-i", IFNAME])
        self.refresh()

    def stop(self, why="przerwany"):
        p = self.proc
        if not p:
            return
        p.finished.disconnect()
        self.error = why
        p.terminate()
        if not p.waitForFinished(1500):
            p.kill()
            p.waitForFinished(500)
        self.on_finished()

    def on_finished(self, *_):
        if not self.proc:
            return
        self.on_output()
        err = bytes(self.proc.readAllStandardError()).decode(errors="replace").strip()
        self.proc.deleteLater()
        self.proc = None
        if len(self.res) < 2 and not self.error:
            self.error = err[-150:] or "pomiar nie ruszył"
        if self.res:
            names = self.NAMES[self.mode]
            log_event(f"prędkość ({self.mode}): " + ", ".join(
                f"{names[k].lower()} {fmt_mbps(r['mbps'])} Mb/s" for k, r in self.res.items()))
            rep = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "mode": self.mode, **self.info,
                   "error": self.error or None, "results": self.res, "chart": self.chart.data}
            self.app.attach("predkosc_" + self.mode, rep)
            try:
                self.app._write_json("predkosc", rep)
            except OSError:
                self.error = "nie udało się zapisać wyniku"
        self.refresh()

    def on_output(self):
        if not self.proc:
            return
        self.buf += bytes(self.proc.readAllStandardOutput())
        *lines, self.buf = self.buf.split(b"\n")
        for ln in lines:
            try:
                m = json.loads(ln)
            except json.JSONDecodeError:
                continue
            t = m.pop("type")
            if t in ("start", "server"):
                self.info.update(m)
            elif t == "idle":
                self.info["idle_ms"] = m["ping_ms"]
            elif t == "step":
                self.step = m["id"]
                self.chart.data[self.step] = []
            elif t == "rate":
                self.chart.data[m["id"]].append((m["t"], m["mbps"]))
            elif t == "result":
                self.res[m["id"]] = m
            elif t == "error":
                self.error = m["text"]
        self.refresh()

    def comment(self):
        """Co wynik znaczy – pod wykresem."""
        link, r = self.info.get("link"), self.res
        L, full = [], link and link * 0.94                    # tyle danych mieści się w łączu (reszta to nagłówki)
        if self.mode == "internet":
            pings = [x["ping_ms"] for x in r.values() if x.get("ping_ms") is not None]
            idle = self.info.get("idle_ms")
            if idle is not None and pings:
                worst = max(pings)
                note = "bardzo dobrze" if worst < idle + 10 else "dobrze" if worst < idle + 50 else "rozmowy i gry mogą się zacinać"
                L.append(f"Opóźnienie: w spoczynku {num(idle)} ms, pod obciążeniem {num(worst)} ms – {note}.")
            if full and any(x["mbps"] >= full * 0.9 for x in r.values()):
                L.append(f"Wynik ogranicza port {link} Mb/s, łącze internetowe może być szybsze.")
        elif full and r:
            ok = all(x["mbps"] >= full * 0.9 for x in r.values())
            L.append(f"Port {link} Mb/s daje w praktyce do ok. {full:.0f} Mb/s danych. " + (
                "Gniazdo i switche przepuszczają pełną prędkość." if ok else
                "Wynik jest niższy: może ograniczać drugie urządzenie (np. jest na Wi-Fi), kabel albo switch."))
            rt = r.get("up", {}).get("retransmits")
            if rt:
                L.append(f"Pakiety wysłane ponownie: {rt}.")
        used = sum(x["bytes"] for x in r.values()) / 1e6
        srv = r.get("down", {}).get("server") or self.info.get("server")
        if srv and r:
            many = f" (są też: {', '.join(self.info['others'][:3])})" if self.info.get("others") else ""
            L.append(f"{'Serwer' if self.mode == 'internet' else 'Drugie urządzenie'}: {srv}{many} · "
                     f"przesłano {num(used / 1000) + ' GB' if used >= 1000 else num(used, 0) + ' MB'}")
        return "\n".join(L)

    def refresh(self):
        names = self.NAMES[self.mode]
        for k, (head, val, sub) in self.cards.items():
            pts, r = self.chart.data.get(k), self.res.get(k)
            head.setText(names[k] + (" ← do testera" if k == "down" else " → z testera") if self.mode == "lan" else names[k])
            val.setText(fmt_mbps(r["mbps"]) if r else fmt_mbps(pts[-1][1]) if pts else "–")
            sub.setText("Mb/s" + (" · mierzę…" if self.proc and not r and pts is not None else ""))
        what = "Internet" if self.mode == "internet" else "Sieć lokalna"
        if self.error:
            text, bg = self.error if len(self.error) < 62 else f"{what}: pomiar się nie udał", "#5c1e1b"
        elif self.proc:
            text = f"{what}: " + (names[self.step].lower() + "…" if self.step else "mierzę opóźnienie…" if self.mode == "internet"
                                  else "szukam urządzenia z iperf3…")
            bg = PANEL2
        elif self.res:
            slow = self.mode == "lan" and self.info.get("link") and any(
                x["mbps"] < self.info["link"] * 0.94 * 0.9 for x in self.res.values())
            text, bg = f"{what}: gotowe", TILE_BG["UWAGA" if slow else "OK"]
        else:
            text, bg = "Wybierz pomiar: L albo R" if not self.fixed else f"{what}: Zmierz (A)", PANEL2
        self.state.setText(text)
        self.state.setStyleSheet(f"background:{bg}; font-size:15px; font-weight:600; padding-left:10px;")
        if self.res:
            self.text.setText(self.comment())
        elif self.error:
            self.text.setText(self.error)
        elif not self.proc:
            self.text.setText("L  Internet: ok. 20 s, zużywa do ok. 1–2 GB danych na szybkim łączu.\n"
                              "R  Sieć lokalna: na drugim komputerze uruchom „iperf3 -s”,\n"
                              "    tester sam go znajdzie. Sprawdza kabel, gniazdo i switche.")
        else:
            self.text.setText("")
        for b in self.btns[:2]:
            b.setEnabled(not self.proc)
            b.setVisible(not self.fixed)
        self.btns[3].setVisible(bool(self.fixed))
        self.btns[3].setEnabled(not self.proc)
        self.bar.title.setText({"internet": "Prędkość · internet", "lan": "Prędkość · sieć lokalna"}.get(self.fixed, "Prędkość"))
        self.btns[2].setEnabled(not self.proc and bool(self.res) and self.app.can_save_socket())
        self.chart.update()

    def back(self):
        if self.proc:
            self.stop()
        else:
            self.app.leave_ping()


class RecordPage(QWidget):
    """Nagrywanie ruchu z kabla do pliku dla Wiresharka. Trwa także przy zgaszonym ekranie i bez kabla."""

    def __init__(self, app):
        super().__init__()
        self.app, self.proc, self.buf = app, None, b""
        self.stat, self.res, self.error, self.closing = {}, None, "", False
        self.setObjectName("page")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.bar = TopBar("Nagrywanie", on_back=self.back)
        lay.addWidget(self.bar)
        self.state = QLabel("")
        self.state.setFixedHeight(30)
        lay.addWidget(self.state)
        row = QHBoxLayout()
        row.setContentsMargins(10, 10, 10, 4)
        row.setSpacing(8)
        self.cards = []
        for name in ("czas", "pakiety", "plik", "Mb/s teraz"):
            fr = QFrame()
            fr.setStyleSheet(f"QFrame {{ background:{PANEL}; border-radius:10px; }}")
            cl = QVBoxLayout(fr)
            cl.setContentsMargins(6, 8, 6, 8)
            cl.setSpacing(2)
            val, lab = QLabel("–"), QLabel(name)
            val.setStyleSheet("font-size:21px; font-weight:700;")
            lab.setStyleSheet(f"color:{MUTED}; font-size:12px;")
            for x in (val, lab):
                x.setAlignment(Qt.AlignmentFlag.AlignCenter)
                cl.addWidget(x)
            self.cards.append(val)
            row.addWidget(fr, 1)
        lay.addLayout(row)
        cols = QHBoxLayout()
        cols.setContentsMargins(14, 6, 14, 0)
        cols.setSpacing(16)
        self.kinds, self.devs = QLabel(""), QLabel("")
        for x, w in ((self.kinds, 5), (self.devs, 6)):
            x.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
            x.setTextFormat(Qt.TextFormat.PlainText)
            x.setStyleSheet(f"font:12px '{MONO}';")
            cols.addWidget(x, w)
        lay.addLayout(cols, 1)
        self.text = QLabel("")
        self.text.setWordWrap(True)
        self.text.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.text.setStyleSheet("font-size:13px; padding:4px 12px;")
        self.text.setFixedHeight(96)
        lay.addWidget(self.text)
        foot, self.btns = button_footer("Select: koniec / wstecz", ("A|Nagrywaj", self.toggle), ("L|Nagrania", app.open_recordings))
        lay.addWidget(foot)
        self.refresh()

    def running(self):
        return self.proc is not None

    def toggle(self):
        if self.proc:
            self.stop()
            return
        self.buf, self.stat, self.res, self.error, self.closing = b"", {}, None, "", False
        p = self.proc = QProcess(self)
        p.readyReadStandardOutput.connect(self.on_output)
        p.finished.connect(self.on_finished)
        p.errorOccurred.connect(lambda e: self.on_finished() if e == QProcess.ProcessError.FailedToStart else None)
        p.start("/usr/bin/python3", [RECORDER, "-i", IFNAME])
        self.refresh()

    def stop(self, wait=False):
        """Silnik domyka plik i kończy podsumowanie (zwykle poniżej sekundy, najdłużej ok. 20 s)."""
        if not self.proc:
            return
        self.closing = True
        self.proc.terminate()
        if wait:
            self.proc.waitForFinished(8000)
        else:
            self.refresh()

    def on_finished(self, *_):
        if not self.proc:
            return
        self.on_output()
        err = bytes(self.proc.readAllStandardError()).decode(errors="replace").strip()
        self.proc.deleteLater()
        self.proc = None
        if self.res:
            log_event(f"nagranie {self.res['file']}: {fmt_size(self.res['size'])}, {self.res['packets']} pakietów, {self.res['why']}")
        elif not self.error:
            self.error = err[-150:] or "Nagrywanie nie ruszyło"
        self.refresh()

    def on_output(self):
        if not self.proc:
            return
        self.buf += bytes(self.proc.readAllStandardOutput())
        *lines, self.buf = self.buf.split(b"\n")
        for ln in lines:
            try:
                m = json.loads(ln)
            except json.JSONDecodeError:
                continue
            t = m.pop("type")
            if t == "stat":
                self.stat = m
            elif t == "closing":
                self.closing = True
            elif t == "result":
                self.res = m
            elif t == "error":
                self.error = m["text"]
        self.refresh()

    def refresh(self):
        s, r = self.stat, self.res
        src = r or s
        for lab, v in zip(self.cards, (fmt_clock(r["seconds"] if r else s.get("t", 0)), fmt_count(src.get("packets", 0)),
                                       fmt_size(src.get("size", 0)), "–" if r or not s else num(s["mbps"], 1))):
            lab.setText(v)
        n = max(1, src.get("packets", 0))
        rows = [f"{k[:21]:<22}{c * 100 / n:>3.0f}%" for k, c, *_ in src.get("kinds", [])[:7]]
        self.kinds.setText("\n".join(["Rodzaje ruchu (pakiety)", ""] + rows) if rows else "")
        devs = [(d["ip"], d["mac"], d["vendor"], d["packets"]) for d in r["devices"]] if r else \
               [(ip, mac, v, c) for mac, ip, c, v in s.get("devices", [])]
        rows = [f"{(ip or mac)[:17]:<18}{c * 100 / n:>3.0f}% {v[:11]}" for ip, mac, v, c in devs[:7]]
        self.devs.setText("\n".join([f"Kto nadaje ({src['ndev']})", ""] + rows) if rows else "")
        if self.error:
            text, bg = "Nagrywanie się nie udało", "#5c1e1b"
        elif self.proc:
            text, bg = ("Zamykam plik…", PANEL2) if self.closing else ("● Nagrywam" + ("" if self.app.link_up else " – czekam na kabel"), "#5c1e1b")
        elif r:
            text, bg = "Nagrane" + ("" if r["why"] == "zatrzymane" else f" – {r['why']}"), TILE_BG[record_status(r)]
        else:
            text, bg = "Gotowe do nagrywania", PANEL2
        self.state.setText(text)
        self.state.setStyleSheet(f"background:{bg}; font-size:15px; font-weight:600; padding-left:10px;")
        self.text.setText(self.error or (record_comment(r) if r else "Select albo A kończy nagrywanie. Ekran może zgasnąć, nagrywanie trwa dalej.\n"
                          "Największy plik: 1 GB." if self.proc else
                          "Zapisuje cały ruch z kabla do pliku, który otwiera Wireshark.\n"
                          "Możesz zacząć przed wpięciem kabla – złapie wtedy także przydział adresu.\n"
                          "Plik zostaje na testerze; na pendrive przegrasz go z listy nagrań (L)."))
        self.btns[0].label("Zatrzymaj" if self.proc else "Nagrywaj")
        self.btns[0].setEnabled(not self.closing or not self.proc)
        self.btns[1].setEnabled(not self.proc)

    def back(self):
        if self.proc:
            self.stop()
        else:
            self.app.leave_ping()


class RecordingsPage(ListPage):
    """Nagrania na testerze: szczegóły, kopia na pendrive, usuwanie."""

    def __init__(self, app):
        super().__init__(app, "Nagrania")
        self.foot.hide()
        self.back_cb = app.back_to_record
        foot, self.btns = button_footer("Start: szczegóły  Select: wstecz", ("L|Na pendrive", self.copy), ("R|Usuń", self.remove))
        self.layout().addWidget(foot)
        self.busy, self.ask = False, (None, 0.0)

    def reload(self):
        recs = nagrywanie.load()
        self.set_items(f"Razem: <b>{len(recs)}</b> · {fmt_size(sum(r['size'] for r in recs))} · zawierają ruch z sieci, nie są wysyłane na GitHub",
                       [{"title": r["time"], "right": fmt_size(r["size"]), "payload": r, "color": TILE_EDGE[record_status(r)],
                         "sub": " · ".join([fmt_long(r["seconds"]), fmt_count(r["packets"]) + " pakietów",
                                            ", ".join(k for k, *_ in r["kinds"][:3])]) if "packets" in r else r["why"]} for r in recs],
                       self.app.open_recording, "")
        for b in self.btns:
            b.setEnabled(bool(recs) and not self.busy)

    def copy(self):
        if self.busy or not self.rows:
            return
        rec, self.busy = self.payloads[self.current()], True
        self.app.show_overlay("Kopiuję na pendrive…\nnie wyjmuj go", 0)

        def done(res):
            self.busy = False
            code, text = (1, f"Błąd: {res}") if isinstance(res, Exception) else res
            log_event("pendrive: " + text.replace("\n", " · "))
            self.app.show_overlay(text, 4000 if code == 0 else 6000, danger=bool(code))
        self.app.run_bg(lambda: nagrywanie.copy_to_usb(rec), done)

    def remove(self):
        if self.busy or not self.rows:
            return
        rec, now = self.payloads[self.current()], time.monotonic()
        if self.ask[0] != rec["file"] or now - self.ask[1] > 5:
            self.ask = rec["file"], now
            self.app.show_overlay(f"Usunąć nagranie {rec['time']}?\nnaciśnij R jeszcze raz", 5000, danger=True)
            return
        self.ask = None, 0.0
        self.app.overlay.hide()
        nagrywanie.delete(rec)
        log_event("usunięto " + rec["file"])
        self.reload()


class PasswordPage(QWidget):
    NOTE = "Hasło zostaje tylko w pamięci, w tymczasowym profilu sieci – nie trafia na kartę, a tester usuwa je po teście."

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.setObjectName("page")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.bar = TopBar("Hasło Wi-Fi", on_back=app.back_to_wifi_list)
        lay.addWidget(self.bar)
        box = QVBoxLayout()
        box.setContentsMargins(24, 24, 24, 24)
        box.setSpacing(12)
        self.label = QLabel("")
        self.label.setWordWrap(True)
        self.label.setStyleSheet(f"color:{TEXT}; font-size:15px;")
        box.addWidget(self.label)
        self.edit = QLineEdit()
        self.edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.edit.setStyleSheet(f"font:18px '{MONO}'; padding:8px; background:{PANEL2};"
                                f" color:{TEXT}; border:1px solid {ACCENT}; border-radius:6px;")
        self.edit.returnPressed.connect(app.wifi_password_entered)
        self.show_btn = KeyButton("X", "Pokaż")    # przycisk X albo dotyk (pisanie idzie dalej do pola hasła)
        self.show_btn.setMinimumWidth(110)
        self.show_btn.clicked.connect(self.toggle_echo)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(self.edit, 1)
        row.addWidget(self.show_btn)
        box.addLayout(row)
        self.note = QLabel(self.NOTE)
        self.note.setWordWrap(True)
        self.note.setStyleSheet(f"color:{MUTED}; font-size:12px;")
        box.addWidget(self.note)
        box.addStretch()
        lay.addLayout(box, 1)
        self.foot = Footer("Start: połącz i testuj · Select: wstecz")
        lay.addWidget(self.foot)

    def ask(self, net, optional=False):
        self.label.setText(f"Sieć: <b>{html.escape(net['ssid'])}</b> · {net['security']}<br>"
                           f"AP {net['bssid']} · kanał {net['channel']} · {net['signal']} dBm")
        self.note.setText(("Bez hasła zostaw puste: tester zmierzy samą siłę sygnału, bez łączenia.\n\n" if optional else "") + self.NOTE)
        self.foot.findChild(QLabel).setText("Start: dalej · Select: wstecz" if optional else "Start: połącz i testuj · Select: wstecz")
        self.edit.clear()
        self.edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.show_btn.label("Pokaż")
        self.edit.setFocus()

    def toggle_echo(self):
        pw = QLineEdit.EchoMode.Password
        hidden = self.edit.echoMode() == pw
        self.edit.setEchoMode(QLineEdit.EchoMode.Normal if hidden else pw)
        self.show_btn.label("Ukryj" if hidden else "Pokaż")
        self.edit.setFocus()


class TdrPage(QWidget):
    """Wynik pomiaru kabla: zdanie podsumowania i 4 pary (stan, długość)."""
    WHAT = {"open": "koniec wolny", "short": "zwarcie w parze", "cross": "zwarcie z inną parą",
            "ok": "urządzenie na końcu", "busy": "zajęta – sygnał z drugiej strony", "invalid": "brak wyniku"}

    def __init__(self, app):
        super().__init__()
        self.setObjectName("page")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(TopBar("Kabel (TDR)", on_back=app.go_home))
        body = QVBoxLayout()
        body.setContentsMargins(18, 12, 18, 8)
        body.setSpacing(8)
        self.head = QLabel("")
        self.head.setWordWrap(True)
        self.head.setTextFormat(Qt.TextFormat.PlainText)
        self.head.setStyleSheet("font-size:17px; font-weight:700;")
        body.addWidget(self.head)
        self.note = QLabel("")
        self.note.setWordWrap(True)
        self.note.setTextFormat(Qt.TextFormat.PlainText)
        self.note.setStyleSheet(f"color:{MUTED}; font-size:12px;")
        body.addWidget(self.note)
        self.rows = []
        for _ in range(4):
            fr = QFrame()
            hl = QHBoxLayout(fr)
            hl.setContentsMargins(14, 8, 14, 8)
            labs = [QLabel(""), QLabel(""), QLabel("")]
            labs[0].setStyleSheet(f"font:15px '{MONO}'; font-weight:600;")
            labs[1].setStyleSheet("font-size:14px;")
            labs[2].setStyleSheet("font-size:16px; font-weight:700;")
            labs[2].setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            for lab, st in zip(labs, (2, 4, 2)):
                lab.setTextFormat(Qt.TextFormat.PlainText)
                hl.addWidget(lab, st)
            body.addWidget(fr)
            self.rows.append((fr, labs))
        body.addStretch()
        lay.addLayout(body, 1)
        foot, _ = button_footer("Select: wstecz", ("A|Zmierz ponownie", app.start_tdr))
        lay.addWidget(foot)

    def show_result(self, r):
        self.head.setText(r.get("text") or r.get("error") or "")
        self.note.setText(f"{r.get('time', '')[11:16]} · średnia z {TDR_ROUNDS_GUI} pomiarów · dokładność ok. ±0,5 m · "
                          "pomarańczowy = koniec kabla bez urządzenia, czerwony = przerwa wcześniej albo zwarcie")
        for (fr, labs), p in zip(self.rows, r.get("pairs") or [{}] * 4):
            st = p.get("status", "invalid")
            col = TILE_EDGE["BŁĄD"] if p.get("fault") else {"open": TILE_EDGE["UWAGA"], "ok": TILE_EDGE["OK"]}.get(st, TILE_EDGE["POMINIĘTO"])
            fr.setStyleSheet(f"QFrame {{ background:{PANEL2}; border-left:5px solid {col}; border-radius:6px; }}"
                             " QLabel { background:transparent; border:none; }")
            labs[0].setText(f"para {p.get('pair', '')}")
            what = "przerwa" if p.get("fault") and st == "open" else self.WHAT.get(st, st)
            labs[1].setText(what + ("" if p.get("sure", True) else " (niepewne)"))
            m = p.get("length_m")
            labs[2].setText(f"{m:.1f} m".replace(".", ",") if m is not None else "–")


def mtr_verdict(hops):
    """(stan, zdanie) z wyniku trasy: liczą się straty, które ciągną się do celu – pojedynczy router po drodze, który nie
    odpowiada na każdą sondę, ruchu nie gubi."""
    hs = [h for h in hops if h.get("sent")]
    if not hs:
        return "UWAGA", "brak wyniku"
    loss = lambda h: 100 * (h["sent"] - h["recv"]) / h["sent"]
    end = loss(hs[-1])
    if hs[-1]["recv"] == 0:
        last_ok = max((h["hop"] for h in hs if h["recv"]), default=0)
        return "BŁĄD", f"cel nie odpowiada; ostatni odpowiadający przeskok: {last_ok}"
    txt, st = f"do celu straty {end:.0f}%", "OK" if end < 2 else "UWAGA" if end < 10 else "BŁĄD"
    if end >= 2:
        start = hs[-1]
        for h in reversed(hs):
            if not h["recv"]:
                continue                     # router, który w ogóle nie odpowiada na sondy, nic nie mówi
            if loss(h) >= end / 2:
                start = h
            else:
                break
        txt += f"; zaczynają się na przeskoku {start['hop']} ({start.get('ip') or '?'})" + \
               (" – to już sieć lokalna albo router klienta" if start["hop"] == 1 else " – przed nim czysto, tam szukać przyczyny")
    jumps = [(a, b) for a, b in zip(hs, hs[1:]) if a.get("avg") and b.get("avg") and b["avg"] - a["avg"] > 30
             and hs[-1].get("avg", 0) - a["avg"] > 30]
    if jumps:
        a, b = jumps[0]
        txt += f"; opóźnienie rośnie na przeskoku {b['hop']} (+{b['avg'] - a['avg']:.0f} ms)"
    elif end < 2 and any(loss(h) >= 10 for h in hs[:-1]):
        txt += "; niektóre routery po drodze nie odpowiadają na każdą sondę – to normalne, ruch idzie dalej"
    return st, txt


class MtrPage(QWidget):
    """Trasa z jakością przeskoków na żywo (Internet · X, 2026-12-20)."""

    def __init__(self, app):
        super().__init__()
        self.setObjectName("page")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(TopBar("Trasa do internetu", on_back=app.stop_mtr))
        box = QVBoxLayout()
        box.setContentsMargins(12, 8, 12, 6)
        box.setSpacing(6)
        self.state = QLabel("")
        self.state.setWordWrap(True)
        self.state.setStyleSheet("font-size:15px; font-weight:700;")
        box.addWidget(self.state)
        self.table = QLabel("")
        self.table.setTextFormat(Qt.TextFormat.PlainText)
        self.table.setStyleSheet(f"font:12px '{MONO}';")
        self.table.setAlignment(Qt.AlignmentFlag.AlignTop)
        box.addWidget(self.table, 1)
        self.note = QLabel("Co sekundę sonda do każdego routera po drodze, przez minutę. Liczą się straty, które ciągną się aż do celu.")
        self.note.setWordWrap(True)
        self.note.setStyleSheet(f"color:{MUTED}; font-size:11px;")
        box.addWidget(self.note)
        lay.addLayout(box, 1)
        foot, (self.again,) = button_footer("Select: wstecz", ("A|Od nowa", app.start_mtr))
        lay.addWidget(foot)

    def reset(self):
        self.hops, self.round = [], 0
        self.state.setText("Ustalam drogę…")
        self.state.setStyleSheet("font-size:15px; font-weight:700;")
        self.table.setText("")
        self.again.setEnabled(False)

    def add(self, m):
        self.hops, self.round = m["hops"], m["round"]
        st, txt = mtr_verdict(self.hops)
        self.state.setText(f"{self.round} s z 60 · {txt}")
        self.state.setStyleSheet(f"font-size:15px; font-weight:700; color:{STATUS_BG[st]};")
        rows = [" #  router            straty  średnio  najgorzej"]
        for h in self.hops:
            ls = 100 * (h["sent"] - h["recv"]) / h["sent"] if h["sent"] else 0
            def f(v):
                return "–" if v is None else num(v, 1 if v < 10 else 0)
            rows.append(f"{h['hop']:>2}  {(h.get('ip') or '?')[:16]:<16}  {num(ls, 0):>4}%  {f(h.get('avg')):>7}  {f(h.get('worst')):>8}")
        self.table.setText("\n".join(rows))

    def finish(self):
        self.again.setEnabled(True)
        if self.round:
            self.state.setText(self.state.text().replace(f"{self.round} s z 60 · ", "Wynik z {} s · ".format(self.round)))



class WatchPage(QWidget):
    """Czuwanie (prośba Piotra 2026-12-20): stan na górze, zdarzenia z godziną – najnowsze na górze."""

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.setObjectName("page")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(TopBar("Czuwanie", on_back=app.stop_watch))
        head = QVBoxLayout()
        head.setContentsMargins(12, 8, 12, 4)
        head.setSpacing(3)
        self.state = QLabel("")
        self.state.setStyleSheet("font-size:16px; font-weight:700;")
        self.nums = QLabel("")
        self.nums.setStyleSheet(f"font:13px '{MONO}';")
        self.note = QLabel("")
        self.note.setWordWrap(True)
        self.note.setStyleSheet(f"color:{MUTED}; font-size:11px;")
        for w in (self.state, self.nums, self.note):
            head.addWidget(w)
        lay.addLayout(head)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        touch_scroll(self.scroll)
        lay.addWidget(self.scroll, 1)
        foot, _ = button_footer("↑↓ przewijanie   Select: zakończ")
        lay.addWidget(foot)
        self.reset()

    def reset(self):
        self.events, self.secs, self.last = [], 0, {}
        self.started = time.strftime("%H:%M")
        self.state.setText("Czuwanie: zaczynam…")
        self.state.setStyleSheet("font-size:16px; font-weight:700;")
        self.nums.setText("")
        self.note.setText("Zostaw tester wpięty – zapisuje każde zdarzenie z godziną. Na noc podłącz ładowarkę "
                          "(bateria wystarcza na ok. 3 h). Ekran może zgasnąć, czuwanie trwa dalej.")
        self.draw()

    def add(self, m):
        if m.get("type") == "status":
            self.secs, self.last = m.get("secs", 0), m
            self.show_state()
            return
        if m.get("type") != "event":
            return
        self.events.append(m)
        self.show_state()
        self.draw()

    def problems(self):
        return [e for e in self.events if e["level"] in ("BŁĄD", "UWAGA")]

    def show_state(self):
        bad = self.problems()
        col = "BŁĄD" if any(e["level"] == "BŁĄD" for e in bad) else "UWAGA" if bad else "OK"
        self.state.setText(f"Czuwanie od {self.started} · {fmt_long(self.secs)} · "
                           + (f"zdarzeń: {len(bad)}" if bad else "bez zdarzeń"))
        self.state.setStyleSheet(f"font-size:16px; font-weight:700; color:{STATUS_BG[col]};")
        m = self.last

        def ms(v):
            return "brak" if v is None else f"{v:.1f} ms".replace(".", ",")
        if m:
            self.nums.setText(("link jest" if m.get("link") else "BRAK LINKU") + f" · brama {ms(m.get('gw'))} · internet {ms(m.get('net'))}\n"
                              f"urządzeń {m.get('devices', 0)} · rozgłoszenia {m.get('rate', 0)}/s")

    def draw(self):
        body = QWidget()
        body.setObjectName("page")
        v = QVBoxLayout(body)
        v.setContentsMargins(10, 4, 10, 4)
        v.setSpacing(2)
        for e in reversed(self.events[-300:]):
            lab = QLabel(f"{time.strftime('%H:%M:%S', time.localtime(e['t']))}  {self.app.watch_text(e)}")
            lab.setTextFormat(Qt.TextFormat.PlainText)
            lab.setWordWrap(True)
            col = STATUS_BG.get(e["level"], MUTED) if e["level"] != "INFO" else MUTED
            lab.setStyleSheet(f"color:{col}; font:13px '{MONO}';")
            v.addWidget(lab)
        if not self.events:
            lab = QLabel("Na razie spokój.")
            lab.setStyleSheet(f"color:{MUTED}; padding:10px;")
            v.addWidget(lab)
        v.addStretch()
        self.scroll.setWidget(body)

    def summary(self):
        if not self.secs and not self.events:
            return None
        return {"start": self.started, "secs": self.secs, "events": [{**e, "text": self.app.watch_text(e)} for e in self.events[-200:]],
                "problems": len(self.problems())}



class GonePage(QWidget):
    """„Co zniknęło?” (prośba Piotra 2026-12-24): zapamiętane urządzenia, potem te, które przestały odpowiadać – najnowsze na górze.
    Jedna próba = jedno odłączenie (bezpiecznik, switch); próby zostają z nazwami, więc na koniec wiadomo, co na czym wisi."""

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.setObjectName("page")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(TopBar("Co zniknęło?", on_back=app.stop_gone))
        head = QVBoxLayout()
        head.setContentsMargins(12, 8, 12, 4)
        head.setSpacing(3)
        self.state, self.note = QLabel(""), QLabel("")
        self.state.setWordWrap(True)
        self.note.setWordWrap(True)
        self.note.setTextFormat(Qt.TextFormat.PlainText)
        self.note.setStyleSheet(f"color:{MUTED}; font-size:13px;")
        head.addWidget(self.state)
        head.addWidget(self.note)
        lay.addLayout(head)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        touch_scroll(self.scroll)
        lay.addWidget(self.scroll, 1)
        foot, (self.name_btn, self.next_btn) = button_footer("↑↓ przewijanie   Select: zakończ", ("Y|Nazwij próbę", app.name_gone),
                                                             ("A|Nowa próba", app.next_gone))
        lay.addWidget(foot)
        self.reset()

    def reset(self):
        self.dev, self.rounds, self.items, self.name = {}, [], {}, ""      # mac → opis; zakończone próby; mac → co zniknęło w tej próbie
        self.phase, self.left, self.link, self.ended, self.error = "learn", None, True, False, ""
        self.absent, self.n = set(), 0                                     # nieobecne już na początku próby
        self.show_state()
        self.draw()

    def add(self, m):
        k = m.get("type")
        if k == "status":
            self.phase, self.left, self.link = m["phase"], m["left"], m["link"]
            self.n = m["n"] if self.phase == "learn" and not self.dev else len(self.dev)
        elif k == "base":
            self.phase = "watch"
            self.dev.update({x["mac"]: x for x in m["new"]})
            self.n = len(self.dev)
        elif k == "gone":
            if m["mac"] in self.items:                                     # zniknęło drugi raz w tej samej próbie
                self.items[m["mac"]].update(t=m["t"], back=None)
            else:
                self.items[m["mac"]] = {"mac": m["mac"], "ip": m["ip"], "t": m["t"], "back": None}
        elif k == "back":
            self.absent.discard(m["mac"])
            if m["mac"] in self.items:
                self.items[m["mac"]].update(back=m["t"], ip=m["ip"])
        elif k == "link":
            self.link = m["up"]
        elif k == "error":
            self.error = m["text"]
        self.show_state()
        if k in ("gone", "back", "base"):
            self.draw()

    def away(self):
        return [x for x in self.items.values() if not x["back"]]

    def describe(self, mac):
        """(nazwa, rodzaj) – z listy Sąsiedzi, a gdy jej nie ma, producent karty."""
        d = self.dev.get(mac) or {}
        h = next((h for h in self.app.lan_hosts() or [] if h.get("mac") == mac), {})
        label = self.app.neighbors_page.hist(mac).get("label")
        return label or h.get("name") or h.get("vendor") or d.get("vendor") or "producent nieznany", h.get("kind")

    def show_state(self):
        gone, away = len(self.items), len(self.away())
        col, note = TEXT, ""
        if self.error:
            txt, col = self.error[:1].upper() + self.error[1:], STATUS_BG["BŁĄD"]
        elif self.ended:
            txt = "Zakończone" + (f" · zniknęło {gone}, nie wróciło {away}" if gone else "")
        elif not self.link:
            txt, col = "Tester stracił połączenie", STATUS_BG["BŁĄD"]
            note = "Kabel testera albo przełącznik, w który jest wpięty. Liczenie wstrzymane do powrotu."
        elif self.phase == "learn":
            txt = f"Zapamiętuję, kto jest w sieci: {self.n}" + (f" · jeszcze {self.left} s" if self.left else "")
            note = "Jeszcze niczego nie odłączaj."
        elif not gone:
            txt, col = f"Zapamiętane: {self.n}. Teraz coś odłącz.", STATUS_BG["OK"]
            note = "Bezpiecznik, przełącznik, punkt Wi-Fi albo kabel. Wynik po ok. 5–10 s."
        elif away:
            txt, col = f"Zniknęło: {away} z {self.n}", STATUS_BG["UWAGA"]
            if gone > away:
                txt = f"Wróciło {gone - away} z {gone}, brakuje: {away}"
            kinds = rodzaj.summary([self.describe(x["mac"])[1] for x in self.away()], 4)
            note = ", ".join(kinds)
            if away >= 3 and away >= self.n - len(self.absent):
                note = "Zniknęło wszystko – odłączone jest chyba coś, przez co przechodzi też tester."
        else:
            txt, col = f"Wróciło wszystko: {gone} z {gone}", STATUS_BG["OK"]
            note = "A: nowa próba z czymś innym."
        self.state.setText(txt)
        self.state.setStyleSheet(f"font-size:18px; font-weight:700; color:{col};")
        extra = [f"Ta próba: {self.name}"] if self.name else []
        extra += ["Poprzednie: " + ", ".join(f"{r['name']} ({len(r['devices'])})" for r in self.rounds[-4:])] if self.rounds else []
        self.note.setText("\n".join(x for x in [note, *extra] if x))
        ready = self.phase == "watch" and not self.ended and not self.error
        self.name_btn.setVisible(bool(self.items) and not self.error)
        self.next_btn.setVisible(ready and bool(self.items))

    def draw(self):
        body = QWidget()
        body.setObjectName("page")
        v = QVBoxLayout(body)
        v.setContentsMargins(10, 4, 10, 4)
        v.setSpacing(3)
        rows = sorted(self.items.values(), key=lambda x: (bool(x["back"]), -(x["back"] or x["t"])))
        for x in rows[:200]:
            name, kind = self.describe(x["mac"])
            clock = time.strftime("%H:%M:%S", time.localtime(x["back"] or x["t"]))
            sub = " · ".join(p for p in (("wróciło " if x["back"] else "ostatnio ") + clock, x["ip"], kind if kind != "inne" else "",
                                         "może samo zasnęło" if not x["back"] and (self.dev.get(x["mac"]) or {}).get("unsteady") else "") if p)
            lab = QLabel(f"{'✓' if x['back'] else '✗'} {name}\n    {sub}")
            lab.setTextFormat(Qt.TextFormat.PlainText)
            lab.setWordWrap(True)
            lab.setStyleSheet(f"color:{STATUS_BG['OK'] if x['back'] else TEXT}; font-size:14px;")
            v.addWidget(lab)
        v.addStretch()
        self.scroll.setWidget(body)

    def round_rec(self):
        """Bieżąca próba do zapisania; None, gdy nic nie zniknęło."""
        if not self.items:
            return None
        devs = []
        for x in self.items.values():
            name, kind = self.describe(x["mac"])
            devs.append({**x, "name": name, "kind": kind})
        return {"name": self.name or f"próba {len(self.rounds) + 1}", "time": time.strftime("%H:%M", time.localtime(min(x["t"] for x in devs))),
                "devices": devs, "missing": len(self.away())}

    def close_round(self):
        r = self.round_rec()
        if r:
            self.rounds.append(r)
        self.absent |= {x["mac"] for x in self.away()}
        self.items, self.name = {}, ""

    def report(self):
        cur = self.round_rec()
        rounds = self.rounds + ([cur] if cur else [])
        return {"n": self.n, "rounds": rounds} if rounds else None


def kinds_tile(arp):
    """Kafelek Sąsiedzi: zamiast producentów kart – rodzaje urządzeń (kamery 12, drukarki 3…); w szczegółach całe zestawienie."""
    hosts = (arp.get("details") or {}).get("hosts") or []
    parts = rodzaj.summary([h.get("kind") for h in hosts])
    if not parts:
        return arp
    first = (arp.get("short") or arp.get("summary") or "").split("\n")[0]
    lines = []
    for p in parts[:4]:
        name, _, n = p.rpartition(" ")
        lines.append(f"{name[:13]:<13}{n:>5}")
    return {**arp, "short": "\n".join([first] + lines), "details": {**arp["details"], "kinds": ", ".join(parts)}}


class L2Chart(QWidget):
    """Słupki: ramki do wszystkich na sekundę od początku pomiaru (przy dłuższym – największa wartość z kilku sekund)."""

    def __init__(self):
        super().__init__()
        self.data, self.loops = [], []
        self.setMinimumHeight(150)

    def paintEvent(self, _):
        q, w, h = QPainter(self), self.width(), self.height()
        q.fillRect(0, 0, w, h, QColor(PANEL))
        if not self.data:
            return
        n = len(self.data)
        step = max(1, -(-n // w))                 # sekund na piksel
        cols = [(max(self.data[i:i + step]), any(self.loops[i:i + step])) for i in range(0, n, step)]
        top = max(50, max(v for v, _ in cols) * 1.15)
        for y_val in (STORM_WARN_GUI, STORM_FAIL_GUI):
            if y_val < top:
                y = h - 1 - int(y_val / top * (h - 16))
                q.setPen(QPen(QColor(STATUS_BG["UWAGA"] if y_val == STORM_WARN_GUI else STATUS_BG["BŁĄD"]), 1, Qt.PenStyle.DashLine))
                q.drawLine(0, y, w, y)
        bw = max(1, min(6, w // max(1, len(cols))))
        for i, (v, loop) in enumerate(cols):
            bh = int(v / top * (h - 16))
            c = STATUS_BG["BŁĄD"] if loop or v >= STORM_FAIL_GUI else STATUS_BG["UWAGA"] if v >= STORM_WARN_GUI else ACCENT
            q.fillRect(i * bw, h - 1 - bh, max(1, bw - (1 if bw > 2 else 0)), bh + 1, QColor(c))
        q.setPen(QColor(MUTED))
        f = QFont("DejaVu Sans")
        f.setPixelSize(11)
        q.setFont(f)
        q.drawText(4, 12, f"skala do {top:.0f}/s · {fmt_long(n)}" + (f" · słupek = {step} s" if step > 1 else ""))


STORM_WARN_GUI, STORM_FAIL_GUI = 300, 1500     # jak STORM_WARN / STORM_FAIL w silniku


class L2Page(QWidget):
    """Rozgłoszenia i multicast na żywo (prośba Piotra 2026-12-20): burza, pętla, kto najwięcej wysyła. Tylko słucha."""

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.setObjectName("page")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(TopBar("Rozgłoszenia na żywo", on_back=app.stop_l2))
        body = QVBoxLayout()
        body.setContentsMargins(12, 8, 12, 6)
        body.setSpacing(6)
        self.state = QLabel("Słucham…")
        self.state.setWordWrap(True)
        self.state.setStyleSheet("font-size:16px; font-weight:700;")
        body.addWidget(self.state)
        self.nums = QLabel("")
        self.nums.setStyleSheet(f"font:13px '{MONO}';")
        body.addWidget(self.nums)
        self.chart = L2Chart()
        self.chart.setFixedHeight(150)              # stała wysokość: lista pod spodem nie przesuwa wykresu (prośba Piotra 2026-12-20)
        body.addWidget(self.chart)
        self.top = QLabel("")
        self.top.setTextFormat(Qt.TextFormat.PlainText)
        self.top.setWordWrap(True)
        self.top.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.top.setStyleSheet(f"color:{MUTED}; font:12px '{MONO}';")
        body.addWidget(self.top, 1)
        lay.addLayout(body, 1)
        foot, _ = button_footer("Select: zakończ")
        lay.addWidget(foot)
        self.reset()

    def reset(self):
        self.chart.data, self.chart.loops = [], []
        self.peak, self.peak_t, self.loop_s, self.eap = 0, 0, 0, 0
        self.state.setText("Słucham… pierwszy wynik za sekundę")
        self.state.setStyleSheet("font-size:16px; font-weight:700;")
        self.nums.setText("")
        self.top.setText("Tester tylko słucha. Przepinaj go w różne miejsca – tam, gdzie słupki są najwyższe, jest bliżej źródła.")
        self.chart.update()

    def add(self, m):
        v = int(m.get("bcast", 0)) + int(m.get("mcast", 0))
        loop = int(m.get("repeat", 0)) >= 5
        self.chart.data.append(v)
        self.chart.loops.append(loop)
        if len(self.chart.data) > 24 * 3600:
            del self.chart.data[0], self.chart.loops[0]
        self.loop_s += loop
        self.eap += int(m.get("eap", 0))
        if v > self.peak:
            self.peak, self.peak_t = v, len(self.chart.data)
        d = self.chart.data
        avg = sum(d) / len(d)
        if loop:
            st, col = "PĘTLA? Ta sama ramka krąży w kółko", "BŁĄD"
        elif v >= STORM_FAIL_GUI:
            st, col = f"Burza rozgłoszeń: {v}/s", "BŁĄD"
        elif v >= STORM_WARN_GUI:
            st, col = f"Dużo rozgłoszeń: {v}/s", "UWAGA"
        else:
            st, col = "Spokojnie – mało ramek do wszystkich", "OK"
        if self.loop_s and not loop:
            st += f" · pętla była przez {self.loop_s} s"
        st += f"\nsłucham od {fmt_long(len(d))}"
        self.state.setText(st)
        self.state.setStyleSheet(f"font-size:16px; font-weight:700; color:{STATUS_BG[col]};")
        self.nums.setText(f"ramek na sekundę – teraz {v} (rozgłoszenia {m.get('bcast', 0)}, multicast {m.get('mcast', 0)})\n"
                          f"średnio {avg:.0f} · najwięcej {self.peak} po {fmt_long(self.peak_t)} · uwaga od {STORM_WARN_GUI}")
        top = m.get("top") or []
        self.top.setText(("Najwięcej teraz:\n" + "\n".join(f"{mac}  {n:>5}/s  {ven}" for mac, ven, n in top) if top
                          else "Nikt teraz nic nie rozgłasza.")
                         + (f"\nRamki 802.1X: {self.eap} (port wymaga logowania)" if self.eap else ""))
        self.chart.update()

    def summary(self):
        d = self.chart.data
        if not d:
            return None
        return {"secs": len(d), "avg": round(sum(d) / len(d), 1), "peak": self.peak, "loop_s": self.loop_s,
                "time": time.strftime("%H:%M")}



class DiscPage(QWidget):
    """Etap C szukania w sieci bez DHCP: zakres, postęp, znalezione sieci. Esc przerywa (wynik zostaje)."""

    def __init__(self, app):
        super().__init__()
        self.setObjectName("page")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(TopBar("Szukanie urządzeń", on_back=app.stop_discover))
        body = QVBoxLayout()
        body.setContentsMargins(18, 14, 18, 8)
        body.setSpacing(10)
        self.labs = []
        for css in ("font-size:17px; font-weight:700;", f"font:15px '{MONO}';", "font-size:16px;",
                    f"color:{MUTED}; font-size:12px;"):
            lab = QLabel("")
            lab.setWordWrap(True)
            lab.setTextFormat(Qt.TextFormat.PlainText)
            lab.setStyleSheet(css)
            body.addWidget(lab)
            self.labs.append(lab)
        self.prog = QProgressBar()
        self.prog.setRange(0, 1000)
        self.prog.setTextVisible(False)
        self.prog.setFixedHeight(14)
        self.prog.setStyleSheet(f"QProgressBar {{ background:{PANEL2}; border:none; border-radius:5px; }}"
                                f" QProgressBar::chunk {{ background:{ACCENT}; border-radius:5px; }}")
        body.insertWidget(2, self.prog)
        body.addStretch()
        lay.addLayout(body, 1)
        foot, _ = button_footer("Select: przerwij (znalezione zostają)", ("Przerwij (Select)", app.stop_discover))
        lay.addWidget(foot)

    quick = False                          # S z listy Sąsiedzi (inna adresacja) zamiast etapu C

    def show_progress(self, m):
        pct = float(m.get("pct") or 0)
        self.labs[0].setText(f"Zakres {m.get('step', 1)} z {m.get('steps', 4)}: {m.get('range', '')}")
        self.labs[1].setText(f"{pct:.1f} % całości".replace(".", ","))
        self.prog.setValue(int(pct * 10))
        n = int(m.get("found") or 0)
        nets = ", ".join(m.get("nets") or [])
        self.labs[2].setText(f"Znaleziono: {n} {'urządzenie' if n == 1 else 'urządzenia' if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else 'urządzeń'}"
                             + (f"\nSieci: {nets}" if nets else ""))
        self.labs[3].setText("Zapytania ARP z 0.0.0.0 o ok. 14 tys. typowych adresów, ping IPv6, mDNS, BACnet – ok. 30 s. Własna sieć "
                             "testera pominięta (jest na liście). Select przerywa – wynik to, co znaleziono do tej pory."
                             if self.quick else
                             "Zapytania ARP z 0.0.0.0 – tester nie zajmuje żadnego adresu. Całość ok. 25 min; kończy sama, gdy każde "
                             "urządzenie z odpowiedzią IPv6 ma już adres IPv4. Select przerywa – wynik to, co znaleziono do tej pory.")


TDR_ROUNDS_GUI = 5                         # tyle pomiarów robi silnik (lan_autotest.TDR_ROUNDS)


class Bg(QObject):
    """Przekazuje wynik zadania z wątku w tle do wątku interfejsu."""
    done = Signal(object, object)


class WalkPage(QWidget):
    """Obchód z Wi-Fi (prośba Piotra 2026-12-26): na górze sygnał na żywo, pod nim zmierzone miejsca, ostatnie na górze."""

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.setObjectName("page")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(TopBar("Obchód z Wi-Fi", on_back=app.stop_walk))
        head = QVBoxLayout()
        head.setContentsMargins(12, 8, 12, 4)
        head.setSpacing(3)
        self.now, self.note = QLabel(""), QLabel("")
        self.note.setStyleSheet(f"color:{MUTED}; font-size:13px;")
        for w in (self.now, self.note):
            w.setWordWrap(True)
            w.setTextFormat(Qt.TextFormat.PlainText)              # nazwa sieci i miejsc to tekst
            head.addWidget(w)
        lay.addLayout(head)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        touch_scroll(self.scroll)
        lay.addWidget(self.scroll, 1)
        foot, (self.go_btn,) = button_footer("↑↓ przewijanie   Select: zakończ", ("A|Zmierz tutaj", app.ask_place))
        lay.addWidget(foot)
        self.reset("", True)

    def reset(self, ssid, connected):
        self.ssid, self.connected, self.places = ssid, connected, []
        self.busy, self.when, self.t0, self.path = "", time.strftime("%Y-%m-%d %H:%M:%S"), time.monotonic(), None
        self.link, self.asked_pin, self.end_at = None, False, 0
        self.show_state()
        self.draw()

    def next_name(self):
        """„piętro 1” po ostatnim „piętro 0” to zgadywanie – podpowiadamy tylko numer, gdy ostatnia nazwa się nim kończy."""
        if not self.places:
            return "miejsce 1"
        m = re.fullmatch(r"(.*?)(\d+)", self.places[-1]["name"])
        return pomiary.next_number(m, {p["name"].lower() for p in self.places}) if m else f"miejsce {len(self.places) + 1}"

    def show_state(self):
        col, li = TEXT, self.link
        if self.busy:
            txt = f"Mierzę: {self.busy}. Stój w miejscu…"
        elif not self.connected:
            txt = "Stań w miejscu do sprawdzenia i naciśnij A"
        elif li and li.get("signal") is not None:
            col = sig_color(li["signal"])
            txt = f"{li['signal']} dBm · {self.app.obchod.radio.signal_quality(li['signal'])[0]}"
        elif li is None:
            txt = "Czekam na odczyt sygnału…"
        else:
            txt, col = "Brak połączenia z siecią", STATUS_BG["BŁĄD"]
        self.now.setText(txt)
        self.now.setStyleSheet(f"font-size:18px; font-weight:700; color:{col};")
        how = "" if self.connected else " · bez łączenia, sama siła sygnału"
        first = "" if self.places else "Stań tam, gdzie ma działać Wi-Fi, i naciśnij A. Pomiar trwa ok. 12 s."
        lock = "PIN nie podany: wynik zapisze się dopiero po jego wpisaniu na końcu." if sejf.locked() else ""
        self.note.setText("\n".join(x for x in (f"Sieć: {self.ssid}{how}", self.app.obchod.summary(self.places) if self.places else first, lock) if x))
        self.go_btn.setEnabled(not self.busy)

    def draw(self):
        body = QWidget()
        body.setObjectName("page")
        v = QVBoxLayout(body)
        v.setContentsMargins(8, 6, 8, 6)
        v.setSpacing(5)
        for p in reversed(self.places):
            row = LiteRow(p["name"], f"{p['signal']} dBm" if p["signal"] is not None else "brak",
                          " · ".join(x for x in (p["text"], self.app.obchod.where(p), f"{p['rtt']:.0f} ms" if p.get("rtt") is not None else "") if x),
                          TILE_EDGE[p["status"]])
            row.setFocusPolicy(Qt.FocusPolicy.NoFocus)            # wiersze tylko do czytania
            v.addWidget(row)
        v.addStretch()
        self.scroll.setWidget(body)

    def walk(self):
        return {"ssid": self.ssid, "connected": self.connected, "places": self.places}


def sig_color(dbm):
    if dbm is None:
        return "#3a4552"
    return "#3fb950" if dbm >= -67 else "#d29922" if dbm >= -75 else "#f85149"


class MessagePage(QWidget):
    def __init__(self, app):
        super().__init__()
        self.setObjectName("page")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.bar = TopBar("", on_back=app.go_home)
        lay.addWidget(self.bar)
        self.text = QLabel()
        self.text.setTextFormat(Qt.TextFormat.PlainText)   # błędy z poleceń i nazwy sieci – tekst, nie HTML
        self.text.setWordWrap(True)
        self.text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.text.setStyleSheet(f"color:{MUTED}; font-size:15px; padding:30px;")
        lay.addWidget(self.text, 1)
        lay.addWidget(Footer("← wstecz"))


# ------------------------------------------------------------------ aplikacja
class App(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Tester sieci")
        self.stack = QStackedWidget()
        self.stack.setMinimumSize(1, 1)            # za szeroka treść jednej strony nie może poszerzyć wszystkich
        self.setCentralWidget(self.stack)
        self.home = HomePage(self)
        self.results_page = ResultsPage(self)
        self.detail = DetailPage(self)
        self.msg = MessagePage(self)
        self.wifi_menu = BigButtonsPage(self, "Wi-Fi", (
            ("1", "Skan sieci", "sieci w pobliżu, kanały,\nzabezpieczenia · połącz i testuj", self.start_wifi_scan),
            ("2", "Autotest", "bieżące połączenie Wi-Fi:\nradio + L2–L4",
             lambda: self.when_wifi_ready(True, lambda: self.start_test("wifi")))),
            "1–2 lub dotyk · Select: wstecz")
        self.list_page = ListPage(self, "")
        self.pw_page = PasswordPage(self)
        self.name_page, self.sockets_page = NamePage(self), SocketsPage(self)
        self.targets_page, self.targets, self.targets_busy = TargetsPage(self), [], False   # targets: wybrane urządzenia w bieżącym teście
        self.targets_locked = False                # wybrane czytane przy zamkniętym sejfie (PIN podany w trakcie testu)
        self.neighbors_page, self.manual = NeighborsPage(self), []      # manual: adresy wpisane z ręki, do wypięcia kabla
        self.form_page, self.pdf_rec = FormPage(self), None      # pdf_rec: ostatni raport, do skopiowania na pendrive
        self.ping_page, self.speed_page, self.ping_back = PingPage(self), SpeedPage(self), None
        self.record_page, self.recordings_page = RecordPage(self), RecordingsPage(self)
        self.tdr_page, self.settings_page = TdrPage(self), ListPage(self, "Ustawienia")
        self.tests_page = ListPage(self, "Wszystkie testy")
        self.l2_page, self.l2_proc = L2Page(self), None
        self.watch_page, self.watch_proc, self.watch_stop_at = WatchPage(self), None, 0
        self.mtr_page, self.mtr_proc = MtrPage(self), None
        self.gone_page, self.gone_proc = GonePage(self), None
        self._obchod, self.walk_busy_live = None, False
        self.walk_page = WalkPage(self)
        self.walk_timer = QTimer(self)
        self.walk_timer.timeout.connect(self.walk_tick)
        self.disc_page, self.disc_proc = DiscPage(self), None
        self.alias = None                          # dodatkowy adres do pingu urządzenia z inną adresacją: {"net", "ip"}
        QProcess.startDetached("sudo", ["-n", "/usr/bin/python3", ADDR, "--alias-clear"])   # pozostałość po awarii
        self.tdr_proc, self.tdr_last, self.settings = None, None, load_settings()
        self.tests_back, self.tests_row = None, 0
        self.name_for = self.name_back = None      # zapisywany wynik i strona, na którą wrócić
        self.sending = False
        for p in (self.home, self.results_page, self.detail, self.msg, self.wifi_menu,
                  self.list_page, self.pw_page, self.name_page, self.sockets_page, self.ping_page, self.speed_page,
                  self.record_page, self.recordings_page, self.form_page, self.targets_page, self.neighbors_page,
                  self.tdr_page, self.settings_page, self.disc_page, self.tests_page, self.l2_page, self.watch_page, self.mtr_page, self.gone_page, self.walk_page):
            self.stack.addWidget(p)
        self.kind = "lan"
        self.bg = Bg()
        self.bg.done.connect(lambda cb, res: cb(res))
        self.scan_proc = None
        self.dark = self.dark_pending = False      # ekran wygaszony / zaraz zgaśnie
        self.woke_at, self.active_at = 0.0, time.monotonic()
        # podświetlenie (program klawiatury): eco = przygaszony ekran na baterii; bl_ok False = klawiatura nie odpowiada
        self.eco, self.bl_ok, self.bl_fail, self.settings_screen = False, None, 0, False
        self.bl_preview = QTimer(self, singleShot=True)
        self.bl_preview.timeout.connect(lambda: self.set_backlight(self.settings["bright"]))
        QTimer.singleShot(0, lambda: self.set_backlight(self.settings["bright"]))
        self.dark_v = self.touch_notifier = None   # napięcie w chwili wygaszenia z bezczynności
        self.dark_go = self.dark_cancel = None
        self.notice_timer = QTimer(self)
        self.notice_timer.setSingleShot(True)
        self.notice_timer.timeout.connect(self.notice_done)
        self.dark_timer = QTimer(self)
        self.dark_timer.setSingleShot(True)
        self.dark_timer.timeout.connect(self.screen_on)
        QApplication.instance().aboutToQuit.connect(self.on_quit)
        self.probing = False              # silnik sprawdza kabel – link chwilowo znika
        self.blink_proc = None            # trwa mruganie portem – check_link wtedy nie reaguje
        self.bt_live = False              # trwa skan Bluetooth i lista czeka na wyniki
        self.bt_on, self.bt_idle_at = None, time.monotonic()      # None = nie wiadomo – po starcie wyłączamy
        self.last_wifi_scan = None
        # aktualizacje: wynik ostatniego sprawdzenia, trwający proces, postęp instalacji
        self.upd, self.upd_proc, self.upd_stage, self.upd_show, self.upd_auto_done = None, None, "", False, False
        self.second_guest = ""            # adres drugiego gościa w próbie izolacji
        self.wifi_then = "test"           # co po połączeniu z wybraną siecią: 12 testów albo „izolacja”
        self.main_net = None              # adresy z ostatniego testu po kablu (izolacja gości): {"ips", "sub", "time"}
        self.wifi_session = None          # {"prev": nazwa, "connect_s": s} gdy łączyliśmy się sami
        self.pending_net = None
        self.radio = None                 # Wi-Fi: True / False, None = jeszcze nie wiadomo
        self.wifi_mode = self.wifi_connecting = False
        self.radio_at = self.wifi_idle_at = time.monotonic()

        self.plan, self.results = [], {}
        self.proc, self.t0, self.done_s = None, 0.0, None
        self.aborted = False
        self.cut_after = False            # kabel wypięty po silniku, w trakcie szukania nazw i wybranych urządzeń
        self.buf = ""
        self.ticker = QTimer(self)
        self.ticker.timeout.connect(self.update_state)

        # gest „wstecz”: przesunięcie palcem w poziomie, w dowolną stronę
        self.swipe_from, self.swiped = None, False
        self.swipe_hint = QLabel("‹  wstecz", self)
        self.swipe_hint.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.swipe_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.swipe_hint.setStyleSheet(f"background:{ACCENT}; color:#ffffff; font-size:18px; font-weight:700; border-radius:22px;")
        self.swipe_hint.resize(130, 44)
        self.swipe_hint.hide()

        QShortcut(QKeySequence("Ctrl+Q"), self, self.close)
        QApplication.instance().installEventFilter(self)

        # komunikat na wierzchu (link, bateria, wyłączanie)
        self.overlay = QLabel(self)
        self.overlay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.overlay.setWordWrap(True)
        self.overlay.setTextFormat(Qt.TextFormat.PlainText)   # w komunikatach bywają nazwy sieci – nie jako HTML
        self.overlay.hide()
        self.overlay_timer = QTimer(self)
        self.overlay_timer.setSingleShot(True)
        self.overlay_timer.timeout.connect(self.overlay.hide)

        # pilnowanie linku: punkt odniesienia liczników + autotest po podłączeniu
        self.link_up = self._carrier()
        self.base_cc = None
        if self.link_up:
            self._write_baseline("od uruchomienia aplikacji")
        b = SysStats.battery()
        log_event("start aplikacji" + (f" · miernik baterii {b['soc']:.0f}% {b['v']:.2f} V" if b else ""))
        self.lan_saved = None             # ostatni pełny wynik LAN: plan, results, done_s
        self.extra = {}                   # ping i prędkość z tego samego gniazda (od wpięcia kabla)
        self.lan_note = ""                # co pokazać na głównym, gdy nie ma wyniku (np. „przerwany”)
        # kabel wpięty już przy starcie aplikacji też ma być przetestowany
        self.lan_due = AUTO_TEST and self.link_up
        self.wait_ip_until = time.monotonic() + 15 if self.lan_due else None
        self.mndp = {}                    # MikroTiki słyszane od wpięcia kabla: MAC → opis
        self.static_on, self.static_last = False, {}     # stały adres ustawiony z aplikacji; ostatnie wpisane wartości
        self.mndp_sock = self.mndp_notifier = None
        self.listen_mndp()
        self.link_timer = QTimer(self)
        self.link_timer.timeout.connect(self.check_link)
        self.link_timer.start(1000)
        QTimer.singleShot(200, self.check_link)    # pierwszy test po włączeniu bez czekania na pełną sekundę

        # pilnowanie baterii
        self.bat_streak, self.bat_warned, self.snooze_until = 0, False, 0.0
        self.shutdown_left, self.manual_off = None, False      # manual_off: wyłączanie z Ustawień, nie z baterii
        self.bat_timer = QTimer(self)
        self.bat_timer.timeout.connect(self.check_battery)
        self.bat_timer.start(10_000)
        self.sd_timer = QTimer(self)
        self.sd_timer.timeout.connect(self.shutdown_tick)

        self.ip_poll = False
        self.pin_busy, self.pin_open = False, False    # pin_open: ekran PIN-u jest na wierzchu (test LAN i tak rusza)
        self.go_home()
        if sejf.locked():
            self.ask_pin()

    # --- MikroTik: ogłasza się własnym protokołem MNDP, którego lldpd nie zna; tylko słuchamy
    def listen_mndp(self):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, IFNAME.encode())
            s.bind(("", 5678))
            s.setblocking(False)
        except OSError as e:
            log_event(f"nasłuch MNDP niedostępny: {e}")
            return
        self.mndp_sock = s
        self.mndp_notifier = QSocketNotifier(s.fileno(), QSocketNotifier.Type.Read, self)
        self.mndp_notifier.activated.connect(self.on_mndp)

    def on_mndp(self, *_):
        try:
            d = parse_mndp(self.mndp_sock.recv(2048))
        except OSError:
            return
        if not d or self.mndp.get(d["mac"]) == d:
            return
        self.mndp[d["mac"]] = d
        if self.kind == "lan" and self.results:            # ogłoszenie przyszło już po teście
            self.apply_mndp()
            self.results_page.set_rows(self.plan, self.results)
            self.update_state()

    def apply_mndp(self):
        """Dopisuje usłyszane MikroTiki do wyniku „Switch” i do serwerów DHCP."""
        sw, dh = self.results.get(3), self.results.get(5)
        for s in ((dh or {}).get("details") or {}).get("dhcp_servers") or []:
            m = self.mndp.get(s["mac"]) or next((x for x in self.mndp.values() if x.get("ip") == s["server"]), None)
            if m:
                s["device"] = f"MikroTik {m.get('name', '')} ({m.get('model', '?')}, port {m['port'] or '?'})"
        if not sw or not self.mndp or sw["status"] == "POMINIĘTO":
            return
        det = sw.setdefault("details", {})
        known = det.get("system_name")
        heard = [m for m in self.mndp.values() if m.get("name") != known]
        if not heard:
            return
        det["mikrotik"] = "\n".join(
            " · ".join(x for x in (m.get("name"), m.get("model"), f"port {m['port']}" if m["port"] else "",
                                   m.get("ip"), m["mac"], f"RouterOS {m['version']}" if m["version"] else "") if x)
            for m in heard)
        m = heard[0]
        if known:
            lines = [x for x in sw["short"].split("\n") if not x.startswith("+ ")]
            sw["short"] = "\n".join(lines[:4] + [f"+ MikroTik {m.get('name', '')}"])
        else:                                              # nikt inny się nie przedstawił
            sw.update(status="OK", summary=f"MikroTik {m.get('name', '')} · {m['port']} (MNDP)",
                      short="\n".join(x for x in (f"MikroTik {m.get('name', '')}", m["port"], m["mac"],
                                                  m.get("model"), m.get("ip")) if x))
            det["note"] = "MikroTik może stać dalej, za prostym switchem, który sam się nie przedstawia"

    # --- kafelek LAN na ekranie głównym
    def lan_view(self):
        """(status, duży napis, wiersze) dla kafelka LAN."""
        def summary(res, done_s, total):
            cnt = {k: [res[i] for i in sorted(res) if res[i]["status"] == k] for k in ("OK", "UWAGA", "BŁĄD")}
            bad, warn = cnt["BŁĄD"], cnt["UWAGA"]
            status = "BŁĄD" if bad else "UWAGA" if warn else "OK"
            parts = [f"{len(x)} {n}" for x, n in ((bad, "bł."), (warn, "uw.")) if x]
            big = f"{len(cnt['OK'])} × OK" if not parts else " · ".join(parts)
            if len(parts) == 1:                    # jest miejsce na całe słowo
                n, forms = len(bad or warn), ("błąd", "błędy", "błędów") if bad else ("uwaga", "uwagi", "uwag")
                big = f"{n} {forms[0 if n == 1 else 1 if n < 5 else 2]}"
            took = f"{done_s:.1f} s".replace(".", ",") if done_s else ""
            closed = any((r.get("details") or {}).get("_closed") for r in res.values())      # sieć bez bramy – nie usterka
            lines = [" · ".join(x for x in (f"{len(cnt['OK'])} z {total} OK" if parts else "", "" if closed and not parts else took) if x)
                     or "sieć zamknięta", ""]
            link, sw = res.get(0) or {}, (res.get(3) or {}).get("details") or {}
            sp = re.sub(r"\D", "", str((link.get("details") or {}).get("speed") or ""))
            if sp:
                lines.append(f"{sp} Mb/s")
            if sw.get("system_name"):
                lines += [sw["system_name"], *(res[3].get("short") or "").split("\n")[1:2]]      # nazwa i port
            if parts:
                names = []
                for r in bad + warn:               # przy wybranych urządzeniach mówi więcej ich nazwa niż „Sąsiedzi”
                    tg = [(t["status"], t["name"]) for t in r.get("targets") or [] if t["status"] in ("BŁĄD", "UWAGA")]
                    names += tg or [(r["status"], r["name"])]
                lines += [""] + [("✗ " if st == "BŁĄD" else "! ") + n for st, n in names[:7]]
            return status, big, lines
        if self._running() and self.kind == "lan":
            if self.probing:
                return "…", "sprawdzam", ["link poniżej 1 Gb/s:", "kabel czy port?"]
            n = len(self.plan) or 12
            return "…", f"test {len(self.results)}/{n}", [f"{time.monotonic() - self.t0:.0f} s"]
        if self.link_up:
            if self.wait_ip_until:
                return "…", "link jest", ["czekam na adres IP…"]
            if self.lan_due:
                return "…", "link jest", ["test ruszy po", "zakończeniu bieżącego"]
            if self.lan_saved:
                return summary(self.lan_saved["results"], self.lan_saved["done_s"], len(self.lan_saved["plan"]))
            return "…", self.lan_note or "link jest", ["Start: uruchom test"]
        lines = ["wpnij kabel –", "test ruszy sam"]
        if self.lan_note:
            lines = [self.lan_note, ""] + lines
        if self.lan_saved:
            st, big, _ = summary(self.lan_saved["results"], None, len(self.lan_saved["plan"]))
            lines += ["", "ostatni test:", big]
        return "…", "brak kabla", lines

    def update_home(self):
        self.home.lan.set_view(*self.lan_view())
        t = self.tdr_last
        if self.tdr_proc:
            self.home.tdr.set_view("…", "mierzę…")
        elif self.link_up:
            self.home.tdr.set_view(None, "pomiar tylko bez linku", dim=True)
        elif t and not t.get("error"):
            self.home.tdr.set_view(t["status"], f"{t['time'][11:16]} · {t['text']}")
        else:
            self.home.tdr.set_view(None, "długość kabla, przerwy,\nzwarcia · bez linku")
        self.home.settings.set_view("UWAGA" if self.updates_count() else None, self.updates_text() if self.updates_count() or self.updates_old() or self.upd_stage
                                    else f"ekran {self.settings['bright']}% · gaśnie po {dark_text(self.settings['dark_s'])}")
        self.home.save_btn.setEnabled(self.can_save_socket())
        locked = sejf.locked()
        self.home.bar.title.setText("Tester sieci · bez zapisu" if locked else "Tester sieci")

    def open_lan(self):
        """Kafelek LAN: trwający test albo ostatni wynik; gdy nie ma żadnego – nowy test."""
        if self._running():
            self.go_results()
        elif self.lan_saved:
            self.show_saved_lan()
        elif self.link_up:
            self.start_lan()
        else:
            self.show_overlay("Brak kabla\nwpnij kabel – test ruszy sam", 3000)

    def show_saved_lan(self):
        """Wynik LAN wraca na kafelki (w międzyczasie mógł je zająć test Wi-Fi)."""
        sv, rp = self.lan_saved, self.results_page
        if self.kind != "lan" or self.results is not sv["results"]:
            self.kind, self.plan, self.results, self.done_s = "lan", sv["plan"], sv["results"], sv["done_s"]
            rp.bar.title.setText("LAN")
            rp.blink_btn.setVisible(True)
            rp.record_btn.setVisible(True)
            rp.sockets_btn.setVisible(True)
            rp.set_rows([], {})
            rp.set_rows(self.plan, self.results)
            self.update_state()
        self.last_idx = 0
        self.go_results()

    # --- komunikat na wierzchu
    # --- wygaszanie ekranu (sygnał HDMI do wyświetlacza zakłóca odbiór radiowy)
    def dark_notice(self, what, how_long, go, cancel=None):
        """Komunikat, że ekran zaraz zgaśnie i dlaczego; potem go(). Esc rezygnuje → cancel()."""
        self.dark_pending, self.dark_go, self.dark_cancel = True, go, cancel
        self.show_overlay(f"{what} – wyłączam ekran na {how_long}\n"
                          "(ekran zakłóca odbiór radiowy)\n"
                          "Dowolny klawisz lub dotyk włączy go wcześniej", 0)
        self.notice_timer.start(DARK_NOTICE_S * 1000)

    def notice_done(self, cancelled=False):
        self.notice_timer.stop()
        self.dark_pending = False
        # w międzyczasie ruszył test LAN albo odliczanie do wyłączenia – mają pierwszeństwo
        if cancelled or self._running() or self.shutdown_left is not None:
            if self.shutdown_left is None:
                self.overlay.hide()
            if self.dark_cancel:
                self.dark_cancel()
        else:
            self.dark_go()

    def screen_off(self, seconds=None):
        """Wygasza ekran na podany czas; bez czasu – do dotyku, klawisza albo zdarzenia."""
        try:
            # bezpiecznik: ekran wróci, nawet gdyby aplikacja w tym czasie padła
            wait = f"sleep {seconds + 5}" if seconds else f"while kill -0 {os.getpid()}; do sleep 5; done"
            self.dark_guard = subprocess.Popen(
                ["sh", "-c", f"{wait}; wlopm --on '*'"], start_new_session=True,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if subprocess.run(["wlopm", "--off", "*"], capture_output=True, timeout=5).returncode:
                self._drop_guard()
                return
        except (OSError, subprocess.SubprocessError):
            self._drop_guard()
            return                                 # bez wygaszania skan też działa, tylko słabiej
        self.dark = True
        self.set_backlight(5)                      # najciemniej, jak pozwala klawiatura – gdyby panel świecił bez obrazu
        self.listen_touch()
        if seconds:
            self.dark_timer.start(seconds * 1000)

    def listen_touch(self):
        """Przy wygaszonym ekranie system może nie przekazywać dotyku, więc czytamy go wprost z urządzenia."""
        if self.touch_notifier:
            return
        for p in glob.glob("/sys/class/input/event*/device/name"):
            try:
                with open(p) as f:
                    if "Goodix" not in f.read():
                        continue
                self.touch_fd = os.open("/dev/input/" + p.split("/")[4], os.O_RDONLY | os.O_NONBLOCK)
            except OSError:                        # bez uprawnień zostaje klawiatura
                continue
            self.touch_notifier = QSocketNotifier(self.touch_fd, QSocketNotifier.Type.Read, self)
            self.touch_notifier.activated.connect(self.on_touch)
            return

    def on_touch(self, *_):
        try:
            os.read(self.touch_fd, 4096)
        except OSError:
            return
        self.screen_on()

    def set_backlight(self, percent):
        """Jasność przez program klawiatury. Po 3 próbach bez odpowiedzi przestaje próbować (wraca przy wejściu w ustawienia ekranu)."""
        if self.bl_ok is False:
            return
        r = kbd_backlight(percent)
        if r is None:
            self.bl_fail += 1
            if self.bl_fail >= 3:
                self.bl_ok = False
                log_event("klawiatura nie odpowiada na polecenie jasności")
        else:
            self.bl_ok, self.bl_fail = True, 0

    def eco_off(self):
        if self.eco:
            self.eco = False
            if not self.dark:
                self.set_backlight(self.settings["bright"])

    def check_idle(self, busy):
        """Na baterii, bez dotykania i bez trwającego testu ekran najpierw przygasa (tryb oszczędny), potem gaśnie.
        Długi ping może iść dalej po ciemku."""
        now, b = time.monotonic(), SysStats._bat
        dark_s, eco_s = self.settings["dark_s"], self.settings["eco_s"]
        on_bat = bool(b and b["rate"] < -10)
        if busy or self.blink_proc or self.tdr_proc or self.speed_page.running():
            self.active_at = now
        if not self.dark and not self.bl_preview.isActive():
            if eco_s and on_bat and now - self.active_at >= eco_s:
                if not self.eco:
                    self.eco = True
                    self.set_backlight(self.settings["eco_bright"])
            else:
                self.eco_off()
        if busy or self.blink_proc or self.tdr_proc or self.speed_page.running():
            pass
        elif dark_s and not self.dark and now - self.active_at >= dark_s and b and b["rate"] < -10:
            self.overlay.hide()
            self.dark_v = b["v"]
            self.screen_off()
            self.active_at = now                   # gdyby wygaszenie się nie udało, następna próba dopiero po tym samym czasie

    def _drop_guard(self):
        """Ekran nie zgasł: bezpiecznik zbędny – inaczej każda nieudana próba zostawiałaby proces w tle."""
        g, self.dark_guard = getattr(self, "dark_guard", None), None
        if g and g.poll() is None:
            try:
                os.killpg(g.pid, signal.SIGTERM)
                g.wait(timeout=2)
            except (OSError, subprocess.SubprocessError):
                pass

    def screen_on(self):
        self.dark_timer.stop()
        if not self.dark:
            return
        self.dark, self.woke_at, self.dark_v = False, time.monotonic(), None
        self.active_at = self.woke_at
        self.eco = False
        self.set_backlight(self.settings["bright"])
        self.swipe_from = None                     # gest zaczęty po ciemku nie może cofnąć ekranu
        if self.touch_notifier:
            self.touch_notifier.setEnabled(False)
            self.touch_notifier.deleteLater()
            self.touch_notifier = None
            os.close(self.touch_fd)
        try:
            r = subprocess.run(["wlopm", "--on", "*"], capture_output=True, timeout=5)
            if r.returncode == 0:                  # bezpiecznik już zbędny (przerwałby następny skan)
                os.killpg(self.dark_guard.pid, signal.SIGTERM)
                self.dark_guard.wait(timeout=2)
        except (OSError, subprocess.SubprocessError):
            pass                                   # włączy go bezpiecznik

    def on_quit(self):
        self.screen_on()
        self.bl_preview.stop()
        self.eco_off()
        self.ping_page.stop()
        if self.disc_proc:
            self.disc_proc.write(b"stop\n")
            self.disc_proc.waitForFinished(5000)
        if self.l2_proc:
            self.l2_proc.write(b"stop\n")
            self.l2_proc.waitForFinished(3000)
        if self.watch_proc:
            self.watch_proc.write(b"stop\n")
            self.watch_proc.waitForFinished(5000)
        if self.gone_proc:
            self.gone_proc.write(b"stop\n")
            self.gone_proc.waitForFinished(3000)
        if self.alias:
            self.clear_alias()
        self.speed_page.stop()
        self.record_page.stop(wait=True)
        self.set_radio(True)                       # bez aplikacji (Ctrl+Q) Wi-Fi działa normalnie
        if self.blink_proc:                        # silnik sam włączy łącze po zamknięciu wejścia
            self.blink_proc.write(b"stop\n")
            self.blink_proc.waitForFinished(10000)
        if self.bt_live:                           # nie zostawiaj działającego skanu
            self.bt_live = False
            self.scan_proc.write(b"stop\n")
            self.scan_proc.waitForFinished(2000)

    def show_overlay(self, text, ms=4000, danger=False):
        self.screen_on()                           # każdy komunikat musi być widoczny
        self.eco_off()
        self.active_at = time.monotonic()
        bg, edge = ("#5c1e1b", "#f85149") if danger else (PANEL2, ACCENT)
        self.overlay.setStyleSheet(f"background:{bg}; color:{TEXT}; border:2px solid {edge};"
                                   " border-radius:10px; font-size:17px; font-weight:700; padding:12px;")
        self.overlay.setText(text)
        w = min(560, self.width() - 40)
        self.overlay.setGeometry((self.width() - w) // 2, 150, w, 110)
        self.overlay.show()
        self.overlay.raise_()
        self.overlay_timer.stop()
        if ms:
            self.overlay_timer.start(ms)

    # --- link
    def _carrier(self):
        try:
            with open(f"/sys/class/net/{IFNAME}/carrier") as f:
                return f.read().strip() == "1"
        except OSError:                       # interfejs wyłączony = brak linku
            return False

    def _carrier_changes(self):
        try:
            with open(f"/sys/class/net/{IFNAME}/carrier_changes") as f:
                return int(f.read())
        except (OSError, ValueError):
            return None

    def _write_baseline(self, label):
        base = f"/sys/class/net/{IFNAME}/statistics/"
        try:
            cnt = {}
            for k in COUNTER_KEYS:
                with open(base + k) as f:
                    cnt[k] = int(f.read())
            cc = self._carrier_changes()
            tmp = BASELINE_FILE + ".tmp"
            with open(tmp, "w") as f:
                json.dump({"ifname": IFNAME, "carrier_changes": cc, "t": time.time(),
                           "label": label, "counters": cnt}, f)
            os.replace(tmp, BASELINE_FILE)
            self.base_cc = cc
        except (OSError, ValueError):
            pass

    def _has_ipv4(self):
        try:
            out = subprocess.run(["ip", "-4", "-o", "addr", "show", "dev", IFNAME],
                                 capture_output=True, text=True, timeout=1).stdout
            return " inet " in out and "169.254." not in out
        except (OSError, subprocess.SubprocessError):
            return False

    def _poll_ip(self):
        self.ip_poll = False
        if not self.wait_ip_until:
            return
        if self._has_ipv4():
            self.check_link()
        else:
            self.ip_poll = True
            QTimer.singleShot(250, self._poll_ip)

    def _running(self):
        """Trwa test: silnik albo, zaraz po nim, wybrane urządzenia."""
        return self.targets_busy or (self.proc is not None and self.proc.state() != QProcess.ProcessState.NotRunning)

    # --- mruganie diodą portu w switchu
    def start_blink(self):
        if self.blink_proc or self._running() or self.dark_pending or self.shutdown_left is not None:
            return
        if not self._carrier():
            self.show_overlay("Brak linku\npodłącz kabel, żeby mrugać portem", 3000)
            return
        p = QProcess(self)
        self.blink_proc, st = p, {"buf": b"", "last": None}
        self.wait_ip_until = None
        log_event("mruganie portem: start")

        def on_out():
            st["buf"] += bytes(p.readAllStandardOutput())
            *lines, st["buf"] = st["buf"].split(b"\n")
            for ln in lines:
                try:
                    st["last"] = m = json.loads(ln)
                except json.JSONDecodeError:
                    continue
                if m["type"] == "blink" and self.shutdown_left is None:
                    how = "1 Gb/s" if m["speed"] == 1000 else "100 Mb/s"
                    self.show_overlay(f"Dioda portu: {'ŚWIECI' if m['on'] else 'ciemno, zaraz'} · {how}\n"
                                      + ("szukaj: 3 krótkie błyski, potem 1 długi\n" if m["gigabit"] else
                                         "szukaj krótkich błysków (1 Gb/s nie wstaje)\n")
                                      + "Dowolny klawisz lub dotyk kończy", 0)

        def done(_code, _st):
            on_out()
            err = bytes(p.readAllStandardError()).decode(errors="replace").strip()
            self.blink_proc = None
            self.link_up = self._carrier()         # nasze mrugnięcia to nie nowe wpięcie kabla
            if self.link_up:
                self._write_baseline("od mrugania portem")
            last = st["last"] or {}
            log_event(f"mruganie portem: koniec, {last.get('count', 0)}×, link {'jest' if self.link_up else 'brak'}")
            if self.shutdown_left is not None:
                return
            if last.get("type") != "blink_done":
                self.show_overlay("Mruganie portem nie zadziałało\n"
                                  + ("uruchom ponownie install.sh" if "sudo" in err.lower()
                                     or "password" in err.lower() else err[-80:]), 5000, danger=True)
            else:
                self.show_overlay("Koniec mrugania – link wrócił\nadres IP wróci za kilka sekund"
                                  if self.link_up else "Koniec mrugania\nbrak linku – sprawdź kabel", 3000)
        p.readyReadStandardOutput.connect(on_out)
        p.finished.connect(done)
        p.start("sudo", ["-n", "/usr/bin/python3", ENGINE, "--blink"])

    def stop_blink(self):
        self.blink_proc.write(b"stop\n")
        self.show_overlay("Kończę mruganie…\nczekam na powrót linku", 0)

    def check_link(self):
        if self.blink_proc or self.probing or self.tdr_proc:   # pomiar kabla resetuje kartę
            return
        if self.l2_proc and not self._carrier():            # rozgłoszenia: wypięty kabel = koniec pomiaru
            self.l2_proc.write(b"stop\n")
        if self.disc_proc:                                    # szukanie dalej: wypięty kabel = koniec, wynik zostaje
            if not self._carrier():
                self.disc_proc.write(b"stop\n")
            return
        up, at_home = self._carrier(), self.stack.currentWidget() is self.home
        quiet = (at_home or self.record_page.running() or self.ping_page.running() or self.speed_page.running()
                 or self.watch_proc is not None or self.gone_proc is not None)            # długi ping sam pokazuje wypięty kabel
        if up != self.link_up:                     # ktoś jest przy testerze
            self.screen_on()
            self.active_at = time.monotonic()
        if up and not self.link_up:
            self._write_baseline("od podłączenia kabla")
            log_event("link w górę")
            self.wait_ip_until = time.monotonic() + 15
            self.lan_due, self.lan_note = AUTO_TEST, ""
            self.manual = []
            if (not self.ping_page.running() or self.ping_page.dev) and not self.watch_proc and not self.gone_proc:   # długi ping / czuwanie: ten sam kabel
                self.extra = {}                    # nowe gniazdo; zapisane wyniki trzymają swój słownik
            if AUTO_TEST and not quiet:
                self.show_overlay("Link wykryty\nczekam na adres IP, potem autotest…", 3000)
        elif up and self._carrier_changes() != self.base_cc:
            self._write_baseline("od podłączenia kabla")      # link „mrugnął” przy negocjacji
        elif not up and self.link_up:
            log_event("link w dół")
            self.wait_ip_until, self.lan_due = None, False
            self.speed_page.stop("kabel odłączony")
            self.mndp = {}                         # następne gniazdo = inni sąsiedzi
            if self.alias:
                self.clear_alias()
            if self.static_on:                     # następne gniazdo może mieć DHCP; ostatni adres zostaje do podpowiedzi
                self.static_on = False
                QProcess.startDetached("sudo", ["-n", "/usr/bin/python3", ADDR, "--clear"])
                log_event("stały adres: zdjęty po odłączeniu kabla")
            lan_test = self._running() and self.kind == "lan"
            engine = self.proc is not None and self.proc.state() != QProcess.ProcessState.NotRunning
            if lan_test and engine:
                self.aborted = True
                self.lan_note = "test przerwany"
                self.proc.terminate()          # SIGTERM – sudo przekaże go do silnika
            elif lan_test:                     # silnik skończył: 12 wyników zostaje, odpada tylko sprawdzanie wybranych urządzeń
                self.cut_after = True
            if not quiet:
                self.show_overlay("Kabel odłączony – test przerwany" if lan_test and engine else
                                  "Kabel odłączony\npodłącz kolejne gniazdo", 3000)
        self.link_up = up
        if self.wait_ip_until and (self._has_ipv4() or time.monotonic() > self.wait_ip_until):
            self.wait_ip_until = None
        if self.wait_ip_until and not self.ip_poll:      # adres z DHCP sprawdzany co 0,25 s, nie co sekundę (szybszy start testu)
            self.ip_poll = True
            QTimer.singleShot(250, self._poll_ip)
        # test rusza sam na ekranie głównym i na wynikach LAN; gdzie indziej czeka na powrót
        cur = self.stack.currentWidget()
        pin = self.pin_open and cur is self.form_page      # po włączeniu: test rusza od razu, PIN wpisuje się w tym czasie
        lan_ctx = at_home or pin or (self.kind == "lan" and (cur in (self.results_page, self.neighbors_page) or (
            cur is self.detail and self.detail.back_cb == self.go_results)))
        busy = (self._running() or self.ping_page.running() or self.speed_page.running() or self.dark_pending or self.bt_live or self.shutdown_left is not None
                or (self.scan_proc and self.scan_proc.state() != QProcess.ProcessState.NotRunning))
        self.check_radio()
        self.check_idle(busy and not self.ping_page.running())
        if self.lan_due and up and not self.wait_ip_until and lan_ctx and not busy:
            self.start_test("lan", show=not (at_home or pin))
        self.update_home()

    # --- bateria
    def check_battery(self):
        b = SysStats.battery()
        if not b:
            return
        if self.dark and self.dark_v and b["v"] > self.dark_v + 0.12:
            self.screen_on()                       # podłączono ładowarkę
        state = bat_state(b["soc"], b["v"], b.get("rate_avg"), b.get("v_min"))
        if state == "charging":
            self.bat_streak = 0
            if self.shutdown_left is not None and not self.manual_off:
                log_event(f"wyłączanie odwołane – ładowarka ({b['v']:.2f} V)")
                self.sd_timer.stop()
                self.shutdown_left = None
                self.show_overlay("Ładowarka podłączona\nnie wyłączam", 3000)
            if b["soc"] > BAT_WARN + 5:
                self.bat_warned = False
            return
        if state in ("low", "critical") and not self.bat_warned:
            self.bat_warned = True
            log_event(f"ostrzeżenie: miernik baterii {b['soc']:.0f}% {b['v']:.2f} V")
            self.show_overlay(f"Bateria {bat_show(b['soc']):.0f}%\npodłącz ładowarkę", 8000, danger=True)
        self.bat_streak = self.bat_streak + 1 if state == "critical" else 0
        if (self.bat_streak >= 3 and self.shutdown_left is None
                and time.monotonic() > self.snooze_until):
            self.shutdown_left = SHUTDOWN_COUNTDOWN_S
            log_event(f"odliczanie do wyłączenia: miernik baterii {b['soc']:.0f}% {b['v']:.2f} V")
            self.sd_timer.start(1000)
            self.shutdown_tick()

    def shutdown_tick(self):
        if self.shutdown_left is None:
            return
        if self.shutdown_left <= 10 and not self.manual_off:
            self.check_battery()                              # ostatnia szansa, żeby zauważyć ładowarkę
            if self.shutdown_left is None:
                return
        if self.shutdown_left <= 0:
            self.sd_timer.stop()
            self.show_overlay("Wyłączam system… Gdy zielona dioda Pi przestanie mrugać,\nnaciśnij 2× przycisk (odcina baterię)", 0, danger=True)
            log_event("wyłączam system (" + ("z menu" if self.manual_off else "pusta bateria") + ")")
            self.ping_page.stop()                             # zapisuje dotychczasowy wynik
            self.speed_page.stop()
            self.record_page.stop(wait=True)                  # nagranie domknięte, zanim system zniknie
            QApplication.processEvents()
            os.sync()
            r = subprocess.run(["sudo", "-n", "/usr/bin/systemctl", "poweroff"],
                               capture_output=True)
            if r.returncode != 0:
                subprocess.Popen(["systemctl", "poweroff"])
            return
        self.show_overlay(("Wyłączam tester" if self.manual_off else "Bateria prawie pusta\nwyłączam system")
                          + f" za {self.shutdown_left} s  ·  Select: anuluj", 0, danger=True)
        self.shutdown_left -= 1

    def power_off(self):
        """Wyłączenie z Ustawień (prośba Piotra 2026-12-19): 5 s na rozmyślenie (Esc), potem jak przy pustej baterii."""
        if self.shutdown_left is not None:
            return
        if self._running():
            self.show_overlay("Poczekaj na koniec testu", 2000)
            return
        if self.upd_stage:
            self.show_overlay("Trwa instalowanie aktualizacji\npoczekaj na koniec", 3000, danger=True)
            return
        self.manual_off, self.shutdown_left = True, 5
        log_event("wyłączanie z menu: odliczanie")
        self.sd_timer.start(1000)
        self.shutdown_tick()

    def cancel_shutdown(self):
        log_event("wyłączanie anulowane (Esc)")
        self.sd_timer.stop()
        self.shutdown_left = None
        if self.manual_off:
            self.manual_off = False
            self.show_overlay("Wyłączanie anulowane", 2000)
            return
        self.snooze_until = time.monotonic() + 300            # wróci za 5 min
        self.bat_streak = 0
        self.show_overlay("Wyłączanie anulowane\npodłącz ładowarkę", 3000, danger=True)

    # --- nawigacja
    def go_home(self):
        self.wifi_mode = False
        self.update_home()
        self.stack.setCurrentWidget(self.home)
        self.home.tiles[0].setFocus()
        if self.upd_show:                                  # wynik sprawdzania czekał na powrót na ekran główny
            QTimer.singleShot(0, self.offer_updates)

    def go_results(self):
        self.stack.setCurrentWidget(self.results_page)
        rp = self.results_page
        if rp.tiles:
            rp.tiles[min(getattr(self, "last_idx", 0), len(rp.tiles) - 1)].setFocus()

    def soon(self, name):
        self.msg.bar.title.setText(name)
        self.msg.text.setText(f"Tryb {name} jest w przygotowaniu.\n\n"
                              "Najpierw dopracowujemy autotest LAN.")
        self.stack.setCurrentWidget(self.msg)

    def open_detail(self, idx):
        if idx < 0 or idx >= len(self.plan):
            return
        r = self.results.get(idx)
        if not r:
            return                                   # test jeszcze trwa
        layer, name = self.plan[idx]
        self.last_idx = idx
        self.pending_net = None
        if self.kind == "lan" and idx == ARP_IDX:
            self.neighbors_page.net = cele.network(IFNAME) or self.neighbors_page.net
            self.neighbors_page.keep = None
            self.neighbors_page.back_here()
            return
        keys = []
        if self.kind == "lan" and name == "Adres IP":
            no_ip = not (r.get("details") or {}).get("ip")
            keys = [("L", "Ustaw adres" if no_ip else "Stały adres", lambda: self.ask_static(self.results.get(self.last_idx)))]
            if no_ip:
                keys.append(("R", "Szukaj dalej", self.start_discover))
        elif self.kind == "lan" and name == "Serwery DHCP" and self.no_ipv4():
            keys = [("R", "Szukaj urządzeń dalej", self.start_discover)]
        elif self.kind == "lan" and name == "Brama":          # ping i prędkość rozbite na Bramę i Internet (Piotr 2026-12-19)
            keys = [("L", "Ping bramy", lambda: self.open_ping(None, "gw", "gw")),
                    ("R", "Prędkość LAN", lambda: self.open_speed("lan")),
                    ("X", "Czuwanie", self.start_watch)]
        elif self.kind == "lan" and name == "Internet":
            keys = [("L", "Ping internetu", lambda: self.open_ping(None, "net", "net")),
                    ("R", "Prędkość", lambda: self.open_speed("internet")), ("X", "Trasa", self.start_mtr)]
        elif self.kind == "lan" and name == "DNS i porty":
            keys = [("L", "Porty wychodzące", self.check_egress), ("R", "Porównaj DNS", self.check_dns),
                    ("X", "Czas", self.check_time)]
        elif self.kind == "lan" and name == "VLAN":
            keys = [("L", "Test w VLAN-ie", self.ask_vlan)]
        elif self.kind == "lan" and name == "Switch (LLDP)":
            keys = [("L", "Rozgłoszenia na żywo", self.start_l2)]
        self.detail.show_result(layer, name, r, hint="↑↓ przewijanie   Select: kafelki" if keys else None)
        self.detail.foot.set_keys(keys)
        self.stack.setCurrentWidget(self.detail)

    # --- stały adres (sieć bez DHCP, np. same kamery)
    def ask_static(self, r=None):
        d = (r or {}).get("details") or {}
        last = self.static_last
        pgw = d.get("proposal_gw") if re.match(r"\d+\.\d+\.\d+\.\d+$", str(d.get("proposal_gw") or "")) else ""
        nets = d.get("heard_nets")
        if isinstance(nets, list) and nets:
            heard = "Znaleziono: " + html.escape(", ".join(nets[:3])) + ". Propozycja – wolny adres w najliczniejszej sieci.<br>"
        elif nets:
            heard = html.escape(str(nets)) + ".<br>"
        else:
            heard = ""
        now = (f"Teraz: stały adres <b>{html.escape(last.get('addr', ''))}</b>. Puste pole adresu = wróć do DHCP.<br>"
               if self.static_on else "")
        self.form_page.ask(
            "Stały adres", now + heard + "Adres zostaje do odłączenia kabla. Przed ustawieniem tester sprawdza, czy nikt go nie używa.",
            [("Adres/maska (np. 192.168.1.250/24):", last.get("addr") or d.get("proposal") or "", 18),
             ("Brama (puste = bez bramy):", last.get("gateway") or pgw or "", 15),
             ("DNS (puste = brama):", last.get("dns") or "", 15)],
            "Ustaw", self.set_static, self.go_results)
        self.stack.setCurrentWidget(self.form_page)
        self.form_page.focus()

    def set_static(self, addr, gw, dns):
        import ipaddress
        if not addr:
            if not self.static_on:
                self.go_results()
                return
            self.run_addr("--clear", "Wracam do DHCP…", {})
            return
        try:
            iface = ipaddress.IPv4Interface(addr if "/" in addr else addr + "/24")
            net = iface.network
            if not 8 <= net.prefixlen <= 30 or iface.ip in (net.network_address, net.broadcast_address):
                raise ValueError(f"{iface.ip} nie może być adresem urządzenia w sieci {net}")
            g = ipaddress.IPv4Address(gw) if gw else None
            if g and (g not in net or g == iface.ip):
                raise ValueError(f"brama {g} nie leży w sieci {net}")
            dl = [str(ipaddress.IPv4Address(x)) for x in dns.replace(",", " ").split()] or ([str(g)] if g else [])
        except ValueError as e:
            self.show_overlay(f"Zły adres\n{e}", 4000, danger=True)
            return
        req = {"ip": str(iface.ip), "prefix": net.prefixlen, "gateway": str(g) if g else None, "dns": dl}
        path = f"/run/user/{os.getuid()}/lantester-adres.json"
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                json.dump(req, f)
        except OSError as e:
            self.show_overlay(f"Nie mogę zapisać prośby\n{e}", 4000, danger=True)
            return
        self.run_addr("--apply", f"Sprawdzam, czy {iface.ip} jest wolny,\ni ustawiam adres…",
                      {"addr": str(iface), "gateway": gw, "dns": dns})

    def run_addr(self, arg, text, last):
        self.show_overlay(text, 0)
        p = QProcess(self)

        def done(code, _st):
            out = bytes(p.readAllStandardOutput()).decode(errors="replace").strip().splitlines()
            err = bytes(p.readAllStandardError()).decode(errors="replace").strip()
            try:
                res = json.loads(out[-1])
            except (IndexError, json.JSONDecodeError):
                res = {"ok": False, "msg": "brak uprawnień – uruchom ponownie install.sh" if "sudo" in err.lower() else (err[-200:] or f"kod {code}")}
            if not res.get("ok"):
                self.show_overlay("Nie ustawiono adresu\n" + str(res.get("msg", "")), 7000, danger=True)
                return
            if arg == "--apply":
                self.static_on, self.static_last = True, last
                log_event("stały adres: ustawiony")       # bez adresu – dziennik jest jawny
                self.show_overlay(f"Ustawiono {last['addr']}\npowtarzam test LAN…", 2500)
            else:
                self.static_on = False
                log_event("stały adres: powrót do DHCP")
                self.show_overlay("Wrócono do DHCP\npowtarzam test LAN…", 2500)
            QTimer.singleShot(3000, lambda: self.start_test("lan"))
        p.finished.connect(done)
        p.start("sudo", ["-n", "/usr/bin/python3", ADDR, arg])

    # --- autotest
    def start_lan(self):
        self.start_test("lan")

    def start_test(self, kind, show=True):
        if self._running():
            self.go_results()
            return
        if kind == "wifi" and not self.radio:     # „Powtórz” po bezczynności: najpierw radio i połączenie
            self.when_wifi_ready(True, lambda: self.start_test("wifi"))
            return
        if kind == "wifi":
            if not self.dark_pending:
                self.dark_notice("Test Wi-Fi", "ok. pół minuty", self.begin_wifi_test,
                                 self.end_wifi_session)
            return
        self.run_test(kind, show)

    def begin_wifi_test(self):
        self.overlay.hide()
        self.screen_off(DARK_WIFI_S)
        self.run_test("wifi")

    def end_wifi_session(self):
        """Po teście (albo rezygnacji) wraca Wi-Fi sprzed łączenia z wybraną siecią."""
        if self.wifi_session:
            sess, self.wifi_session = self.wifi_session, None
            self.restore_wifi(sess)

    def run_test(self, kind, show=True):
        """show=False: test idzie w tle, a wynik widać na kafelku LAN ekranu głównego."""
        self.kind = kind
        if kind == "lan":
            self.lan_due, self.lan_saved, self.lan_note = False, None, ""
        self.cut_after = False
        self.targets = [t for t in cele.load() if t["on"]] if kind == "lan" else []
        self.targets_locked = kind == "lan" and sejf.locked()
        self.results_page.bar.title.setText("LAN" if kind == "lan" else "Wi-Fi")
        self.results_page.blink_btn.setVisible(kind == "lan")
        self.results_page.record_btn.setVisible(kind == "lan")
        self.results_page.sockets_btn.setVisible(kind == "lan")
        self.results_page.blink_btn.setEnabled(False)
        self.plan, self.results, self.buf, self.done_s = [], {}, "", None
        self.results_page.set_rows([], {})
        self.results_page.save_btn.setEnabled(False)
        self.results_page.again_btn.setEnabled(False)
        if show:
            self.go_results()
        self.proc = QProcess(self)
        self.proc.setProcessChannelMode(QProcess.ProcessChannelMode.SeparateChannels)
        self.proc.readyReadStandardOutput.connect(self.on_output)
        self.proc.finished.connect(self.on_finished)
        self.t0 = time.monotonic()
        self.ticker.start(500)
        self.update_state()
        self.proc.start("sudo", ["-n", "/usr/bin/python3", *ENGINE_CMD[kind]])

    def on_output(self):
        self.buf += bytes(self.proc.readAllStandardOutput()).decode(errors="replace")
        while "\n" in self.buf:
            line, self.buf = self.buf.split("\n", 1)
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            if msg.get("type") == "plan":
                self.plan = [(t["layer"], t["name"]) for t in msg["tests"]]
            elif msg.get("type") == "result":
                self.results[msg["idx"]] = msg
                if self.kind == "lan" and msg["idx"] in (3, 5):
                    self.apply_mndp()
                if self.kind == "wifi" and msg["idx"] in (8, 9, 10) and msg.get("status") != "POMINIĘTO":
                    msg["details"] = {**(msg.get("details") or {}), "screen": "wyłączony" if self.dark
                                      else "włączony – zakłóca radio, straty mogą być zawyżone"}
            elif msg.get("type") == "probe":       # silnik na chwilę zrywa link, szukając winy kabla
                self.probing = msg["active"]
                if self.probing and self.stack.currentWidget() is self.home:
                    pass                           # pokazuje to kafelek LAN
                elif self.probing:
                    self.show_overlay("Link wolniejszy niż 1 Gb/s\nsprawdzam, czy to kabel, czy port…", 0)
                else:
                    self.overlay.hide()
                    self._write_baseline("od podłączenia kabla")
            elif msg.get("type") == "done":
                self.done_s = msg.get("duration_s")
            self.results_page.set_rows(self.plan, self.results)
        self.update_state()
        if self.kind == "wifi" and all(i in self.results for i in WIFI_L34):
            self.screen_on()                       # pomiary czułe na zakłócenia już są

    def on_finished(self, code, _status):
        if self.kind == "lan" and self.pin_open and self.link_up and sejf.locked() and not self.aborted:
            # spis i wybrane urządzenia są w sejfie – czekamy na PIN; po wypięciu kabla już nie, a nowy test (przełożony kabel)
            # nie może dostać zakończenia starego (2026-12-19, inspekcja)
            proc = self.proc
            QTimer.singleShot(500, lambda: self.proc is proc and self.on_finished(code, _status))
            return
        if self.kind == "lan" and self.targets_locked and not sejf.locked():
            self.targets = [t for t in cele.load() if t["on"]]                 # PIN podany w trakcie testu
        self.targets_locked = False
        link = self.results.get(0, {}).get("status") != "BŁĄD"
        hosts = self.lan_hosts() if self.kind == "lan" else None
        use_spis = hosts is not None and not sejf.locked()          # spis jest w sejfie
        if not (self.kind == "lan" and (self.targets or hosts) and ARP_IDX in self.results and link and not self.aborted):
            self.finish_test(code)
            return
        # wybrane urządzenia dopiero teraz: skan ARP i sonda DHCP z silnika gubią pingi
        self.targets_busy, engine_s = True, self.done_s or 0
        self.done_s = None
        targets = self.targets
        sw = next(((r.get("details") or {}).get("chassis_mac") for r in self.results.values()
                   if r.get("name") == "Switch (LLDP)"), None)

        addr = next(((r.get("details") or {}) for r in self.results.values() if r.get("name") == "Adres IP"), {})
        swd = next(((r.get("details") or {}) for r in self.results.values() if r.get("name") == "Switch (LLDP)"), {})
        try:                                        # teraz, póki jest kabel: po wypięciu adres i brama znikają
            net = cele.network(IFNAME) if use_spis else None
        except (OSError, ValueError):
            net = None

        def job():
            names, models, devs, hints = {}, {}, [], {}
            if hosts:
                try:
                    names = nazwy.find(hosts, IFNAME, addr.get("ip"), addr.get("prefix"), addr.get("dns"), addr.get("gateway"), models, devs,
                                       hints)
                except (OSError, ValueError) as e:
                    log_event(f"nazwy urządzeń: {type(e).__name__}")
            sn = swd.get("system_name")                 # najbliższy switch zna się z LLDP (UniFi nie odpowiada na pytania)
            if sn and sn != "?":
                for h in hosts or []:
                    if h["ip"] not in names and (h.get("mac") == (sw or "").lower() or h["ip"] in str(swd.get("mgmt_ip") or "").split(", ")):
                        names[h["ip"]] = sn[:32]
            named = [{**h, "name": names.get(h["ip"], ""), **({"model": models[h["ip"]]} if h["ip"] in models else {})}
                     for h in hosts or []]
            # rodzaj urządzenia (2026-12-20): z tego, co już wiadomo – bez dodatkowych pytań do sieci
            proto = {d["ip"]: d["proto"] for d in devs}
            swk = {x for x in [sw, *str(swd.get("mgmt_ip") or "").split(", ")] if x}
            ports = {ip: [o["port"] for o in u.get("open") or []] for ip, u in (self.extra.get("uslugi") or {}).items()}
            kinds = {h["ip"]: rodzaj.classify(h, hints.get(h["ip"], []), addr.get("gateway"), swk, ports.get(h["ip"], ()),
                                              proto.get(h["ip"])) for h in named}
            res = cele.check(targets, hosts=hosts) if targets else None
            ch = None
            if use_spis:
                try:
                    ch = spis.update(named, net, sw)
                except (OSError, ValueError, KeyError, TypeError) as e:
                    log_event(f"spis urządzeń: {type(e).__name__}")
            return res, ch, names, models, devs, kinds

        def done(out):
            self.targets_busy = False
            cut, self.cut_after = self.cut_after, False
            if isinstance(out, Exception):
                log_event(f"wybrane urządzenia: {type(out).__name__}")
                out = ({"targets": [{"name": t["name"], "addr": t["addr"], "status": "BŁĄD", "text": f"błąd: {out}"} for t in targets],
                        "duration_s": 0} if targets else None, None, {}, {}, [], {})
            res, ch, names, models, devs, kinds = out
            if devs and not cut:
                self.add_vendor_devs(devs)
            if cut and res:                # bez kabla wybrane urządzenia „nie odpowiadają” – taki wynik byłby fałszywy
                res, self.lan_note = None, "bez wybranych urządzeń"
            for h in ((self.results.get(ARP_IDX) or {}).get("details") or {}).get("hosts") or []:
                if names.get(h["ip"]):
                    h["name"] = names[h["ip"]]
                if models.get(h["ip"]):                  # model z UPnP / ONVIF
                    h["model"] = models[h["ip"]]
                if kinds.get(h["ip"]):
                    h["kind"] = kinds[h["ip"]]
            if kinds and not cut and ARP_IDX in self.results:
                self.results[ARP_IDX] = kinds_tile(self.results[ARP_IDX])
            self.done_s = round(engine_s + (res["duration_s"] if res else 0), 2)
            if not self.aborted:
                if res:
                    self.results[ARP_IDX] = cele.merge(self.results[ARP_IDX], res)
                if ch:
                    self.results[ARP_IDX] = spis.merge(self.results[ARP_IDX], ch)
                self.results_page.set_rows(self.plan, self.results)
            self.finish_test(code)
            if self.stack.currentWidget() is self.neighbors_page:
                self.neighbors_page.reload(self.neighbors_page.key())
        self.run_bg(job, done)

    def lan_hosts(self):
        """Lista ze skanu ARP ostatniego testu LAN."""
        res = self.results if self.kind == "lan" else (self.lan_saved or {}).get("results") or {}
        return ((res.get(ARP_IDX) or {}).get("details") or {}).get("hosts")

    def finish_test(self, code):
        self.ticker.stop()
        self.probing = False
        self.screen_on()
        err = bytes(self.proc.readAllStandardError()).decode(errors="replace").strip()
        self.results_page.again_btn.setEnabled(True)
        self.results_page.blink_btn.setEnabled(True)
        self.results_page.save_btn.setEnabled(bool(self.results))
        if self.kind == "wifi":
            self.end_wifi_session()
        if self.aborted:
            self.aborted = False
            self.results_page.state.setText("przerwany – kabel odłączony")
            self.update_home()
            return
        if code != 0 and not self.results:
            hint = ("Brak uprawnień do uruchomienia testów.\nUruchom ponownie install.sh."
                    if "password" in err.lower() or "sudo" in err.lower() else err[-300:])
            self.results_page.state.setText("Autotest nie wystartował")
            self.lan_note = "test nie ruszył" if self.kind == "lan" else self.lan_note
            self.msg.bar.title.setText(("LAN" if self.kind == "lan" else "Wi-Fi") + " · błąd")
            self.msg.text.setText(hint or f"Silnik testów zakończył się kodem {code}.")
            self.stack.setCurrentWidget(self.msg)
            return
        if self.kind == "lan":
            self.lan_saved = {"plan": self.plan, "results": self.results, "done_s": self.done_s,
                              "time": time.strftime("%Y-%m-%d %H:%M:%S"), "clock_ok": os.path.exists(CLOCK_OK),
                              "extra": self.extra}
            a = next(((r.get("details") or {}) for r in self.results.values() if r.get("name") == "Adres IP"), {})
            if a.get("ip") and a.get("prefix"):
                self.main_net = {"ips": [h["ip"] for h in self.lan_hosts() or []], "time": time.strftime("%H:%M"),
                                 "sub": str(ipaddress.ip_network(f"{a['ip']}/{a['prefix']}", strict=False))}
            net_ok = next((r["status"] for r in self.results.values() if r.get("name") == "Internet"), None) in ("OK", "UWAGA")
            if net_ok:
                QTimer.singleShot(1000, self.auto_updates)
        self.update_state()

    def update_state(self):
        if self.kind == "lan":
            self.update_home()
        counts = {s: sum(r["status"] == s for r in self.results.values())
                  for s in ("OK", "UWAGA", "BŁĄD")}
        tail = f" · {counts['OK']} OK"          # krótko – obok jest CPU/RAM/temp.
        if counts["UWAGA"]:
            tail += f" · {counts['UWAGA']} uw."
        if counts["BŁĄD"]:
            tail += f" · {counts['BŁĄD']} bł."
        if self.done_s is None:
            t = time.monotonic() - self.t0
            n = len(self.plan) or 12
            head = f"{len(self.results)}/{n} · {t:.0f} s"
        else:
            head = f"{self.done_s:.1f} s".replace(".", ",")
        if self.kind == "wifi" and getattr(self, "last_connect_s", None):
            tail += f" · połącz. {self.last_connect_s:.1f} s".replace(".", ",")
        self.results_page.state.setText(head + tail)

    def _write_json(self, prefix, data):
        os.makedirs(REPORT_DIR, exist_ok=True)
        path = os.path.join(REPORT_DIR, time.strftime(f"{prefix}_%Y%m%d_%H%M%S.json"))
        with open(path, "w") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        return path.replace(os.path.expanduser("~"), "~")

    def save_report(self):
        if not self.results:
            return
        if self.kind == "lan":
            self.save_socket()
            return
        if not self.need_pin(self.save_report):
            return
        data = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "kind": self.kind,
                "duration_s": self.done_s,
                "results": [self.results.get(i) for i in range(len(self.plan))]}
        self.results_page.state.setText("Zapisano: " + self._write_json(self.kind, data))

    # ================================================================ długi ping
    def vendor_dev(self, ip, mac=None):
        """Urządzenie rozpoznane protokołem producenta (po adresie, a przy innej adresacji też po MAC-u)."""
        for v in self.extra.get("producenci") or []:
            if v["ip"] == ip and (not mac or not v["mac"] or v["mac"] == mac):
                return v
        return None

    def add_vendor_devs(self, devs):
        import ipaddress
        a = next(((r.get("details") or {}) for r in self.results.values() if r.get("name") == "Adres IP"), {}) if self.kind == "lan" else {}
        try:
            own = ipaddress.IPv4Network(f"{a['ip']}/{a['prefix']}", strict=False)
        except (KeyError, ValueError, TypeError):
            own = None
        cur = {(v["proto"], v["mac"] or v["ip"]): v for v in self.extra.get("producenci") or []}
        for v in devs:
            v = dict(v, own=bool(own and ipaddress.IPv4Address(v["ip"]) in own))
            cur[(v["proto"], v["mac"] or v["ip"])] = v
        self.attach("producenci", list(cur.values()))
        log_event(f"protokoły producentów: {len(devs)} urz.")          # bez adresów i modeli – dziennik jest jawny

    def scan_services(self, ip, name, alias=False):
        if not alias and not self._can_measure():
            return
        if not self.link_up:
            if alias:
                self.clear_alias()
            self.show_overlay("Brak kabla\npodłącz kabel, żeby sprawdzać", 3000)
            return
        self.show_overlay(f"Sprawdzam usługi {ip}…\nok. 5 s", 0)

        def done(r):
            self.overlay.hide()
            if alias:
                self.clear_alias()                 # drugi adres był tylko na czas sprawdzania
            if not isinstance(r, Exception):
                vd = self.vendor_dev(ip)
                if vd:
                    r["vendor"] = producenci.describe(vd)
                    r["warnings"] = vd["warnings"] + [w for w in r["warnings"] if w not in vd["warnings"]]
                    r["status"] = "UWAGA" if r["warnings"] else r["status"]
            if isinstance(r, Exception):
                self.show_overlay(f"Nie udało się sprawdzić usług\n{type(r).__name__}", 3000, danger=True)
                return
            us = dict(self.extra.get("uslugi") or {})
            us[ip] = {**r, "name": name}
            self.attach("uslugi", us)
            log_event(f"usługi urządzenia: {len(r['open'])} otwartych portów, {len(r['warnings'])} uwag")   # bez adresu (jawny)
            self.show_services(r, name)
        self.run_bg(lambda: uslugi.scan(ip), done)

    def show_services(self, r, name):
        det = {}
        if r["warnings"]:
            det["Uwagi"] = "\n".join("• " + w for w in r["warnings"])
        for k, v in (r.get("vendor") or {}).items():
            det[k] = v
        if r["notes"]:
            det["Do sprawdzenia"] = "\n".join("• " + w for w in r["notes"])
        for x in r["open"]:
            det[f"{x['port']} · {x['label']}"] = x.get("info") or "otwarty"
        if not r["open"]:
            det["Porty"] = f"żaden z {r['checked']} sprawdzanych nie jest otwarty"
        if r.get("clock"):
            det["Zegar urządzenia"] = r["clock"]
        if r.get("snmp"):
            det["SNMP (hasło public)"] = "\n".join(f"{k}: {v}" for k, v in r["snmp"].items())
        if r.get("bacnet"):
            det["BACnet"] = "\n".join(f"{k}: {v}" for k, v in r["bacnet"].items())
        n, w = len(r["open"]), len(r["warnings"])
        summ = f"{n} {'usługa' if n == 1 else 'usługi' if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else 'usług'}" \
               + (f" · {w} {'uwaga' if w == 1 else 'uwagi' if w in (2, 3, 4) else 'uwag'}" if w else "")
        disp = {"status": r["status"], "summary": summ, "details": det, "duration_s": r["duration_s"]}
        self.detail.show_result("L4", f"Usługi · {name}", disp, back=self.neighbors_page.back_here,
                                hint="↑↓ przewijanie   Select: lista", header=f"{r['ip']} · {summ} · {fmt_dur(r['duration_s'])}")
        x = next((x for x in self.neighbors_page.entries() if x.get("addr") == r["ip"]), None)
        self.detail.foot.set_keys([("L", "Wszystkie porty", lambda: x and self.full_ports(x)),
                                   ("A", "Sprawdź ponownie", lambda: x and self.neighbors_page.services_for(x))])
        self.stack.setCurrentWidget(self.detail)

    def full_ports(self, x):
        """Wszystkie porty TCP jednego urządzenia i typowe UDP (2026-12-20), ok. 15–60 s, z postępem."""
        addr, name = x.get("addr") or "", x.get("name") or x.get("addr") or ""
        if x.get("other"):
            self.with_alias(x, lambda: self._full_ports(addr, name, True))
        elif self._can_measure():
            self._full_ports(addr, name, False)

    def _full_ports(self, ip, name, alias):
        if not self.link_up:
            if alias:
                self.clear_alias()
            self.show_overlay("Brak kabla", 2000)
            return
        st = {"pct": 0, "n": 0}
        tick = QTimer(self)
        tick.timeout.connect(lambda: self.show_overlay(f"Wszystkie porty {ip}…\n{st['pct']}% · otwarte: {st['n']}", 0))
        tick.start(500)
        self.show_overlay(f"Wszystkie porty {ip}…\nok. 15–60 s", 0)

        def prog(pct, n):
            st["pct"], st["n"] = pct, n

        def done(r):
            tick.stop()
            self.overlay.hide()
            if alias:
                self.clear_alias()
            if isinstance(r, Exception):
                self.show_overlay(f"Nie udało się sprawdzić\n{type(r).__name__}", 3000, danger=True)
                return
            us = dict(self.extra.get("uslugi") or {})
            us[ip] = {**(us.get(ip) or {"ip": ip, "name": name, "open": [], "warnings": [], "notes": []}), "all_ports": r}
            self.attach("uslugi", us)
            log_event(f"wszystkie porty: {len(r['open'])} TCP, {len(r['udp'])} UDP, {r['duration_s']} s")
            det = {f"{o['port']} · {o['label']}": o.get("info") or "otwarty" for o in r["open"]}
            for o in r["udp"]:
                det[f"{o['port']}/udp · {o['label']}"] = "odpowiada"
            if not det:
                det["Porty"] = "żaden port TCP nie jest otwarty"
            det["Jak sprawdzone"] = ("wszystkie porty TCP 1–65535 (samo połączenie) i typowe UDP: DNS, NTP, SNMP, UPnP, BACnet. "
                                     "Opis „wg numeru portu” to tylko zwykłe przeznaczenie tego numeru.")
            n = len(r["open"])
            summ = f"otwarte TCP: {n}" + (f", UDP: {len(r['udp'])}" if r["udp"] else "")
            self.detail.show_result("L4", f"Porty · {name}", {"status": "OK", "summary": summ, "details": det, "duration_s": r["duration_s"]},
                                    back=self.neighbors_page.back_here, hint="↑↓ przewijanie   Select: lista",
                                    header=f"{ip} · {summ} · {fmt_dur(r['duration_s'])}")
            self.detail.foot.set_keys([])
            self.stack.setCurrentWidget(self.detail)
        self.run_bg(lambda: uslugi.full_scan(ip, prog), done)

    def check_egress(self):
        """Porty wychodzące do internetu (zapora klienta) – ze szczegółów „DNS i porty”."""
        if not self._can_measure():
            return
        idx = self.last_idx
        self.show_overlay("Sprawdzam porty wychodzące…\nok. 5 s", 0)

        def done(r):
            self.overlay.hide()
            if isinstance(r, Exception):
                self.show_overlay(f"Nie udało się sprawdzić\n{type(r).__name__}", 3000, danger=True)
                return
            self.attach("porty_wychodzace", r)
            log_event(f"porty wychodzące: zablokowane {r['blocked'] or 'żaden'}")
            det = {}
            if r["error"]:
                det["Uwaga"] = r["error"]
            if r["blocked"]:
                det["Zablokowane"] = ", ".join(map(str, r["blocked"])) + \
                    ("\n(25 – poczta serwer do serwera – operatorzy często blokują; to zwykle normalne)" if 25 in r["blocked"] else "")
            if r["unknown"]:
                det["Niesprawdzone"] = ", ".join(map(str, r["unknown"])) + "\n(serwer testowy portquiz.net nie odpowiada)"
            for x in r["rows"]:
                det[f"{x['port']}{'/udp' if x.get('udp') else ''} · {x['label']}"] = (
                    "niesprawdzony" if x.get("unknown") else "ZABLOKOWANY" if x["ms"] is None else f"przechodzi · {num(x['ms'], 0)} ms")
            nb = len(r["blocked"])
            summ = "wszystkie przechodzą" if not nb else f"zablokowane: {nb}"
            disp = {"status": r["status"], "summary": summ, "details": det, "duration_s": r["duration_s"]}
            self.detail.show_result("L4", "Porty wychodzące", disp, back=lambda: self.open_detail(idx),
                                    hint="↑↓ przewijanie   Select: wstecz", header=f"{summ} · {fmt_dur(r['duration_s'])}")
            self.detail.foot.set_keys([("A", "Sprawdź ponownie", self.check_egress)])
            self.stack.setCurrentWidget(self.detail)
        self.run_bg(uslugi.egress, done)

    def check_dns(self):
        """Porównanie serwerów DNS (2026-12-20): DNS z sieci klienta i trzy publiczne – znane i nowe nazwy."""
        if not self._can_measure():
            return
        idx = self.last_idx
        addr = next(((r.get("details") or {}) for r in self.results.values() if r.get("name") == "Adres IP"), {})
        dns = [x for x in (addr.get("dns") or []) if re.match(r"\d+\.\d+\.\d+\.\d+$", str(x))]
        self.show_overlay("Porównuję serwery DNS…\nok. 3 s" + ("" if dns else "\n(sieć nie podała DNS – tylko publiczne)"), 0)

        def done(r):
            self.overlay.hide()
            if isinstance(r, Exception):
                self.show_overlay(f"Nie udało się sprawdzić\n{type(r).__name__}", 3000, danger=True)
                return
            self.attach("dns_porownanie", r)
            det = {}
            if r["warnings"]:
                det["Uwagi"] = "\n".join("• " + w for w in r["warnings"])

            def ms(v):
                return "brak odpowiedzi" if v is None else f"{num(v, 0 if v >= 10 else 1)} ms"
            for x in r["rows"]:
                det[f"{x['server']} · {x['name']}"] = (f"znane nazwy {ms(x['warm'])} · nowe {ms(x['cold'])}"
                                                      + (f" · zgubione {x['lost']} z {x['asked']}" if x["lost"] else ""))
            det["Co to znaczy"] = ("„Znane” – nazwy, które serwer zwykle ma w pamięci (google.com, wp.pl…); „nowe” – serwer musi zapytać dalej, "
                                   "tak jak przy pierwszym otwarciu strony. Wolny DNS = strony długo się otwierają, choć internet jest szybki.")
            summ = "DNS w porządku" if not r["warnings"] else f"uwagi: {len(r['warnings'])}"
            disp = {"status": r["status"], "summary": summ, "details": det, "duration_s": r["duration_s"]}
            self.detail.show_result("L4", "Porównanie DNS", disp, back=lambda: self.open_detail(idx),
                                    hint="↑↓ przewijanie   Select: wstecz", header=f"{summ} · {fmt_dur(r['duration_s'])}")
            self.detail.foot.set_keys([("A", "Sprawdź ponownie", self.check_dns)])
            self.stack.setCurrentWidget(self.detail)
        self.run_bg(lambda: uslugi.dns_compare([(x, "z sieci") for x in dns]), done)

    def check_time(self, back=None):
        """Zgodność czasu (2026-12-24): serwer czasu z DHCP, brama i DNS z tej podsieci na tle serwerów internetowych."""
        if not self._can_measure():
            return
        if not self.link_up:
            self.show_overlay("Brak kabla", 2000)
            return
        if back is None:
            idx = self.last_idx
            self.tests_row = self.tests_page.current()
            back = (lambda: self.open_detail(idx)) if self.stack.currentWidget() is self.detail else self.back_to_tests
        a = next(((r.get("details") or {}) for r in self.results.values() if r.get("name") == "Adres IP"), {})
        srv = {x: ("z DHCP", True) for x in a.get("ntp") or []}
        for x in nazwy.local_servers(a.get("dns"), a.get("gateway"), a.get("ip"), a.get("prefix")) if a.get("ip") else []:
            srv.setdefault(x, ("brama" if x == a.get("gateway") else "serwer DNS", False))
        self.show_overlay("Sprawdzam czas…\nok. 5 s", 0)

        def done(r):
            self.overlay.hide()
            if isinstance(r, Exception):
                self.show_overlay(f"Nie udało się sprawdzić\n{type(r).__name__}", 3000, danger=True)
                return
            self.attach("czas", r)
            log_event(f"zgodność czasu: uwagi {len(r['warnings'])}")          # bez adresów – dziennik jest jawny
            det = {}
            if r["warnings"]:
                det["Uwagi"] = "\n".join("• " + w for w in r["warnings"])
            if r["notes"]:
                det["Dobrze wiedzieć"] = "\n".join("• " + w for w in r["notes"])
            loc = [x for x in r["rows"] if x["local"]]
            for x in loc:
                det[f"{x['server']} · {x['name']}"] = x["text"]
            if not loc:
                det["W tej sieci"] = "brak serwera czasu (DHCP go nie podaje, brama nie odpowiada) – to normalne w małych sieciach"
            for x in r["rows"]:
                if not x["local"]:
                    det[x["name"]] = x["text"]
            if r["base"]:
                det["Porównane z"] = r["base"]
            if r["tester_s"] is not None:
                t = r["tester_s"]
                det["Zegar testera"] = "zgodny" if abs(t) < 0.5 else f"{'spieszy się' if t > 0 else 'spóźnia się'} o {czas.fmt_off(t)}"
            det["Zegar kamery"] = "Sąsiedzi, wybierz urządzenie, A: wiersz „Zegar urządzenia” (jeśli jego strona WWW podaje czas)"
            summ = "czas w porządku" if not r["warnings"] else f"uwagi: {len(r['warnings'])}"
            self.detail.show_result("L4", "Zgodność czasu", {"status": r["status"], "summary": summ, "details": det, "duration_s": r["duration_s"]},
                                    back=back, hint="↑↓ przewijanie   Select: wstecz", header=f"{summ} · {fmt_dur(r['duration_s'])}")
            self.detail.foot.set_keys([("A", "Sprawdź ponownie", lambda: self.check_time(back))])
            self.stack.setCurrentWidget(self.detail)
        self.run_bg(lambda: czas.check([(k, *v) for k, v in srv.items()]), done)

    def back_to_tests(self):
        tp = self.tests_page
        self.stack.setCurrentWidget(tp)
        if tp.rows:
            tp.rows[min(self.tests_row, len(tp.rows) - 1)].setFocus()

    def show_firmware(self):
        """Wiek oprogramowania – zebrane z ostatniego testu i „Usług”, bez pytań do sieci (2026-12-24)."""
        self.tests_row = self.tests_page.current()
        names = {h["ip"]: h.get("name") or "" for h in self.lan_hosts() or []}
        det, n, words = {}, 0, ("oprogramowanie", "RouterOS", "program SSH", "system bez aktualizacji", "serwer WWW", "szyfrowanie")
        res = self.results if self.kind == "lan" else (self.lan_saved or {}).get("results") or {}
        sw = next(((r.get("details") or {}) for r in res.values() if r.get("name") == "Switch (LLDP)"), {})
        if sw.get("firmware_age"):
            det[f"Switch {sw.get('system_name') or ''}"] = sw["firmware_age"]
            n += 1
        dev = {}
        for v in self.extra.get("producenci") or []:
            dev.setdefault(v["ip"], [v.get("model") or v["vendor"], v.get("firmware") or "", []])[2].extend(v["warnings"])
        for ip, u in (self.extra.get("uslugi") or {}).items():
            dev.setdefault(ip, [u.get("name") or "", "", []])[2].extend(u.get("warnings") or [])
        rows = []
        for ip, (model, fw, warns) in dev.items():
            aged = list(dict.fromkeys(w for w in warns if any(k in w for k in words)))
            if aged or fw:
                rows.append((not aged, f"{names.get(ip) or model} · {ip}", "\n".join(["• " + w for w in aged] or [fw])))
                n += bool(aged)
        for _, k, t in sorted(rows):
            det[k] = t
        det["Skąd to wiadomo"] = ("Tylko urządzenia, które same podają wersję: Hikvision, Dahua, XMeye, Ubiquiti, MikroTik, Netgear, switch z LLDP "
                                  "oraz sprawdzone przyciskiem A na liście Sąsiedzi. Brak na liście nie znaczy, że oprogramowanie jest nowe.")
        summ = f"do aktualizacji: {n}" if n else "nic starego nie znaleziono"
        self.detail.show_result("L4", "Oprogramowanie urządzeń", {"status": "UWAGA" if n else "OK", "summary": summ, "details": det}, back=self.back_to_tests,
                                hint="↑↓ przewijanie   Select: wstecz", header=summ)
        self.detail.foot.set_keys([])
        self.stack.setCurrentWidget(self.detail)

    def _can_measure(self):
        if self._running() or self.blink_proc or self.dark_pending or self.shutdown_left is not None:
            self.show_overlay("Poczekaj na koniec testu", 2000)
            return False
        return True

    def open_speed(self, mode=None):
        """Bez trybu (klawisz T) tylko otwiera stronę z wyborem – pomiar zużywa dużo danych. Z trybem (przycisk w szczegółach
        Bramy albo Internetu) od razu mierzy: to już był wybór."""
        if not self._can_measure():
            return
        self.ping_back = self.stack.currentWidget()
        sp = self.speed_page
        if not sp.running():
            sp.fixed = mode
        sp.refresh()
        self.stack.setCurrentWidget(sp)
        sp.setFocus()
        if mode and not sp.running():
            sp.start(mode)

    def open_record(self):
        if not self._can_measure() or not self.need_pin(self.open_record):
            return
        self.ping_back = self.stack.currentWidget()
        self.back_to_record()

    def back_to_record(self):
        self.record_page.refresh()
        self.stack.setCurrentWidget(self.record_page)
        self.record_page.setFocus()

    def open_recordings(self):
        self.recordings_page.reload()
        self.back_to_recordings()

    def back_to_recordings(self):
        self.stack.setCurrentWidget(self.recordings_page)
        if self.recordings_page.rows:
            self.recordings_page.rows[0].setFocus()

    def open_recording(self, r):
        det = {"rec_file": f"~/nagrania/{r['file']} · {fmt_size(r['size'])}"}
        if "packets" in r:
            n = max(1, r["packets"])
            det.update({
                "note": record_comment(r),
                "rec_len": f"{fmt_long(r['seconds'])} · {r['why']}", "rec_own": f"{r['own'] * 100 / n:.0f}% pakietów",
                "rec_bcast": f"{fmt_count(r['broadcast'])} · najwięcej {r['broadcast_peak']} na sekundę", "rec_lost": fmt_count(r["lost"]),
                "rec_kinds": "\n".join(f"{k:<24}{fmt_count(c):>10}  {fmt_size(b):>9}" for k, c, b in r["kinds"]),
                "rec_devs": "\n".join(f"{d['ip']:<16}{d['mac']:<19}{fmt_count(d['packets']):>9}  {d['vendor']}" for d in r["devices"])})
        self.detail.show_result("L2", "Nagranie", {"status": record_status(r), "details": det}, back=self.back_to_recordings,
                                hint="↑↓ przewijanie   ← / Select: lista nagrań", header=r["time"])
        self.stack.setCurrentWidget(self.detail)

    def open_ping(self, dev=None, view="both", solo=None):
        """Nowy pomiar; wraca się tam, skąd był uruchomiony. dev = jedno urządzenie zamiast bramy i internetu;
        view/solo = ping bramy albo internetu ze szczegółów kafelka (mierzone są oba, widać jeden)."""
        if not self._can_measure():
            return
        if not self.link_up:
            self.show_overlay("Brak kabla\npodłącz kabel, żeby mierzyć", 3000)
            return
        cur = self.stack.currentWidget()
        if cur is not self.ping_page:
            self.ping_back = cur
        if self.ping_page.running() and bool(self.ping_page.dev) != bool(dev):
            self.show_overlay("Trwa inny ping\nzakończ go najpierw", 2500)
            return
        self.ping_page.start(dev)
        self.ping_page.set_view(view, solo)
        self.stack.setCurrentWidget(self.ping_page)
        self.ping_page.setFocus()

    def leave_ping(self):
        if self.alias:
            self.clear_alias()
        if self.ping_back is self.neighbors_page:
            self.neighbors_page.back_here()
        elif self.ping_back is self.results_page:
            self.go_results()
        elif self.ping_back is self.detail:              # ping / prędkość ze szczegółów Bramy albo Internetu
            self.stack.setCurrentWidget(self.detail)
        elif self.ping_back is self.tests_page:          # z listy „Wszystkie testy”
            self.stack.setCurrentWidget(self.tests_page)
        else:
            self.go_home()

    def open_outages(self, rows, st):
        """Lista przerw; pomiar w tle trwa dalej."""
        more = [f"(starszych, niepokazanych: {st.outages_n - len(rows)})"] if st.outages_n > len(rows) else []
        self.detail.show_result("L3", "Przerwy", {"status": st.level(), "details": {"outages": "\n".join(rows + more)}},
                                back=lambda: self.stack.setCurrentWidget(self.ping_page),
                                hint="↑↓ przewijanie   ← / Select: wykres",
                                header=f"od {time.strftime('%H:%M', time.localtime(st.start))} · {fmt_long(st.n)} pomiaru · "
                                       f"przerwy razem {fmt_long(st.outage_s)}")
        self.stack.setCurrentWidget(self.detail)

    # ================================================================ gniazda
    def can_save_socket(self):
        return bool(self.lan_saved and self.lan_saved["results"] and not (self._running() and self.kind == "lan"))

    def save_socket(self):
        """Pyta o nazwę gniazda i zapisuje ostatni pełny wynik LAN (kabel może być już wypięty)."""
        if not self.can_save_socket():
            self.show_overlay("Nie ma jeszcze wyniku do zapisania", 2000)
            return
        if not self.need_pin(self.save_socket):
            return
        sv = self.name_for = self.lan_saved
        self.name_back = self.stack.currentWidget()
        s = pomiary.summarize(list(sv["results"].values()))
        info = " · ".join(x for x in (s["switch"], s["port"], s["speed"] and s["speed"] + " Mb/s",
                                      f"{s['ok']} z {s['total']} OK") if x)
        self.name_page.ask(f"Wynik z {sv['time'][11:16]}:<br>{html.escape(info)}<br><br>Nazwa gniazda:",
                           pomiary.suggest(pomiary.load(), sv["time"][:10], sv["time"]),
                           "" if sv["clock_ok"] else "Zegar testera nie ustawił się jeszcze z internetu – "
                                                     "data i godzina mogą być błędne.")
        self.stack.setCurrentWidget(self.name_page)
        self.name_page.edit.setFocus()

    def name_entered(self):
        name, sv = " ".join(self.name_page.edit.text().split()), self.name_for
        if not name:
            self.name_page.note.setText("Wpisz nazwę, np. „salon 1”.")
            return
        try:
            self.write_socket(sv, name)
            self.show_overlay(f"Zapisano: {name}\nW: wyślij na GitHub", 2500)
        except OSError as e:
            self.show_overlay(f"Nie udało się zapisać\n{e.strerror}", 4000)
        self.name_cancel()

    @staticmethod
    def write_socket(sv, name):
        pomiary.save(name, sv["time"], sv["done_s"], [sv["results"][i] for i in sorted(sv["results"])],
                     sv["clock_ok"], sv["extra"])
        sv["name"] = name                          # kolejne pomiary z tego gniazda dopiszą się same

    def attach(self, kind, rep):
        """Dokłada ping albo prędkość do wyniku gniazda; zapisane już gniazdo uzupełnia na dysku."""
        self.extra[kind] = rep
        sv = self.lan_saved
        if sv and sv.get("name") and sv["extra"] is self.extra:
            try:
                self.write_socket(sv, sv["name"])
                self.show_overlay(f"Dopisano do: {sv['name']}", 2000)
            except OSError as e:
                self.show_overlay(f"Nie udało się dopisać\n{e.strerror}", 4000)

    def name_cancel(self):
        if self.name_back in (self.ping_page, self.speed_page):
            self.stack.setCurrentWidget(self.name_back)
            return
        if self.name_back is self.results_page:
            self.go_results()
        else:
            self.go_home()

    def open_sockets(self):
        if not self.need_pin(self.open_sockets):
            return
        self.sockets_page.show_records(pomiary.load())
        self.stack.setCurrentWidget(self.sockets_page)
        if self.sockets_page.rows:
            self.sockets_page.rows[0].setFocus()

    def open_socket(self, r):
        det = {x["name"]: f"{x['status']} · {x['summary']}" for x in r["results"] if x}
        if pomiary.is_walk(r):
            ob, w = self.obchod, r["walk"]
            det = {"Wynik": ob.summary(w["places"]), "Sposób": "po połączeniu z siecią" if w["connected"] else "sama siła sygnału, bez łączenia",
                   **{p["name"]: "\n".join(x for x in (p["status"] + " · " + ob.numbers(p), ob.where(p), p["text"]) if x) for p in ob.ranked(w["places"])}}
        for x in r["results"]:
            for t in (x or {}).get("targets") or []:
                det["– " + t["name"]] = f"{t['status']} · {t['text']}"
        for label, text in (("Prędkość internetu", pomiary.speed_text(r, "internet")),
                            ("Prędkość w sieci", pomiary.speed_text(r, "lan")), ("Długi ping", pomiary.ping_text(r))):
            if text:
                det[label] = text
        if r.get("note"):
            det = {"Uwagi": r["note"], **det}
        outs = ((r.get("extra") or {}).get("ping") or {}).get("outages")
        if outs:
            det["outages"] = "\n".join(f"{o['start'][11:]}  {fmt_long(o['seconds']):<12}{o['cause']}" for o in outs[::-1])
        self.detail.show_result("L0", r["name"], {"status": r["status"], "details": det},
                                back=self.back_to_sockets, hint="↑↓ przewijanie   ← / Select: lista gniazd",
                                header=" · ".join(x for x in (r["time"][:16], r["switch"], r["port"]) if x))
        self.stack.setCurrentWidget(self.detail)

    def back_to_sockets(self):
        self.stack.setCurrentWidget(self.sockets_page)

    # --- sejf (PIN)
    def need_pin(self, then):
        """True = można czytać i zapisywać. Inaczej pyta o PIN, wraca na ten sam ekran i wykonuje „then”."""
        if not sejf.locked():
            return True
        self.ask_pin(then)
        return False

    def ask_pin(self, then=None):
        back = self.stack.currentWidget()
        self.pin_open = True

        def leave(go=None):
            self.pin_open = False
            if back is self.home:
                self.go_home()
            else:
                self.stack.setCurrentWidget(back)
                back.setFocus()
            if go:
                go()

        def ok(pin):
            def done(res):
                if self.form_page.on_ok is ok and self.stack.currentWidget() is self.form_page:
                    leave(then)
                else:
                    self.update_home()
            self.pin_work("Otwieram…", lambda: sejf.unlock(pin), done)
        self.form_page.ask("Podaj PIN", "PIN otwiera zapisane gniazda, nagrania i raporty.<br>"
                           "Bez PIN-u (<b>Select</b>) testy działają, ale wyniku nie da się zapisać.",
                           [("PIN:", "", 64)], "Otwórz", ok, leave, secret=True)
        self.stack.setCurrentWidget(self.form_page)
        self.form_page.focus()

    def pin_work(self, text, fn, ok):
        """Praca sejfu w tle (kilka sekund); po błędzie zostaje ten sam ekran z pustym pierwszym polem."""
        if self.pin_busy:
            return
        self.pin_busy = True
        self.show_overlay(text, 0)

        def done(res):
            self.pin_busy = False
            self.overlay.hide()
            if isinstance(res, Exception):
                log_event("sejf: zły PIN" if isinstance(res, sejf.WrongPin) else f"sejf: {type(res).__name__}")
                self.show_overlay(str(res) or "Błąd", 2500 if isinstance(res, sejf.WrongPin) else 6000, danger=True)
                if self.stack.currentWidget() is self.form_page and self.form_page.secret:
                    self.form_page.rows[0][1].clear()
                    self.form_page.focus()
                return
            ok(res)
        self.run_bg(fn, done)

    def open_pin(self):
        """Klawisz B: ustawienie PIN-u, zmiana albo odblokowanie."""
        if sejf.locked():
            self.ask_pin()
            return
        if self._running() or self.record_page.running() or self.ping_page.running():
            self.show_overlay("Poczekaj na koniec testu", 2000)
            return
        fp, change = self.form_page, sejf.configured()
        base = ("Chroni dane klientów, gdy ktoś znajdzie tester albo wyjmie kartę. Najlepiej 8 znaków lub więcej, litery i cyfry. "
                "<b>Zapomnianego PIN-u nie da się odzyskać.</b>")
        new = 1 if change else 0

        def typed():
            s, text = sejf.strength(fp.rows[new][1].text())
            color = TILE_EDGE["BŁĄD" if s < 86400 else "UWAGA" if s < 365 * 86400 else "OK"]
            fp.info.setText(base + (f"<br>Złamanie na komputerze: <b><span style='color:{color}'>{text}</span></b>" if text else "<br>"))

        def ok(*pins):
            if len(pins[new]) < sejf.MIN_LEN:
                self.show_overlay(f"PIN musi mieć co najmniej {sejf.MIN_LEN} znaki", 2500)
                return
            if pins[new] != pins[new + 1]:
                self.show_overlay("PIN-y się różnią – wpisz jeszcze raz", 2500)
                return

            def done(_):
                log_event("sejf: " + ("zmieniony PIN" if change else "utworzony"))
                self.go_home()
                self.show_overlay("PIN zmieniony" if change else "Gotowe – dane są zaszyfrowane\nPIN będzie potrzebny po każdym włączeniu", 5000)
            self.pin_work("Zmieniam PIN…" if change else "Szyfruję dane…\nnie wyłączaj testera",
                          (lambda: sejf.change(pins[0], pins[1])) if change else (lambda: sejf.create(pins[0])), done)
        fp.ask("Zmiana PIN-u" if change else "Ustaw PIN", base + "<br>",
               [("Dotychczasowy PIN:", "", 64)] * change + [("Nowy PIN:", "", 64), ("Powtórz nowy PIN:", "", 64)],
               "Zapisz", ok, self.go_home, secret=True, on_type=typed)
        self.stack.setCurrentWidget(fp)
        fp.focus()

    # --- wybrane urządzenia
    def open_targets(self):
        if not self.need_pin(self.open_targets):
            return
        tp, cur = self.targets_page, self.stack.currentWidget()
        tp.back_cb = (self.neighbors_page.back_here if cur is self.neighbors_page else
                      self.go_results if cur is self.results_page else self.go_home)
        tp.res = {r["name"]: r for r in ((self.results.get(ARP_IDX) or {}).get("targets") or [])} if self.kind == "lan" else {}
        tp.net = cele.network(IFNAME)
        tp.reload()
        self.stack.setCurrentWidget(tp)
        if tp.rows:
            tp.rows[0].setFocus()

    # --- uwagi i raport PDF
    def ask_note(self):
        sp = self.sockets_page
        if not sp.rows:
            return
        r, i = sp.payloads[sp.current()], sp.current()

        def done(text):
            try:
                pomiary.set_note(r["path"], text)
                self.show_overlay("Zapisano uwagi" if text else "Usunięto uwagi", 1500)
            except (OSError, ValueError) as e:
                self.show_overlay(f"Nie udało się zapisać\n{e}", 4000)
            self.back_to_list(i)
        self.form_page.ask("Uwagi do gniazda", f"<b>{html.escape(r['name'])}</b> · {r['time'][:16]}<br>"
                           "Np. wynik z Fluke: „mapa żył OK, 23 m”. Trafi do raportu PDF.",
                           [("Uwagi:", r.get("note") or "", 120)], "Zapisz", done, lambda: self.back_to_list(i))
        self.stack.setCurrentWidget(self.form_page)
        self.form_page.focus()

    def ask_report(self):
        sp = self.sockets_page
        if not sp.rows:
            return
        i, day, conf = sp.current(), sp.payloads[sp.current()]["time"][:10], raport_pdf.load_conf()
        n = sum(r["time"].startswith(day) for r in sp.payloads)

        def done(client, author):
            self.show_overlay("Tworzę raport…", 0)
            QApplication.processEvents()
            try:
                raport_pdf.save_conf({**conf, "wykonawca": author, "klient": client})
                path, socks, pages = raport_pdf.create(day, client, author)
            except OSError as e:
                self.show_overlay(f"Nie udało się utworzyć raportu\n{e.strerror}", 5000, danger=True)
                return
            self.pdf_rec = {"path": path, "file": os.path.basename(path), "size": os.path.getsize(path)}
            log_event(f"raport PDF: gniazda {socks}, strony {pages}")      # dziennik jest jawny: bez nazwy klienta
            self.back_to_list(i)
            self.show_overlay(f"Raport gotowy · pomiary: {socks} · strony: {pages}\nY: na pendrive   X: wyślij na GitHub", 8000)
        self.form_page.ask("Raport PDF", f"Zapisane pomiary z dnia <b>{raport_pdf.day_text(day)}</b>: {n}. Inny dzień: wybierz gniazdo z tego dnia.",
                           [("Klient / obiekt:", conf.get("klient", ""), 60), ("Wykonawca (tester zapamięta):", conf.get("wykonawca", ""), 60)],
                           "Utwórz raport", done, lambda: self.back_to_list(i))
        self.stack.setCurrentWidget(self.form_page)
        self.form_page.focus()

    def back_to_list(self, i=0):
        sp = self.sockets_page
        sp.show_records(pomiary.load())
        self.back_to_sockets()
        if sp.rows:
            sp.rows[min(i, len(sp.rows) - 1)].setFocus()

    def copy_report(self):
        rec = self.pdf_rec
        if not rec or self.sending:
            self.show_overlay("Najpierw utwórz raport (R)", 2500)
            return
        self.sending = True
        self.show_overlay("Kopiuję na pendrive…\nnie wyjmuj go", 0)

        def done(res):
            self.sending = False
            code, text = (1, f"Błąd: {res}") if isinstance(res, Exception) else res
            log_event("pendrive: " + text.replace("\n", " · "))
            self.show_overlay(text, 4000 if code == 0 else 6000, danger=bool(code))
        self.run_bg(lambda: nagrywanie.copy_to_usb(rec), done)

    def send_from_anywhere(self):
        """W na ekranie głównym i na wynikach: pokazuje listę gniazd i od razu wysyła."""
        if self.need_pin(self.send_from_anywhere):
            self.open_sockets()
            self.send_sockets()

    def send_sockets(self):
        if self.sending:
            return
        if not self.sockets_page.send_btn.isEnabled():
            self.show_overlay("Wszystko jest już wysłane" if self.sockets_page.rows else
                              "Nie ma jeszcze zapisanych gniazd\nS po teście LAN: zapisz", 3000)
            return
        self.sending = True
        self.sockets_page.send_btn.setEnabled(False)
        self.show_overlay("Wysyłam na GitHub…", 0)

        def done(res):
            self.sending = False
            code, text = (1, f"Błąd wysyłki: {res}") if isinstance(res, Exception) else res
            log_event("gniazda: " + text.replace("\n", " · "))
            self.show_overlay(text, 3000 if code == 0 else 6000)
            self.sockets_page.show_records(pomiary.load())
        self.run_bg(pomiary.send, done)

    # ================================================================ Wi-Fi / Bluetooth
    def run_bg(self, fn, cb):
        def work():
            try:
                res = fn()
            except Exception as e:  # noqa: BLE001
                res = e
            self.bg.done.emit(cb, res)
        threading.Thread(target=work, daemon=True).start()

    def run_json(self, args, cb, busy_text):
        """Jednorazowe polecenie silnika (skan) – wynik to jeden obiekt JSON."""
        if self.scan_proc and self.scan_proc.state() != QProcess.ProcessState.NotRunning:
            return
        self.show_overlay(busy_text, 0)
        p = QProcess(self)
        self.scan_proc = p

        def done(code, _st):
            self.overlay.hide()
            out = bytes(p.readAllStandardOutput()).decode(errors="replace").strip().splitlines()
            err = bytes(p.readAllStandardError()).decode(errors="replace").strip()
            try:
                data = json.loads(out[-1]) if out else None
            except json.JSONDecodeError:
                data = None
            if data is None:
                self.msg.bar.title.setText("Błąd")
                self.msg.text.setText(("Brak uprawnień – uruchom ponownie install.sh."
                                       if "sudo" in err.lower() or "password" in err.lower()
                                       else err[-300:]) or f"Kod {code}")
                self.stack.setCurrentWidget(self.msg)
                return
            cb(data)
        p.finished.connect(done)
        p.start("sudo", ["-n", "/usr/bin/python3", RADIO, *args])

    def wifi_state(self):
        """(stan NetworkManagera: 100 = połączone, 40–90 = łączy się, nazwa sieci, adres IP)"""
        try:
            out = subprocess.run(["nmcli", "-t", "-f", "GENERAL.STATE,GENERAL.CONNECTION,IP4.ADDRESS",
                                  "device", "show", WIFI_IF], capture_output=True, text=True,
                                 timeout=3).stdout
        except (OSError, subprocess.SubprocessError):
            return 0, "", ""
        st, con, ip = (re.search(p, out) for p in (r"GENERAL.STATE:(\d+)", r"GENERAL.CONNECTION:(.*)",
                                                   r"IP4.ADDRESS\[1\]:(\S+)"))
        con = con.group(1).strip() if con else ""
        return int(st.group(1)) if st else 0, "" if con == "--" else con, ip.group(1) if ip else ""

    def wifi_status_text(self):
        st, con, ip = self.wifi_state()
        if st == 100:
            return f"Wi-Fi połączone: {con}" + (f" · {ip}" if ip else "")
        if 40 <= st < 100 or (self.radio and time.monotonic() - self.radio_at < 6):
            return "Wi-Fi włączone, łączę się ze znaną siecią" + (f": {con}…" if con else "…")
        return "Wi-Fi: brak połączenia. Wybierz „Skan sieci”, żeby połączyć się z siecią."

    # --- radio Wi-Fi: wyłączone, włączane tylko w trybie Wi-Fi (decyzja Piotra; ok. 8% poboru)
    def set_radio(self, on):
        if self.radio == on:
            return
        self.radio, self.radio_at = on, time.monotonic()
        try:
            r = subprocess.run(["sudo", "-n", "/usr/bin/nmcli", "radio", "wifi", "on" if on else "off"],
                               capture_output=True, text=True, timeout=8)
            if r.returncode:
                log_event(f"Wi-Fi: nie udało się {'włączyć' if on else 'wyłączyć'}: {r.stderr.strip()[-100:]}")
        except (OSError, subprocess.SubprocessError):
            pass

    def set_bt(self, on):
        """Bluetooth wyłączony, gdy nie trwa skan Bluetooth (prośba Piotra 2026-12-19); silnik skanu sam go włącza.
        Stan rfkill system pamięta po restarcie."""
        self.bt_on = on
        try:
            r = subprocess.run(["sudo", "-n", "/usr/sbin/rfkill", "unblock" if on else "block", "bluetooth"],
                               capture_output=True, text=True, timeout=8)
            if r.returncode:
                log_event(f"Bluetooth: nie udało się {'włączyć' if on else 'wyłączyć'}: {r.stderr.strip()[-100:]}")
        except (OSError, subprocess.SubprocessError):
            pass

    def check_radio(self):
        """Co sekundę: po wyjściu z trybu Wi-Fi, gdy nic już z niego nie korzysta, radio gaśnie. Bluetooth gaśnie po skanie."""
        if self.bt_live:
            self.bt_on, self.bt_idle_at = True, time.monotonic()      # skan włączył radio Bluetooth
        elif self.bt_on is not False and time.monotonic() - self.bt_idle_at > BT_OFF_DELAY_S:
            self.set_bt(False)
        idle = time.monotonic() - self.active_at > WIFI_IDLE_OFF_S   # zostawiony na ekranie Wi-Fi (2026-12-20: radio działało do pustej baterii)
        busy = ((self.wifi_mode and not idle) or self.wifi_session or self.wifi_connecting or self.dark_pending
                or (self._running() and self.kind == "wifi")
                or (self.scan_proc and self.scan_proc.state() != QProcess.ProcessState.NotRunning))
        if busy:
            self.wifi_idle_at = time.monotonic()
        elif self.radio is not False and time.monotonic() - self.wifi_idle_at > WIFI_OFF_DELAY_S:
            self.set_radio(False)
        if self.stack.currentWidget() is self.wifi_menu:
            self.wifi_menu.state.setText(self.wifi_status_text())

    def when_wifi_ready(self, need_net, go):
        """Po włączeniu radia: skan czeka, aż karta wstanie, autotest – aż tester połączy się ze znaną siecią."""
        if not self.radio:                         # radio zgasło po bezczynności – włącz je z powrotem
            self.set_radio(True)
        since = time.monotonic() - self.radio_at
        if not self.wifi_mode:                     # użytkownik wyszedł, zanim Wi-Fi wstało
            self.overlay.hide()
            return
        st = self.wifi_state()[0]                  # w trakcie łączenia skan nic nie widzi, więc też czeka
        if st == 100 or since > 25 or (since > (15 if need_net else 6) and not 40 <= st < 100):
            self.overlay.hide()
            go()
            return
        self.show_overlay("Włączam Wi-Fi…\n" + ("czekam na połączenie ze znaną siecią (ok. 12 s)" if need_net else "za chwilę skan (ok. 12 s)"), 0)
        QTimer.singleShot(700, lambda: self.when_wifi_ready(need_net, go))

    def home_wifi_scan(self):
        self.wifi_mode = True
        self.set_radio(True)
        self.start_wifi_scan()

    def home_wifi_test(self):
        self.wifi_mode = True
        self.set_radio(True)
        self.when_wifi_ready(True, lambda: self.start_test("wifi"))

    # --- pomiar kabla (TDR)
    def start_tdr(self):
        if self.tdr_proc or self.blink_proc or self._running() or self.dark_pending or self.shutdown_left is not None:
            return
        if self._carrier():
            self.show_overlay("Kabel ma link\npomiar tylko bez linku: wolny koniec\nalbo przerwany kabel", 3500)
            return
        p = QProcess(self)
        self.tdr_proc, st = p, {"buf": b"", "last": None}
        self.show_overlay("Mierzę kabel…\nok. 5 s", 0)
        self.update_home()

        def on_out():
            st["buf"] += bytes(p.readAllStandardOutput())
            *lines, st["buf"] = st["buf"].split(b"\n")
            for ln in lines:
                try:
                    m = json.loads(ln)
                except json.JSONDecodeError:
                    continue
                st["last"] = m
                if m.get("type") == "tdr_progress":
                    self.show_overlay(f"Mierzę kabel…\n{m['n']} z {m['of']}", 0)

        def done(_code, _st):
            on_out()
            err = bytes(p.readAllStandardError()).decode(errors="replace").strip()
            self.tdr_proc = None
            self.overlay.hide()
            r = dict(st["last"] or {})
            if r.get("type") != "tdr_done":
                r = {"error": "Pomiar kabla nie zadziałał\n" + ("uruchom ponownie install.sh" if not err or "sudo" in err.lower()
                                                                  or "password" in err.lower() else err[-80:])}
            r.pop("raw", None)
            r["time"] = time.strftime("%Y-%m-%d %H:%M:%S")
            self.tdr_last = r
            log_event("pomiar kabla: " + (r.get("text") or r.get("error") or "?"))   # bez nazw i adresów
            self.update_home()
            if r.get("error") and not r.get("pairs"):
                self.show_overlay(r["error"], 5000, danger=True)
                return
            self.tdr_page.show_result(r)
            self.stack.setCurrentWidget(self.tdr_page)
        p.readyReadStandardOutput.connect(on_out)
        p.finished.connect(done)
        p.start("sudo", ["-n", "/usr/bin/python3", ENGINE, "--tdr"])

    # --- sieć bez DHCP: szukanie dalej (etap C)
    # --- wszystkie testy na życzenie (B „Testy”, prośba Piotra 2026-12-20: żeby nie pamiętać, w którym kafelku co jest)
    def tests_items(self, mode):
        """(nazwa, gdzie mieszka, do czego służy, co uruchomić) – po kolei jak kafelki. Gdzie = droga na skróty."""
        def tile(name):
            i = next((n for n, (_, nm) in enumerate(self.plan) if nm == name), None)
            return self.results.get(i) if i is not None else None

        def nb(text, then=None):
            def go():
                self.neighbors_page.net = cele.network(IFNAME) or self.neighbors_page.net
                self.neighbors_page.back_here()
                if then:
                    then()
                else:
                    self.show_overlay(text, 3500)
            return go
        if mode == "lan":
            no_ip = self.no_ipv4()
            t = [("Test w VLAN-ie", "VLAN · L", "DHCP i brama w wybranych VLAN-ach – np. telefony, kamery, goście", self.ask_vlan),
                 ("Rozgłoszenia na żywo", "Switch · L", "wykres burzy rozgłoszeń i pętli, kto najwięcej wysyła", self.start_l2),
                 ("Mruganie portem switcha", "kafelki · X", "dioda portu na switchu mruga – tak znajdziesz gniazdo w szafie", self.start_blink),
                 ("Pomiar długości kabla", "Kabel (TDR)", "tylko bez linku: wolny koniec albo przerwany kabel; ekran główny", self.start_tdr),
                 ("Ustaw adres" if no_ip else "Stały adres", "Adres IP · L", "własny adres testera w sieci bez DHCP albo zamiast DHCP",
                  lambda: self.ask_static(tile("Adres IP")))]
            if no_ip:
                t.append(("Szukaj urządzeń dalej", "Adres IP · R", "pełne szukanie w sieci bez DHCP, nawet ok. 25 min", self.start_discover))
            t += [("Ping urządzenia", "Sąsiedzi · Start", "wybierz urządzenie z listy",
                   nb("Wybierz urządzenie strzałkami\ni naciśnij Start")),
                  ("Usługi urządzenia", "Sąsiedzi · A", "otwarte porty, strony, kamery, uwagi o bezpieczeństwie",
                   nb("Wybierz urządzenie strzałkami\ni naciśnij A")),
                  ("Wszystkie porty urządzenia", "Usługi · L", "wszystkie 65 tys. portów TCP i typowe UDP, ok. 15–60 s",
                   nb("Wybierz urządzenie strzałkami,\nnaciśnij A, potem L")),
                  ("Szukaj innych adresacji", "Sąsiedzi · Y", "urządzenia ze stałymi adresami z innej sieci, ok. 22 s", self.start_quick),
                  ("Sprawdź wpisany adres", "Sąsiedzi · R", "ping, port albo strona WWW urządzenia spoza listy",
                   nb("", lambda: self.neighbors_page.type_addr())),
                  ("Lista urządzeń na pendrive", "Sąsiedzi · na dole", "arkusz CSV do Excela: rodzaj, nazwa, historia, usługi",
                   self.export_csv),
                  ("Co zniknęło?", "Sąsiedzi · na dole", "odłącz bezpiecznik albo przełącznik i zobacz, co na nim wisi", self.start_gone),
                  ("Wybrane urządzenia", "Sąsiedzi · X", "urządzenia sprawdzane przy każdym teście w tej sieci", self.open_targets),
                  ("Czuwanie", "Brama · X", "godziny w gnieździe: przerwy, nowe i znikające urządzenia, DHCP, pętle",
                   self.start_watch),
                  ("Ping bramy", "Brama · L", "długi pomiar: przerwy i opóźnienia w sieci lokalnej", lambda: self.open_ping(None, "gw", "gw")),
                  ("Prędkość w sieci lokalnej", "Brama · R", "do komputera z programem iperf3", lambda: self.open_speed("lan")),
                  ("Ping internetu", "Internet · L", "długi pomiar: przerwy i opóźnienia do internetu", lambda: self.open_ping(None, "net", "net")),
                  ("Trasa z jakością przeskoków", "Internet · X", "na którym routerze po drodze giną pakiety – dowód dla operatora",
                   self.start_mtr),
                  ("Prędkość internetu", "Internet · R", "pobieranie, wysyłanie i opóźnienie pod obciążeniem", lambda: self.open_speed("internet")),
                  ("Porty wychodzące", "DNS i porty · L", "czy z tej sieci wyjdzie poczta, VPN, kamery w chmurze", self.check_egress),
                  ("Porównanie DNS", "DNS i porty · R", "czy DNS sieci nie spowalnia otwierania stron", self.check_dns),
                  ("Zgodność czasu", "DNS i porty · X", "czy serwer czasu w sieci działa i nie spóźnia się – kamery, alarmy", self.check_time),
                  ("Oprogramowanie urządzeń", "tylko tutaj", "które urządzenia mają stare oprogramowanie, z tego co podały", self.show_firmware),
                  ("Nagrywanie ruchu", "kafelki · R", "zapis ruchu z kabla do pliku dla Wiresharka", self.open_record),
                  ("Zapisz gniazdo", "kafelki · Y", "wynik pod nazwą gniazda, do raportu PDF", self.save_report),
                  ("Gniazda i raport PDF", "kafelki · L", "zapisane gniazda, uwagi, raport dla klienta", self.open_sockets)]
        elif mode == "wifi":
            t = [("Lista sieci Wi-Fi", "Wi-Fi · skan", "sieci w okolicy: kanały, sygnał, zabezpieczenia", self.start_wifi_scan),
                 ("Test wybranej sieci", "lista sieci · Start", "połączenie i 12 testów jak w LAN", self.start_wifi_scan),
                 ("Izolacja gości", "szczegóły sieci · X", "czy gość z Wi-Fi dostanie się do kamer, komputerów i routera",
                  lambda: self.pick_net("Wybierz sieć gości, Start,\npotem X: Izolacja")),
                 ("Obchód z Wi-Fi", "szczegóły sieci · Y", "zasięg w nazwanych miejscach budynku, najsłabsze do raportu PDF",
                  lambda: self.pick_net("Wybierz sieć, Start,\npotem Y: Obchód")),
                 ("Podszyty punkt", "tylko tutaj", "punkty, które nie pasują do reszty swojej sieci, z ostatniego skanu", self.show_suspects)]
            if self.stack.currentWidget() is self.results_page or self.tests_back is self.results_page:
                t += [("Powtórz test", "kafelki · A", "ten sam test Wi-Fi od nowa", lambda: self.start_test("wifi")),
                      ("Zapisz wynik", "kafelki · Y", "wynik testu Wi-Fi do pliku", self.save_report)]
        else:
            t = [("Skanuj ponownie", "lista · A", "urządzenia Bluetooth w okolicy, do 3 minut", self.start_bt_scan),
                 ("Zapisz listę", "lista · Y", "lista urządzeń do pliku", self.save_list)]
        return t

    def open_tests(self):
        cur = self.stack.currentWidget()
        if cur is self.tests_page:
            return
        mode = self.kind if cur is self.results_page else (self.list_kind if cur is self.list_page else "lan")
        self.tests_back = cur
        tp = self.tests_page
        tp.back_cb = lambda: (self.stack.setCurrentWidget(self.tests_back), self.tests_back.setFocus())
        items = [{"title": n, "right": where, "sub": what, "color": ACCENT, "payload": {"run": run}}
                 for n, where, what, run in self.tests_items(mode)]
        title = {"lan": "LAN", "wifi": "Wi-Fi", "bt": "Bluetooth"}.get(mode, "")
        tp.set_items(f"Testy na życzenie – {title}. Z prawej: gdzie jeszcze je znajdziesz.", items,
                     lambda p: p["run"](), "↑↓ wybór · Start: uruchom · Select: wstecz")
        self.stack.setCurrentWidget(tp)

    def no_ipv4(self):
        r = self.results.get(ADDR_IDX) or {}
        return self.kind == "lan" and r.get("name") == "Adres IP" and not (r.get("details") or {}).get("ip")

    def start_discover(self):
        if self.disc_proc or self.tdr_proc or self.blink_proc or self._running():
            return
        if not self.no_ipv4() or not self._carrier():
            self.show_overlay("Szukanie dalej tylko w sieci bez DHCP\n(kabel wpięty, tester bez adresu)", 3500)
            return
        p = QProcess(self)
        self.disc_proc, st = p, {"buf": b"", "last": None}
        self.disc_page.quick = False
        self.disc_page.show_progress({"range": "IPv6, mDNS, BACnet – kto w ogóle jest", "pct": 0})
        self.stack.setCurrentWidget(self.disc_page)
        log_event("szukanie dalej: start")

        def on_out():
            st["buf"] += bytes(p.readAllStandardOutput())
            *lines, st["buf"] = st["buf"].split(b"\n")
            for ln in lines:
                try:
                    m = json.loads(ln)
                except json.JSONDecodeError:
                    continue
                st["last"] = m
                if m.get("type") == "disc_progress":
                    self.disc_page.show_progress(m)

        def done(_code, _st):
            on_out()
            err = bytes(p.readAllStandardError()).decode(errors="replace").strip()
            self.disc_proc = None
            m = st["last"] or {}
            if m.get("type") != "disc_done":
                log_event("szukanie dalej: błąd")
                self.go_results()
                self.show_overlay("Szukanie nie zadziałało\n" + ("uruchom ponownie install.sh" if not err or "sudo" in err.lower()
                                                                   else err[-80:]), 5000, danger=True)
                return
            log_event("szukanie dalej: " + str(m.get("ended")))          # bez adresów – dziennik jest jawny
            r = {k: v for k, v in m.items() if k not in ("type", "ended")}
            self.results[ADDR_IDX] = r
            self.results_page.set_rows(self.plan, self.results)
            self.update_state()
            self.open_detail(ADDR_IDX)
        p.readyReadStandardOutput.connect(on_out)
        p.finished.connect(done)
        p.start("sudo", ["-n", "/usr/bin/python3", ENGINE, "--discover-full"])

    # --- test w wybranych VLAN-ach (VLAN · L, 2026-12-20)
    def ask_vlan(self):
        if self._running() or self.tdr_proc or self.blink_proc:
            return
        seen = next(((r.get("details") or {}).get("tagged_vlans_seen") or [] for r in self.results.values() if r.get("name") == "VLAN"), [])
        back = self.stack.currentWidget()

        def done(txt):
            ids = sorted({int(x) for x in re.findall(r"\d+", txt) if 1 <= int(x) <= 4094})
            if not ids or len(ids) > 16:
                self.show_overlay("Podaj od 1 do 16 numerów VLAN\n(1–4094, np. 10, 20)", 3000, danger=True)
                return
            self.start_vlan(ids, back)
        self.form_page.ask("Test w VLAN-ie", "Tester na chwilę dołoży kartę z tym numerem VLAN, zapyta o DHCP (bez brania adresu) i sprawdzi, "
                           "czy brama odpowiada. " + (f"Na porcie słychać: {', '.join(map(str, seen))}." if seen else
                                                    "Na porcie nie słychać tagów – port zwykły albo VLAN-y milczą."),
                           [("Numery VLAN:", ", ".join(map(str, seen[:16])), 80)], "Sprawdź", done,
                           lambda: self.stack.setCurrentWidget(back))
        self.stack.setCurrentWidget(self.form_page)
        self.form_page.focus()

    def start_vlan(self, ids, back):
        if not self._carrier():
            self.show_overlay("Brak kabla", 2000)
            return
        path = f"/run/user/{os.getuid()}/lantester-vlan.json"
        try:
            with open(path, "w") as f:
                json.dump({"ids": ids}, f)
        except OSError as e:
            self.show_overlay(f"Nie udało się\n{e.strerror}", 3000, danger=True)
            return
        self.stack.setCurrentWidget(back)
        self.show_overlay(f"Sprawdzam VLAN: {', '.join(map(str, ids))}…\nok. {5 + 2 * ((len(ids) - 1) // 8)} s", 0)
        p, buf, rows = QProcess(self), [b""], []
        t0 = time.monotonic()

        def on_out():
            buf[0] += bytes(p.readAllStandardOutput())
            *lines, buf[0] = buf[0].split(b"\n")
            for ln in lines:
                try:
                    rows.append(json.loads(ln))
                except json.JSONDecodeError:
                    pass

        def done(_code, _st):
            on_out()
            self.overlay.hide()
            err = next((m["text"] for m in rows if m.get("type") == "vlan_error"), None) or \
                bytes(p.readAllStandardError()).decode(errors="replace").strip()[-80:]
            res = [m for m in rows if m.get("type") == "vlan"]
            if not res:
                self.show_overlay("Test VLAN nie zadziałał\n" + ("uruchom ponownie install.sh" if "sudo" in err.lower() else err), 5000, danger=True)
                return
            self.attach("vlany", {"time": time.strftime("%H:%M"), "vlans": res})
            log_event(f"test VLAN: {len(res)} sprawdzonych, z DHCP {sum(1 for m in res if m.get('servers'))}")
            self.show_vlan(res, round(time.monotonic() - t0, 1), back)
        p.readyReadStandardOutput.connect(on_out)
        p.finished.connect(done)
        p.start("sudo", ["-n", "/usr/bin/python3", ENGINE, "--vlan"])

    def show_vlan(self, res, dur, back):
        det, bad = {}, 0
        for m in res:
            srv = m.get("servers") or []
            if m.get("error"):
                txt, bad = f"błąd: {m['error']}", bad + 1
            elif not srv:
                txt, bad = (f"brak DHCP ({m.get('asked', 0)} zapytań bez odpowiedzi) – VLAN nie dochodzi do tego portu "
                            "albo nie ma w nim serwera"), bad + 1
            else:
                parts = []
                for x in srv:
                    g = (x.get("gateway") or "").split(",")[0].strip()
                    alive = (m.get("gateways") or {}).get(g)
                    parts.append(f"DHCP {x['server']} ({x.get('vendor') or x.get('mac')}) · oferuje {x.get('offer')}/{x.get('prefix') or '?'}"
                                 + (f" · brama {g} {'odpowiada' if alive else 'NIE odpowiada'}" if g else " · bez bramy")
                                 + (f" · DNS {', '.join(x['dns'])}" if x.get("dns") else ""))
                    if g and not alive:
                        bad += 1
                if len(srv) > 1:
                    parts.append("UWAGA: kilka serwerów DHCP w tym VLAN-ie")
                    bad += 1
                txt = "\n".join(parts)
            det[f"VLAN {m['id']}"] = txt
        det["Jak sprawdzone"] = ("karta wirtualna z tagiem na czas testu, zapytanie DHCP bez brania adresu, brama sprawdzana pytaniem ARP; "
                                 "tester nie zajmuje adresu i nic nie zmienia w sieci")
        ok = sum(1 for m in res if m.get("servers"))
        summ = f"z DHCP {ok} z {len(res)}"
        self.detail.show_result("L2", "Test w VLAN-ie", {"status": "UWAGA" if bad else "OK", "summary": summ, "details": det, "duration_s": dur},
                                back=lambda: self.stack.setCurrentWidget(back) if back is not self.detail else self.open_detail(self.last_idx),
                                hint="↑↓ przewijanie   Select: wstecz", header=f"{summ} · {fmt_dur(dur)}")
        self.detail.foot.set_keys([("A", "Inne numery", self.ask_vlan)])
        self.stack.setCurrentWidget(self.detail)

    # --- opis urządzenia z listy Sąsiedzi (B, 2026-12-20): historia obecności, własna nazwa i notatka
    def device_info(self, x):
        nb = self.neighbors_page
        mac, addr = x.get("mac") or "", x.get("addr") or ""
        h = next((h for h in self.lan_hosts() or [] if h.get("mac") == mac and h.get("ip") == addr), {})
        hs = nb.hist(mac)
        ch = (self.results.get(ARP_IDX) or {}).get("changes") or {}
        det = {}
        for k, v in (("Własna nazwa", hs.get("label")), ("Notatka", hs.get("note")), ("Nazwa z sieci", h.get("name")),
                     ("Rodzaj", h.get("kind")), ("Model", h.get("model")), ("Adres IP", addr), ("MAC", mac),
                     ("Producent karty", h.get("vendor") or x.get("vendor"))):
            if v:
                det[k] = v
        if spis.random_mac(mac):
            det["Historia"] = "losowy MAC (telefon, laptop) – zmienia się, więc tester go nie zapamiętuje"
        elif hs:
            vt = ch.get("visits_total") or 0
            det["Pierwszy raz"] = spis.date_text(hs.get("first"))
            det["Ostatnio przed tą wizytą"] = spis.date_text(hs.get("prev_last")) if hs.get("prev_last") else "– (pierwsza wizyta z nim)"
            det["Wizyty z nim"] = f"{hs.get('visits', 0)} z {vt}" + (" – stałe urządzenie" if spis.stable(hs, vt - 1) else "")
        else:
            det["Historia"] = ("podaj PIN – historia jest w zapisanych danych" if sejf.locked()
                               else "brak – sieć jeszcze nie spisana" if not ch.get("id") else "brak")
        u = (self.extra.get("uslugi") or {}).get(addr)
        if u:
            det["Usługi"] = ", ".join(str(o["port"]) for o in u.get("open") or []) or "brak otwartych"
            if u.get("warnings"):
                det["Uwagi"] = "\n".join("• " + w for w in u["warnings"])
        title = hs.get("label") or x.get("name") or addr
        self.detail.show_result("L2", title[:28], {"status": "OK", "summary": addr, "details": det}, back=lambda: nb.back_here(),
                                hint="↑↓ przewijanie   Select: lista", header=addr)
        keys = [("A", "Usługi", lambda: nb.services_for(x))]
        if mac and not spis.random_mac(mac) and ch.get("id"):
            keys.insert(0, ("L", "Nazwa i notatka", lambda: self.edit_label(x)))
        self.detail.foot.set_keys(keys)
        self.stack.setCurrentWidget(self.detail)

    def export_csv(self):
        """Lista urządzeń do arkusza (2026-12-20): plik w pamięci (/run/user – nie zostaje na karcie), kopia na pendrive, usunięcie."""
        import csv
        if self.sending:
            return
        hosts = self.lan_hosts() or []
        if not hosts:
            self.show_overlay("Brak listy urządzeń\nnajpierw test LAN", 2500)
            return
        nb = self.neighbors_page
        arp = self.results.get(ARP_IDX) or {}
        ch = arp.get("changes") or {}
        new = {x["mac"] for x in ch.get("new", [])}
        gw = ((self.results.get(ARP_IDX + 1) or {}).get("details") or {}).get("gateway")
        us = self.extra.get("uslugi") or {}
        name = time.strftime("urzadzenia_%Y-%m-%d_%H-%M.csv")
        path = os.path.join(f"/run/user/{os.getuid()}", name)
        try:
            with open(path, "w", newline="", encoding="utf-8-sig") as f:      # BOM: Excel otworzy polskie litery
                wr = csv.writer(f, delimiter=";")
                wr.writerow(["Adres IP", "MAC", "Rodzaj", "Własna nazwa", "Nazwa z sieci", "Model", "Producent karty", "Notatka", "Stan",
                             "Pierwszy raz", "Wizyty", "Otwarte porty", "Uwagi"])
                for h in hosts:
                    if "ten tester" in (h.get("vendor") or ""):
                        continue
                    hs, u = nb.hist(h.get("mac")), us.get(h["ip"]) or {}
                    st = "KONFLIKT" if "KONFLIKT" in (h.get("vendor") or "") else "nowe" if h.get("mac") in new else ""
                    wr.writerow([h["ip"], h.get("mac", ""), "router (brama)" if h["ip"] == gw else h.get("kind") or "", hs.get("label", ""),
                                 h.get("name", ""), h.get("model", ""), h.get("vendor", ""), hs.get("note", ""), st,
                                 spis.date_text(hs["first"]) if hs.get("first") else "", hs.get("visits", ""),
                                 ", ".join(str(o["port"]) for o in u.get("open") or []), "; ".join(u.get("warnings") or [])])
                for x in ch.get("missing", []):
                    hs = nb.hist(x["mac"])
                    wr.writerow([x.get("ip") or "", x["mac"], "", hs.get("label", ""), x.get("name", ""), "", x.get("vendor", ""),
                                 hs.get("note", ""), "brak (stałe)" if x.get("stable") else "brak", spis.date_text(hs.get("first")) if hs.get("first") else "",
                                 hs.get("visits", ""), "", ""])
            rec = {"path": path, "file": name, "size": os.path.getsize(path)}
        except OSError as e:
            self.show_overlay(f"Nie udało się zapisać\n{e.strerror}", 3000, danger=True)
            return
        self.sending = True
        self.show_overlay("Kopiuję listę na pendrive…\nnie wyjmuj go", 0)

        def done(res):
            self.sending = False
            try:
                os.remove(path)
            except OSError:
                pass
            code, text = (1, f"Błąd: {res}") if isinstance(res, Exception) else res
            log_event("pendrive (lista urządzeń): " + text.replace("\n", " · "))
            self.show_overlay(text, 4000 if code == 0 else 6000, danger=bool(code))
        self.run_bg(lambda: nagrywanie.copy_to_usb(rec), done)

    def edit_label(self, x):
        nb, mac = self.neighbors_page, x.get("mac") or ""
        ch = (self.results.get(ARP_IDX) or {}).get("changes") or {}
        hs = nb.hist(mac)

        def done(label, note):
            if sejf.locked() or not spis.set_label(ch.get("id"), mac, label, note):
                self.show_overlay("Nie zapisano\nzapisane dane zamknięte – podaj PIN", 3000, danger=True)
            else:
                d = ch.setdefault("history", {}).setdefault(mac, {})
                for k, v in (("label", label), ("note", note)):
                    if v:
                        d[k] = v
                    else:
                        d.pop(k, None)
                log_event("sąsiedzi: zapisano nazwę urządzenia")       # bez nazwy – dziennik jest jawny
            self.device_info(x)
        self.form_page.ask("Nazwa i notatka", "Zapamiętane w tej sieci – przy następnej wizycie urządzenie będzie się tak nazywać. "
                           "Puste pole = usuń.", [("Własna nazwa:", hs.get("label", ""), 32), ("Notatka:", hs.get("note", ""), 120)],
                           "Zapisz", done, lambda: self.device_info(x))
        self.stack.setCurrentWidget(self.form_page)
        self.form_page.focus()

    # --- trasa z jakością przeskoków (X w szczegółach Internet, 2026-12-20)
    def start_mtr(self):
        if self.mtr_proc or self.tdr_proc or self.blink_proc or self.disc_proc or self._running():
            return
        if not self._carrier():
            self.show_overlay("Brak kabla", 2000)
            return
        if self.stack.currentWidget() is not self.mtr_page:
            self.mtr_back = self.stack.currentWidget()
        p = QProcess(self)
        self.mtr_proc, buf = p, [b""]
        self.mtr_page.reset()
        self.stack.setCurrentWidget(self.mtr_page)

        def on_out():
            buf[0] += bytes(p.readAllStandardOutput())
            *lines, buf[0] = buf[0].split(b"\n")
            for ln in lines:
                try:
                    m = json.loads(ln)
                except json.JSONDecodeError:
                    continue
                if m.get("type") == "mtr":
                    self.mtr_page.add(m)
                elif m.get("type") == "mtr_error":
                    self.mtr_page.state.setText(m.get("text", "błąd"))

        def done(_code, _st):
            on_out()
            self.mtr_proc = None
            self.mtr_page.finish()
            if self.mtr_page.hops:
                st, txt = mtr_verdict(self.mtr_page.hops)
                self.attach("trasa", {"status": st, "text": txt, "seconds": self.mtr_page.round, "hops": self.mtr_page.hops,
                                      "time": time.strftime("%H:%M")})
                log_event(f"trasa: {st}, {self.mtr_page.round} s")
        p.readyReadStandardOutput.connect(on_out)
        p.finished.connect(done)
        p.start("sudo", ["-n", "/usr/bin/python3", ENGINE, "--mtr"])

    def stop_mtr(self):
        if self.mtr_proc:
            self.mtr_proc.write(b"stop\n")
            return
        back = getattr(self, "mtr_back", None)
        if back is self.detail or back is self.tests_page:
            self.stack.setCurrentWidget(back)
        else:
            self.go_results()

    # --- „Co zniknęło?” (wiersz na liście Sąsiedzi, 2026-12-24)
    def start_gone(self):
        if self.gone_proc or self.tdr_proc or self.blink_proc or self.disc_proc or self._running():
            self.show_overlay("Poczekaj na koniec testu", 2000)
            return
        if not self._carrier():
            self.show_overlay("Brak kabla", 2000)
            return
        gp = self.gone_page
        self.gone_back = self.stack.currentWidget()
        p = QProcess(self)
        self.gone_proc, buf = p, [b""]
        gp.reset()
        self.stack.setCurrentWidget(gp)
        log_event("co zniknęło: start")

        def on_out():
            buf[0] += bytes(p.readAllStandardOutput())
            *lines, buf[0] = buf[0].split(b"\n")
            for ln in lines:
                try:
                    m = json.loads(ln)
                except json.JSONDecodeError:
                    continue
                if m.get("type") in ("gone", "back", "base", "link"):      # ktoś stoi przy rozdzielnicy i czeka na wynik
                    self.screen_on()
                    self.eco_off()
                    self.active_at = time.monotonic()
                gp.add(m)

        def done(_code, _st):
            on_out()
            err = bytes(p.readAllStandardError()).decode(errors="replace").strip()
            self.gone_proc = None
            gp.ended = True
            if err and not gp.dev and not gp.error:
                gp.error = "Nie zadziałało: " + ("uruchom ponownie install.sh" if "sudo" in err.lower() else err[-80:])
            gp.show_state()
            rep = gp.report()
            if rep:
                self.attach("znikniete", rep)
            log_event(f"co zniknęło: koniec, prób {len(rep['rounds']) if rep else 0}")
        p.readyReadStandardOutput.connect(on_out)
        p.finished.connect(done)
        p.start("sudo", ["-n", "/usr/bin/python3", GONE])

    def next_gone(self):
        """A: następne odłączenie. To, co jeszcze nie wróciło, w nowej próbie się nie liczy."""
        if self.gone_proc and self.gone_page.phase == "watch":
            self.gone_page.close_round()
            self.gone_page.phase, self.gone_page.left = "learn", None
            self.gone_proc.write(b"round\n")
            self.gone_page.show_state()
            self.gone_page.draw()

    def name_gone(self):
        gp = self.gone_page

        def back():
            self.stack.setCurrentWidget(gp)

        def done(name):
            gp.name = name
            gp.show_state()
            back()
            if not self.gone_proc and gp.report():                        # nazwa po zakończeniu: popraw to, co już zapisane
                self.attach("znikniete", gp.report())
        self.form_page.ask("Nazwij próbę", "Co było odłączone? Na przykład „bezpiecznik 3” albo „przełącznik na poddaszu”.",
                           [("Nazwa:", gp.name, 40)], "Zapisz", done, back)
        self.stack.setCurrentWidget(self.form_page)
        self.form_page.focus()

    def stop_gone(self):
        """Pierwsze Select kończy i zostawia wynik na ekranie, następne wraca. Gdy nic nie zniknęło, wraca od razu."""
        if self.gone_proc:
            self.gone_proc.write(b"stop\n")
            if self.gone_page.items or self.gone_page.rounds:
                return
        if self.gone_back is self.neighbors_page:
            self.neighbors_page.back_here()
        elif self.gone_back in (self.detail, self.tests_page):
            self.stack.setCurrentWidget(self.gone_back)
        else:
            self.go_results()

    # --- czuwanie (X w szczegółach Brama, 2026-12-20)
    def watch_text(self, e):
        """Tekst zdarzenia z nazwą urządzenia z listy Sąsiedzi, jeśli jest."""
        t = e.get("text", "")
        mac = e.get("mac")
        if mac:
            h = next((h for h in self.lan_hosts() or [] if h.get("mac") == mac), None)
            if h and (h.get("name") or h.get("kind")):
                t += f" – {h.get('name') or h.get('kind')}"
        return t

    def start_watch(self):
        if self.watch_proc:
            self.stack.setCurrentWidget(self.watch_page)
            return
        if self.tdr_proc or self.blink_proc or self.disc_proc or self._running():
            self.show_overlay("Poczekaj na koniec testu", 2000)
            return
        if not self._carrier():
            self.show_overlay("Brak kabla", 2000)
            return
        self.watch_back = self.stack.currentWidget()
        p = QProcess(self)
        self.watch_proc, buf = p, [b""]
        self.watch_page.reset()
        self.stack.setCurrentWidget(self.watch_page)
        log_event("czuwanie: start")

        def on_out():
            buf[0] += bytes(p.readAllStandardOutput())
            *lines, buf[0] = buf[0].split(b"\n")
            for ln in lines:
                try:
                    m = json.loads(ln)
                except json.JSONDecodeError:
                    continue
                self.watch_page.add(m)
                if m.get("type") == "event" and m.get("level") in ("BŁĄD", "UWAGA"):
                    log_event(f"czuwanie: {m.get('kind')}")          # dziennik jawny – bez adresów i nazw

        def done(_code, _st):
            on_out()
            err = bytes(p.readAllStandardError()).decode(errors="replace").strip()
            self.watch_proc = None
            sm = self.watch_page.summary()
            if sm:
                self.attach("czuwanie", sm)
                log_event(f"czuwanie: koniec po {fmt_long(sm['secs'])}, zdarzeń {sm['problems']}")
            if err and not self.watch_page.events:
                self.show_overlay("Czuwanie nie zadziałało\n" + ("uruchom ponownie install.sh" if "sudo" in err.lower() else err[-80:]),
                                  5000, danger=True)
            if self.stack.currentWidget() is self.watch_page:
                self.watch_page.state.setText(self.watch_page.state.text() + " · zakończone")
        p.readyReadStandardOutput.connect(on_out)
        p.finished.connect(done)
        p.start("sudo", ["-n", "/usr/bin/python3", WATCH])

    def stop_watch(self):
        """Pierwsze Select pyta, drugie (w ciągu 4 s) kończy; po zakończeniu Select wraca."""
        if not self.watch_proc:
            back = getattr(self, "watch_back", None)
            if back is self.detail or back is self.tests_page:
                self.stack.setCurrentWidget(back)
            else:
                self.go_results()
            return
        if time.monotonic() - self.watch_stop_at < 4:
            self.watch_proc.write(b"stop\n")
            self.watch_page.state.setText("Kończę…")
        else:
            self.watch_stop_at = time.monotonic()
            self.show_overlay("Zakończyć czuwanie?\nSelect jeszcze raz: zakończ", 4000)

    # --- rozgłoszenia na żywo (L w szczegółach Switch, 2026-12-20)
    def start_l2(self):
        if self.l2_proc or self.tdr_proc or self.blink_proc or self.disc_proc:
            return
        if not self._carrier():
            self.show_overlay("Brak kabla", 2000)
            return
        self.l2_back = self.stack.currentWidget()
        p = QProcess(self)
        self.l2_proc, buf = p, [b""]
        self.l2_page.reset()
        self.stack.setCurrentWidget(self.l2_page)
        log_event("rozgłoszenia na żywo: start")

        def on_out():
            buf[0] += bytes(p.readAllStandardOutput())
            *lines, buf[0] = buf[0].split(b"\n")
            for ln in lines:
                try:
                    m = json.loads(ln)
                except json.JSONDecodeError:
                    continue
                if m.get("type") == "l2":
                    self.l2_page.add(m)

        def done(_code, _st):
            on_out()
            err = bytes(p.readAllStandardError()).decode(errors="replace").strip()
            self.l2_proc = None
            sm = self.l2_page.summary()
            if sm:
                self.attach("rozgloszenia", sm)
                log_event(f"rozgłoszenia: {sm['secs']} s, średnio {sm['avg']}/s, najwięcej {sm['peak']}/s, pętla {sm['loop_s']} s")
            elif err:
                self.show_overlay("Pomiar nie zadziałał\n" + ("uruchom ponownie install.sh" if "sudo" in err.lower() else err[-80:]),
                                  5000, danger=True)
            if self.stack.currentWidget() is self.l2_page:
                self.leave_l2()
        p.readyReadStandardOutput.connect(on_out)
        p.finished.connect(done)
        p.start("sudo", ["-n", "/usr/bin/python3", ENGINE, "--l2-live"])

    def stop_l2(self):
        if self.l2_proc:
            self.l2_proc.write(b"stop\n")
            self.l2_page.state.setText("Kończę…")
        else:
            self.leave_l2()

    def leave_l2(self):
        back = getattr(self, "l2_back", None)
        if back is self.detail or back is self.tests_page:
            self.stack.setCurrentWidget(back)
        else:
            self.go_results()

    def stop_discover(self):
        if self.disc_proc:
            self.disc_proc.write(b"stop\n")
            self.disc_page.labs[0].setText("Kończę – zbieram ostatnie odpowiedzi…")
        elif self.disc_page.quick:
            self.neighbors_page.back_here()
        else:
            self.go_results()

    # --- inna adresacja na tym kablu (S na liście Sąsiedzi, 2026-12-19)
    def start_quick(self):
        if self.disc_proc or self.tdr_proc or self.blink_proc or not self._can_measure():
            return
        if not self._carrier():
            self.show_overlay("Brak kabla", 2000)
            return
        if self.ping_page.running():
            self.show_overlay("Najpierw zakończ ping", 2000)
            return
        p = QProcess(self)
        self.disc_proc, st = p, {"buf": b"", "last": None}
        self.disc_page.quick = True
        self.disc_page.show_progress({"range": "IPv6, mDNS, BACnet – kto w ogóle jest", "step": 1, "steps": 2, "pct": 0})
        self.stack.setCurrentWidget(self.disc_page)
        log_event("szukanie innej adresacji: start")

        def on_out():
            st["buf"] += bytes(p.readAllStandardOutput())
            *lines, st["buf"] = st["buf"].split(b"\n")
            for ln in lines:
                try:
                    m = json.loads(ln)
                except json.JSONDecodeError:
                    continue
                st["last"] = m
                if m.get("type") == "disc_progress":
                    self.disc_page.show_progress(m)

        def done(_code, _st):
            on_out()
            err = bytes(p.readAllStandardError()).decode(errors="replace").strip()
            self.disc_proc = None
            m = st["last"] or {}
            self.neighbors_page.back_here()
            if m.get("type") != "disc_found":
                log_event("szukanie innej adresacji: błąd")
                self.show_overlay("Szukanie nie zadziałało\n" + ("uruchom ponownie install.sh" if not err or "sudo" in err.lower()
                                                                   else err[-80:]), 5000, danger=True)
                return
            hosts = m.get("hosts") or []
            log_event(f"szukanie innej adresacji: {m.get('ended')}, {len(hosts)} urz.")    # bez adresów – dziennik jest jawny
            self.attach("inne_sieci", {**{k: v for k, v in m.items() if k != "type"}, "time": time.strftime("%H:%M")})
            self.show_overlay("Pytam o protokoły producentów…", 0)

            def fin(devs):                          # Hikvision, Dahua… odpowiadają z każdej adresacji (2026-12-19)
                self.overlay.hide()
                if isinstance(devs, list) and devs:
                    self.add_vendor_devs(devs)
                rows = [x for x in self.neighbors_page.other_entries() if not x.get("info")]
                self.neighbors_page.reload("o" if rows else None)
                if rows and not m.get("nets"):
                    self.neighbors_page.reload(rows[0]["key"])
                nets, n = m.get("nets") or {x["addr"].rsplit(".", 1)[0] + ".0/24": 1 for x in rows if not x.get("v6")}, len(rows)
                n6 = sum(1 for x in rows if x.get("v6"))
                if nets:
                    txt = f"Inna adresacja: {len(nets)} {'sieć' if len(nets) == 1 else 'sieci'}, {n} urz.\nsą na liście Sąsiedzi, fioletowe"
                elif n6:
                    txt = f"Innej adresacji nie znaleziono\n{n6} urz. odpowiada tylko po IPv6\n– na dole listy, Start = ping IPv6"
                else:
                    txt = "Nie znaleziono urządzeń\nz inną adresacją"
                self.show_overlay(txt, 3500)
            self.run_bg(lambda: producenci.probe(IFNAME), fin)
        p.readyReadStandardOutput.connect(on_out)
        p.finished.connect(done)
        p.start("sudo", ["-n", "/usr/bin/python3", ENGINE, "--discover-quick"])

    def ping_other(self, x):
        """Ping urządzenia z innej sieci: dodatkowy adres w jego sieci (wolny, sprawdzony arping -D) obok adresu z DHCP;
        zdejmowany po wyjściu z pingu, po wypięciu kabla i przy zamykaniu aplikacji."""
        dev = {"addr": x["addr"], "name": x["name"]}
        self.with_alias(x, lambda: self.open_ping({**dev, "name": f"{x['name']} (z {self.alias['ip']})"}))

    def with_alias(self, x, then):
        """Dokłada drugi adres w sieci urządzenia x (inna adresacja) i woła then(); ping i sprawdzanie usług."""
        import ipaddress
        if not self._can_measure() or self.disc_proc:
            return
        if not self.link_up:
            self.show_overlay("Brak kabla", 2000)
            return
        ip = ipaddress.IPv4Address(x["addr"])
        net = ipaddress.IPv4Network(f"{ip}/{16 if ip in ipaddress.IPv4Network('169.254.0.0/16') else 24}", strict=False)
        if self.alias and self.alias["net"] == str(net):
            then()
            return
        taken = [h["ip"] for h in (self.extra.get("inne_sieci") or {}).get("hosts") or []
                 if h["ip"][0].isdigit() and ipaddress.IPv4Address(h["ip"]) in net]
        path = f"/run/user/{os.getuid()}/lantester-alias.json"
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                json.dump({"target": str(ip), "taken": taken}, f)
        except OSError as e:
            self.show_overlay(f"Nie mogę zapisać prośby\n{e}", 4000, danger=True)
            return
        self.show_overlay(f"Dokładam adres w sieci {net}\nsprawdzam, czy wolny…", 0)
        p = QProcess(self)

        def done(code, _st):
            out = bytes(p.readAllStandardOutput()).decode(errors="replace").strip().splitlines()
            err = bytes(p.readAllStandardError()).decode(errors="replace").strip()
            try:
                res = json.loads(out[-1])
            except (IndexError, json.JSONDecodeError):
                res = {"ok": False, "msg": "brak uprawnień – uruchom ponownie install.sh" if "sudo" in err.lower() else (err[-200:] or f"kod {code}")}
            self.overlay.hide()
            if not res.get("ok"):
                self.alias = None
                self.show_overlay("Nie dołożono adresu\n" + str(res.get("msg", "")), 6000, danger=True)
                return
            if self.stack.currentWidget() not in (self.neighbors_page, self.detail) or not self.link_up:
                self.clear_alias()
                return
            self.alias = {"net": str(net), "ip": res["msg"].split("/")[0]}
            log_event("drugi adres: ustawiony")          # bez adresu – dziennik jest jawny
            then()
        p.finished.connect(done)
        p.start("sudo", ["-n", "/usr/bin/python3", ADDR, "--alias"])

    def clear_alias(self):
        if self.alias:
            log_event("drugi adres: zdjęty")
        self.alias = None
        QProcess.startDetached("sudo", ["-n", "/usr/bin/python3", ADDR, "--alias-clear"])

    # --- aktualizacje (prośba Piotra 2026-12-24)
    def updates_count(self):
        u = self.upd or {}
        return len(u.get("packages") or []) + len(u.get("program") or [])

    def updates_old(self):
        """Od ostatniego sprawdzenia minęły dwa tygodnie (albo nie było żadnego)."""
        return time.time() - aktualizacje.load()["checked"] > UPDATE_REMIND_S

    def updates_text(self):
        if self.upd_stage:
            return "aktualizuję: " + self.upd_stage
        if self.upd and self.upd.get("installed"):
            return "aktualizacje zainstalowane – uruchom ponownie"
        if self.updates_count():
            return f"są aktualizacje: {self.updates_count()} · Start: otwórz"
        t = aktualizacje.load()["checked"]
        if not t:
            return "aktualizacji jeszcze nie sprawdzano"
        d = max(0, int((time.time() - t) // 86400))
        return "aktualizacje sprawdzone " + ("dzisiaj" if d == 0 else "wczoraj" if d == 1 else f"{d} dni temu")

    def home_net(self):
        """Skrót bramy sieci, w której jest teraz tester – po nim aplikacja poznaje sieć oznaczoną jako własna."""
        try:
            return aktualizacje.net_id((cele.network(IFNAME) or {}).get("gw"))
        except (OSError, ValueError):
            return None

    def auto_updates(self):
        """Po teście LAN, raz na włączenie i tylko w sieci oznaczonej jako własna: w sieci klienta nic się samo nie pobiera."""
        if self.upd_auto_done or self.upd_proc or self.upd_stage or not self.link_up:
            return
        nid = self.home_net()
        if nid and nid in aktualizacje.load()["home"]:
            self.upd_auto_done = True
            self.check_updates(auto=True)

    def check_updates(self, auto=False):
        if self.upd_proc or self.upd_stage:
            return
        if not auto and (not self._can_measure() or not self.link_up):
            if not self.link_up:
                self.show_overlay("Brak kabla\npotrzebny internet", 2500)
            return
        if not auto:
            self.show_overlay("Sprawdzam aktualizacje…\ndo minuty", 0)
        self.run_updater("--check", lambda r: self.run_bg(aktualizacje.check_program, lambda prog: self.updates_checked(r, prog, auto)))

    def run_updater(self, arg, cb, progress=None):
        p = QProcess(self)
        self.upd_proc, st = p, {"buf": b"", "res": None}

        def on_out():
            st["buf"] += bytes(p.readAllStandardOutput())
            *lines, st["buf"] = st["buf"].split(b"\n")
            for ln in lines:
                try:
                    m = json.loads(ln)
                except ValueError:
                    continue
                if m.get("type") == "done":
                    st["res"] = m
                elif progress:
                    progress(m)

        def done(*_):
            on_out()
            err = bytes(p.readAllStandardError()).decode(errors="replace")
            self.upd_proc = None
            cb(st["res"] or {"ok": False, "error": "brak uprawnień – uruchom ponownie install.sh" if "sudo" in err or "password" in err
                             else "program aktualizacji nie odpowiedział"})
        p.readyReadStandardOutput.connect(on_out)
        p.finished.connect(done)
        p.errorOccurred.connect(lambda e: done() if e == QProcess.ProcessError.FailedToStart else None)
        p.start("sudo", ["-n", "/usr/bin/python3", UPDATER, arg])

    def updates_checked(self, r, prog, auto):
        if isinstance(prog, Exception):
            prog = None
        self.upd = {"packages": r.get("packages") or [], "program": prog or [], "error": None if r.get("ok") else r.get("error"),
                    "program_ok": prog is not None}
        log_event(f"aktualizacje: pakiety {len(self.upd['packages'])}, program {len(self.upd['program'])}" + (", błąd" if self.upd["error"] else ""))
        if r.get("ok"):
            d = aktualizacje.load()
            try:
                aktualizacje.save({**d, "checked": time.time()})
            except OSError:
                pass
        self.update_home()
        if not auto:
            self.overlay.hide()
            self.show_updates()
        elif self.updates_count():
            self.upd_show = True
            self.offer_updates()

    def offer_updates(self):
        """Sama z siebie pokazuje się tylko na ekranie głównym i tylko raz; w innym miejscu czeka na powrót."""
        if self.upd_show and self.stack.currentWidget() is self.home and not self.dark and self.shutdown_left is None:
            self.upd_show = False
            self.show_updates(offer=True)

    def show_updates(self, offer=False):
        if self.upd_stage:
            self.show_update_progress()
            return
        back = self.go_home if offer else self.open_settings
        u, det, keys = self.upd or {}, {}, []
        pk, pr = u.get("packages") or [], u.get("program") or []
        sec = [x for x in pk if x["security"]]
        if u.get("installed"):
            det["Wynik"] = "zainstalowane. Nowe wersje zadziałają po ponownym uruchomieniu testera"
            keys = [("A", "Uruchom ponownie", self.reboot)]
        elif u:
            if u["error"]:
                det["Nie sprawdzono systemu"] = u["error"]
            else:
                det["System"] = (f"{len(pk)} do zainstalowania, w tym poprawki bezpieczeństwa: {len(sec)}" if pk else "aktualny")
            det["Program testera"] = (f"nowsza wersja, zmian: {len(pr)}" if pr else "aktualny" if u["program_ok"] else "nie udało się sprawdzić")
            if pr:
                det["Co nowego"] = "\n".join("• " + x for x in pr[:8]) + (f"\ni {len(pr) - 8} więcej" if len(pr) > 8 else "")
            if pk:
                det["Pakiety"] = ", ".join(x["name"] for x in sorted(pk, key=lambda x: (not x["security"], x["name"]))[:40]) + (" …" if len(pk) > 40 else "")
        if self.updates_count() and not u.get("installed"):
            det["Przed instalacją"] = "podłącz ładowarkę i zostaw kabel z internetem. Potrwa od kilku do kilkunastu minut"
            keys = [("A", "Zainstaluj", self.install_updates), ("B", "Później", back)]
        elif not u.get("installed"):
            keys = [("A", "Sprawdź", self.check_updates)]
        nid, home = self.home_net(), aktualizacje.load()["home"]
        det["Sprawdzanie samo"] = ("w tej sieci po każdym włączeniu" if nid and nid in home else
                                   "w tej sieci wyłączone. Włącz je u siebie, nie u klienta" if nid else "tylko w sieciach oznaczonych jako Twoje")
        if nid and not u.get("installed"):
            keys.append(("X", "Nie sprawdzaj tu" if nid in home else "To moja sieć", lambda: self.toggle_home_net(nid, offer)))
        summ = self.updates_text().split(" · ")[0]
        self.pending_net = None
        self.detail.show_result("L4", "Aktualizacje", {"status": "UWAGA" if self.updates_count() or u.get("error") else "OK", "summary": summ, "details": det},
                                back=back, hint="Select: wstecz", header=summ)
        self.detail.foot.set_keys(keys)
        self.stack.setCurrentWidget(self.detail)

    def toggle_home_net(self, nid, offer):
        d = aktualizacje.load()
        d["home"] = [x for x in d["home"] if x != nid] if nid in d["home"] else (d["home"] + [nid])[-8:]
        try:
            aktualizacje.save(d)
        except OSError as e:
            self.show_overlay(f"Nie udało się zapisać\n{e.strerror}", 3000)
        self.show_updates(offer)

    def install_updates(self):
        if self.upd_stage or not self._can_measure():
            return
        if not self.link_up:
            self.show_overlay("Brak kabla\npotrzebny internet", 2500)
            return
        b = SysStats.battery()
        # prąd nie może zniknąć w połowie instalacji: ładowarka albo duży zapas
        if b and bat_state(b["soc"], b["v"], b.get("rate_avg"), b.get("v_min")) != "charging" and bat_show(b["soc"]) < UPDATE_MIN_BAT:
            self.show_overlay(f"Bateria {bat_show(b['soc']):.0f}%\nnajpierw podłącz ładowarkę", 4000, danger=True)
            return
        log_event("aktualizacje: instalowanie")
        self.upd_stage = "przygotowuję"
        self.show_update_progress()
        if self.upd["packages"]:
            self.run_updater("--install", self.system_updated, self.update_progress)
        else:
            self.system_updated({"ok": True})

    def update_progress(self, m):
        self.upd_stage = f"system, {m.get('stage')} {m.get('pct')}%"
        self.show_update_progress(False)

    def show_update_progress(self, switch=True):
        self.msg.bar.title.setText("Aktualizacje")
        self.msg.text.setText(f"{self.upd_stage[:1].upper()}{self.upd_stage[1:]}\n\nNie wyłączaj testera i nie wypinaj kabla ani ładowarki.\n"
                              "Możesz wyjść z tego ekranu, instalacja pójdzie dalej.")
        if switch:
            self.stack.setCurrentWidget(self.msg)

    def system_updated(self, r):
        if not r.get("ok"):
            self.updates_failed("system: " + str(r.get("error")))
            return
        if not self.upd["program"]:
            self.updates_done()
            return
        self.upd["packages"] = []
        self.upd_stage = "program testera, kilka minut"
        self.show_update_progress(False)

        def job():
            p = subprocess.run(["bash", os.path.join(aktualizacje.REPO, "update.sh")], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True, errors="replace", timeout=1800)
            return p.returncode, (p.stdout.strip().splitlines() or [""])[-1][-160:]

        def done(res):
            if isinstance(res, Exception) or res[0]:
                self.updates_failed("program testera: " + (type(res).__name__ if isinstance(res, Exception) else res[1]))
            else:
                self.updates_done()
        self.run_bg(job, done)

    def updates_failed(self, why):
        log_event("aktualizacje: nieudane")
        at = self.stack.currentWidget() is self.msg
        self.upd_stage, self.upd = "", None
        self.update_home()
        self.msg.bar.title.setText("Aktualizacje · błąd")
        self.msg.text.setText(f"Nie udało się zainstalować.\n\n{why}\n\nSprawdź internet i spróbuj ponownie: Ustawienia, Aktualizacje.")
        if not at:
            self.show_overlay("Aktualizacja nie powiodła się\nUstawienia, Aktualizacje", 6000, danger=True)

    def updates_done(self):
        log_event("aktualizacje: zainstalowane")
        at = self.stack.currentWidget() is self.msg
        self.upd_stage, self.upd = "", {"installed": True, "packages": [], "program": [], "error": None, "program_ok": True}
        self.update_home()
        if at:
            self.show_updates()
        else:
            self.show_overlay("Aktualizacje zainstalowane\nuruchom tester ponownie", 6000)

    def reboot(self):
        if not self._can_measure():
            return
        self.show_overlay("Uruchamiam ponownie…", 0)
        log_event("ponowne uruchomienie po aktualizacji")
        self.ping_page.stop()
        self.speed_page.stop()
        self.record_page.stop(wait=True)
        QApplication.processEvents()
        os.sync()
        if subprocess.run(["sudo", "-n", "/usr/bin/systemctl", "reboot"], capture_output=True).returncode:
            self.show_overlay("Nie udało się\nwyłącz i włącz tester ręcznie", 5000, danger=True)

    # --- ustawienia
    def screen_summary(self):
        st = self.settings
        eco = f"oszczędna {st['eco_bright']}% po {dark_text(st['eco_s'])}" if st["eco_s"] else "bez przygaszania"
        return f"{st['bright']}% · {eco} · gaśnie po {dark_text(st['dark_s'])}"

    def open_settings(self, screen=False, row=None):
        sp = self.settings_page
        self.settings_screen = screen
        sp.bar.title.setText("Ustawienia ekranu" if screen else "Ustawienia")
        sp.back_cb = self.open_settings if screen else self.go_home
        if screen:
            st, bat = self.settings, "tylko na baterii; z ładowarką ekran ma jasność podstawową"
            if self.bl_ok is False:
                self.bl_ok, self.bl_fail = None, 0         # spróbuj jeszcze raz
            items = [{"title": "Jasność podstawowa", "right": f"{st['bright']}%", "color": ACCENT,
                      "sub": "zwykła jasność ekranu · ←→ lub Start: zmień", "payload": {"key": "bright"}},
                     {"title": "Jasność oszczędna", "right": f"{st['eco_bright']}%", "color": ACCENT,
                      "sub": "przygaszony ekran (pokaz 2 s) · ←→ lub Start: zmień", "payload": {"key": "eco_bright"}},
                     {"title": "Przejście w tryb oszczędny", "right": dark_text(st["eco_s"]), "color": ACCENT,
                      "sub": f"po tym czasie bez dotykania; {bat}", "payload": {"key": "eco_s"}},
                     {"title": "Wygaszanie ekranu", "right": dark_text(st["dark_s"]), "color": ACCENT,
                      "sub": f"podświetlenie całkiem wyłączone; {bat}", "payload": {"key": "dark_s"}}]
            summary = ("Dotyk albo klawisz przywraca jasność podstawową." if self.bl_ok is not False else
                       "Klawiatura nie odpowiada na polecenie jasności – zmienisz ją tylko Fn + minus / Fn + równa się.")
            sp.set_items(summary, items, self.change_setting, "↑↓ wybór · ←→ / Start: zmień · Select: wstecz")
            if row is not None:
                for _ in range(row):
                    sp.move(1)
            self.stack.setCurrentWidget(sp)
            return
        pin = ("zapisane dane zamknięte – Start: podaj PIN" if sejf.locked() else
               "otwarte – Start: zmień PIN" if sejf.configured() else "PIN nie jest ustawiony – Start: ustaw")
        items = [{"title": "Ekran", "right": "", "sub": self.screen_summary() + " · Start: otwórz",
                  "color": ACCENT, "payload": {"key": "screen"}},
                 {"title": "PIN i zapisane dane", "right": "", "sub": pin, "color": ACCENT, "payload": {"key": "pin"}},
                 {"title": "Aktualizacje", "right": "", "sub": self.updates_text(), "color": STATUS_BG["UWAGA"] if self.updates_count() else ACCENT,
                  "payload": {"key": "updates"}},
                 {"title": "Wyłącz tester", "right": "", "color": STATUS_BG["BŁĄD"],
                  "sub": "zamyka system (5 s na Select); gdy zielona dioda przestanie mrugać – 2× przycisk zasilania",
                  "payload": {"key": "off"}}]
        sp.set_items("Ustawienia testera. Kolejne dopiszemy tutaj.", items, self.change_setting,
                     "↑↓ wybór · Start: zmień · Select: wstecz")
        self.stack.setCurrentWidget(sp)

    def change_setting(self, item, step=1, wrap=True):
        key = item["key"]
        if key == "off":
            self.power_off()
            return
        if key == "pin":                          # wcześniej tylko litera B na ekranie głównym (2026-12-19)
            self.open_pin()
            return
        if key == "screen":
            self.open_settings(screen=True)
            return
        if key == "updates":
            self.show_updates()
            return
        ch = SETTINGS_CHOICES[key]
        i = ch.index(self.settings[key]) + step            # „nigdy” (0) stoi na końcu list czasów
        if not wrap and not 0 <= i < len(ch):
            return
        self.settings[key] = ch[i % len(ch)]
        try:
            save_settings(self.settings)
        except OSError as e:
            self.show_overlay(f"Nie udało się zapisać\n{e.strerror}", 3000)
        if key == "bright":
            self.bl_preview.stop()
            self.set_backlight(self.settings["bright"])
        elif key == "eco_bright":                          # pokaz przygaszenia, potem z powrotem jasność podstawowa
            self.set_backlight(self.settings["eco_bright"])
            self.bl_preview.start(2000)
        row = ("bright", "eco_bright", "eco_s", "dark_s").index(key)
        self.open_settings(screen=True, row=row)

    def open_wifi(self):
        self.wifi_mode = True
        self.set_radio(True)
        self.wifi_menu.state.setText(self.wifi_status_text())
        self.stack.setCurrentWidget(self.wifi_menu)
        self.wifi_menu.tiles[0].setFocus()

    # --- skan Wi-Fi
    def start_wifi_scan(self):
        self.when_wifi_ready(False, self.do_wifi_scan)

    def do_wifi_scan(self):
        self.run_json(["--wifi-scan"], self.show_wifi_scan, "Skanuję sieci Wi-Fi…\n(ok. 5 s)")

    def show_wifi_scan(self, data):
        nets = data.get("networks", [])
        self.last_wifi_scan = data
        pb = data.get("per_band", {})
        summ = (f"{len(nets)} AP · " + " · ".join(f"{b}: {n}" for b, n in pb.items()) +
                f"<br>Najmniej zajęte: <b>2,4 GHz → kanał {data.get('best24')}</b> · "
                f"<b>5 GHz → kanał {data.get('best5')}</b> (bez DFS)")
        if data.get("note"):
            summ += f"<br><span style='color:#d29922'>{data['note']}</span>"
        strong = sorted({n["ssid"] for n in nets if (n.get("suspect") or {}).get("strong")})
        if strong:
            summ += "<br><span style='color:#f85149'>Możliwe podszywanie: " + html.escape(", ".join(strong))[:80] + "</span>"
        items = []
        for n in nets:
            sub = f"k. {n['channel']} · {n['band']} · {n['width']} MHz · {n['security']} · {n['standard']}"
            if n.get("connected"):
                sub = "● połączony · " + sub
            if n["warnings"]:
                sub += "  ⚠ " + ", ".join(n["warnings"])
            if n.get("suspect"):                   # na początku – koniec długiego wiersza bywa ucięty
                sub = ("⚠ możliwe podszywanie · " if n["suspect"]["strong"] else "⚠ odstaje od reszty sieci · ") + sub
            items.append({"title": n["ssid"] or "(ukryta sieć)",
                          "right": f"{n['signal']} dBm" if n["signal"] is not None else "?",
                          "sub": sub, "color": "#f85149" if (n.get("suspect") or {}).get("strong") else sig_color(n["signal"]), "payload": n})
        self.list_page.bar.title.setText("Wi-Fi · skan")
        self.list_page.back_cb = self.go_home
        self.list_page.set_items(summ, items, self.open_wifi_net, "↑↓ wybór · Start: szczegóły", data)
        self.list_kind = "wifi"
        self.list_page.foot.set_keys([("A", "Skanuj ponownie", self.start_wifi_scan), ("Y", "Zapisz", self.save_list),
                                      ("B", "Testy", self.open_tests)])
        self.stack.setCurrentWidget(self.list_page)

    def pick_net(self, text):
        if self.last_wifi_scan and self.list_kind == "wifi":
            self.back_to_wifi_list()
            self.show_overlay(text, 3500)
        else:
            self.start_wifi_scan()

    def back_to_wifi_list(self):
        self.stack.setCurrentWidget(self.list_page)

    def open_wifi_net(self, n):
        det = {k: n.get(k) for k in ("ssid", "bssid", "vendor", "signal", "channel", "band", "freq",
                                     "width", "standard", "security", "pmf", "tkip", "wps",
                                     "stations", "utilization_pct", "k", "v", "r", "hidden")}
        for k in ("tkip", "wps", "k", "v", "r", "hidden"):
            det[k] = "tak" if det[k] else "nie"
        det["warnings"] = ", ".join(n["warnings"]) or "brak"
        if n.get("suspect"):
            det = {"suspects": "\n".join("• " + w for w in n["suspect"]["why"]) + "\n" + self.SUSPECT_NOTE, **det}
        status = "BŁĄD" if n["security"].startswith(("otwarta", "WEP")) else \
                 "UWAGA" if n["warnings"] or n.get("suspect") else "OK"
        can = n["ssid"] and not n["security"].startswith("WPA2/3-Enterprise")
        hint = ("↑↓ przewijanie · Start: połącz i testuj · Select: lista" if can
                else "↑↓ przewijanie · Select: lista (tej sieci tester nie połączy)")
        self.pending_net = n if can else None
        self.detail.show_result("L1", n["ssid"] or "(ukryta sieć)",
                                {"status": status, "summary": "", "details": det},
                                back=self.back_to_wifi_list, hint=hint,
                                header=f"{n['signal']} dBm · kanał {n['channel']} · {n['security']}")
        if n["ssid"]:
            self.detail.foot.set_keys(([("X", "Izolacja", lambda: self.ask_isolation(n))] if can else [])
                                      + [("Y", "Obchód", lambda: self.ask_walk(n))])
        self.stack.setCurrentWidget(self.detail)

    SUSPECT_NOTE = ("To podejrzenie, nie dowód: tak samo wygląda wzmacniacz albo router innej firmy z tą samą nazwą. "
                    "Zapytaj właściciela, czy to jego punkt.")

    def show_suspects(self):
        """Podejrzane punkty z ostatniego skanu na jednym ekranie."""
        nets = (self.last_wifi_scan or {}).get("networks") or []
        if not nets:
            self.show_overlay("Najpierw skan sieci Wi-Fi", 2500)
            return
        self.tests_row = self.tests_page.current()
        sus = sorted((n for n in nets if n.get("suspect")), key=lambda n: not n["suspect"]["strong"])
        many = {s for s in (n["ssid"] for n in nets) if s and sum(x["ssid"] == s for x in nets) > 1}
        det = {f"{n['ssid']} · {n['bssid']}": f"{n['vendor'] or 'producent nieznany'} · kanał {n['channel']} · {n['signal']} dBm\n"
               + "\n".join("• " + w for w in n["suspect"]["why"]) for n in sus}
        det["Co to znaczy" if sus else "Wynik"] = self.SUSPECT_NOTE if sus else "żaden punkt nie odstaje od reszty swojej sieci"
        det["Porównane"] = f"sieci z kilkoma punktami w zasięgu: {len(many)}. Sieci z jednym punktem nie ma z czym porównać"
        det["Czego nie widać"] = "punktu, który udaje też adres i zabezpieczenia prawdziwego"
        st = "UWAGA" if any(n["suspect"]["strong"] for n in sus) else "OK"
        summ = f"do sprawdzenia: {len(sus)}" if sus else "nic podejrzanego"
        self.pending_net = None
        self.detail.show_result("L2", "Podszyty punkt", {"status": st, "summary": summ, "details": det}, back=self.back_to_tests,
                                hint="↑↓ przewijanie   Select: wstecz", header=summ)
        self.stack.setCurrentWidget(self.detail)

    # --- izolacja sieci gości (2026-12-24): tester łączy się jak gość i sprawdza, do czego się dostaje
    def ask_isolation(self, n):
        """Adres drugiego gościa jest nieobowiązkowy: bez niego cisza może znaczyć, że nikogo obok nie ma."""
        self.form_page.ask("Izolacja gości", f"Sieć: <b>{html.escape(n['ssid'])}</b><br>Połącz z nią telefon, najlepiej przy innym punkcie dostępowym, "
                           "i wpisz jego adres z ustawień Wi-Fi. Bez telefonu zostaw puste.",
                           [("Adres drugiego gościa (można pominąć):", self.second_guest, 15)],
                           "Dalej", lambda ip: self.isolation_go(n, ip), lambda: self.open_wifi_net(n))
        self.stack.setCurrentWidget(self.form_page)
        self.form_page.focus()

    def isolation_go(self, n, ip):
        if ip:
            try:
                ip = str(ipaddress.IPv4Address(ip))
            except ValueError:
                self.show_overlay("To nie jest adres IP\nnp. 192.168.4.20", 2500, danger=True)
                return
        self.second_guest, self.pending_net = ip, n
        self.wifi_connect_chosen("izolacja")

    def start_isolation(self):
        m = self.main_net or {}
        self.show_overlay("Sprawdzam, co widzi gość…\nok. 10 s", 0)

        def done(r):
            self.overlay.hide()
            self.end_wifi_session()
            if isinstance(r, Exception):
                self.msg.bar.title.setText("Izolacja gości")
                self.msg.text.setText(f"Nie udało się sprawdzić ({type(r).__name__}).")
                self.stack.setCurrentWidget(self.msg)
                return
            log_event(f"izolacja gości: {r['status']}, uwagi {len(r['warnings'])}")       # bez nazw i adresów – dziennik jest jawny
            if self.link_up:
                self.attach("izolacja", r)
            self.show_isolation(r, m)
        self.run_bg(lambda: izolacja.check(WIFI_IF, m.get("ips") or (), m.get("sub"), self.second_guest or None), done)

    def show_isolation(self, r, m):
        def dev(x):
            what = ", ".join(f"port {p}" for p in x["open"]) or ("odpowiada na ping" if x["ping"] else "odmawia połączeń, ale żyje")
            return f"{x['ip']}  {what}"
        det = {}
        if r["warnings"]:
            det["Uwagi"] = "\n".join("• " + w for w in r["warnings"])
        if r["notes"]:
            det["Dobrze wiedzieć"] = "\n".join("• " + w for w in r["notes"])
        if r.get("subnet"):
            det["Podsieć gości"] = r["subnet"]
            det["Sieć główna"] = f"{r['main_subnet']}, z testu po kablu o {m.get('time')}" if r["main_subnet"] else "nieznana"
            if r["main_checked"]:
                det["Urządzenia z sieci głównej"] = f"dostępne dla gościa: {len(r['main_reached'])} z {r['main_checked']} sprawdzonych"
            if r["second"]:
                det["Drugi gość"] = f"{r['second']} – " + ("dostępny: goście widzą się nawzajem" if r["second_reached"] else "nie odpowiada")
            det["Internet"] = "działa" if r["internet"] else "nie odpowiada"
            for k, t in (("reached", "Widoczne w podsieci gości"), ("main_reached", "Widoczne w sieci głównej"), ("arp_only", "Tylko adres MAC")):
                if r[k]:
                    det[t] = "\n".join(dev(x) if k != "arp_only" else x["ip"] for x in r[k][:30]) + (f"\ni {len(r[k]) - 30} więcej" if len(r[k]) > 30 else "")
            if r["names"]:
                det["Nazwy z innej sieci"] = "\n".join(f"{ip}  {', '.join(n[:2])}" for ip, n in sorted(r["names"].items(), key=lambda x: ipaddress.ip_address(x[0])))
        self.pending_net = None
        self.detail.show_result("L2", "Izolacja gości", {"status": r["status"], "summary": r["summary"], "details": det},
                                back=self.back_to_wifi_list, hint="↑↓ przewijanie   Select: lista",
                                header=f"{r['summary']} · {fmt_dur(r['duration_s'])}")
        self.stack.setCurrentWidget(self.detail)

    # --- obchód z Wi-Fi (2026-12-26)
    @property
    def obchod(self):
        if self._obchod is None:                   # dopiero gdy potrzebny: ciągnie silniki, a aplikacja ma wstawać szybko
            import obchod
            self._obchod = obchod
        return self._obchod

    def ask_walk(self, n):
        self.pending_net = n
        self.wifi_connect_chosen("obchod")

    def start_walk(self, connected):
        n = self.pending_net
        self.walk_page.reset(n["ssid"], connected)
        self.stack.setCurrentWidget(self.walk_page)
        self.walk_page.setFocus()
        self.active_at = time.monotonic()
        log_event("obchód Wi-Fi: start" + ("" if connected else " bez łączenia"))      # bez nazwy sieci – dziennik jest jawny
        self.walk_timer.start(1000)
        self.walk_tick()

    def walk_tick(self):
        """Co sekundę: sygnał na żywo; po kwadransie bez dotykania obchód kończy się sam."""
        wp = self.walk_page
        if not wp.busy and time.monotonic() - self.active_at > WALK_IDLE_OFF_S:
            self.finish_walk()
            return
        if not wp.connected or wp.busy or self.dark or self.walk_busy_live or self.stack.currentWidget() is not wp:
            return
        self.walk_busy_live = True

        def done(r):
            self.walk_busy_live = False
            if not wp.busy and self.walk_timer.isActive():
                wp.link = r if isinstance(r, dict) and r.get("ssid") == wp.ssid else {}
                wp.show_state()
        self.run_bg(lambda: self.obchod.live(WIFI_IF), done)

    def ask_place(self):
        wp = self.walk_page
        if wp.busy:
            return

        def back():
            self.stack.setCurrentWidget(wp)
            wp.setFocus()

        def done(name):
            if not name:
                self.show_overlay("Wpisz nazwę miejsca,\nnp. „salon”", 2000)
                return
            back()
            if wp.connected:
                self.measure_place(name)
            else:                                      # radio mogło zgasnąć po bezczynności
                self.when_wifi_ready(False, lambda: self.measure_place(name))
        self.form_page.ask("Nowe miejsce", "Pomiar zacznie się od razu, więc stań już w tym miejscu. "
                           "Ta sama nazwa drugi raz zastępuje poprzedni pomiar.", [("Nazwa miejsca:", wp.next_name(), 40)], "Zmierz", done, back)
        self.stack.setCurrentWidget(self.form_page)
        self.form_page.focus()
        self.form_page.rows[0][1].selectAll()          # pisanie od razu zastępuje podpowiedź

    def measure_place(self, name):
        wp = self.walk_page
        if wp.busy or not self.walk_timer.isActive():
            return
        wp.busy = name
        wp.show_state()

        def done(r):
            wp.busy = ""
            self.active_at = time.monotonic()
            if isinstance(r, Exception):
                log_event(f"obchód Wi-Fi: błąd pomiaru ({type(r).__name__})")
                self.show_overlay("Pomiar się nie udał\nspróbuj jeszcze raz", 3000, danger=True)
            elif r.get("scan_failed"):
                self.show_overlay("Skan się nie udał\nspróbuj jeszcze raz", 3000, danger=True)
            else:
                wp.places = [p for p in wp.places if p["name"].lower() != name.lower()] + [{"name": name, **r}]
                self.obchod.review(wp.places, wp.connected)
                self.save_walk()
                self.screen_on()                       # ktoś stoi i czeka na wynik
            wp.show_state()
            wp.draw()
        self.run_bg(lambda: self.obchod.measure(WIFI_IF, wp.ssid, wp.connected), done)

    def save_walk(self):
        """Po każdym miejscu – wyczerpana bateria nie zabierze obchodu. False = niezapisane."""
        wp = self.walk_page
        if not wp.places or sejf.locked():
            return not wp.places
        try:
            pomiary.save_walk(f"Wi-Fi {wp.ssid}", wp.when, round(time.monotonic() - wp.t0), wp.walk(), os.path.exists(CLOCK_OK))
            return True
        except OSError as e:
            self.show_overlay(f"Nie udało się zapisać\n{e.strerror}", 4000, danger=True)
            return False

    def stop_walk(self):
        """Select: pierwszy raz ostrzega, drugi kończy (przypadkowy gest w trakcie chodzenia nie może przerwać obchodu)."""
        wp = self.walk_page
        if wp.busy:
            self.show_overlay("Poczekaj na koniec pomiaru", 1500)
            return
        if wp.places and time.monotonic() > wp.end_at:
            wp.end_at = time.monotonic() + 4
            self.show_overlay("Select jeszcze raz:\nzakończ obchód", 2500)
            return
        if wp.places and sejf.locked() and not wp.asked_pin:
            wp.asked_pin = True                        # rezygnacja z PIN-u wraca tutaj; następne wyjście jest już bez zapisu
            wp.end_at = 0
            self.ask_pin(self.finish_walk)
            return
        self.finish_walk()

    def finish_walk(self):
        wp = self.walk_page
        self.walk_timer.stop()
        saved = self.save_walk()
        self.end_wifi_session()
        log_event(f"obchód Wi-Fi: koniec, miejsc {len(wp.places)}")
        if self.stack.currentWidget() in (wp, self.form_page):
            self.back_to_wifi_list()
        if wp.places:
            self.show_overlay((f"Obchód zapisany w Gniazdach\nmiejsc: {len(wp.places)}" if saved else "Obchód niezapisany"), 4000, danger=not saved)

    # --- łączenie z wybraną siecią
    def wifi_connect_chosen(self, then="test"):
        n = self.pending_net
        if not n:
            return
        self.wifi_then = then
        if then == "obchod" and n["security"].startswith("WPA2/3-Enterprise"):      # tester się nie zaloguje, sygnał zmierzy
            self.start_walk(False)
        elif n["security"].startswith("otwarta") or n["security"].startswith("OWE"):
            self.wifi_do_connect(n, "")
        else:
            self.pw_page.ask(n, optional=then == "obchod")
            self.stack.setCurrentWidget(self.pw_page)

    def wifi_password_entered(self):
        pw = self.pw_page.edit.text()
        if not pw and self.wifi_then == "obchod":
            self.start_walk(False)
            return
        wep = self.pending_net["security"].startswith("WEP")
        if wep and len(pw) not in (5, 10, 13, 26):
            self.pw_page.note.setText("Klucz WEP ma 5 lub 13 znaków albo 10 lub 26 cyfr szesnastkowych.")
            return
        if len(pw) < 8 and not wep:
            self.pw_page.note.setText("Hasło WPA ma co najmniej 8 znaków.")
            return
        self.pw_page.edit.clear()
        self.wifi_do_connect(self.pending_net, pw)

    def wifi_do_connect(self, n, pw):
        if not self.radio:                         # radio zgasło po bezczynności na liście sieci
            self.when_wifi_ready(False, lambda: self.wifi_do_connect(n, pw))
            return
        self.wifi_connecting = True
        self.show_overlay(f"Łączę z „{n['ssid']}”…\nna czas testu tester rozłączy bieżące Wi-Fi", 0)
        log_event("Wi-Fi: łączę z wybraną siecią")
        walk = self.wifi_then == "obchod"
        self.run_bg(lambda: nm_connect(n, pw, roam=walk), self.wifi_connected)

    def wifi_connected(self, res):
        self.wifi_connecting = False
        self.overlay.hide()
        if isinstance(res, Exception) or not res.get("ok"):
            # opis wyjątku bywa długi i zawiera polecenie – do dziennika i na ekran tylko jego rodzaj
            err = f"błąd programu ({type(res).__name__})" if isinstance(res, Exception) else res.get("error", "?")
            log_event(f"Wi-Fi: nie połączono: {err}")
            self.msg.bar.title.setText("Wi-Fi · nie połączono")
            self.msg.text.setText(f"Nie udało się połączyć.\n\n{err}\n\n"
                                  "Najczęściej: złe hasło albo za słaby sygnał.")
            self.stack.setCurrentWidget(self.msg)
            return
        self.last_connect_s = res["connect_s"]
        self.wifi_session = res
        log_event(f"Wi-Fi: połączono w {res['connect_s']:.1f} s")
        QTimer.singleShot(1500, {"izolacja": self.start_isolation, "obchod": lambda: self.start_walk(True)}.get(self.wifi_then, lambda: self.start_test("wifi")))   # chwila na DHCP/trasy

    def restore_wifi(self, sess):
        prev = sess.get("prev")
        self.show_overlay("Przywracam poprzednie Wi-Fi" + (f" ({prev})" if prev else "") + "…", 4000)
        self.run_bg(lambda: nm_restore(prev), lambda _r: None)

    # --- Bluetooth
    def start_bt_scan(self):
        """Lista uzupełnia się na żywo: silnik co chwilę podaje wszystko, co dotąd usłyszał."""
        if self.dark_pending or (self.scan_proc and
                                 self.scan_proc.state() != QProcess.ProcessState.NotRunning):
            return
        self.dark_notice("Skan Bluetooth", f"{DARK_S} s", self.begin_bt_scan)

    def begin_bt_scan(self):
        self.bt_on, self.bt_idle_at = True, time.monotonic()
        self.show_overlay("Skanuję Bluetooth…", 0)
        self.screen_off(DARK_S)
        p = QProcess(self)
        self.scan_proc, self.bt_live = p, True
        self.list_page.opened = None
        st = {"buf": b"", "first": True, "final": False}

        def on_out():
            st["buf"] += bytes(p.readAllStandardOutput())
            *lines, st["buf"] = st["buf"].split(b"\n")
            data = None
            for ln in lines:
                try:
                    data = json.loads(ln)
                except json.JSONDecodeError:
                    continue
            if data is None or not self.bt_live:
                return
            partial = bool(data.get("partial"))
            st["final"] = not partial
            if partial and (not data["devices"]
                            or QApplication.mouseButtons() != Qt.MouseButton.NoButton):
                return                     # nic jeszcze nie ma albo palec jest na ekranie
            self.overlay.hide()
            self.show_bt_scan(data, live=not st["first"])
            st["first"] = False

        def done(code, _st):
            on_out()
            self.screen_on()
            if self.bt_live and not st["final"]:
                self.overlay.hide()
                err = bytes(p.readAllStandardError()).decode(errors="replace").strip()
                self.msg.bar.title.setText("Bluetooth · błąd")
                self.msg.text.setText(("Brak uprawnień – uruchom ponownie install.sh."
                                       if "sudo" in err.lower() or "password" in err.lower()
                                       else err[-300:]) or f"Kod {code}")
                self.stack.setCurrentWidget(self.msg)
            self.bt_live = False
        p.readyReadStandardOutput.connect(on_out)
        p.finished.connect(done)
        p.start("sudo", ["-n", "/usr/bin/python3", RADIO, "--bt-scan"])
        p.write(b"live\n")                 # skan trwa do wyjścia z listy (najwyżej 3 min)

    def leave_bt(self):
        """Wyjście z listy przerywa trwający skan."""
        if self.bt_live:
            self.bt_live = False
            self.scan_proc.write(b"stop\n")
        self.go_home()

    def show_bt_scan(self, data, live=False):
        if data.get("error"):
            self.msg.bar.title.setText("Bluetooth")
            self.msg.text.setText(data["error"])
            self.stack.setCurrentWidget(self.msg)
            return
        devs = data.get("devices", [])
        ad = data.get("adapter", {})
        pub = sum(1 for d in devs if d["address_type"] == "publiczny")
        head = (f"Skanuję {data['seconds']} s… {len(devs)} urządzeń"
                if data.get("partial") else f"{len(devs)} urządzeń w {data.get('seconds')} s")
        summ = (f"{head} · {pub} z adresem publicznym · "
                f"{len(devs) - pub} z losowym<br>Adapter testera: {ad.get('address') or '?'}")
        items = []
        for d in devs:
            who = d.get("company") or d.get("vendor") or ""
            sub = " · ".join(x for x in (d["kind"], who, d["address_type"], d["mac"]) if x)
            items.append({"title": d["name"] or "(bez nazwy)",
                          "right": f"{d['rssi']} dBm" if d["rssi"] is not None else "?",
                          "sub": sub, "color": sig_color(d["rssi"]), "payload": d})
        self.list_page.bar.title.setText("Bluetooth · skan")
        self.list_page.back_cb = self.leave_bt
        self.list_kind = "bt"
        (self.list_page.update_items if live else self.list_page.set_items)(
            summ, items, self.open_bt_dev, "↑↓ wybór · Start: szczegóły", data)
        if not live:
            self.list_page.foot.set_keys([("A", "Skanuj ponownie", self.start_bt_scan), ("Y", "Zapisz", self.save_list),
                                          ("B", "Testy", self.open_tests)])
        if not live:                       # w trakcie skanu nie wyrywaj z ekranu szczegółów
            self.stack.setCurrentWidget(self.list_page)

    def open_bt_dev(self, d):
        det = dict(d)
        det["paired"] = "tak" if d["paired"] else "nie"
        det["connected"] = "tak" if d["connected"] else "nie"
        if d["address_type"] != "publiczny":
            det["note"] = ("adres losowy – telefony i opaski zmieniają go co kilkanaście minut "
                           "dla prywatności, dlatego producent jest znany tylko z ogłoszenia")
        self.pending_net = None
        self.detail.show_result("L1", d["name"] or "(bez nazwy)",
                                {"status": "OK", "summary": "", "details": det},
                                back=lambda: self.stack.setCurrentWidget(self.list_page),
                                hint="↑↓ przewijanie · Select: lista",
                                header=f"{d['rssi']} dBm · {d['mac']}")
        self.stack.setCurrentWidget(self.detail)

    def save_list(self):
        data = self.list_page.data
        if data and self.need_pin(self.save_list):
            path = self._write_json("wifi_skan" if self.list_kind == "wifi" else "bt_skan", data)
            self.list_page.summary.setText(self.list_page.summary.text() + f"<br>Zapisano: {path}")

    # --- klawiatura (filtr na całą aplikację: listy i przyciski nie "zjadają" klawiszy)
    def changeEvent(self, e):
        super().changeEvent(e)
        # po włączeniu okno dostaje klawiaturę dopiero po zbudowaniu ekranu PIN-u – kursor od razu w polu (prośba Piotra 2026-12-19)
        if e.type() == QEvent.Type.ActivationChange and self.isActiveWindow() and self.stack.currentWidget() is self.form_page \
                and not any(ed.hasFocus() for _, ed in self.form_page.rows):
            QTimer.singleShot(0, self.form_page.focus)

    def eventFilter(self, obj, e):
        if e.type() in (QEvent.Type.KeyPress, QEvent.Type.MouseButtonPress, QEvent.Type.TouchBegin):
            self.active_at = time.monotonic()
            self.eco_off()                         # przygaszony ekran widać – dotyk działa normalnie, tylko wraca jasność
            if self.dark or time.monotonic() - self.woke_at < WAKE_IGNORE_S:
                self.screen_on()                   # ten dotyk / klawisz tylko budzi ekran
                return True
            if self.blink_proc:
                self.stop_blink()
                return True
            if self.dark_pending:                  # komunikat przed zgaśnięciem: Esc rezygnuje
                if e.type() == QEvent.Type.KeyPress and e.key() == Qt.Key.Key_Escape:
                    self.notice_done(cancelled=True)
                return True
        if e.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseMove, QEvent.Type.MouseButtonRelease):
            self.track_swipe(obj, e)
        if e.type() in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease) and e.nativeScanCode() in PAD_KEYS:
            if e.type() == QEvent.Type.KeyPress and self.isActiveWindow():
                self.pad_key(PAD_KEYS[e.nativeScanCode()])
            return True
        if e.type() == QEvent.Type.KeyPress and self.isActiveWindow():
            return self.handle_key(e)
        return False

    def pad_key(self, pad):
        """Select = Esc, Start = Enter (także w polach do wpisywania); L R X Y A B naciskają przycisk z tą literą w stopce."""
        if pad in ("SELECT", "START"):
            k = Qt.Key.Key_Escape if pad == "SELECT" else Qt.Key.Key_Return
            target = QApplication.focusWidget() or self
            QApplication.sendEvent(target, QKeyEvent(QEvent.Type.KeyPress, k, Qt.KeyboardModifier.NoModifier))
            return
        cur = self.stack.currentWidget()
        for b in cur.findChildren(KeyButton):
            if b.key == pad and b.isVisibleTo(cur):           # ukryte i usuwane przyciski się nie liczą
                if b.isEnabled():
                    b.click()
                return

    def track_swipe(self, obj, e):
        """Rozpoznaje gest „wstecz”. Zdarzenia okna przychodzą raz na ruch; te do widżetów służą tylko do skasowania kliknięcia."""
        kind = e.type()
        if not obj.isWindowType():
            # podniesienie palca po geście nie może wcisnąć kafelka, na którym się skończył
            if self.swiped and kind == QEvent.Type.MouseButtonRelease and isinstance(obj, QAbstractButton):
                obj.setDown(False)
            return
        pos = e.position().toPoint()
        if kind == QEvent.Type.MouseButtonPress:
            cur = self.stack.currentWidget()
            ok = cur is not self.home and self.shutdown_left is None and not isinstance(self.childAt(pos), QLineEdit)
            self.swipe_from, self.swiped = pos if ok else None, False
            return
        if self.swipe_from is None:
            return
        d = pos - self.swipe_from
        far = abs(d.x()) >= SWIPE_PX and abs(d.y()) <= abs(d.x()) / 2
        if kind == QEvent.Type.MouseMove:
            if far and not self.swipe_hint.isVisible():
                self.swipe_hint.move((self.width() - 130) // 2, (self.height() - 44) // 2)
                self.swipe_hint.raise_()
            self.swipe_hint.setVisible(far)        # cofnięcie palca przed puszczeniem = rezygnacja
            return
        self.swipe_from = None
        self.swipe_hint.hide()
        if far:
            self.swiped = True
            QTimer.singleShot(0, self.swipe_back)  # najpierw niech przycisk pod palcem dostanie puszczenie

    def swipe_back(self):
        self.swiped = False
        self.handle_key(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))

    def handle_key(self, e):
        k, cur = e.key(), self.stack.currentWidget()
        if self.shutdown_left is not None and k == Qt.Key.Key_Escape:
            self.cancel_shutdown()
            return True
        # Litery z klawiatury (prośba Piotra 2026-12-19): L R X Y A B działają jak przyciski nad klawiaturą, reszta nic nie
        # robi – dawne skróty (N, K, P…) były niewidoczne i robiły co innego niż przycisk z tą samą literą. Pola do
        # wpisywania (PIN, hasło, nazwa, adres) dostają litery normalnie.
        t = e.text()
        if (len(t) == 1 and t.isalpha() and not e.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier)
                and cur not in (self.pw_page, self.name_page, self.form_page)
                and not isinstance(QApplication.focusWidget(), QLineEdit)):
            if t.upper() in "LRXYAB":
                self.pad_key(t.upper())
            return True
        if cur is self.pw_page:
            if k == Qt.Key.Key_Escape:
                self.back_to_wifi_list()
                return True
            if k == Qt.Key.Key_Tab:
                self.pw_page.toggle_echo()
                return True
            return False                          # resztę klawiszy dostaje pole hasła
        if cur is self.name_page:
            if k == Qt.Key.Key_Escape:
                self.name_cancel()
                return True
            if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.name_entered()               # tu, nie w polu: pole puściłoby Enter dalej, do kafelka LAN
                return True
            return False                          # resztę klawiszy dostaje pole nazwy
        if cur is self.form_page:
            if self.pin_busy:
                return True
            if k == Qt.Key.Key_Escape:
                cur.cancel()
                return True
            if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                cur.enter()
                return True
            if e.text().strip() and not any(ed.hasFocus() for _, ed in cur.rows):
                # pole bez kursora (np. PIN po włączeniu, zanim okno dostało klawiaturę): znak trafia do pierwszego pola
                cur.focus()
                QApplication.sendEvent(cur.rows[0][1], QKeyEvent(e.type(), e.key(), e.modifiers(), e.text()))
                return True
            return False                          # resztę klawiszy dostają pola
        if cur is self.neighbors_page:
            if k in (Qt.Key.Key_Down, Qt.Key.Key_Up):
                cur.move(1 if k == Qt.Key.Key_Down else -1)
            elif k in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space, Qt.Key.Key_Right, Qt.Key.Key_P):
                cur.open_current()
            elif k in (Qt.Key.Key_Escape, Qt.Key.Key_Backspace, Qt.Key.Key_Left):
                cur.back_cb()
            else:
                return False
            return True
        if cur is self.targets_page:
            if k in (Qt.Key.Key_Down, Qt.Key.Key_Up):
                cur.move(1 if k == Qt.Key.Key_Down else -1)
            elif k in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Right):
                cur.open_current()
            elif k in (Qt.Key.Key_Escape, Qt.Key.Key_Backspace, Qt.Key.Key_Left):
                cur.back_cb()
            elif k == Qt.Key.Key_Space:
                cur.toggle()
            else:
                return False
            return True
        if cur is self.sockets_page:
            sp = self.sockets_page
            if k in (Qt.Key.Key_Down, Qt.Key.Key_Up):
                sp.move(1 if k == Qt.Key.Key_Down else -1)
            elif k in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space, Qt.Key.Key_Right):
                sp.open_current()
            elif k in (Qt.Key.Key_Escape, Qt.Key.Key_Backspace, Qt.Key.Key_Left):
                self.go_home()
            else:
                return False
            return True
        if cur is self.speed_page:
            if k in (Qt.Key.Key_Escape, Qt.Key.Key_Backspace, Qt.Key.Key_Left):
                self.speed_page.back()
            elif k in (Qt.Key.Key_1, Qt.Key.Key_2):
                self.speed_page.start("internet" if k == Qt.Key.Key_1 else "lan")
            else:
                return False
            return True
        if cur is self.record_page:
            rp = self.record_page
            if k in (Qt.Key.Key_Escape, Qt.Key.Key_Backspace, Qt.Key.Key_Left):
                rp.back()
            elif k in (Qt.Key.Key_R, Qt.Key.Key_Return, Qt.Key.Key_Enter) and rp.btns[0].isEnabled():
                rp.toggle()
            else:
                return False
            return True
        if cur is self.recordings_page:
            lp = self.recordings_page
            if k in (Qt.Key.Key_Down, Qt.Key.Key_Up):
                lp.move(1 if k == Qt.Key.Key_Down else -1)
            elif k in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space, Qt.Key.Key_Right):
                lp.open_current()
            elif k in (Qt.Key.Key_Escape, Qt.Key.Key_Backspace, Qt.Key.Key_Left):
                self.back_to_record()
            else:
                return False
            return True
        if cur is self.ping_page:
            pp = self.ping_page
            if k in (Qt.Key.Key_Escape, Qt.Key.Key_Backspace, Qt.Key.Key_Left):
                pp.back()
            elif k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                pp.show_outages()
            else:
                return False
            return True
        if cur is self.wifi_menu:
            if k in (Qt.Key.Key_1, Qt.Key.Key_2):
                self.wifi_menu.tiles[0 if k == Qt.Key.Key_1 else 1].click()
            elif k in (Qt.Key.Key_Left, Qt.Key.Key_Right):
                t = self.wifi_menu.tiles
                i = next((n for n, x in enumerate(t) if x.hasFocus()), 0)
                t[(i + (1 if k == Qt.Key.Key_Right else -1)) % len(t)].setFocus()
            elif k in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
                next((x for x in self.wifi_menu.tiles if x.hasFocus()), self.wifi_menu.tiles[0]).click()
            elif k in (Qt.Key.Key_Escape, Qt.Key.Key_Backspace):
                self.go_home()
            else:
                return False
            return True
        if cur is self.disc_page:
            if k in (Qt.Key.Key_Escape, Qt.Key.Key_Backspace, Qt.Key.Key_Left):
                self.stop_discover()
                return True
            return False
        if cur is self.tdr_page:
            if k in (Qt.Key.Key_Escape, Qt.Key.Key_Backspace, Qt.Key.Key_Left):
                self.go_home()
            elif k in (Qt.Key.Key_K, Qt.Key.Key_R, Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.start_tdr()
            else:
                return False
            return True
        if cur is self.settings_page:
            sp = self.settings_page
            if k in (Qt.Key.Key_Down, Qt.Key.Key_Up):
                sp.move(1 if k == Qt.Key.Key_Down else -1)
            elif self.settings_screen and k in (Qt.Key.Key_Left, Qt.Key.Key_Right):
                self.change_setting(sp.payloads[sp.current()], 1 if k == Qt.Key.Key_Right else -1, wrap=False)
            elif k in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space, Qt.Key.Key_Right):
                sp.open_current()
            elif k in (Qt.Key.Key_Escape, Qt.Key.Key_Backspace, Qt.Key.Key_Left):
                sp.back_cb()
            else:
                return False
            return True
        if cur is self.mtr_page:
            if k in (Qt.Key.Key_Escape, Qt.Key.Key_Backspace, Qt.Key.Key_Left):
                self.stop_mtr()
                return True
            return False
        if cur is self.gone_page:
            if k in (Qt.Key.Key_Escape, Qt.Key.Key_Backspace, Qt.Key.Key_Left):
                self.stop_gone()
            elif k in (Qt.Key.Key_Down, Qt.Key.Key_Up):
                sb = self.gone_page.scroll.verticalScrollBar()
                sb.setValue(sb.value() + (40 if k == Qt.Key.Key_Down else -40))
            else:
                return False
            return True
        if cur is self.walk_page:
            if k in (Qt.Key.Key_Escape, Qt.Key.Key_Backspace, Qt.Key.Key_Left):
                self.stop_walk()
            elif k in (Qt.Key.Key_Down, Qt.Key.Key_Up):
                sb = self.walk_page.scroll.verticalScrollBar()
                sb.setValue(sb.value() + (40 if k == Qt.Key.Key_Down else -40))
            else:
                return False
            return True
        if cur is self.watch_page:
            if k in (Qt.Key.Key_Escape, Qt.Key.Key_Backspace, Qt.Key.Key_Left):
                self.stop_watch()
            elif k in (Qt.Key.Key_Down, Qt.Key.Key_Up):
                sb = self.watch_page.scroll.verticalScrollBar()
                sb.setValue(sb.value() + (40 if k == Qt.Key.Key_Down else -40))
            else:
                return False
            return True
        if cur is self.l2_page:
            if k in (Qt.Key.Key_Escape, Qt.Key.Key_Backspace, Qt.Key.Key_Left):
                self.stop_l2()
                return True
            return False
        if cur is self.tests_page:
            tp = self.tests_page
            if k in (Qt.Key.Key_Down, Qt.Key.Key_Up):
                tp.move(1 if k == Qt.Key.Key_Down else -1)
            elif k in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space, Qt.Key.Key_Right):
                tp.open_current()
            elif k in (Qt.Key.Key_Escape, Qt.Key.Key_Backspace, Qt.Key.Key_Left):
                tp.back_cb()
            else:
                return False
            return True
        if cur is self.list_page:
            lp = self.list_page
            if k == Qt.Key.Key_Down:
                lp.move(1)
            elif k == Qt.Key.Key_Up:
                lp.move(-1)
            elif k in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space, Qt.Key.Key_Right):
                lp.open_current()
            elif k in (Qt.Key.Key_Escape, Qt.Key.Key_Backspace, Qt.Key.Key_Left):
                lp.back_cb()
            else:
                return False
            return True
        if cur is self.home:
            idx = {Qt.Key.Key_1: 0, Qt.Key.Key_2: 1, Qt.Key.Key_3: 2, Qt.Key.Key_4: 3, Qt.Key.Key_5: 4, Qt.Key.Key_6: 5}.get(k)
            if idx is not None:
                self.home.tiles[idx].click()
            elif k in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down):
                tiles = self.home.tiles
                i = next((n for n, t in enumerate(tiles) if t.hasFocus()), 0)
                r, c = divmod(i, 3)
                if k in (Qt.Key.Key_Left, Qt.Key.Key_Right):
                    c = (c + (1 if k == Qt.Key.Key_Right else -1)) % 3
                else:
                    r = 1 - r
                tiles[r * 3 + c].setFocus()
            elif k in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
                next((t for t in self.home.tiles if t.hasFocus()), self.home.tiles[0]).click()
            else:
                return False
            return True
        if cur is self.results_page:
            rp = self.results_page
            moves = {Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0),
                     Qt.Key.Key_Up: (0, -1), Qt.Key.Key_Down: (0, 1)}
            if k in moves:
                if not rp.move(*moves[k]):         # lewo z pierwszego kafelka (Link) = powrót
                    self.go_home()
            elif k in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
                self.open_detail(rp.current_index())
            elif k in (Qt.Key.Key_Escape, Qt.Key.Key_Backspace):
                self.go_home()
            else:
                return False
            return True
        if cur is self.detail:
            if k in (Qt.Key.Key_Left, Qt.Key.Key_Escape, Qt.Key.Key_Backspace):
                self.detail.back_cb()
            elif k in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.pending_net \
                    and self.detail.back_cb == self.back_to_wifi_list:
                self.wifi_connect_chosen()
            elif k == Qt.Key.Key_Down:
                self.detail.scroll_by(40)
            elif k == Qt.Key.Key_Up:
                self.detail.scroll_by(-40)
            else:
                return False
            return True
        if cur is self.msg and k in (Qt.Key.Key_Left, Qt.Key.Key_Escape, Qt.Key.Key_Backspace):
            self.go_home()
            return True
        return False


# ------------------------------------------------------------------ NetworkManager
def _nm(*args, timeout=40):
    """Błąd jako krótki tekst, nigdy z poleceniem: w poleceniu bywa hasło Wi-Fi (opis wyjątku TimeoutExpired go zawiera)."""
    try:
        p = subprocess.run(["nmcli", *args], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return 1, f"NetworkManager nie odpowiedział w {timeout} s"
    except OSError as e:
        return 1, f"nmcli: {e.strerror}"
    return p.returncode, (p.stdout + p.stderr).strip()


def _nm_error(out, pw="", ssid=""):
    """Właściwy błąd z odpowiedzi nmcli: bez dopisku „Hint: use journalctl…” i bez hasła oraz nazwy sieci
    (komunikat trafia do jawnego dziennika; nmcli potrafi powtórzyć w nim odrzuconą wartość)."""
    lines = [ln.strip() for ln in out.splitlines() if ln.strip() and not ln.strip().startswith("Hint:")]
    text = lines[-1] if lines else "?"
    if pw:                                     # co najmniej 5 znaków (WEP), WPA 8
        text = text.replace(pw, "…")
    if len(ssid) >= 5:
        text = text.replace(ssid, "…")
    elif ssid:                                 # krótka nazwa („net”) tylko w cudzysłowie – inaczej psułaby słowa komunikatu
        for q in ("'%s'", '"%s"', "„%s”"):
            text = text.replace(q % ssid, q % "…")
    return text[-200:]


def nm_active_wifi():
    rc, out = _nm("-t", "-f", "GENERAL.CONNECTION", "device", "show", WIFI_IF, timeout=5)
    m = re.search(r"GENERAL.CONNECTION:(.*)", out)
    name = m.group(1).strip() if m else ""
    return None if name in ("", "--", TMP_CON) else name


def nm_connect(n, pw, roam=False):
    """Tymczasowy profil przypięty do wybranego AP (BSSID). Zwraca czas połączenia.
    roam (obchód): bez przypięcia, żeby tester przechodził między punktami, i z powrotem po zerwaniu w miejscu bez zasięgu."""
    prev = nm_active_wifi()
    _nm("connection", "delete", TMP_CON, timeout=10)
    # save no: profil (z hasłem) tylko w pamięci, nie na karcie – po zaniku prądu nic po nim nie zostaje
    args = ["connection", "add", "save", "no", "type", "wifi", "ifname", WIFI_IF, "con-name", TMP_CON,
            "ssid", n["ssid"], *(("connection.autoconnect", "yes", "connection.autoconnect-priority", "100", "connection.autoconnect-retries", "0")
                                 if roam else ("802-11-wireless.bssid", n["bssid"], "connection.autoconnect", "no")),
            "ipv4.may-fail", "no", "ipv6.method", "auto", "ipv6.may-fail", "yes"]
    sec = n["security"]
    if sec.startswith("WPA3"):
        args += ["wifi-sec.key-mgmt", "sae", "wifi-sec.psk", pw]
    elif sec.startswith(("WPA2", "WPA (")):
        args += ["wifi-sec.key-mgmt", "wpa-psk", "wifi-sec.psk", pw]
    elif sec.startswith("WEP"):
        args += ["wifi-sec.key-mgmt", "none", "wifi-sec.wep-key0", pw]
    elif sec.startswith("OWE"):
        args += ["wifi-sec.key-mgmt", "owe"]
    rc, out = _nm(*args, timeout=10)
    if rc != 0:
        _nm("connection", "delete", TMP_CON, timeout=10)     # po przekroczeniu czasu profil mógł jednak powstać
        return {"ok": False, "error": _nm_error(out, pw, n["ssid"]), "prev": prev}
    t0 = time.monotonic()
    rc, out = _nm("--wait", "30", "connection", "up", TMP_CON)
    dt = time.monotonic() - t0
    if rc != 0:
        _nm("connection", "delete", TMP_CON, timeout=10)
        if prev:
            _nm("connection", "up", prev)
        return {"ok": False, "error": _nm_error(out, pw, n["ssid"]), "prev": prev}
    return {"ok": True, "connect_s": dt, "prev": prev}


def nm_restore(prev):
    _nm("connection", "down", TMP_CON, timeout=15)
    _nm("connection", "delete", TMP_CON, timeout=10)
    if prev:
        _nm("connection", "up", prev)
    return True


def main():
    # Pulpit ustawia QT_QPA_PLATFORMTHEME=qt5ct: Qt ładuje wtedy GTK, a GTK przy starcie budzi Xwayland –
    # przy włączaniu testera ok. 2,7 s czekania. Wygląd i tak ustala QSS, więc zwykły motyw (2026-12-19).
    os.environ["QT_QPA_PLATFORMTHEME"] = "generic"
    app = QApplication(sys.argv)
    app.setStyleSheet(QSS)
    f = QFont("DejaVu Sans")
    f.setPixelSize(14)
    app.setFont(f)
    # Autostart + uruchomienie z menu = dwie aplikacje naraz; druga od razu się zamyka
    lock = QLockFile(os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "/tmp", "lantester-gui.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(100):
        sys.exit("Tester sieci jest już uruchomiony.")
    w = App()
    if "--window" in sys.argv:
        w.resize(640, 480)
        w.show()
    else:
        w.showFullScreen()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
