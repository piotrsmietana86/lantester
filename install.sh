#!/bin/bash
# Instalator testera sieci (PocketTerm35 / Raspberry Pi 4).
# Uruchom w folderze z plikami lan_autotest.py, lan_gui.py i install.sh:
#     bash install.sh
set -e
cd "$(dirname "$0")"
USR="${SUDO_USER:-$USER}"
DEST=/opt/lantester

for f in system/firewall.nft lan_autotest.py lan_gui.py radio_autotest.py battery_log.py pomiary.py dlugi_ping.py predkosc.py nagrywanie.py raport_pdf.py cele.py sejf.py adres.py spis.py nazwy.py uslugi.py producenci.py rodzaj.py czuwanie.py zniknelo.py czas.py wiek.py izolacja.py obchod.py aktualizacje.py; do
  [ -f "$f" ] || { echo "Brak pliku $f w tym folderze."; exit 1; }
done

echo "== 1/6 Pakiety (Qt dla Pythona i narzędzia sieciowe)"
sudo apt-get update -qq
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y \
  python3-pyside6.qtwidgets ethtool lldpd arp-scan nmap tcpdump iputils-ping fonts-dejavu-core curl ieee-data iw bluez rfkill wlopm iperf3 gocryptfs iputils-arping avahi-utils
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends smbclient    # foldery bez hasła (Usługi)

echo "== 2/6 Program do $DEST (właściciel root, żeby nikt go nie podmienił)"
sudo install -d -o root -g root -m 755 "$DEST"
sudo install -o root -g root -m 644 lan_autotest.py lan_gui.py radio_autotest.py battery_log.py pomiary.py dlugi_ping.py predkosc.py nagrywanie.py raport_pdf.py cele.py sejf.py adres.py spis.py nazwy.py uslugi.py producenci.py rodzaj.py czuwanie.py zniknelo.py czas.py wiek.py izolacja.py obchod.py aktualizacje.py "$DEST/"
# skompilowany kod obok (użytkownik nie może zapisać __pycache__ w /opt) – aplikacja nie kompiluje modułów przy każdym starcie
sudo python3 -m compileall -q "$DEST" >/dev/null || true

echo "== 3/6 Zgoda sudo tylko na silnik testów, bez hasła"
SUDO_TMP=$(mktemp)
RULE="$USR ALL=(root) NOPASSWD: /usr/bin/python3 $DEST/lan_autotest.py --stream"
RULE2="$USR ALL=(root) NOPASSWD: /usr/bin/systemctl poweroff"     # wyłączenie przy pustej baterii
R="$USR ALL=(root) NOPASSWD: /usr/bin/python3 $DEST/radio_autotest.py"
RULE3="$USR ALL=(root) NOPASSWD: /usr/bin/python3 $DEST/lan_autotest.py --blink"   # dioda portu w switchu
RULE4="$USR ALL=(root) NOPASSWD: /usr/bin/python3 $DEST/lan_autotest.py --tdr"     # pomiar kabla bez linku
RULE5="$USR ALL=(root) NOPASSWD: /usr/bin/python3 $DEST/lan_autotest.py --discover-full"   # sieć bez DHCP: szukanie dalej
RULE6="$USR ALL=(root) NOPASSWD: /usr/bin/python3 $DEST/lan_autotest.py --discover-quick"  # Y na liście Sąsiedzi: inna adresacja
RULE7="$USR ALL=(root) NOPASSWD: /usr/bin/python3 $DEST/lan_autotest.py --l2-live"  # rozgłoszenia na żywo (Switch, L)
RULE10="$USR ALL=(root) NOPASSWD: /usr/bin/python3 $DEST/lan_autotest.py --vlan"  # test w VLAN-ach (VLAN, L)
RULE9="$USR ALL=(root) NOPASSWD: /usr/bin/python3 $DEST/lan_autotest.py --mtr"  # trasa z jakością przeskoków (Internet, X)
RULE11="$USR ALL=(root) NOPASSWD: /usr/bin/python3 $DEST/zniknelo.py \"\""  # „Co zniknęło?” (lista Sąsiedzi)
RULE8="$USR ALL=(root) NOPASSWD: /usr/bin/python3 $DEST/czuwanie.py \"\""  # czuwanie (Brama, X)
printf '%s\n' "$RULE" "$RULE2" "$RULE3" "$RULE4" "$RULE5" "$RULE6" "$RULE7" "$RULE8" "$RULE9" "$RULE10" "$RULE11" "$R --wifi-scan" "$R --wifi-stream" "$R --bt-scan" \
  "$USR ALL=(root) NOPASSWD: /usr/bin/nmcli radio wifi on" "$USR ALL=(root) NOPASSWD: /usr/bin/nmcli radio wifi off" \
  "$USR ALL=(root) NOPASSWD: /usr/sbin/rfkill block bluetooth" "$USR ALL=(root) NOPASSWD: /usr/sbin/rfkill unblock bluetooth" \
  "$USR ALL=(root) NOPASSWD: /usr/bin/tcpdump -i eth0 -Z $USR -B 65536 -n -U -w -" \
  "$USR ALL=(root) NOPASSWD: /usr/bin/python3 $DEST/adres.py --apply" "$USR ALL=(root) NOPASSWD: /usr/bin/python3 $DEST/adres.py --clear" \
  "$USR ALL=(root) NOPASSWD: /usr/bin/python3 $DEST/aktualizacje.py --check" "$USR ALL=(root) NOPASSWD: /usr/bin/python3 $DEST/aktualizacje.py --install" \
  "$USR ALL=(root) NOPASSWD: /usr/bin/systemctl reboot" \
  "$USR ALL=(root) NOPASSWD: /usr/bin/python3 $DEST/adres.py --alias" "$USR ALL=(root) NOPASSWD: /usr/bin/python3 $DEST/adres.py --alias-clear" \
  > "$SUDO_TMP"
