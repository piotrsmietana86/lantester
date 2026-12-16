#!/bin/bash
# Raport z testera do prywatnego repozytorium: stan systemu, autotest, zrzut ekranu.
# Użycie:  bash ~/lantester/report.sh  ["opis, co sprawdzałeś"]
set -u
CFG="$HOME/.config/lantester/raporty_repo"
[ -f "$CFG" ] || { echo "Najpierw: bash ~/lantester/report_setup.sh"; exit 1; }
REPO=$(cat "$CFG")
/usr/bin/python3 "$(dirname "$(readlink -f "$0")")/sejf.py" >/dev/null && SEJF=0 || SEJF=$?
[ "$SEJF" = 1 ] && { echo "Dane są zaszyfrowane – najpierw podaj PIN w aplikacji (klawisz B na ekranie głównym)."; exit 1; }
DIR="$HOME/lantester-raporty"
SRC="$(dirname "$(readlink -f "$0")")"
NOTE="${1:-}"

if [ ! -d "$DIR/.git" ]; then
  git clone -q "git@github-raporty:$REPO.git" "$DIR" || { echo "Nie mogę sklonować $REPO – czy klucz jest dodany z prawem zapisu?"; exit 1; }
fi
# bez wejścia do repo raportów dalsze „git add/commit/push” poszłyby w bieżącym folderze (np. w kopii publicznego repo)
cd "$DIR" || { echo "Nie mogę wejść do $DIR"; exit 1; }
git pull -q --rebase 2>/dev/null || true

STAMP=$(date +%Y%m%d_%H%M%S)
OUT="raporty/$STAMP"
mkdir -p "$OUT"
echo "== Raport $STAMP"

{
  echo "# lan-tester · $(date '+%Y-%m-%d %H:%M:%S')"
  [ -n "$NOTE" ] && echo "Notatka: $NOTE"
  echo; echo "## Wersja programu"; git -C "$SRC" log -1 --format='%h %cd %s' --date=iso 2>&1
  echo; echo "## System"; uname -a; grep PRETTY_NAME /etc/os-release; uptime
  echo; echo "## Temperatura / dławienie"; vcgencmd measure_temp 2>&1; vcgencmd get_throttled 2>&1
  echo; echo "## Bateria (MAX17048)"
  python3 - <<'PY' 2>&1
import os, fcntl
try:
    fd = os.open("/dev/i2c-1", os.O_RDWR); fcntl.ioctl(fd, 0x0703, 0x36)
    def r(reg):
        os.write(fd, bytes([reg])); b = os.read(fd, 2); return (b[0] << 8) | b[1]
    v, s, c = r(0x02) * 78.125e-6, r(0x04) / 256, r(0x16)
    c = (c - 0x10000 if c & 0x8000 else c) * 0.208
    print(f"{v:.3f} V · {s:.1f} % · CRATE {c:+.1f} %/h")
except OSError as e:
    print("brak odczytu:", e)
PY
  echo; echo "## Bateria – ostatnie 24 h (co 5 min)"; tail -n 289 "$HOME/.local/state/lantester/battery.csv" 2>&1
  echo; echo "## Dziennik zdarzeń aplikacji (ostatnie)"; tail -25 "$HOME/.local/state/lantester/events.log" 2>&1
  echo; echo "## Poprzednie uruchomienie – koniec logu systemu"; journalctl -b -1 -n 15 --no-pager 2>&1
  echo; echo "## Uruchomienia systemu"; journalctl --list-boots --no-pager 2>&1 | tail -5
  echo "trwały dziennik: $( [ -d /var/log/journal ] && echo tak || echo nie )"
  echo; echo "## Ethernet"; ethtool eth0 2>&1 | grep -E "Speed|Duplex|Link detected|Auto-neg"
  sudo -n ethtool --show-eee eth0 2>/dev/null | head -3 || ethtool --show-eee eth0 2>&1 | head -3
  ip -br addr; nmcli -t -f DEVICE,STATE,CONNECTION dev 2>&1
  echo; echo "## dmesg (eth/goodix/i2c, ostatnie)"; sudo -n dmesg 2>/dev/null | grep -iE "bcmgenet|eth0|goodix|i2c" | tail -15 || echo "(brak uprawnień do dmesg)"
  echo; echo "## Ostatnie błędy systemu"; journalctl -b -p err -n 15 --no-pager 2>&1
} > "$OUT/system.txt" 2>&1

echo "== Autotest"
sudo -n /usr/bin/python3 /opt/lantester/lan_autotest.py --stream > "$OUT/autotest.jsonl" 2> "$OUT/autotest.err" \
  || echo "autotest zakończony z błędem (szczegóły w autotest.err)"
[ -s "$OUT/autotest.err" ] || rm -f "$OUT/autotest.err"

echo "== Skan Wi-Fi i Bluetooth"
WIFI_BYLO=$(nmcli radio wifi 2>/dev/null || true)      # na co dzień Wi-Fi jest wyłączone – włącz na czas pomiaru
if [ "$WIFI_BYLO" = "disabled" ]; then
  sudo -n nmcli radio wifi on || true
  for _ in $(seq 20); do nmcli -t -f DEVICE,STATE device | grep -q '^wlan0:connected' && break; sleep 1; done
fi
sudo -n /usr/bin/python3 /opt/lantester/radio_autotest.py --wifi-scan > "$OUT/wifi_skan.json" 2>/dev/null || rm -f "$OUT/wifi_skan.json"
sudo -n /usr/bin/python3 /opt/lantester/radio_autotest.py --wifi-stream > "$OUT/wifi_autotest.jsonl" 2>/dev/null || true
if [ "$WIFI_BYLO" = "disabled" ]; then sudo -n nmcli radio wifi off || true; fi
sudo -n /usr/bin/python3 /opt/lantester/radio_autotest.py --bt-scan 2>/dev/null | tail -n 1 > "$OUT/bt_skan.json"; [ -s "$OUT/bt_skan.json" ] || rm -f "$OUT/bt_skan.json"

echo "== Zrzut ekranu"
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
if [ -z "${WAYLAND_DISPLAY:-}" ]; then
  WAYLAND_DISPLAY=$(ls "$XDG_RUNTIME_DIR" 2>/dev/null | grep -E '^wayland-[0-9]+$' | head -1)
  export WAYLAND_DISPLAY
fi
if command -v grim >/dev/null && [ -n "$WAYLAND_DISPLAY" ]; then
  grim "$OUT/ekran.png" 2>/dev/null || echo "   zrzut się nie udał"
else
  echo "   brak grim albo sesji graficznej – pomijam"
fi

# zostaw ostatnie 40 raportów
ls -1d raporty/*/ 2>/dev/null | sort | head -n -40 | xargs -r git rm -rq --
cp "$HOME/.local/state/lantester/battery.csv" "$OUT/battery.csv" 2>/dev/null || true
rm -rf latest && cp -r "$OUT" latest

git add -A
git -c user.name="lan-tester" -c user.email="lan-tester@localhost" commit -qm "Raport $STAMP${NOTE:+ – $NOTE}"
if git push -q; then
  echo "== Wysłano: $REPO  ($OUT)"
else
  echo "== Nie udało się wysłać – sprawdź klucz (Allow write access) i internet"
  exit 1
fi
