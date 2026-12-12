# lantester

Ręczny tester sieci LAN 1 Gb/s (warstwy 1–4) na Waveshare PocketTerm35‑Pi4 (Raspberry Pi 4B, ekran 640×480).

- `lan_autotest.py` – silnik testów (link, autonegocjacja, liczniki błędów, LLDP, VLAN, DHCP, ARP, adres IP, brama, DNS, internet, porty TCP); wymaga roota
- `lan_gui.py` – aplikacja PySide6: LAN (kafelki 4×3), Wi-Fi (skan, połączenie, autotest), Bluetooth (skan), CPU/RAM/temperatura/bateria na pasku
- `radio_autotest.py` – silnik testów Wi-Fi i Bluetooth (root)
- `install.sh` – instaluje pakiety, kopiuje pliki do `/opt/lantester`, reguła sudoers, skrót w menu
- `update.sh` – pobiera najnowszą wersję z GitHuba i instaluje

## Pierwsza instalacja

```
git clone https://github.com/piotrsmietana86/lantester ~/lantester && bash ~/lantester/install.sh
```

## Aktualizacja

```
bash ~/lantester/update.sh
```