# Sprawdzenie PRZED podmianą: plik z błędem w /etc/sudoers.d wyłącza całe sudo, a Pi nie ma hasła roota
if ! sudo visudo -cf "$SUDO_TMP" >/dev/null; then
  rm -f "$SUDO_TMP"
  echo "BŁĄD: nowe reguły sudo są niepoprawne – zostają poprzednie."
  exit 1
fi
# nazwa z kropką: sudo pomija taki plik, dopóki mv go nie podmieni w całości
sudo install -o root -g root -m 440 "$SUDO_TMP" /etc/sudoers.d/lantester.nowy
sudo mv /etc/sudoers.d/lantester.nowy /etc/sudoers.d/lantester
rm -f "$SUDO_TMP"

echo "== 4/6 Bazy producentów kart sieciowych (IEEE + Wireshark, odświeżane co 7 dni)"
UA="Mozilla/5.0 (X11; Linux aarch64) lantester/1.0"
fetch() {   # fetch URL CEL MIN_ROZMIAR WZORZEC
  if [ -n "$(find "$2" -mtime -7 2>/dev/null)" ]; then echo "   $(basename "$2"): aktualna"; return; fi
  local TMP; TMP=$(mktemp)
  if curl -fsSL -A "$UA" --max-time 180 -o "$TMP" "$1" \
     && [ "$(stat -c %s "$TMP")" -gt "$3" ] && grep -q "$4" "$TMP"; then
    sudo install -D -o root -g root -m 644 "$TMP" "$2"
    echo "   $(basename "$2"): pobrano $(grep -vc '^#' "$2") wierszy"
  else
    echo "   $(basename "$2"): nie udało się pobrać (zostaje poprzednia / zapasowa)"
  fi
  rm -f "$TMP"
}
fetch https://standards-oui.ieee.org/oui/oui.csv     "$DEST/ieee/oui.csv"   1000000 "Espressif"
fetch https://standards-oui.ieee.org/oui28/mam.csv   "$DEST/ieee/mam.csv"   100000  "MA-M"
fetch https://standards-oui.ieee.org/oui36/oui36.csv "$DEST/ieee/oui36.csv" 100000  "MA-S"
fetch https://www.wireshark.org/download/automated/data/manuf "$DEST/manuf" 500000 "Raspberry"

