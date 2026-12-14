#!/usr/bin/env python3
"""Próba baterii: czeka na odłączenie ładowarki, potem co 10 min robi test LAN bez budzenia ekranu, aż system się zamknie.

Ekran gasi aplikacja (3 min bez dotykania), ona też wyłącza system przy pustej baterii. Uruchamiać jako usługę:
  sudo systemd-run --unit=test-baterii --uid=piotr -E XDG_RUNTIME_DIR=/run/user/1000 -E WAYLAND_DISPLAY=wayland-0 \
       /usr/bin/python3 ~/lantester/testy/test_baterii.py
Wynik: ~/.local/state/lantester/proba_baterii_*.csv (bez danych sieci)
  --co S      odstęp testów w sekundach (600)      --od-razu   nie czeka na odłączenie ładowarki
"""
import argparse
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, "/opt/lantester")
from battery_log import battery, running  # noqa: E402

TEST = ["sudo", "-n", "/usr/bin/python3", "/opt/lantester/lan_autotest.py", "--stream"]
DROP_V = 0.06                          # tyle spada napięcie po odłączeniu ładowarki
LAST_SOC = 6                           # zapas, gdyby aplikacja nie działała (ona wyłącza przy 8%)


def read():
    """Średnia z 5 odczytów napięcia – pojedynczy potrafi skoczyć."""
    got = []
    for _ in range(20):
        try:
            got.append(battery())
        except OSError:
            pass
        if len(got) == 5:
            break
        time.sleep(0.4)
    if not got:
        return None
    return got[-1][0], sum(g[1] for g in got) / len(got), got[-1][2]


def screen():
    try:
        out = subprocess.run(["wlopm"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return "?"
    return "0" if " off" in out else "1" if " on" in out else "?"


def lan_test():
    t0, res = time.monotonic(), []
    try:
        out = subprocess.run(TEST, capture_output=True, text=True, timeout=120).stdout
    except subprocess.SubprocessError:
        return "nie dokończony", round(time.monotonic() - t0)
    for line in out.splitlines():
        try:
            m = json.loads(line)
        except json.JSONDecodeError:
            continue
        if m.get("type") == "result":
            res.append((m["status"], m["name"]))
    bad = [f"{n}: {s}" for s, n in res if s not in ("OK", "POMINIĘTO")]
    return f"{sum(s == 'OK' for s, _ in res)}/{len(res)} OK" + "".join("; " + b for b in bad), round(time.monotonic() - t0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--co", type=int, default=600)
    ap.add_argument("--od-razu", action="store_true")
    a = ap.parse_args()
    path = os.path.expanduser(time.strftime("~/.local/state/lantester/proba_baterii_%Y%m%d_%H%M.csv"))
    with open(path, "a") as f:
        def row(what, b, text=""):
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')},{what},{b[0]:.1f},{b[1]:.3f},{b[2]:+.1f},{screen()},{text}\n")
            f.flush()
            os.fsync(f.fileno())
        f.write("czas,co,proc,napiecie_V,crate_proc_h,ekran,wynik\n")
        base = read() or (0, 4.1, 0)
        row("czeka", base)
        low = 0
        while not a.od_razu and low < 3:
            time.sleep(5)
            b = read()
            if b:
                low = low + 1 if b[1] < base[1] - DROP_V else 0
        row("start", read() or base)
        start = time.monotonic()
        nxt, minute, up, empty = start + a.co, start + 60, 0, 0
        while up < 3:
            time.sleep(max(0, min(nxt, minute) - time.monotonic()))
            b = read()
            if not b:
                minute += 60
                continue
            if time.monotonic() >= nxt:
                nxt += a.co
                row("przed", b)
                text, s = lan_test()
                b = read() or b
                row("test", b, f"{text}; {s} s")
            if time.monotonic() >= minute:
                minute += 60
                row("pomiar", b)
                up = up + 1 if b[2] > 5 else 0                     # ładowarka wróciła
                empty = empty + 1 if b[0] <= LAST_SOC else 0
                if empty >= 3 and not running("/opt/lantester/lan_gui.py"):
                    row("wyłączam", b)
                    subprocess.run(["sudo", "-n", "systemctl", "poweroff"])
                    return
        row("koniec", b, "ładowarka")


if __name__ == "__main__":
    main()
