#!/usr/bin/env python3
"""
Tester sieci – interfejs graficzny (PySide6 / Qt 6) na ekran 640×480 PocketTerm35.

Uruchomienie:   python3 /opt/lantester/lan_gui.py            (pełny ekran)
                python3 /opt/lantester/lan_gui.py --window   (okno, do testów)

Sterowanie:
  ekran startowy   1 / 2 / 3 albo dotyk   – LAN / Wi-Fi / Bluetooth
  lista wyników    ↑ ↓ wybór, → lub Enter – szczegóły, R – powtórz, S – zapisz raport
  wszędzie         ← lub Esc – wstecz, Ctrl+Q – zamknij

Testy wykonuje lan_autotest.py jako root (przez regułę sudo z install.sh),
a ten program działa jako zwykły użytkownik i tylko wyświetla wyniki.
"""

import json
import os
import subprocess
import sys
import time

from PySide6.QtCore import QEvent, QProcess, QSize, Qt, QTimer
from PySide6.QtGui import QFont, QFontMetrics, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication, QFrame, QGridLayout, QHBoxLayout, QLabel, QListWidget,
    QListWidgetItem, QMainWindow, QPushButton, QScrollArea, QScroller,
    QSizePolicy, QStackedWidget, QVBoxLayout, QWidget,
)

HERE = os.path.dirname(os.path.abspath(__file__))
IFNAME = "eth0"
AUTO_TEST = True                       # autotest sam startuje po podłączeniu kabla
BASELINE_FILE = "/tmp/lantester-linkup.json"
COUNTER_KEYS = ["rx_crc_errors", "rx_errors", "rx_dropped", "rx_frame_errors",
                "rx_length_errors", "tx_errors", "tx_dropped", "collisions"]
BAT_WARN, BAT_CRIT, BAT_CRIT_V = 10, 5, 3.40   # %, %, V
SHUTDOWN_COUNTDOWN_S = 30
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
                   font-size: 15px; padding: 6px 8px; }}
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
    "carrier_changes": "Zmiany linku", "protocol": "Protokół", "system_name": "Nazwa switcha",
    "system_description": "Opis switcha", "port_id": "ID portu", "port_id_type": "Typ ID portu",
    "port_description": "Opis portu", "pvid": "VLAN portu (PVID)",
    "mgmt_ip": "Adres zarządzania", "capabilities": "Możliwości", "ttl": "TTL",
    "tagged_vlans_seen": "Widoczne tagi VLAN", "servers": "Serwery DHCP",
    "offered": "Oferowane adresy", "probe_s": "Czas sondy [s]", "hosts": "Urządzenia",
    "duplicates": "Konflikty IP", "ip": "Adres IP", "prefix": "Maska (prefiks)",
    "gateway": "Brama", "dns": "Serwery DNS", "dhcp_server": "Serwer DHCP",
    "lease_s": "Dzierżawa [s]", "domain": "Domena", "loss_pct": "Straty [%]",
    "min_ms": "Min [ms]", "avg_ms": "Średnio [ms]", "max_ms": "Maks [ms]",
    "jitter_ms": "Jitter [ms]", "target": "Cel",
    "port_label": "Port", "port_source": "Źródło numeru portu", "stp_bridge": "Most STP (MAC)",
    "stp_port": "Port wg STP", "stp_root": "Most główny STP", "stp_role": "Rola portu STP",
    "stp_version": "Wersja STP", "period": "Okres liczenia",
    "sent": "Wysłano pakietów", "lost_seq": "Zgubione (nr pakietu)",
    "eee_local": "EEE na testerze", "eee_partner": "EEE oferowane przez switch",
}


WORDS = {"yes": "tak", "no": "nie", "on": "wł.", "off": "wył.", "unknown": "nieznany",
         "full": "pełny (full)", "half": "połówkowy (half)"}


def num(v, dec=1):
    """Liczba z polskim przecinkiem."""
    return f"{v:.{dec}f}".replace(".", ",") if isinstance(v, (int, float)) else str(v)


def fmt_dur(s):
    return "< 0,1 s" if not s or s < 0.1 else num(s) + " s"