getent group i2c >/dev/null && sudo usermod -aG i2c "$USR"   # odczyt baterii (MAX17048) bez roota

# EEE (oszczędzanie energii na łączu) w karcie Raspberry Pi 4 gubi pojedyncze pakiety
# przez kilka sekund po podłączeniu kabla – fałszywe straty w testach. Wyłączamy na stałe
# w config.txt (działa od następnego startu). Reguła udev działała za wcześnie (karta
# jeszcze niegotowa, błąd 76) – usuwana. Wpis zaraz po ostatnim [all], przed nakładkami,
# bo dtparam po dtoverlay dotyczy najpierw tej nakładki.
sudo rm -f /etc/udev/rules.d/70-lantester-eee.rules
BOOTCFG=/boot/firmware/config.txt
if [ -f "$BOOTCFG" ] && ! grep -q '^dtparam=eee=off' "$BOOTCFG"; then
  NEWCFG=$(mktemp)
  awk '{ l[NR] = $0; if ($0 ~ /^\[all\]/) n = NR }
       END { for (i = 1; i <= NR; i++) { print l[i]; if (i == n) print "dtparam=eee=off" }
             if (!n) print "[all]\ndtoverlay=\ndtparam=eee=off" }' "$BOOTCFG" > "$NEWCFG"
  if grep -q '^dtparam=eee=off' "$NEWCFG" && [ "$(wc -l < "$NEWCFG")" -gt "$(wc -l < "$BOOTCFG")" ]; then
    sudo cp "$BOOTCFG" "$BOOTCFG.przed-eee"
    sudo cp "$NEWCFG" "$BOOTCFG.nowy" && sudo sync && sudo mv "$BOOTCFG.nowy" "$BOOTCFG" && sudo sync
    echo "   EEE wyłączone na stałe w config.txt (od następnego startu)"
  fi
  rm -f "$NEWCFG"
fi
# Zielona dioda = bicie serca przez cały czas działania systemu (domyślnie mruga tylko przy zapisie na kartę,
# więc przy zgaszonym ekranie wyglądała na wyłączony tester). Brak mrugania = system zamknięty, można 2× przycisk.
if [ -f "$BOOTCFG" ] && grep -q '^dtparam=eee=off' "$BOOTCFG" && ! grep -q '^dtparam=act_led_trigger=' "$BOOTCFG"; then
  NEWCFG=$(mktemp)
  awk '{ print } /^dtparam=eee=off/ { print "dtparam=act_led_trigger=heartbeat" }' "$BOOTCFG" > "$NEWCFG"
  if grep -q '^dtparam=act_led_trigger=heartbeat' "$NEWCFG" && [ "$(wc -l < "$NEWCFG")" -gt "$(wc -l < "$BOOTCFG")" ]; then
    sudo cp "$NEWCFG" "$BOOTCFG.nowy" && sudo sync && sudo mv "$BOOTCFG.nowy" "$BOOTCFG" && sudo sync
    echo "   zielona dioda: bicie serca (config.txt)"
  fi
  rm -f "$NEWCFG"
fi
echo heartbeat | sudo tee /sys/class/leds/ACT/trigger >/dev/null 2>&1 || true
if sudo ethtool --show-eee eth0 2>/dev/null | grep -q "EEE status: enabled"; then
  echo "   wyłączam EEE na eth0 (łącze przez chwilę się rozłączy)"
  sudo ethtool --set-eee eth0 eee off || true
fi

# Trwały dziennik systemu (do 50 MB) – żeby po nagłym wyłączeniu było widać, co się działo
# (Raspberry Pi OS ustawia Storage=volatile w 40-rpi-volatile-storage.conf – nasz plik jest później)
JCONF=/etc/systemd/journald.conf.d/90-lantester.conf
if ! grep -q SyncInterval "$JCONF" 2>/dev/null; then
  sudo mkdir -p /var/log/journal /etc/systemd/journald.conf.d
  printf '[Journal]\nStorage=persistent\nSystemMaxUse=50M\nSyncIntervalSec=30s\n' | sudo tee "$JCONF" >/dev/null
  sudo systemctl restart systemd-journald
  sudo journalctl --flush
  echo "   włączono trwały dziennik systemu"
