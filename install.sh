#!/bin/bash
# Instalator testera sieci (PocketTerm35 / Raspberry Pi 4).
# Uruchom w folderze z plikami lan_autotest.py, lan_gui.py i install.sh:
#     bash install.sh
set -e
cd "$(dirname "$0")"
USR="${SUDO_USER:-$USER}"
DEST=/opt/lantester

for f in lan_autotest.py lan_gui.py; do
  [ -f "$f" ] || { echo "Brak pliku $f w tym folderze."; exit 1; }
done

echo "== 1/5 Pakiety (Qt dla Pythona i narzędzia sieciowe)"
sudo apt-get update -qq
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y \
  python3-pyside6.qtwidgets ethtool lldpd arp-scan nmap tcpdump iputils-ping fonts-dejavu-core

echo "== 2/5 Program do $DEST (właściciel root, żeby nikt go nie podmienił)"
sudo install -d -o root -g root -m 755 "$DEST"
sudo install -o root -g root -m 644 lan_autotest.py lan_gui.py "$DEST/"

echo "== 3/5 Zgoda sudo tylko na silnik testów, bez hasła"
RULE="$USR ALL=(root) NOPASSWD: /usr/bin/python3 $DEST/lan_autotest.py --stream"
echo "$RULE" | sudo tee /etc/sudoers.d/lantester >/dev/null
sudo chmod 440 /etc/sudoers.d/lantester
sudo visudo -cf /etc/sudoers.d/lantester

echo "== 4/5 Usługa LLDP"
sudo systemctl enable --now lldpd

echo "== 5/5 Skrót w menu"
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

echo
echo "Gotowe. Uruchom z menu (Internet → Tester sieci) albo poleceniem:"
echo "    python3 $DEST/lan_gui.py            # pełny ekran (Ctrl+Q zamyka)"
echo "    python3 $DEST/lan_gui.py --window   # w oknie"