def fmt_value(v):
    if v is None or v == "" or v == []:
        return "–"
    if isinstance(v, list):
        if v and isinstance(v[0], dict) and "ip" in v[0]:          # lista sąsiadów
            return "\n".join(f"{h['ip']:<16}{h.get('mac', ''):<19}{h.get('vendor', '')}"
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
    _hist = []                                   # (czas, %) z ostatnich 20 min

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
                fcntl.ioctl(fd, 0x0703, cls.BAT_ADDR)          # I2C_SLAVE
                vcell = cls._reg16(fd, 0x02) * 78.125e-6        # V
                soc = cls._reg16(fd, 0x04) / 256.0              # %
                crate = cls._reg16(fd, 0x16)
                crate = (crate - 0x10000 if crate & 0x8000 else crate) * 0.208   # %/h
            finally:
                os.close(fd)
            soc = max(0.0, min(100.0, soc))
            # lekkie wygładzenie, żeby procent nie skakał przy zmianach obciążenia
            if cls._bat and abs(cls._bat["soc"] - soc) < 5:
                soc = cls._bat["soc"] * 0.7 + soc * 0.3
            # własne tempo z historii (stabilniejsze niż chwilowe CRATE z układu,
            # które przez pierwszą godzinę po podłączeniu mocno przesadza)
            cls._hist = [(t, x) for t, x in cls._hist if now - t <= 1200] + [(now, soc)]
            t0, s0 = cls._hist[0]
            span = now - t0
            rate = (soc - s0) / span * 3600 if span >= 300 else None
            cls._bat, cls._bat_ok = {"soc": soc, "v": vcell, "rate": crate,
                                     "rate_avg": rate}, True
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
            c = "#f85149" if b["soc"] < 15 else "#d29922" if b["soc"] < 30 else MUTED
            ra = b.get("rate_avg")
            arrow = " ↑" if (ra if ra is not None else b["rate"]) > 1 else ""
            parts.append(f"<span style='color:{c}'>BAT {b['soc']:.0f}%{arrow}</span>")
        thr = d["thr"]
        if thr:
            if thr & 0x1:                     # podnapięcie teraz
                parts.append("<span style='color:#f85149'>⚡</span>")
            if thr & 0xE:                     # obniżone taktowanie / dławienie / limit temp. teraz
                parts.append("<span style='color:#f85149'>▼</span>")
        return "&nbsp;&nbsp;".join(parts)


class TopBar(QFrame):
    def __init__(self, title, on_back=None):
        super().__init__()
        self.setObjectName("bar")
        self.setFixedHeight(40)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 0, 14, 0)
        if on_back:
            b = QPushButton("‹ Wstecz")
            b.setObjectName("back")
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.clicked.connect(on_back)
            lay.addWidget(b)
        self.title = QLabel(title)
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

    def tick(self):
        if not self.isVisible() and self.clock.text():
            return                            # ukryte strony nie czytają /proc
        self.clock.setText(time.strftime("%H:%M"))
        self.sys.setText(SysStats.html())
        b = SysStats._bat
        if b:
            r = b.get("rate_avg")
            if r is None:
                tail = "tempo: liczę (ok. 5 min)…"
            elif r < -0.5:
                h = b["soc"] / -r
                tail = f"{r:+.0f} %/h · zostało ok. {int(h)} h {int(h % 1 * 60):02d} min"
            elif r > 0.5:
                tail = f"{r:+.0f} %/h · ładowanie"
            else:
                tail = "bez zmian"
            v = f"{b['v']:.2f}".replace(".", ",")
            self.sys.setToolTip(f"Bateria {v} V · {b['soc']:.0f}%\n{tail}")

    def showEvent(self, e):
        super().showEvent(e)
        self.tick()


class Footer(QFrame):
    def __init__(self, text):
        super().__init__()
        self.setObjectName("foot")
        self.setFixedHeight(28)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 0, 14, 0)
        lab = QLabel(text)
        lab.setStyleSheet(f"font-family:'{MONO}'; font-size:11px; color:{MUTED};")
        lay.addWidget(lab)


def page(*widgets, stretch_index=None):
    w = QWidget()
    w.setObjectName("page")
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(0)
    for i, x in enumerate(widgets):
        lay.addWidget(x, 1 if i == stretch_index else 0)
    return w


def touch_scroll(widget):
    QScroller.grabGesture(widget.viewport() if hasattr(widget, "viewport") else widget,
                          QScroller.ScrollerGestureType.LeftMouseButtonGesture)