fi

# Oszczędzanie energii karty Wi-Fi daje skoki opóźnień do ~300 ms – wyłączone na stałe
printf '[connection]\nwifi.powersave=2\n' | sudo tee /etc/NetworkManager/conf.d/lantester-wifi-powersave.conf >/dev/null
sudo iw dev wlan0 set power_save off 2>/dev/null || true

# Tymczasowy profil Wi-Fi (hasło klienta) jest teraz tylko w pamięci. Starsze wersje zapisywały go
# na kartę i zostawał tam po zaniku prądu w trakcie testu – taką pozostałość usuwamy.
OLD_TMP=$(sudo grep -rlx --include='*.nmconnection' 'id=lantester-tmp' /etc/NetworkManager/system-connections/ 2>/dev/null || true)
if [ -n "$OLD_TMP" ]; then
  printf '%s\n' "$OLD_TMP" | while IFS= read -r f; do sudo rm -f "$f"; done
  sudo nmcli connection reload || true
  echo "   usunięto z karty stary tymczasowy profil Wi-Fi z hasłem"
fi

# Tester bywa w tej samej podsieci po kablu i po Wi-Fi naraz. Domyślnie Linux odpowiada
# na ARP o adres jednej karty także przez drugą („ARP flux”) – brama gubi wtedy, którędy
# odsyłać odpowiedzi, a testy pokazują straty i skoki opóźnień. Każda karta odpowiada
# tylko za swój adres:
printf '%s\n' "net.ipv4.conf.all.arp_ignore=1" "net.ipv4.conf.all.arp_announce=2" \
  "net.ipv4.conf.default.arp_ignore=1" "net.ipv4.conf.default.arp_announce=2" \
  | sudo tee /etc/sysctl.d/90-lantester-arp.conf >/dev/null
sudo sysctl -q --system >/dev/null

# Dziennik baterii co 5 minut (cron użytkownika, niezależnie od aplikacji)
CRONLINE="*/5 * * * * /usr/bin/python3 $DEST/battery_log.py"
# "|| true": przy pustym crontabie grep zwraca 1, a set -e przerywało przed dopisaniem wpisu
( crontab -l 2>/dev/null | grep -v "battery_log.py" || true; echo "$CRONLINE" ) | crontab -
/usr/bin/python3 "$DEST/battery_log.py" || true

echo "== 5/6 Usługa LLDP"
# Tylko słuchanie (-r): przyrząd nie ogłasza się w cudzej sieci. Oprócz LLDP także
# CDP (Cisco), EDP (Extreme), FDP (Foundry) i SONMP (Nortel).
LCONF=/etc/systemd/system/lldpd.service.d/lantester.conf
LWANT='[Service]
Environment="LLDPD_OPTIONS=-r -c -e -f -s"'
if [ "$(cat "$LCONF" 2>/dev/null)" != "$LWANT" ]; then
  sudo mkdir -p "$(dirname "$LCONF")"
  echo "$LWANT" | sudo tee "$LCONF" >/dev/null
  sudo systemctl daemon-reload
  sudo systemctl restart lldpd
fi
sudo systemctl enable --now lldpd

echo "   zabezpieczenia: SSH tylko kluczem, zapora, bez zbędnych usług"
# SSH bez haseł – tester bywa w cudzych sieciach. Tylko gdy jest czym się zalogować.
if [ -s "$HOME/.ssh/authorized_keys" ]; then
  # nazwa 10-…: w sshd wygrywa pierwszy wpis, a 50-cloud-init.conf włącza hasła
  SCONF=/etc/ssh/sshd_config.d/10-lantester.conf
  printf '%s\n' "PasswordAuthentication no" "KbdInteractiveAuthentication no" "PermitRootLogin no" "X11Forwarding no" \
    "MaxAuthTries 3" | sudo tee "$SCONF" >/dev/null
  if sudo /usr/sbin/sshd -t; then sudo systemctl reload ssh; else sudo rm -f "$SCONF"; echo "   SSH: błąd ustawień, zostają poprzednie"; fi
else
  echo "   SSH: brak klucza w authorized_keys – logowanie hasłem zostaje"
