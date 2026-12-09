#!/bin/bash
# Naprawa dotyku: dodaje nakładkę goodix-5d (kontroler GT911 pod adresem 0x5d).
# Użycie:  bash ~/lantester/fix_touch.sh   a potem  sudo reboot
# Cofnięcie: usuń linię "dtoverlay=goodix-5d" z /boot/firmware/config.txt
set -e
cd "$(dirname "$(readlink -f "$0")")"
CFG=/boot/firmware/config.txt

command -v dtc >/dev/null || sudo apt-get install -y device-tree-compiler
echo "== Kompiluję nakładkę"
dtc -@ -q -I dts -O dtb -o /tmp/goodix-5d.dtbo system/goodix-5d.dts
sudo cp /tmp/goodix-5d.dtbo /boot/firmware/overlays/goodix-5d.dtbo
rm -f /tmp/goodix-5d.dtbo

if grep -q "^dtoverlay=goodix-5d" "$CFG"; then
  echo "== config.txt już zawiera dtoverlay=goodix-5d"
else
  sudo cp "$CFG" "$CFG.przed-dotykiem.bak"
  echo "== Kopia: $CFG.przed-dotykiem.bak"
  if grep -q "^dtoverlay=waveshare-35dpi-4b" "$CFG"; then
    sudo sed -i '/^dtoverlay=waveshare-35dpi-4b/a dtoverlay=goodix-5d' "$CFG"
  else
    echo "dtoverlay=goodix-5d" | sudo tee -a "$CFG" >/dev/null
  fi
fi
echo "== Nakładki w config.txt:"
grep -n "^dtoverlay\|^dtparam" "$CFG"
echo
echo "Gotowe. Uruchom ponownie:  sudo reboot"
echo "Po starcie sprawdź:        sudo dmesg | grep -i goodix"