# ------------------------------------------------------------------ ekrany
class HomePage(QWidget):
    def __init__(self, app):
        super().__init__()
        self.setObjectName("page")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(TopBar("Tester sieci"))
        grid = QHBoxLayout()
        grid.setContentsMargins(16, 18, 16, 18)
        grid.setSpacing(14)
        self.tiles = []
        for key, name, sub, cb in (("1", "LAN", "eth0 · autotest L1–L4", app.start_lan),
                                   ("2", "Wi-Fi", "w przygotowaniu", lambda: app.soon("Wi-Fi")),
                                   ("3", "Bluetooth", "w przygotowaniu",
                                    lambda: app.soon("Bluetooth"))):
            b = QPushButton(f"{name}\n")
            b.setObjectName("tile")
            b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
            b.clicked.connect(cb)
            inner = QVBoxLayout(b)
            k = QLabel(key)
            k.setStyleSheet(f"color:{MUTED}; font:13px '{MONO}'; background:transparent;")
            inner.addWidget(k, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            inner.addStretch()
            s = QLabel(sub)
            s.setAlignment(Qt.AlignmentFlag.AlignCenter)
            s.setStyleSheet(f"color:{MUTED}; font-size:12px; background:transparent;")
            inner.addWidget(s)
            grid.addWidget(b)
            self.tiles.append(b)
        lay.addLayout(grid, 1)
        lay.addWidget(Footer("1–3 lub dotyk: wybór trybu · Ctrl+Q: zamknij"))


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
        lay.addWidget(self.value)
        for w in (self.layer, self.status, self.name, self.value):
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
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
        w = self.width() - 20 if self.width() > 100 else 132   # 20 = marginesy kafelka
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
        self.state.setStyleSheet(f"color:{MUTED}; font-size:12px;")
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
        hint = QLabel("strzałki: wybór  Enter: szczegóły  Esc: wstecz")
        hint.setStyleSheet(f"font-family:'{MONO}'; font-size:11px; color:{MUTED};")
        fl.addWidget(hint, 1)
        self.save_btn = QPushButton("Zapisz (S)")
        self.save_btn.clicked.connect(app.save_report)
        self.again_btn = QPushButton("Powtórz (R)")
        self.again_btn.clicked.connect(app.start_lan)
        for b in (self.save_btn, self.again_btn):
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setStyleSheet("font-size:12px; padding:4px 12px;")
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
        for r in range(rows):
            self.grid.setRowStretch(r, 1)
        for c in range(self.COLS):
            self.grid.setColumnStretch(c, 1)
        if self.tiles:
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
        """Przesuwa zaznaczenie po siatce. Zwraca False, gdy wyjście poza lewą krawędź."""
        if not self.tiles:
            return True
        i = self.current_index()
        c, r = i % self.COLS, i // self.COLS
        if dx < 0 and c == 0:
            return False
        j = i + dx + dy * self.COLS
        if 0 <= j < len(self.tiles) and (dy or j // self.COLS == r):
            self.tiles[j].setFocus()
        return True


class DetailPage(QWidget):
    def __init__(self, app):
        super().__init__()
        self.setObjectName("page")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.bar = TopBar("", on_back=app.go_results)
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
        lay.addWidget(Footer("↑↓ przewijanie   ← / Esc: kafelki"))

    def show_result(self, layer, name, r):
        self.bar.title.setText(name)
        while self.hl.count():
            w = self.hl.takeAt(0).widget()
            if w:
                w.deleteLater()
        self.hl.addWidget(pill(r["status"]))
        info = QLabel(f"Warstwa {layer[1:]} · {r['summary']} · {fmt_dur(r.get('duration_s'))}")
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
            kl.setStyleSheet(f"color:{MUTED};")
            kl.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            vl = QLabel(fmt_value(v))
            vl.setWordWrap(True)
            vl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            vl.setStyleSheet(f"font:13px '{MONO}';")
            if k == "hosts":                       # długa lista: pod spodem, na całą szerokość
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


class MessagePage(QWidget):
    def __init__(self, app):
        super().__init__()
        self.setObjectName("page")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.bar = TopBar("", on_back=app.go_home)
        lay.addWidget(self.bar)
        self.text = QLabel()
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
        self.setCentralWidget(self.stack)
        self.home = HomePage(self)
        self.results_page = ResultsPage(self)
        self.detail = DetailPage(self)
        self.msg = MessagePage(self)
        for p in (self.home, self.results_page, self.detail, self.msg):
            self.stack.addWidget(p)

        self.plan, self.results = [], {}
        self.proc, self.t0, self.done_s = None, 0.0, None
        self.aborted = False
        self.buf = ""
        self.ticker = QTimer(self)
        self.ticker.timeout.connect(self.update_state)

        QShortcut(QKeySequence("Ctrl+Q"), self, self.close)
        QApplication.instance().installEventFilter(self)

        # komunikat na wierzchu (link, bateria, wyłączanie)
        self.overlay = QLabel(self)
        self.overlay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.overlay.setWordWrap(True)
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
        log_event("start aplikacji" + (f" · bateria {b['soc']:.0f}% {b['v']:.2f} V" if b else ""))
        self.wait_ip_until = None
        self.link_timer = QTimer(self)
        self.link_timer.timeout.connect(self.check_link)
        self.link_timer.start(1000)

        # pilnowanie baterii
        self.bat_streak, self.bat_warned, self.snooze_until = 0, False, 0.0
        self.shutdown_left = None
        self.bat_timer = QTimer(self)
        self.bat_timer.timeout.connect(self.check_battery)
        self.bat_timer.start(10_000)
        self.sd_timer = QTimer(self)
        self.sd_timer.timeout.connect(self.shutdown_tick)

        self.go_home()

    # --- komunikat na wierzchu
    def show_overlay(self, text, ms=4000, danger=False):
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

    def _running(self):
        return self.proc is not None and self.proc.state() != QProcess.ProcessState.NotRunning

    def check_link(self):
        up = self._carrier()
        if up and not self.link_up:
            self._write_baseline("od podłączenia kabla")
            log_event("link w górę")
            self.wait_ip_until = time.monotonic() + 15
            if AUTO_TEST:
                self.show_overlay("Link wykryty\nczekam na adres IP, potem autotest…", 0)
        elif up and self._carrier_changes() != self.base_cc:
            self._write_baseline("od podłączenia kabla")      # link „mrugnął” przy negocjacji
        elif not up and self.link_up:
            log_event("link w dół")
            self.wait_ip_until = None
            if self._running():
                self.aborted = True
                self.proc.terminate()          # SIGTERM – sudo przekaże go do silnika
                self.show_overlay("Kabel odłączony – test przerwany", 3000)
            else:
                self.show_overlay("Kabel odłączony\npodłącz kolejne gniazdo", 3000)
        self.link_up = up
        if self.wait_ip_until and (self._has_ipv4() or time.monotonic() > self.wait_ip_until):
            self.wait_ip_until = None
            self.overlay.hide()
            if AUTO_TEST and not self._running() and self.shutdown_left is None:
                self.start_lan()

    # --- bateria
    def check_battery(self):
        b = SysStats.battery()
        if not b:
            return
        ra = b.get("rate_avg")
        if ra is not None and ra > 0.5:                       # ładowanie
            self.bat_streak = 0
            if b["soc"] > BAT_WARN + 5:
                self.bat_warned = False
            return
        if b["soc"] <= BAT_WARN and not self.bat_warned:
            self.bat_warned = True
            log_event(f"ostrzeżenie: bateria {b['soc']:.0f}% {b['v']:.2f} V")
            self.show_overlay(f"Bateria {b['soc']:.0f}%\npodłącz ładowarkę", 8000, danger=True)
        crit = b["soc"] <= BAT_CRIT or b["v"] <= BAT_CRIT_V
        self.bat_streak = self.bat_streak + 1 if crit else 0
        if (self.bat_streak >= 3 and self.shutdown_left is None
                and time.monotonic() > self.snooze_until):
            self.shutdown_left = SHUTDOWN_COUNTDOWN_S
            log_event(f"odliczanie do wyłączenia: bateria {b['soc']:.0f}% {b['v']:.2f} V")
            self.sd_timer.start(1000)
            self.shutdown_tick()

    def shutdown_tick(self):
        if self.shutdown_left is None:
            return
        if self.shutdown_left <= 0:
            self.sd_timer.stop()
            self.show_overlay("Wyłączam system…", 0, danger=True)
            log_event("wyłączam system (pusta bateria)")
            QApplication.processEvents()
            r = subprocess.run(["sudo", "-n", "/usr/bin/systemctl", "poweroff"],
                               capture_output=True)
            if r.returncode != 0:
                subprocess.Popen(["systemctl", "poweroff"])
            return
        self.show_overlay(f"Bateria prawie pusta\nwyłączam system za {self.shutdown_left} s"
                          "  ·  Esc: anuluj", 0, danger=True)
        self.shutdown_left -= 1

    def cancel_shutdown(self):
        log_event("wyłączanie anulowane (Esc)")
        self.sd_timer.stop()
        self.shutdown_left = None
        self.snooze_until = time.monotonic() + 300            # wróci za 5 min
        self.bat_streak = 0
        self.show_overlay("Wyłączanie anulowane\npodłącz ładowarkę", 3000, danger=True)

    # --- nawigacja
    def go_home(self):
        self.stack.setCurrentWidget(self.home)
        self.home.tiles[0].setFocus()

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
        self.detail.show_result(layer, name, r)
        self.stack.setCurrentWidget(self.detail)

    # --- autotest
    def start_lan(self):
        if self.proc and self.proc.state() != QProcess.ProcessState.NotRunning:
            self.go_results()
            return
        self.plan, self.results, self.buf, self.done_s = [], {}, "", None
        self.results_page.set_rows([], {})
        self.results_page.save_btn.setEnabled(False)
        self.results_page.again_btn.setEnabled(False)
        self.go_results()
        self.proc = QProcess(self)
        self.proc.setProcessChannelMode(QProcess.ProcessChannelMode.SeparateChannels)
        self.proc.readyReadStandardOutput.connect(self.on_output)
        self.proc.finished.connect(self.on_finished)
        self.t0 = time.monotonic()
        self.ticker.start(500)
        self.update_state()
        self.proc.start("sudo", ["-n", "/usr/bin/python3", ENGINE, "--stream"])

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
            elif msg.get("type") == "done":
                self.done_s = msg.get("duration_s")
            self.results_page.set_rows(self.plan, self.results)
        self.update_state()

    def on_finished(self, code, _status):
        self.ticker.stop()
        err = bytes(self.proc.readAllStandardError()).decode(errors="replace").strip()
        self.results_page.again_btn.setEnabled(True)
        self.results_page.save_btn.setEnabled(bool(self.results))
        if self.aborted:
            self.aborted = False
            self.results_page.state.setText("przerwany – kabel odłączony")
            return
        if code != 0 and not self.results:
            hint = ("Brak uprawnień do uruchomienia testów.\nUruchom ponownie install.sh."
                    if "password" in err.lower() or "sudo" in err.lower() else err[-300:])
            self.results_page.state.setText("Autotest nie wystartował")
            self.msg.bar.title.setText("LAN · błąd")
            self.msg.text.setText(hint or f"Silnik testów zakończył się kodem {code}.")
            self.stack.setCurrentWidget(self.msg)
            return
        self.update_state()

    def update_state(self):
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
        self.results_page.state.setText(head + tail)

    def save_report(self):
        if not self.results:
            return
        os.makedirs(REPORT_DIR, exist_ok=True)
        path = os.path.join(REPORT_DIR, time.strftime("lan_%Y%m%d_%H%M%S.json"))
        data = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "duration_s": self.done_s,
                "results": [self.results.get(i) for i in range(len(self.plan))]}
        with open(path, "w") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        self.results_page.state.setText("Zapisano: " + path.replace(os.path.expanduser("~"), "~"))

    # --- klawiatura (filtr na całą aplikację: listy i przyciski nie "zjadają" klawiszy)
    def eventFilter(self, obj, e):
        if e.type() == QEvent.Type.KeyPress and self.isActiveWindow():
            return self.handle_key(e)
        return False

    def handle_key(self, e):
        k, cur = e.key(), self.stack.currentWidget()
        if self.shutdown_left is not None and k == Qt.Key.Key_Escape:
            self.cancel_shutdown()
            return True
        if cur is self.home:
            idx = {Qt.Key.Key_1: 0, Qt.Key.Key_2: 1, Qt.Key.Key_3: 2}.get(k)
            if idx is not None:
                self.home.tiles[idx].click()
            elif k in (Qt.Key.Key_Left, Qt.Key.Key_Right):
                tiles = self.home.tiles
                i = next((n for n, t in enumerate(tiles) if t.hasFocus()), 0)
                tiles[(i + (1 if k == Qt.Key.Key_Right else -1)) % 3].setFocus()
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
                if not rp.move(*moves[k]):
                    self.go_home()
            elif k in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
                self.open_detail(rp.current_index())
            elif k in (Qt.Key.Key_Escape, Qt.Key.Key_Backspace):
                self.go_home()
            elif k == Qt.Key.Key_R and rp.again_btn.isEnabled():
                self.start_lan()
            elif k == Qt.Key.Key_S:
                self.save_report()
            else:
                return False
            return True
        if cur is self.detail:
            if k in (Qt.Key.Key_Left, Qt.Key.Key_Escape, Qt.Key.Key_Backspace):
                self.go_results()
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


def main():
    app = QApplication(sys.argv)
    app.setStyleSheet(QSS)
    f = QFont("DejaVu Sans")
    f.setPixelSize(14)
    app.setFont(f)
    w = App()
    if "--window" in sys.argv:
        w.resize(640, 480)
        w.show()
    else:
        w.showFullScreen()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