fi
sudo install -D -o root -g root -m 644 system/firewall.nft /etc/lantester/firewall.nft
sudo tee /etc/systemd/system/lantester-firewall.service >/dev/null <<'EOF'
[Unit]
Description=Zapora testera sieci
DefaultDependencies=no
Wants=network-pre.target
Before=network-pre.target shutdown.target
Conflicts=shutdown.target
After=local-fs.target

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/sbin/nft -f /etc/lantester/firewall.nft
ExecReload=/usr/sbin/nft -f /etc/lantester/firewall.nft
ExecStop=/usr/sbin/nft delete table inet lantester

[Install]
WantedBy=sysinit.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable -q lantester-firewall
sudo systemctl restart lantester-firewall
# dyski sieciowe (NFS) – nieużywane, a nasłuchują na porcie 111
sudo systemctl disable -q --now rpcbind.socket rpcbind.service nfs-blkmap.service 2>/dev/null || true
# szybszy start (2026-12-19): bez szukania kamery i ekranu DSI (ekran idzie przez nakładkę DPI) – sondowanie po I2C przed startem jądra
if [ -f "$BOOTCFG" ] && grep -qE '^(camera|display)_auto_detect=1' "$BOOTCFG"; then
  sudo sed -i 's/^camera_auto_detect=1/camera_auto_detect=0/; s/^display_auto_detect=1/display_auto_detect=0/' "$BOOTCFG"
fi
# bez initramfs (2026-12-19): jądro Pi ma wbudowane SD i ext4, a 18,5 MB initramfs (głównie plymouth i baza udev) bootloader czytał ok. 3,7 s
# z karty (ok. 5 MB/s); sprawdzone przez tryboot, ARM startuje 4 s wcześniej, jądro 1,2 s szybciej
if [ -f "$BOOTCFG" ] && grep -q '^auto_initramfs=1' "$BOOTCFG"; then
  sudo sed -i 's/^auto_initramfs=1/auto_initramfs=0/' "$BOOTCFG"
fi
# cloud-init (konfiguracja z Imagera, potrzebna tylko przy pierwszym uruchomieniu) stał na drodze startu
# ok. 2,7 s; PackageKit (sprawdzanie aktualizacji z panelu) przy każdym starcie pobierał listy pakietów – w sieci klienta tester ma tylko słuchać,
# a aktualizacji pilnuje aplikacja (aktualizacje.py): sama tylko w sieci oznaczonej jako własna, gdzie indziej na żądanie
[ -d /etc/cloud ] && [ ! -e /etc/cloud/cloud-init.disabled ] && sudo touch /etc/cloud/cloud-init.disabled
sudo systemctl mask -q packagekit.service 2>/dev/null || true
# Szybszy start, etap 2 (2026-12-19; test od startu jądra 20,8 → ok. 14 s):
# - logowanie nie czeka na sieć (systemd-user-sessions ma After=network.target, a NetworkManager wstaje ok. 3 s)
USU=/etc/systemd/system/systemd-user-sessions.service
if [ ! -f "$USU" ] && [ -f /usr/lib/systemd/system/systemd-user-sessions.service ]; then
  sed 's/^After=.*/After=remote-fs.target nss-user-lookup.target home.mount/' /usr/lib/systemd/system/systemd-user-sessions.service | sudo tee "$USU" >/dev/null
  sudo systemctl daemon-reload
fi
# - eth0 włączona zaraz po wykryciu karty: uzgadnianie 1 Gb/s ze switchem (ok. 3 s) idzie, zanim NetworkManager wstanie (ok. 10 s od startu jądra);
#   adresu nie ustawia – DHCP dalej robi NetworkManager
sudo tee /etc/systemd/system/lantester-eth0.service >/dev/null <<'EOF'
[Unit]
Description=Tester sieci: wczesne włączenie eth0 (szybszy link po starcie)
BindsTo=sys-subsystem-net-devices-eth0.device
After=sys-subsystem-net-devices-eth0.device
[Service]
Type=oneshot
ExecStart=/usr/sbin/ip link set eth0 up
[Install]
WantedBy=sys-subsystem-net-devices-eth0.device
EOF
sudo systemctl daemon-reload
sudo systemctl enable -q lantester-eth0.service
# - wymiana tylko w RAM (zram), bez pliku /var/swap na karcie (jego przygotowanie stało na drodze startu ok. 1 s; RAM zajęty w ok. 20%)
sudo install -d /etc/rpi/swap.conf.d
printf '[Main]\nMechanism=zram\n' | sudo tee /etc/rpi/swap.conf.d/lantester.conf >/dev/null
# - bez dźwięku (pipewire, wireplumber ładował przy starcie kamerę i kodeki BT) i bez portali pulpitu (budziły Xwayland, a bez pipewire portal wlr
#   wywracał się w kółko); tester nie gra i nie udostępnia ekranu
sudo systemctl --global mask -q pipewire.socket pipewire.service pipewire-pulse.socket pipewire-pulse.service wireplumber.service \
  filter-chain.service mpris-proxy.service xdg-desktop-portal.service xdg-desktop-portal-gtk.service xdg-desktop-portal-wlr.service 2>/dev/null || true
# - pulpit rysuje procesor (pixman): ekran 640×480, a wczytanie sterownika 3D z karty zabierało labwc ok. 2,2 s przed autostartem
LENV="$HOME/.config/labwc/environment"
mkdir -p "$(dirname "$LENV")"; touch "$LENV"
grep -q '^WLR_RENDERER=' "$LENV" || echo 'WLR_RENDERER=pixman' >> "$LENV"
# - najpierw aplikacja, panel, ikony pulpitu i agent polkit 20 s później (inaczej czytały kartę razem z nią)
LAUTO=/etc/xdg/labwc/autostart
if [ -f "$LAUTO" ] && ! grep -q '^# lantester' "$LAUTO"; then
  sudo cp -n "$LAUTO" /etc/xdg/labwc/autostart.przed-lantester
  sudo tee "$LAUTO" >/dev/null <<'EOF'
# lantester: aplikacja najpierw, panel, pulpit i agent polkit 20 s później (krótszy start; oryginał w autostart.przed-lantester)
/usr/bin/kanshi &
/usr/bin/lxsession-xdg-autostart &
(sleep 20; exec /usr/bin/lwrespawn /usr/bin/wf-panel-pi) &
(sleep 20; exec /usr/bin/lwrespawn /usr/bin/pcmanfm-pi) &
(sleep 20; exec /usr/libexec/polkit-mate-authentication-agent-1) &
EOF
fi
printf '[Desktop Entry]\nType=Application\nName=polkit (lantester: start z opóźnieniem w autostarcie labwc)\nHidden=true\n' \
  | install -D -m 644 /dev/stdin "$HOME/.config/autostart/polkit-mate-authentication-agent-1.desktop"
# avahi: nazwy .local zna, ale własnej nie ogłasza (do testera łączyć się po adresie z ekranu)
ACONF=/etc/avahi/avahi-daemon.conf
if [ -f "$ACONF" ] && ! grep -q '^disable-publishing=yes' "$ACONF"; then
  sudo sed -i '/^#\?disable-publishing=/d; s/^\[publish\]$/[publish]\ndisable-publishing=yes/' "$ACONF"
  sudo systemctl restart avahi-daemon
fi

echo "== 6/6 Skrót w menu"
mkdir -p "$HOME/.local/share/applications"
cat > "$HOME/.local/share/applications/lantester.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Tester sieci
Comment=Autotest LAN L1–L4
Exec=/usr/bin/python3 $DEST/lan_gui.py
Terminal=false
Categories=Network;Utility;
EOF
# Autostart po włączeniu testera – aplikacja pilnuje baterii i bezpiecznego wyłączenia
install -D -m 644 "$HOME/.local/share/applications/lantester.desktop" "$HOME/.config/autostart/lantester.desktop"

echo
echo "Gotowe. Uruchom z menu (Internet → Tester sieci) albo poleceniem:"
echo "    python3 $DEST/lan_gui.py            # pełny ekran (Ctrl+Q zamyka)"
echo "    python3 $DEST/lan_gui.py --window   # w oknie"
