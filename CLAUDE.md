# lantester – kontekst projektu dla Claude

Ręczny tester sieci LAN 1 Gb/s (warstwy 1–4) z trybami Wi-Fi i Bluetooth, na Raspberry Pi 4B.
Właściciel: Piotr (inżynier, elektronik-hobbysta; **nie programuje** – rozmawia o potrzebach i ogląda wyniki).

## Jak rozmawiać z Piotrem
- **Po polsku**, zwięźle, najpierw odpowiedź. Często czyta z telefonu.
- **Bez tabel**, chyba że Piotr wyraźnie poprosi: ok. 95% odpowiedzi odsłuchuje czytnikiem głosowym – pisać pełnymi zdaniami, do słuchania (2026-12-19).
- Nie zakładaj, że zna Pythona/Qt. Polecenia podawaj gotowe do wklejenia.
- Tester ma działać **samodzielnie w każdej sieci** – bez konfiguracji po stronie switcha (SNMP),
  bez kontrolera (UniFi). Wszystko tester ma ustalić sam z tego, co słyszy na kablu/w eterze.
- Wszystkie napisy w aplikacji po polsku, liczby z przecinkiem dziesiętnym.

## Sprzęt
- Waveshare **PocketTerm35-Pi4**: Raspberry Pi 4B Rev 1.5, **2 GB RAM**, ekran DPI 3,5" **640×480**
  z dotykiem, klawiatura QWERTY, moduł UPS, bateria 5000 mAh (zmierzone ok. 2,5 h).
- Ethernet: BCM2711 GENET + PHY BCM54213PE (PHYAD 1). `ethtool --cable-test` nieobsługiwany.
- Dotyk: Goodix GT911 na I2C-1. Kontroler wstaje pod adresem **0x5d**, a nakładka Waveshare zna tylko
  0x14 → naprawione nakładką `system/goodix-5d.dts` (`fix_touch.sh`, `dtoverlay=goodix-5d`).
- Miernik baterii **MAX17048** (Adafruit 5580) na **I2C-1, adres 0x36** (piny 1/3/5/6), wpięty równolegle
  do ogniwa. Rejestry: 0x02 VCELL ×78,125 µV, 0x04 SOC /256 %, 0x16 CRATE ×0,208 %/h (ze znakiem).
- **Klawiatura**: RP2040 z CircuitPythonem (USB: klawiatura, mysz, port `/dev/ttyACM0`). Od 2026-12-19 przerobiony program
  (`system/klawiatura/`, therezor/PocketTerm35-OS, MIT; oryginał w prywatnym repo raportów i `~/klawiatura-oryginal/`): przyciski nad klawiaturą
  L/R/X/Y/B/A = F13–F18, Select/Start = F21/F22 (fabrycznie litery i Print Screen/Pause – nie do odróżnienia od klawiatury); jasność ekranu
  (podświetlenie steruje RP2040, system go nie widzi) przez port: `B<5-100>` / `B?` + nowa linia → `PT35 B=<n>`, bez roota (grupa dialout).
  Port otwierać tylko surowo, bez echa (zwykłe ustawienia odsyłały znaki i zapchały bufor); nigdy 1200 bodów (tryb wgrywania).
  W spoczynku klawiatura daje ok. 1100 przerwań/s (port dwc2) – nie do zmiany programem.
- Wi-Fi/BT: CYW43455 (jedno radio, jedna antena). 2,4/5 GHz, 802.11ac 1×1, brak trybu monitora.
- Radiator Geekworm P165-B (pełna osłona) – zamontowany (2026-12-19); w spoczynku ok. 50–55°C (bez niego bywało 55–70°C).
- System: oficjalny **Raspberry Pi OS (Debian 13 trixie), jądro 6.18**, Wayland (labwc). Host `lan-tester`,
  użytkownik `piotr`. Dostęp zdalny: SSH i Raspberry Pi Connect.
- Wyłączanie: `sudo poweroff`, poczekać aż zielona dioda przestanie mrugać, potem 2× przycisk zasilania
  (2× przycisk sam w sobie od razu odcina prąd – niebezpieczne dla karty). Zielona dioda = bicie serca przez cały czas
  działania (`dtparam=act_led_trigger=heartbeat`, od 2026-12-15); wcześniej świeciła tylko przy zapisie na kartę, więc
  przy zgaszonym ekranie tester wyglądał na wyłączony i Piotr odciął mu prąd w trakcie próby baterii.

## Repozytoria
- `piotrsmietana86/lantester` (**publiczne**) – kod. Na testerze sklonowane w `~/lantester`.
- `piotrsmietana86/lantester-raporty` (**prywatne**) – raporty z testera (zawierają dane sieci:
  IP, MAC, nazwy – **nigdy nie wrzucać ich do publicznego repo**).

## Pliki
| plik | rola |
|---|---|
| `lan_autotest.py` | silnik LAN (root). `--stream` = JSON Lines: `plan` → `result` (z `idx`) → `done`. `--tdr` = pomiar kabla bez linku (`tdr_summary`, 5 pomiarów). 12 testów: Link, Autonegocjacja, Błędy karty, Switch (LLDP+STP), VLAN, Serwery DHCP, Sąsiedzi (ARP), Adres IP, Brama, Internet, IPv6, DNS i porty (DNS + TCP razem, żeby zostało 12 kafelków). `shorten()` = tekst na kafelek (≤5 linii po ~18 znaków). |
| `radio_autotest.py` | silnik Wi-Fi/BT (root): `--wifi-scan`, `--wifi-stream`, `--bt-scan`. Importuje `lan_autotest` (L2–L4 na `wlan0`); kafelki 7–11 jak w LAN: Adres IP, Brama, Internet, IPv6, DNS i porty (IPv6 od 2026-12-15; profil `lantester-tmp` z `ipv6.method auto`, `ipv4.may-fail no`, `save no` – tylko w pamięci, hasło klienta nie trafia na kartę; zapisany profil sieci Piotra ma `ignore`, ale jądro i tak przyjmuje RA). `iw` zapisuje bajty spoza ASCII w SSID jako `\xNN` – `iw_ssid` dekoduje (polskie litery). |
| `lan_gui.py` | aplikacja PySide6, pełny ekran 640×480 (`--window` w oknie). Kafelki 4×3, szczegóły, listy skanów, pasek CPU/RAM/temp/BAT, autotest po wpięciu kabla, ostrzeżenie i bezpieczne wyłączenie przy pustej baterii, dziennik zdarzeń `~/.local/state/lantester/events.log`. |
| `pomiary.py` | zapis wyników pod nazwą gniazda (`~/.local/share/lantester/gniazda/RRRR-MM-DD/`), lista, wysyłka do **prywatnego** repo: `pomiary/RRRR-MM-DD/` + README.md z tabelą dnia (bez roota) |
| `raport_pdf.py` | raport PDF dla klienta z gniazd jednego dnia (Gniazda → P): `QTextDocument` + `QPdfWriter`, bez MAC, listy urządzeń i zewnętrznego IP; plik obok gniazd (`gniazda/RRRR-MM-DD/raport_*.pdf`), K = pendrive, W = prywatne repo; klient i wykonawca pamiętane w `~/.config/lantester/raport.json`. Uwagi do gniazda (klawisz U, pole `note`) – np. wynik z Fluke. Najpierw próba bez przejść do nowej strony (`compact`, mniejsze odstępy); gdy wyjdzie > 1 strona – szczegóły od nowej. Porównanie z poprzednią wizytą (nowe/brak) zostaje w raporcie (decyzja Piotra 2026-12-15) |
| `cele.py` | wybrane urządzenia (decyzja Piotra 2026-12-14: wybór z listy zamiast przepisywania IP, bez osobnego kafelka): ping / port / strona WWW, `~/.config/lantester/cele.json` (najwyżej 12); bez roota, aplikacja sprawdza je po zakończeniu silnika i dopisuje wynik do „Sąsiedzi” (`merge`, `targets` w wyniku). Dodane z listy są szukane po MAC-u (`locate`), a `net` (MAC bramy, podsieć) pilnuje, żeby nie były sprawdzane u innego klienta. Kafelek Sąsiedzi = `NeighborsPage`: Enter/dotknięcie = ping urządzenia (`PingPage` z `dev`, nic nie zapisuje), D = dodaj/usuń, W albo ostatni wiersz = wpisz adres, C = pełna lista (`TargetsPage`). W teście Wi-Fi zostaje zwykły ekran szczegółów |
| `adres.py` | stały adres IPv4 na eth0 w sieci bez DHCP (root przez sudo: `--apply` czyta `/run/user/UID/lantester-adres.json`, `--clear` = DHCP). Profil NetworkManagera `lantester-staly` tylko w pamięci, bez autołączenia – po wypięciu kabla (aplikacja woła `--clear`) i po restarcie wraca DHCP. Przed ustawieniem `arping -D` (zajęty = odmowa). `--alias` / `--alias-clear` = **drugi adres** obok obecnego (etykieta `eth0:lt`, prośba `lantester-alias.json`: `target`, `taken`) do pingu urządzenia z inną adresacją – wolny od .250 w dół, sprawdzony `arping -D`; DHCP, brama i trasa do internetu bez zmian (NetworkManager go nie zdejmuje – sprawdzone 2026-12-19) |
| `spis.py` | spis urządzeń każdej sieci i porównanie skanu Sąsiedzi z poprzednimi wizytami (decyzja Piotra 2026-12-15): sieć = MAC bramy + podsieć (VRRP/HSRP albo brak bramy → MAC switcha z LLDP albo ≥ 50% wspólnych urządzeń; inny MAC bramy przy wspólnych urządzeniach = „router wymieniony”). Wizyta = skany bez przerwy > 12 h, porównanie ze stanem sprzed wizyty, skany jednej wizyty się sumują. Stałe urządzenie = ≥ 2 wizyty i ≥ 60% z nich; UWAGA tylko przy braku stałego albo innym MAC-u na jego adresie. Losowe MAC (bit lokalny) liczone osobno. Aplikacja woła `update` po każdym teście LAN, tylko przy otwartym sejfie (`~/.local/share/lantester/spis` jest w `DIRS`); wynik `changes` w Sąsiedzi, `NeighborsPage` znaczy nowe i dopisuje brakujące; problemy na górze listy (konflikt IP, inny MAC, brak stałego, nowe – prośba Piotra 2026-12-16), dalej po adresach |
| `nazwy.py` | nazwy urządzeń z listy Sąsiedzi (bez roota, ok. 2,5 s po teście LAN, razem z wybranymi i spisem): DNS odwrotny w routerze / DNS z tej podsieci (publicznym serwerom listy adresów nie wysyłamy), mDNS przez `avahi-resolve-address` (zapora wpuszcza tylko port 5353, więc nie własne gniazdo), NetBIOS. Ubiquiti (UDP 10001, pytanie jak aplikacja UniFi: rozgłoszenie + 233.89.188.1 + każdy adres; odpowiedzi na stały port 10002 – reguła w zaporze; pole 0x06 = nazwa z UniFi z polskimi znakami, 0x0B = hostname): router, NVR, kamery, AP – kamery odpowiadają tylko na rozgłoszenie, przełączniki UniFi po adopcji wcale; najbliższy switch dostaje nazwę z LLDP (GUI, po MAC-u albo adresie zarządzania). DNS odwrotny: kolejne numery zapytań i sprawdzenie pytania w odpowiedzi (losowe numery dawały nazwę złemu adresowi, 2026-12-16). Ważność: Ubiquiti > router > mDNS > NetBIOS; `clean` odrzuca nazwy z adresem/MAC-iem, dekoduje punycode. Sieć Piotra: 39 z 49 (2026-12-15). Nazwy są w gniazdach i spisie (sejf), nie w raporcie PDF ani `events.log`. Od 2026-12-19 też UPnP/SSDP (M-SEARCH, opis XML tylko z adresu tego samego urządzenia; odpowiedzi na port 10003) i WS-Discovery (sonda ogólna + ONVIF; nazwa i model ze „scopes”; port 10004) – model trafia do `h["model"]` i do drugiej linii wiersza w Sąsiedzi. Ważność nazw: Ubiquiti > router > mDNS > WS-Discovery > UPnP > NetBIOS |
| `uslugi.py` | funkcje Nmapa bez Nmapa (prośba Piotra 2026-12-19; własny kod bez roota – nmap jako root byłby dziurą): `scan(ip)` = 39 typowych portów (WWW, kamery, rejestratory, BMS/PLC, drukarki, zdalny dostęp) + co usługa mówi o sobie (tytuł strony, Server, certyfikat przez `openssl`, banery SSH/FTP/Telnet/VNC, serwer RTSP, identyfikacja Modbus 43/14, SMB 1, SNMP v2c/v1 „public”, nazwa BACnet) i uwagi bezpieczeństwa; na porty drukarek tylko połączenie, bez danych. Ok. 3–5 s. GUI: A na liście Sąsiedzi (urządzenie z innej adresacji: `with_alias` dokłada drugi adres na czas sprawdzania, jak przy pingu, i zdejmuje), wynik w `App.extra["uslugi"]` (gniazdo), uwagi trafiają do raportu PDF. `egress()` = porty wychodzące (L w szczegółach „DNS i porty”, `extra["porty_wychodzace"]`, też w PDF): prawdziwe usługi na danym porcie (poczta Microsoft/Google, GitHub, MQTT, SIP, DoT), reszta przez portquiz.net – ten po serii połączeń przestał odpowiadać (2026-12-19), więc najpierw próba portu 80, inaczej „niesprawdzone”; 25 zablokowany = zwykle operator, nie UWAGA. Ok. 1,5 s |
| `producenci.py` | protokoły wyszukiwania producentów (prośba Piotra 2026-12-19; bez roota, tylko pytania „kto tu jest”): Hikvision SADP (239.255.255.250:37020), Dahua DHIP (239.255.255.251:37810, dwa warianty nagłówka), XMeye (rozgłoszenie 34569), Netgear NSDP (63322/63324), MikroTik MNDP (puste pytanie na 5678 – odpowiadają od razu). Odpowiedzi rozgłoszeniem/multicastem, więc **słychać urządzenia z każdej adresacji** bez drugiego adresu; reguły w zaporze (37020, 37810, 34569, 63321, 63323). Wynik: model, oprogramowanie, numer seryjny, adres stały/DHCP, uwagi (Hikvision nieaktywowany = bez hasła, zegar 1970, oprogramowanie > 3 lata, XMeye zawsze). Woła go `nazwy.find` (po teście LAN) i szukanie innych adresacji (Y); `App.extra["producenci"]` (gniazdo), urządzenia spoza sieci testera trafiają do sekcji „Inna adresacja”, uwagi do wyniku A i raportu PDF (bez numeru seryjnego). Sprawdzone na żywo tylko Hikvision (DS-2CD1041G0-I/PL w sieci Piotra, 2026-12-19: ONVIF wyłączony fabrycznie, SADP działa); pozostałe na spreparowanych pakietach. Bez pewnego opisu nie dopisane: TP-Link Easy Smart (szyfrowane), Omada, Hanwha, Synology, QNAP. Uwagi o inicjalizacji Dahua celowo brak (znaczenie pól niepewne) |
| `rodzaj.py` | rodzaj urządzenia na liście Sąsiedzi (prośba Piotra 2026-12-20): router, switch, punkt dostępowy, rejestrator, kamera, drukarka, NAS, komputer, telefon lub komputer, TV i multimedia, automatyka, sprzęt sieciowy, inne. Bez pytań do sieci – z tego, co już jest: brama, switch z LLDP, protokół producenta, usługi mDNS (`nazwy.by_services`, `avahi-browse -k`), typ UPnP (`deviceType`) i WS-Discovery, model (Ubiquiti pole 0x15/0x0C: „UVC G5 Bullet”, „UNVR”), nazwa, otwarte porty z „Usług”, producent karty, losowy MAC. Kafelek Sąsiedzi pokazuje rodzaje zamiast producentów (`kinds_tile`), szczegóły „Rodzaje urządzeń”. Sieć Piotra: kamery UniFi, rejestrator, NAS, Shelly rozpoznane |
| `czuwanie.py` | czuwanie (root, sudoers bez argumentów; prośba Piotra 2026-12-20; Brama · X): ping bramy i 1.1.1.1 co 1 s (przerwa ≥ 2 s), link, ramki do wszystkich (burza ≥ 300/s przez 3 s, pętla), odpowiedzi DHCP słyszane na kablu, co 2 min `arp-scan` (nowe, zniknięte po 2 skanach – bez losowych MAC-ów, wróciło, zmiana adresu, inny MAC bramy, konflikt), co 10 min sonda DHCP; JSON Lines `event`/`status`, „stop” na wejściu, najwyżej 24 h. GUI `WatchPage` (zdarzenia z godziną, najnowsze na górze, Select dwa razy kończy), wynik `extra["czuwanie"]` – gniazdo i raport PDF (bez MAC-ów), `events.log` tylko rodzaj zdarzenia. Kto milczy w szybkim skanie, dostaje dłuższe pytanie (`PATIENT`), pierwszy skan też cierpliwy (ok. 7 s): przysypiające Wi-Fi dało w 6 h 143 fałszywe zniknięcia (2026-12-26); po poprawce na 42 skanach 1 zamiast 38. Po powrocie linku 15 s na odzyskanie adresu (`LINK_GRACE_S`), wcześniej wyjęcie kabla kończyło się fałszywym „brama nie odpowiada”. Test: `testy/test_czuwanie.py` (z rootem też zerwanie łącza w `ip netns`) |
| `zniknelo.py` | „Co zniknęło?” (prośba Piotra 2026-12-24; wiersz na dole listy Sąsiedzi i „Testy”; root, sudoers bez argumentów): ok. 18 s zapamiętywania (3 przejścia ARP po podsieci + nauka przerw każdego urządzenia), potem co 1 s pytanie ARP wprost do karty (co trzecie bez odpowiedzi do wszystkich); zniknęło = cisza dłuższa niż 2,5 × zwykła przerwa + 2 s, od 5 do 40 s. Po MAC-u, więc nowy adres z DHCP nie przeszkadza; zanik linku testera wstrzymuje liczenie. GUI `GonePage`: Y nazwa próby („bezpiecznik 3”), A nowa próba („round” – dopisuje nowe urządzenia, nieobecne się nie liczą), `extra["znikniete"]`, PDF tylko nazwy prób i rodzaje. Nie widać zniknięcia urządzeń, za które odpowiada „proxy ARP” punktu dostępowego. Testy: `testy/test_zniknelo.py` (z rootem także udawany switch w `ip netns`) |
| `czas.py` | zgodność czasu (prośba Piotra 2026-12-24; DNS i porty · X): NTP do serwera z DHCP (opcja 42), bramy i DNS z tej podsieci na tle mediany Cloudflare/GUM/pool – różnice między serwerami, więc zły zegar testera nie szkodzi; > 1 s, serwer bez czasu, martwy z DHCP albo brak jakiegokolwiek = UWAGA; `extra["czas"]`, PDF. Zegar pojedynczego urządzenia: nagłówek `Date` jego strony WWW w „Usługach” (`uslugi.device_clock`, bez nowych pytań; > 1 min = UWAGA, równe godziny = tylko „może strefa”) |
| `wiek.py` | wiek oprogramowania (prośba Piotra 2026-12-24), bez pytań do sieci: data w wersji (Hikvision, Dahua, XMeye, UniFi – pole 0x03 w `by_ubnt`, RouterOS, Cisco „Compiled”, jądro Linuksa z SNMP/LLDP) > 3 lata = uwaga; bez daty tylko pewne granice (RouterOS, Dropbear, OpenSSH < 7, IIS bez wsparcia, Boa, Apache 2.2, TLS ≤ 1.1). Numerów OpenSSH/Apache/nginx celowo nie oceniamy – dystrybucje łatają stare wersje. Zebrane na jednym ekranie: Testy → „Oprogramowanie urządzeń” (`show_firmware`). Testy obu: `testy/test_czas.py` |
| `izolacja.py` | izolacja sieci gości (prośba Piotra 2026-12-24; lista Wi-Fi → szczegóły sieci · X; bez roota): tester łączy się jak gość (`nm_connect`, jak przy teście Wi-Fi) i sprawdza przez kartę Wi-Fi (`SO_BINDTODEVICE`, `ping -I`) swoją podsieć (ping, ARP, 6 portów – odmowa też znaczy „dosięga”), urządzenia z ostatniego testu po kablu (`App.main_net`, tylko w pamięci) i porty zarządzania routera; widoczne urządzenie = BŁĄD, wspólna podsieć z siecią główną albo otwarty router = UWAGA, cisza = OK z uwagą, że trzeba drugiego urządzenia; `extra["izolacja"]`, PDF bez adresów. Próba na żywo 2026-12-24 (laptop, UniFi, sama „izolacja” bez VLAN-u): gość dosięgał urządzeń na kablu; po dodaniu VLAN-u już nie; dwaj goście na tym samym AP się nie widzieli, na dwóch różnych tak (izolacja UniFi działa w obrębie AP). Dlatego formularz pyta o adres drugiego gościa (`second`), a wynik podaje też nazwy z mDNS przekazywane przez router do gości (`names`, UWAGA). Na laptopie mierzyć z odłączonym kablem (`arp_ignore=0`), tester ma `arp_ignore=1` |
| `obchod.py` | obchód z Wi-Fi (prośba Piotra 2026-12-26; lista Wi-Fi → szczegóły sieci · Y; bez roota poza skanem `--wifi-scan`): w nazwanym miejscu ok. 6 s pingów bramy i odczytów sygnału, potem skan (razem ok. 10–12 s). Bez hasła (puste pole, Enterprise) sama siła sygnału z dwóch skanów. Profil sieci bez przypięcia do BSSID i z autołączeniem (`nm_connect(roam=True)`), żeby tester przechodził między punktami i wracał po braku zasięgu. Progi sygnału jak na liście sieci (−67 / −75), straty 15 / 40% (karta Pi sama gubi kilka procent przy włączonym ekranie), „trzyma się dalszego nadajnika” tylko w tym samym paśmie (2,4 GHz tego samego punktu jest o ok. 10 dB mocniejsze). Zapis po każdym miejscu (`pomiary.save_walk`, `kind: obchod`, plik obok gniazd: lista Gniazda, uwagi, GitHub, PDF z nadajnikami jako litery). GUI `WalkPage`, Select dwa razy kończy, sam kończy po 15 min bez dotykania (`WALK_IDLE_OFF_S`). Testy: `testy/test_obchod.py` |
| `aktualizacje.py` | aktualizacje systemu i programu (prośba Piotra 2026-12-24; Ustawienia → Aktualizacje). Root: `--check` (`apt-get update` + symulacja), `--install` (`upgrade --with-new-pkgs`, nigdy `full-upgrade`; nasze pliki ustawień zostają; zamknięcie aplikacji nie przerywa). Bez roota: `check_program` = `git fetch` w `~/lantester`, instalacja przez `update.sh`. **Samo** sprawdza raz na włączenie, po teście LAN i tylko w sieci oznaczonej „To moja sieć” (skrót MAC-u bramy w `~/.config/lantester/aktualizacje.json`) – w sieci klienta nic się samo nie pobiera (dlatego PackageKit zostaje zamaskowany); po 14 dniach przypomina kafelek Ustawienia. Ekran z propozycją tylko na ekranie głównym i raz. Instalacja: ładowarka albo ≥ 60% baterii, wyłączanie z menu zablokowane, na końcu „Uruchom ponownie” (sudoers `systemctl reboot`). Testy: `testy/test_aktualizacje.py` |
| `sejf.py` | szyfrowanie danych PIN-em (gocryptfs, bez roota): `~/.local/share/lantester/sejf.enc` → `…/sejf`; `~/raporty`, `~/nagrania`, gniazda, kopia repo raportów, klucz do niego, klient i własne cele to dowiązania do sejfu – bez PIN-u prowadzą donikąd, więc zapis się nie udaje zamiast iść jawnie. Klawisz B: ustaw/zmień/podaj PIN. Nowe dane klienta = dopisać do `DIRS`/`FILES`; pliki zapisywać przez `os.path.realpath`; `events.log` i `battery.csv` są jawne – bez nazw klientów i sieci |
| `dlugi_ping.py` | długi ping bramy i 1.1.1.1 co 1 s (bez roota, JSON Lines; `-t ADRES` = jedno urządzenie) + statystyki i lista przerw (`Stats`); wykres rysuje `PingPage` w `lan_gui.py`, wynik po zakończeniu w `~/raporty/ping_*.json`, przerwy też w `events.log` |
| `predkosc.py` | pomiar prędkości na żądanie (klawisz T, bez roota, JSON Lines): `--internet` (Cloudflare, 4 połączenia TLS, 2 s rozpędu + 6 s pomiaru, ping pod obciążeniem), `--lan` (iperf3 do urządzenia znalezionego po porcie 5201); ekran `SpeedPage`, wyniki `~/raporty/predkosc_*.json` |
| `nagrywanie.py` | nagrywanie ruchu z kabla (klawisz N) do `~/nagrania/*.pcap` + podsumowanie `.json`, lista, kopia na pendrive (`udisksctl`); bez roota, sam `tcpdump` przez sudo; ekrany `RecordPage`, `RecordingsPage` |
| `battery_log.py` | cron co 5 min → `~/.local/state/lantester/battery.csv` |
| `install.sh` | pakiety, kopiuje pliki do `/opt/lantester` (root:root 644), **sudoers tylko na dokładne polecenia**, sprawdzany `visudo -c` przed podmianą (`lan_autotest.py --stream/--blink/--tdr/--discover-full/--discover-quick`, `adres.py --apply/--clear/--alias/--alias-clear`, `radio_autotest.py --wifi-scan/--wifi-stream/--bt-scan`, `systemctl poweroff`), EEE off, Wi-Fi powersave off, arp_ignore/announce, trwały journal, cron baterii, baza OUI (IEEE + Wireshark). Idempotentny. |
| `update.sh` | `git pull` + `install.sh` + automatyczny raport |
| `report.sh` / `report_setup.sh` | raport (system, bateria, autotest LAN i Wi-Fi, skany, zrzut ekranu `grim`) → prywatne repo raportów |
| `fix_touch.sh`, `system/goodix-5d.dts` | naprawa adresu dotyku |

Zasada: zmiana w silniku = te same argumenty wywołania, bo sudoers dopuszcza tylko dokładne polecenia.
Nowe polecenie roota → dopisz regułę w `install.sh`.

## Cykl pracy (z laptopa z dostępem SSH do testera)
1. Edytuj kod lokalnie w klonie repo, `python3 -m py_compile *.py`, `bash -n *.sh`.
2. Commit po polsku, push do `main`.
3. `ssh lan-tester 'bash ~/lantester/update.sh'` – instaluje i wysyła raport.
4. Sprawdzenie na żywo przez SSH, np.:
   - `sudo -n /usr/bin/python3 /opt/lantester/lan_autotest.py --stream`
   - `sudo -n /usr/bin/python3 /opt/lantester/radio_autotest.py --wifi-scan`
   - zrzut ekranu: `XDG_RUNTIME_DIR=/run/user/1000 WAYLAND_DISPLAY=wayland-0 grim /tmp/ekran.png` i `scp`
   - aplikacja po aktualizacji musi być uruchomiona ponownie (stara instancja trzyma stary kod).
   - uruchomiona przez SSH nie ma zgody polkit (sesja SSH, nie ekranu): Wi-Fi z łączeniem („Insufficient privileges”) i pendrive nie działają –
     do takich prób Piotr zamyka ją Ctrl+Q i uruchamia z menu (Internet → Tester sieci) (2026-12-16).
5. **Uwaga na SSH przez Wi-Fi:** `lan-tester.local` może wskazywać adres Wi-Fi testera. Test Wi-Fi
   z łączeniem do innej sieci (tymczasowy profil `lantester-tmp`) zrywa wtedy sesję SSH na czas testu –
   uruchamiaj go w tle (`nohup`/`setsid`) i odczytuj wynik po powrocie połączenia, albo pracuj po kablu.
6. GUI nie da się przetestować bez ekranu testera – po zmianach w GUI zrób zrzut ekranu i obejrzyj go.

## Ważne ustalenia (nie cofać bez powodu)
- **EEE wyłączone** na eth0 – z EEE karta Pi gubiła pakiety co 1,2 s przez ~5 s po wpięciu kabla.
  Robi to `dtparam=eee=off` w `config.txt` (`install.sh`). Wcześniejsza reguła udev nigdy nie działała przy starcie (błąd 76, karta
  jeszcze niegotowa) i EEE wracało po każdym restarcie (wykryte 2026-12-13).
- **Skan ARP i sonda DHCP po pomiarach opóźnień** – zalew ARP gubił pingi.
- Ping: 2 pakiety rozgrzewki + 20 pomiarowych co 0,2 s, w szczegółach numery zgubionych.
- **arp_ignore=1 / arp_announce=2** – tester bywa po kablu i po Wi-Fi w tej samej podsieci.
- Wi-Fi: powersave off; na czas testu Wi-Fi **Bluetooth wyłączony** (wspólne radio: straty 12% → 4%).
  Zostają skoki ~307 ms = DTIM 3 × beacon – ograniczenie karty Pi; tester to opisuje w szczegółach.
- LLDP: USW-Flex (UniFi) wysyła jako ID portu MAC całego switcha i opis „eth0” na każdym porcie →
  tester pokazuje „port nieznany”. Zapas: numer portu z ramek STP, gdy most STP = ten sam switch.
  Flex Mini podaje porty poprawnie.
- Liczniki błędów karty liczone **od podłączenia kabla** (punkt odniesienia `/tmp/lantester-linkup.json`
  zapisuje GUI; ważny tylko przy tym samym `carrier_changes`).
- **Skan Bluetooth idzie przez gniazdo mgmt jądra** (jak `btmgmt`), nie przez `bluetoothctl` – ten pokazywał
  2–4 urządzenia. Słabe nadajniki (ok. −90 dBm) wymagają czasu: 10 s → 8–12 urządzeń, 60 s → 15–19, więc skan
  jest ciągły i wyniki się sumują: 60 s bez aplikacji, do 3 min z aplikacją („live” na stdin; „stop” przerywa).
  `--bt-scan` wypisuje JSON Lines: listy częściowe (`partial`), ostatnia linia pełna.
- **Ekran zakłóca odbiór BT** (HDMI-A-1, 640×480@75): skan 30 s z ekranem 11/13/13 urządzeń, z wygaszonym
  17/16/24, powtórka 6/5/4 → 10/9/10 (2026-12-12). Dlatego skan BT sam gasi ekran na 30 s (`wlopm`, po komunikacie;
  klawisz/dotyk budzi). Wi-Fi 5 GHz (5240 MHz), 6 par po 100 pingów: straty 2–5% → 0–1%, średni RTT 11,3 → 6,4 ms,
  poziom sygnału bez zmian. Powtórka 12×150 pingów: 3–7% → 0%, po kablu bez różnicy.
  Test Wi-Fi w aplikacji też gasi ekran (do końca pomiarów L3/L4); `report.sh` uruchamia silnik bez gaszenia. Wi-Fi nie wpływa wyraźnie na skan BT.
- **Ekran główny: 6 kafelków w 3 kolumnach** (decyzja Piotra 2026-12-16): LAN / Kabel (TDR), Wi-Fi skan / Wi-Fi test, Bluetooth / Ustawienia;
  klawisze 1–3 górny rząd, 4–6 dolny, K = pomiar kabla. Kafelek LAN ma pół wysokości – najwyżej 4 wiersze, problemy przed switchem.
  Ustawienia (`~/.config/lantester/ustawienia.json`, jawne): Ekran (prośba Piotra 2026-12-19) – jasność podstawowa (30–100%), oszczędna (5–50%),
  czas do przygaszenia (30 s – 5 min / nigdy) i do wygaszenia (1/3/5/10 min / nigdy); oba czasy tylko na baterii, dotyk/klawisz/komunikat wraca do
  podstawowej; jasność przez program klawiatury (`kbd_backlight`, port `/dev/ttyACM0`), przy wygaszeniu 5%. Wyłącz tester (5 s, Esc anuluje).
- **Przyciski nad klawiaturą** (decyzja Piotra 2026-12-19): Select = wstecz (Esc), Start = Enter, L R X Y A B naciskają przycisk z tą literą
  w stopce bieżącego ekranu (`KeyButton`, `PAD_KEYS` po `nativeScanCode`, `pad_key`; nowe przyciski: `button_footer("L|Napis", …)` albo
  `Footer.set_keys`). Litery z klawiatury: **L R X Y A B działają jak przyciski nad klawiaturą, inne litery nic nie robią** poza polami do wpisywania (decyzja Piotra 2026-12-19: dawne niewidoczne skróty N, K, P, B… robiły co innego niż przycisk z tą samą literą; cyfry 1–6 na ekranie głównym zostają). Na ekranach i w komunikatach podawać tylko L R X Y A B, strzałki, Start, Select. Nowa funkcja = przycisk w stopce, nie litera. Wyniki LAN: L Gniazda, R Nagraj, X Mrugaj, Y Zapisz, A Powtórz; Gniazda: L Uwagi, R Raport PDF, X Na GitHub, Y PDF na pendrive; PIN: Ustawienia → „PIN i zapisane dane”; hasło Wi-Fi: X Pokaż. Podpowiedzi w stopce (Start, Select, strzałki) rysuje `HintLabel` jako niebieskie znaczki jak L/R (prośba Piotra 2026-12-19) – tekst podpowiedzi bez zmian („↑↓ wybór   Start: szczegóły”, separator dwie spacje albo „ · ”). Na kafelkach wyników (LAN, Wi-Fi) lewo/prawo idą po kolei jak przy czytaniu (koniec wiersza → początek następnego, stop na ostatnim), lewo z pierwszego kafelka = powrót; góra/dół po kolumnie (prośba Piotra 2026-12-19). Ekran główny bez stopki; wyniki LAN: L Gniazda, X Mrugaj, Y Zapisz, A Powtórz.
  Ping i prędkość rozbite na szczegóły kafelków: Brama = L ping bramy, R prędkość w sieci lokalnej; Internet = L ping internetu, R prędkość
  internetu (rusza od razu). Ping bramy/internetu mierzy zawsze oba (`dlugi_ping` bez `-t`), X przełącza widok jeden / oba bez utraty historii.
- **Ekran główny jest domyślny** (decyzja Piotra): po wpięciu kabla test LAN idzie w tle, a wynik
  (kolor, „12 × OK” lub lista problemów, czas, prędkość, switch, port) jest na kafelku LAN; 12 kafelków dopiero po wejściu w LAN,
  bez ponownego testu. Wpięcie kabla w innym trybie (Wi-Fi/BT) → test czeka na powrót na ekran główny (`lan_due`).
  Do testów wypięcia kabla nie używać `ip link set eth0 down` – włącza z powrotem EEE; uśpić PHY (BMCR 0x0800).
- **Czas od włączenia do testu** (2026-12-19, kabel wpięty; `sudo vclog -m` = dziennik firmware z czasem od włączenia, „Starting ARM” = start jądra):
  było ok. 43 s do ekranu PIN-u (stoper Piotra) i test dopiero po PIN-ie; jest ARM 10,8 s + ok. 21,7 s do testu = **ok. 32 s** (potwierdzone stoperem: logo po ok. 20 s, system ok. 10 s, aplikacja ok. 2 s). Zmiany:
  test rusza w tle przy ekranie PIN-u (`pin_open`; spis i wybrane czekają w `on_finished` na sejf); EEPROM `NET_INSTALL_AT_POWER_ON=0`,
  `NET_INSTALL_ENABLED=0` (ten sam obraz 2026-05-17, firmware rusza po 3,0 zamiast 8,0 s); `config.txt` `auto_initramfs=0` (jądro ma wbudowane SD i ext4;
  18,5 MB initramfs to głównie plymouth – bootloader czyta kartę ok. 5 MB/s, −4 s; sprawdzone najpierw przez `reboot "0 tryboot"`), `camera_auto_detect=0`,
  `display_auto_detect=0` (kopia `config.txt.przed-2026-12-19`); `install.sh` wyłącza cloud-init i maskuje PackageKit (panel pobierał listy pakietów –
  ruch w sieci klienta).
  **Etap 2** (2026-12-19, test od startu jądra 20,8 → 13,8 s, czyli od włączenia ok. 25 s): Qt dostawał od pulpitu `QT_QPA_PLATFORMTHEME=qt5ct` → ładował GTK,
  a GTK budził Xwayland – `QApplication()` 2,7 s, teraz 0,06 s (`main()` ustawia `generic`; wygląd bez zmian, bo QSS); labwc na `WLR_RENDERER=pixman`
  (wczytanie sterownika 3D z karty 2,2 s przed autostartem); logowanie nie czeka na sieć (kopia `systemd-user-sessions.service` bez `network.target`);
  bez pipewire/wireplumber i portali pulpitu (`--global mask`); panel, ikony pulpitu i agent polkit 20 s po aplikacji (`/etc/xdg/labwc/autostart`,
  oryginał `autostart.przed-lantester`); swap tylko zram; `compileall` w `/opt/lantester`; `lantester-eth0.service` włącza eth0 zaraz po wykryciu karty
  (link 1 Gb/s gotowy, zanim NetworkManager wstanie po ok. 10 s; EEE dalej wyłączone); GUI sprawdza adres DHCP co 0,25 s. Przeniesienie profili
  z netplan do plików NM nic nie dało (NM i tak uruchamia `netplan generate` + przeładowanie systemd ok. 1 s) – cofnięte. Sprawdzanie: `systemd-analyze`,
  `journalctl -b -o short-monotonic | grep -E 'alias-clear|--stream'` (start aplikacji / testu), `labwc -d` (czasy pulpitu).
  Zostaje: jądro z karty i rozpakowanie ok. 5 s (własne odchudzone jądro: ok. −3 s, nie zrobione), aplikacja ok. 2,5 s (importy 1,3 s, okna 1 s).
  **Dalsze skracanie odpuszczone** (decyzja Piotra 2026-12-19, stoper: ok. 24 s): własne jądro trzeba by przebudowywać przy każdej aktualizacji,
  a tester ma być aktualizowany i bezpieczny; NVMe tylko przez USB 3 na zewnątrz (Pi 4 nie ma PCIe), zysk najwyżej 2–4 s, a pobór 1–3 W;
  karta Samsung EVO+ nie przyspieszy (obecna: 44 MB/s, 2256 odczytów 4k/s – karta to ok. 2 s startu).
- **Autostart aplikacji**: `~/.config/autostart/lantester.desktop` (z `install.sh`); druga instancja sama się zamyka
  (`lantester-gui.lock`), więc po aktualizacji najpierw zamknąć starą (Ctrl+Q).
- **Link < 1000: kabel czy port?** Na kablu 2-parowym switch (USW-Flex-Mini) 3× próbuje 1 Gb/s, potem przestaje go
  oferować i `ethtool` pokazuje „partner max 100”. Dlatego `cable_probe` uzgadnia link od nowa i patrzy w rejestr 10 PHY,
  czy partner na początku ogłasza 1000 (ok. 2 s); wynik w `/run/lantester-cable.json` ważny dla tego samego `carrier_changes`.
  GUI dostaje zdarzenia `probe` i nie reaguje wtedy na znikający link.
- **Mruganie portem** (`--blink`, X „Mrugaj” na wynikach LAN): PHY sterowany rejestrami MII; wzór `BLINK_PATTERN`:
  3 krótkie błyski 100 Mb/s + 1 długi 1 Gb/s (na USW-Flex-Mini: pomarańczowa / zielona); gdy 1 Gb/s nie wstaje – same krótkie.
  Dioda gaśnie od razu, świeci dowolnie długo, ale zapala się najwcześniej po ok. 1,6 s (1 Gb/s: 3,4 s;
  wymuszone 100: 1,9 s) – dlatego Morse nie ma sensu. Na koniec wracają prędkości 10/100/1000 (`restore_speed`).
  Zrywa SSH po kablu – zdalnie testować przez Wi-Fi.
- **Zasilanie**: z portu USB komputera (5 W) bateria praktycznie się nie ładuje przy włączonym testerze; ładowarka
  17 W daje ok. 46 %/h. Przy pustej baterii bez ładowarki tester wpada w pętlę restartów (2026-12-12).
  Wyłączając aplikację do testów zdalnych, pamiętać: nikt wtedy nie pilnuje baterii.
- **Pętla restartów przy pustej baterii** (2026-12-12): po starcie na ładowarce miernik jeszcze przez minuty pokazuje 3%, a trend jest
  znany dopiero po 5 min – aplikacja wyłączała ładujący się tester. Teraz ładowarkę poznaje po napięciu (`bat_state`, ≥ 3,60 V przy
  ≤ 20%) i odwołuje odliczanie. Wyłączanie przy 8% (było 5%): po `poweroff` przy 3,43 V dziennik urwał się bez śladu zamykania.
  Nie wyjaśnione: co samo włącza tester po `poweroff` bez ładowarki (podejrzany moduł UPS).
- **lldpd tylko słucha** (`-r`, decyzja Piotra) i zna LLDP, CDP, EDP, FDP, SONMP – drop-in
  `/etc/systemd/system/lldpd.service.d/lantester.conf`. Test bez sprzętu Cisco/Extreme: `testy/udawaj_switch.py cdp|edp`
  na laptopie (kabel laptop–tester) albo na parze veth. CDP przychodzi co 60 s.
- **PoE z LLDP** (2026-12-15, `_poe`): lldpd odczytuje IEEE 802.3 Power via MDI i LLDP-MED; kafelek Switch pokazuje „PoE 25,5 W” / „PoE wyłączone” /
  „port bez PoE”, szczegóły: standard, klasa, pary, moc dla portu, priorytet; trafia też do gniazda i raportu PDF. To deklaracja switcha – tester
  nie pobiera prądu i nie mierzy napięcia. Brak informacji = switch nic nie podał (jak USW-Flex-Mini). Sprawdzone tylko na udawanym switchu
  (`testy/udawaj_switch.py lldp --poe at|af|off|bez`, lldpd w `ip netns` na parze veth na testerze); CDP-owego PoE lldpd nie odczytuje. Prawdziwy switch (USW-Flex, 2026-12-15): nie wysyła PoE portu (brak TLV Power via MDI), tylko LLDP-MED „PD, 51 W” = sam jest zasilany z PoE – to opis urządzenia, nie portu, więc kafelek nic nie pokazuje, a szczegóły to wyjaśniają.
- **Podszyty punkt dostępowy** (prośba Piotra 2026-12-24, `radio_autotest.mark_suspects`, w skanie i na kafelku Zabezpieczenia): porównanie punktów o tej samej albo
  prawie tej samej nazwie. Mocne = otwarty/WEP obok zabezpieczonych albo zwykłe hasło obok Enterprise (UWAGA, czerwony wiersz); słabe = inny producent, losowy adres,
  nazwa różniąca się drobiazgiem („odstaje od reszty sieci”, bo tak wygląda też wzmacniacz). Zawsze pisać „podejrzenie”. Kopii z tym samym adresem i zabezpieczeniami
  nie widać. Testy: `testy/test_wifi_bezp.py`. Na testerze jeszcze niesprawdzone.
- **Sieć bez DHCP** (prośba Piotra 2026-12-15): `t_address` bez adresu słucha 10 s (`listen_ipv4`, ARP i rozgłoszenia, nic nie wysyła), proponuje
  najczęstszą sieć /24, bramę .1/.254 i wolny adres od .250 w dół sprawdzony `arping -D` (z 0.0.0.0 – tester się nie przedstawia); w 10 s słychać
  tylko część urządzeń (10–12 z ok. 50), dlatego sprawdzanie. Enter na kafelku Adres IP bez adresu = formularz (adres/maska, brama, DNS), A w szczegółach
  = zmiana albo puste pole = DHCP. Brak DHCP da się udać tylko blokadą na wejściu karty (`nft` netdev ingress, `udp sport 67 drop`) – zwykła zapora
  nie działa, bo klient DHCP czyta z gniazda pakietowego. Sprawdzone tak na testerze 2026-12-15; sonda „Serwery DHCP” widzi wtedy serwer i tak.
- **Sieć bez DHCP i cisza** (2026-12-18, zgoda Piotra na aktywne pytanie): obiekt z BMS – urządzenia ze stałymi adresami same nic nie nadają, a 10 s
  nasłuchu nic nie dało. Teraz `t_address` bez adresu po nasłuchu szuka sam (`discover`, bez zajmowania adresu IPv4): ping IPv6 do ff02::1 (MAC-i
  urządzeń z IPv6), mDNS i BACnet Who-Is z 0.0.0.0 (odpowiedzi multicastem/rozgłoszeniem), ARP z 0.0.0.0 o ok. 14 tys. typowych adresów
  (`discover_targets`: 192.168.x po 15 adresów, wybrane 10.x i 172.16–31.x po 5) – cała lista, 1000/s, ok. 14 s; znalezione sieci /24 (do 4) w całości.
  Wynik: wszystkie sieci z liczbą urządzeń, lista urządzeń, propozycja wolnego adresu w najliczniejszej → Enter = formularz. Urządzenia tylko po IPv6 =
  „adres spoza typowych”. Sprawdzone w `ip netns` na testerze (ciche urządzenia, BACnet, adres spoza listy) i w sieci Piotra (bez własnego adresu
  41 urządzeń w 18 s, 19 z nich odpowiedziało na mDNS). Kafelek Adres IP bez adresu: Enter = szczegóły (sieci, propozycja, urządzenia), A = formularz.
  **Etap C** (`--discover-full`, klawisz C w szczegółach Adres IP i Serwery DHCP, tylko bez adresu): po kolei 192.168/16, 169.254/16, 10.x.x po 5
  typowych adresów, 172.16/12 (ok. 25 min), ekran `DiscPage` z postępem; Esc / wypięty kabel = „stop” na wejściu silnika (wynik zostaje); sam kończy,
  gdy każdy MAC z odpowiedzią IPv6 ma adres IPv4. Wynik zastępuje kafelek Adres IP. 10/8 w całości (4,5 h) pominięte. Sprawdzone w `ip netns`.
  **Inna adresacja przy działającym DHCP** (prośba Piotra 2026-12-19: u klienta tester dostał adres z DHCP, a na tym samym kablu były urządzenia ze
  stałymi adresami z innej sieci – lista Sąsiedzi ich nie pokazała): **S** (albo wiersz „Szukaj innych adresacji…”) na liście Sąsiedzi = `--discover-quick` –
  to samo szukanie (bez własnej sieci testera, `own_nets`), ok. 22 s, ekran `DiscPage` (`quick`); wynik w `App.extra["inne_sieci"]` (gniazdo), sekcja
  „Inna adresacja” (fioletowa) zaraz pod problemami i nowymi urządzeniami (`rank` 4; prośba Piotra 2026-12-19, wcześniej na dole listy). Enter na takim urządzeniu = `adres.py --alias` (drugi adres w jego /24) i ping; adres zdejmowany po wyjściu
  z pingu, wypięciu kabla, zamknięciu i przy starcie aplikacji. Nasłuch bierze z ramek IPv4 tylko rozgłoszenia/multicast z adresów prywatnych –
  odpowiedź 1.1.1.1 na ping testera przychodzi od routera i router wyglądał na urządzenie z „inną adresacją” 1.1.1.0/24 (inspekcja 2026-12-19). Sprawdzone w `ip netns` (własna 10.20.30.x, znaleziona 192.168.5.20, ping z .249).
  **Sieć zamknięta na szaro** (2026-12-24, `Ctx.no_uplink`, `not_checked`): adres jest, a sieć nie podaje bramy → Brama, Internet, DNS i porty (przy stałym
  adresie też Serwery DHCP) = POMINIĘTO z opisem, kafelek LAN „sieć zamknięta”. Zostaje BŁĄD, gdy DHCP podał bramę albo DNS jest spoza podsieci
  (błąd ustawień). Bez adresu IP te kafelki też szare („nie sprawdzono”), czerwone zostają Adres IP i Serwery DHCP. Brama jest, a internetu nie ma =
  dalej BŁĄD: awarii nie da się odróżnić od celowej blokady.
- **Port 100 Mb/s na zielono** (prośba Piotra 2026-12-24): tylko gdy `cable_probe` sprawdził, że port od początku nie oferuje 1000 (`partner_1000 is False`),
  link 100 Full; szczegóły i PDF mówią, że pary 4-5 i 7-8 nie są sprawdzone. Kabel (partner umie 1000), 10 Mb/s i nieudana próba = UWAGA, półdupleks = BŁĄD.
  `check_port_speed`: prędkości portu z LLDP (802.3 MAC/PHY, `auto-negotiation` w lldpctl) potwierdzają wynik; LLDP „umie 1000”, a kabel nie = UWAGA bez
  przesądzania o kablu, bo prosty switch bywa, że przepuszcza LLDP z dalszego urządzenia. Link i Autonegocjacja przychodzą wtedy z silnika drugi raz.
  Testy: `testy/test_port100.py` (bez sprzętu), `testy/udawaj_switch.py lldp --mau 1000|kabel|100`. Na testerze jeszcze niesprawdzone.
- **Pierwsza grupa z listy funkcji** (prośba Piotra 2026-12-20): Usługi – sposoby logowania SSH (zapytanie „none”, bez prób hasła) i udziały SMB
  (`smbclient -N`); DNS i porty · R = porównanie DNS sieci z Cloudflare/Google/Quad9; Internet · X = trasa z jakością przeskoków (`--mtr`, minuta);
  Sąsiedzi · B Opis = historia obecności (pierwszy raz, ostatnio przed wizytą, wizyty – ze spisu), L w opisie = własna nazwa i notatka (spis sieci,
  sejf; `spis.set_label`, w wierszu zamiast nazwy z sieci); wiersz „Szukaj na liście…” (filtr, od 9 wierszy); wiersz „Lista na pendrive” = CSV
  (`;`, BOM dla Excela, plik tylko w `/run/user`); Usługi · L = wszystkie porty TCP 1–65535 (partie po 800, ok. 15–60 s) + typowe UDP;
  VLAN · L = test w VLAN-ach (`--vlan`, numery w `/run/user/UID/lantester-vlan.json`, karta `ltvN` na czas testu, sonda DHCP bez brania adresu,
  brama przez ARP z 0.0.0.0; sprawdzone w `ip netns`). Wszystko trafia do gniazda (`extra`) i większość do PDF.
- **Testy na życzenie – B „Testy”** (prośba Piotra 2026-12-20): na kafelkach LAN i Wi-Fi oraz na listach Wi-Fi i Bluetooth B otwiera „Wszystkie testy”
  (`tests_page`, `tests_items`): nazwa, do czego służy, z prawej gdzie mieszka („Brama · L”), Start uruchamia. Nowy test na życzenie = przycisk
  w szczegółach właściwego kafelka **i** wiersz w `tests_items`. Kafelki wyników nie mają już podpowiedzi „Start: szczegóły” (6 przycisków).
- **Switch: 802.1X, rozgłoszenia, pętla** (prośba Piotra 2026-12-20, `l2_listen` w `t_lldp`, 6 s równolegle z LLDP): ramki do wszystkich na sekundę
  (multicast przez PACKET_MR_ALLMULTI), ≥ 300/s UWAGA, ≥ 1500/s BŁĄD, ta sama ramka rozgłoszeniowa ≥ 20 razy = pętla (BŁĄD); 802.1X: nasłuch EAPOL,
  a gdy switch sam nie zapyta – po 2,5 s jedno EAPOL-Start (wyjątek od „tylko słucha”, nic się nie loguje) → UWAGA „port wymaga logowania”.
  Własne ramki testera się nie liczą. Sprawdzone udawanym switchem w `ip netns` (802.1X, burza, pętla); sieć Piotra: 4–15/s, test dalej 12 s.
  Na żywo: Switch · L „Rozgłoszenia na żywo” (`--l2-live`, `L2Page`: wykres od startu, kto najwięcej wysyła; `extra["rozgloszenia"]`, PDF).
- **PPPoE i DHCPv6 w teście automatycznym** (prośba Piotra 2026-12-19, wyjątek od „tylko słucha” – jak sonda DHCP i RS): `pppoe_probe` (PADI, 2 razy,
  zbiera PADO: nazwa koncentratora i usługa; nigdy PADR) równolegle z `dhcp_probe` w „Serwery DHCP” – brak DHCP + PPPoE = UWAGA „kabel z modemu/ONT
  zamiast portu WAN routera”, DHCP + PPPoE = uwaga. `dhcp6_probe` (Solicit z DUID-LL, IA_NA, ORO DNS; nigdy Request) równolegle z nasłuchem RA w IPv6:
  serwery, oferowany adres, DNS; ≥ 2 serwery = UWAGA. Odpowiedzi DHCPv6 czytane z karty (AF_PACKET), bo dnsmasq odpowiada na port nadawcy, a nie 546.
  Sprawdzone na udawanych serwerach w `ip netns` (veth trzeba wyłączyć z NetworkManagera, inaczej zdejmuje adres fe80).
- **Serwery DHCP**: własna sonda (`dhcp_probe`, bez nmap) – zawsze 3 zapytania DISCOVER z prawdziwym MAC (5, gdy cisza), rosnące
  `secs`, serwer = para (server-id, MAC). Sprawdzone na Netis + MikroTik w jednej sieci (2026-12-12).
- **Internet**: adres zewnętrzny z Cloudflare (DNS CH TXT `whoami.cloudflare` @1.1.1.1, zapas HTTP `/cdn-cgi/trace`), operator z Team Cymru
  (DNS), traceroute własny (ICMP, 3 rundy, do 20 skoków) po pingach; wynik zgodny z systemowym `traceroute -I`. Bez internetu kafelek
  pokazuje, dokąd pakiety dochodzą.
- **MikroTik** przez prosty switch nie był słyszalny po CDP/LLDP, tylko po MNDP (UDP 5678 co 30 s). Słucha go aplikacja (`listen_mndp`,
  bez roota, nic nie wysyła) i dopisuje do wyników Switch i DHCP, także po zakończeniu testu. Silnik sam MNDP nie zna.
- **Nazwa z LLDP to tylko to, co switch pamięta** (np. z dawnej adopcji w UniFi, do resetu fabrycznego); egzemplarz
  identyfikuje MAC – jest na kafelku. Ramki LLDP z USW-Flex-Mini mają tag VLAN 1 na zwykłym porcie – test VLAN pomija
  ramki link-local (01:80:c2:00:00:0x) i CDP.
- **Pełna bateria = ok. 92% na mierniku**: ładowarka kończy przy 4,18 V, potem napięcie opada do 4,13 V (noc 2026-12-13/14).
  Ekran pokazuje skalę przeliczoną tabelą `BAT_MAP` (2026-12-15, z dwóch pełnych rozładowań: surowe → % pozostałego czasu pracy,
  ≥ 93 → 100, 8 → 0 = wyłączenie; sprawdzona na trzecim: odchyłka od prostej 4,4 → 2,2 pkt); progi, `battery.csv` i `events.log` są surowe.
  Ładowarkę po napięciu (`BAT_CHARGE_V`) uznaje się tylko, gdy procent nie spada albo napięcie skoczyło o 0,1 V (`v_min` z 20 min) –
  przy zgaszonym ekranie rozładowywane ogniwo ma przy 15–20% aż 3,60–3,63 V i mogło zablokować ostrzeżenie i wyłączenie.
  Ostrzeżenie „podłącz ładowarkę” przy 26% surowo (= ok. 15% na ekranie, 25–35 min zapasu; przy dawnych 15% było ok. 10 min).
- **Czas pracy na baterii** z oszczędnym ekranem (30% / 5% po minucie / wygaszenie po 3 min) i Bluetoothem wyłączonym od ok. 20:50: **3 h 23 min** przy intensywnym używaniu (2026-12-19, kilka restartów i testów); ostrzeżenie 26% surowo pojawiło się 34 min przed wyłączeniem. Wcześniej: **2 h 29 min** (2026-12-14, ekran główny, LAN + Wi-Fi, bez testów; średnio 34 %/h surowo). Zgaszony ekran, bez Wi-Fi, test LAN co 10 min (2026-12-15, `testy/test_baterii.py`): 91 → 33% w 3 h 10 min, średnio 18 %/h (w środku 13–15, poniżej 55% ok. 24 %/h), 19/19 testów 12/12 OK; test obniża napięcie o ok. 20 mV. Powtórka do końca (2026-12-15 rano): od odłączenia 98% do zamknięcia systemu przy 8% **3 h 52 min**, od 91% do 8% 3 h 40 min (z włączonym ekranem 2 h 29 min, czyli ok. +48%); 23/23 testów 12/12 OK. Szacunek 4 h 15 min był za wysoki: miernik w środku skali spada ok. 14 %/h, poniżej 30% ok. 35–48 %/h przy tym samym obciążeniu – to nieliniowość miernika bez pomiaru prądu (stąd pomysł INA260). Przy 8% (3,52 V)
  system zamyka się do końca i nie wstaje sam, ale moduł UPS **dalej zasila Pi** (czerwona dioda) – odcina dopiero 2× przycisk.
- **Długi ping**: przerwa = ≥ 2 s z rzędu bez odpowiedzi. Przyczyna: brak linku / brama / internet. Cel, który od początku milczy
  (sieć bez internetu, brama bez pingu), nie jest przerwą. Pamięć stała (kolumny wykresu łączone po dwie), najwyżej 24 h.
- **Prędkość**: TLS 1.2 z ChaCha20, bo Pi 4 nie ma sprzętowego AES; przy 494 Mb/s procesor zajęty w ok. 10%. Liczone bajty danych
  (pełny 1 Gb/s = ok. 940 Mb/s). Cloudflare po kilku pomiarach odmawia pobierania na godzinę (429, wysyłanie działa dalej) – wtedy
  pobieranie samo przechodzi na Hetznera lub OVH (najwyżej 2 połączenia naraz, wymagany User-Agent, więcej = 429). Pełny 1 Gb/s sprawdzony 2026-12-15 (iperf3 na laptopie po kablu, ten sam switch): pobieranie 933,6, wysyłanie 941,4 Mb/s, 0 retransmisji, dwa razy tak samo. Laptop z Wi-Fi w tej samej podsieci: serwer `-B` na adresie z kabla i Wi-Fi wyłączone, bo trasa wracała przez Wi-Fi.
- **Ping i prędkość należą do gniazda**: `App.extra` od wpięcia kabla (nowe wpięcie = nowy słownik, chyba że trwa długi ping); trafiają do
  pliku gniazda jako `extra` i do tabeli dnia. Gniazdo zapisane wcześniej dopisuje się samo (`attach`).
- **Duże pakiety IPv4** (2026-12-15, `big_packets4` w teście Internet, także Wi-Fi): ping 1.1.1.1 z DF i 1472 B danych. Przechodzą = nic na kafelku; router
  zgłasza mniejsze MTU (PPPoE, VPN, LTE) = OK i „MTU 1492”; giną bez zgłoszenia = UWAGA, „duże giną >X”, granica szukana połowieniem (do ok. 10 prób)
  i sprawdzenie, czy do bramy dochodzą. Sprawdzone w `ip netns` (router z MTU 1400, z ICMP i bez); sieć Piotra: 1500 B przechodzą, +0,5 s.
- **IPv6** (`t_ipv6`): wysyła zapytanie o router (RS) i 4 s zbiera ogłoszenia (RA). Brak IPv6 = OK; UWAGA, gdy ogłoszone, a nie działa, brak
  adresu, 2 routery albo giną duże pakiety. Sieć Piotra nie ma IPv6 (2026-12-14) – sprawdzane w `ip netns` na testerze; nigdy nie ogłaszać
  RA w prawdziwej sieci.
- **Wi-Fi jest na stałe wyłączone** (decyzja Piotra 2026-12-14): aplikacja włącza radio (`nmcli radio wifi on`, sudoers) po wejściu w tryb Wi-Fi i
  wyłącza 10 s po wyjściu (`check_radio`), a także po 5 min bez dotykania na ekranach Wi-Fi (`WIFI_IDLE_OFF_S`; 2026-12-20 tester zostawiony na wynikach Wi-Fi
  trzymał radio do pustej baterii); test, skan i łączenie same je wtedy włączają (`when_wifi_ready`). **SSH tylko po kablu**; gdy testy zrywają link, uruchamiać je w tle. Ctrl+Q w aplikacji włącza Wi-Fi.
  Bez kabla z internetem zegar się nie ustawi (brak RTC), a wyniki gniazd czekają na wysyłkę.
- **Nagrywanie** (`nagrywanie.py`): `tcpdump -Z piotr` oddaje roota zaraz po otwarciu karty, dlatego da się go zatrzymać bez sudo; polecenie w
  `tcpdump_cmd` musi być identyczne z regułą sudoers. Koniec przy 1 GB, 24 h albo < 3 GB wolnego. Wydajność (iperf3 w `ip netns` na testerze,
  8 s): do 300 Mb/s bez strat, 400 Mb/s ok. 11% zgubionych. Zwykły port switcha pokazuje tylko ruch testera i rozgłoszenia.
  Pendrive otwiera się tylko z aplikacji uruchomionej z autostartu (sesja przy ekranie); uruchomiona przez SSH nie ma zgody polkit.
  **Nagrania zawierają cudzy ruch – nie wysyłać na GitHub** (żaden skrypt tego nie robi).
- **Szerokość okna**: zmienny tekst (nazwy producentów, switchy) w zwykłym `QLabel` poszerzał całe okno ponad 640 px i ucinał wszystkie ekrany – używać
  `ElideLabel`, `setWordWrap` albo polityki `Ignored` (2026-12-14).
- **Tekst z sieci to tekst** (2026-12-16): SSID, nazwy LLDP/BT/mDNS, błędy poleceń – `QLabel` z `PlainText` albo `html.escape` w tekście z HTML
  (AutoText brał „<b>” z nazwy sieci za formatowanie).
- **Hasło Wi-Fi klienta** (2026-12-16): profil `save no`; błędy `nmcli` bez polecenia (opis `TimeoutExpired` zawiera hasło), bez hasła i nazwy sieci
  (`_nm`, `_nm_error`) – idą do jawnego `events.log`. `install.sh` usuwa z karty profil zapisany przez starsze wersje.
- **Kabel wypięty po silniku** (2026-12-16): gdy silnik skończył, a trwa szukanie nazw i wybranych urządzeń (`targets_busy`), wynik 12 testów zostaje
  (`cut_after`), odpadają tylko wybrane urządzenia („bez wybranych urządzeń”) – wcześniej cały wynik ginął. Sieć dla spisu ustalana przed zadaniem w tle.
- **Komputer z kablem i Wi-Fi w jednej podsieci** (Linux, `arp_ignore=0`) odpowiada każdą kartą na oba adresy: `multi_homed` = adresy połączone
  wspólnymi MAC-ami, 2 ≤ kart ≤ adresów ≤ 4 → „dwie karty jednego urządzenia”, nie konflikt – także gdy jedna odpowiedź zginęła (2026-12-16: fałszywy
  konflikt na adresie Wi-Fi laptopa). Spis trzyma dla takiej karty zapisany adres (`_fixed`), żeby nie liczyć zmiany adresu.
- **Listy kończą się na ostatnim wierszu** (prośba Piotra 2026-12-19): strzałki nie przeskakują z końca na początek – na żadnej liście
  (`ListPage.move`; Sąsiedzi mieli własne zawijanie, usunięte).
- **PIN po włączeniu**: kursor od razu w polu, bez klikania (prośba Piotra 2026-12-19). Siatka wyników ustawia zaznaczenie na kafelku tylko,
  gdy jest widoczna – test w tle zabierał kursor z pola PIN-u ok. 0,5 s po starcie; znak wpisany bez kursora i tak trafia do pola.
- **Gest „wstecz”** (prośba Piotra 2026-12-14): przesunięcie w poziomie ≥ 90 px w dowolną stronę = Esc (`track_swipe`), także z kafelka lub wiersza listy; cofa
  też dotknięcie tytułu w pasku. Dotyk dochodzi jako mysz (labwc `mouseEmulation`).
- **GUI da się obejrzeć na laptopie** bez testera: `QT_QPA_PLATFORM=offscreen` + PySide6 (koło z PyPI) i `w.grab().save()`.
- **Zabezpieczenia** (decyzja Piotra 2026-12-14, robi je `install.sh`): SSH tylko kluczem, zapora `system/firewall.nft` (z zewnątrz tylko SSH; nowy
  nasłuch w aplikacji = dopisać regułę), wyłączone rpcbind/NFS, avahi nie ogłasza nazwy – **`lan-tester.local` już nie działa**, w `~/.ssh/config`
  laptopa jest adres IP (może się zmienić: wtedy odczytać z kafelka „Adres IP”). Zmiany w SSH i zaporze wgrywać zdalnie tylko z samoczynnym cofnięciem
  (`systemd-run --on-active=300 …`). Nazw sieci, adresów i MAC-ów nie wpisywać do tego repo – jest publiczne.
- **PIN** (decyzja Piotra 2026-12-14): pytanie po każdym włączeniu, Esc = testy bez zapisu. Najkrótszy 4 znaki, aplikacja pokazuje, ile wytrzyma
  (4 cyfry po wyjęciu karty = minuty, bo jedna próba to ok. 2 s na Pi, a na mocnym PC ułamek). Zapomnianego nie da się odzyskać. `report.sh`
  działa tylko przy otwartym sejfie; zdalnie PIN-u nie podawać ani nie zapisywać. Zapis w sejfie ok. 20 MB/s (zwykły ok. 30).
- „drop rx” to zwykle nieobsługiwane protokoły, nie błędy łącza.
- Raspberry Pi nie ma zegara RTC – czas startu pochodzi z ostatniego zapisu (fake-hwclock).

## Przystawka PoE i mapa gniazd (sprzęt, od 2026-12-16)
Projekt elektryczny gotowy, następny etap: dobór elementów z magazynu JLCPCB → schemat w KiCadzie → płytka.
Pełny opis: `docs/przystawka/specyfikacja.md` i `docs/przystawka/projekt-elektryczny.md` (przeczytać przed pracą).
- **Budowa pod znakiem zapytania** (2026-12-19, `docs/przystawka/oplacalnosc-2026-12-19.md`): do 2 sprawnych pełnych płytek potrzeba do ok. 10 tys. zł,
  hobbystycznie Piotr uznał to za bezsensowne; gotowe urządzenia i ceny są w tym pliku. Decyzja otwarta – bez zgody Piotra nie zaczynać schematu
  w KiCadzie i nic nie zamawiać.
- **Osobna rozmowa i osobny folder**: sprzętem zajmuje się rozmowa w `~/projekty/lantester-hw` (druga kopia repo), oprogramowaniem
  ta w `~/projekty/lantester`. Rozmowa sprzętowa zmienia tylko `hardware/` (projekt KiCad), `docs/przystawka/` i ten rozdział.
- Piotr nie jest elektronikiem: decyzje techniczne podejmujesz sam i tłumaczysz je prosto; od niego tylko kierunek.
- **Przystawka = osobna płytka w osobnej obudowie, podłączana kablem USB** (decyzja Piotra 2026-12-18, `przeglad-2026-12-18.md` 8f; wcześniej J2
  wpinane w GPIO – nieaktualne): USB-C + CH340C → ISO7721 → Pico, zasilanie 5 V z USB; Pi widzi `/dev/ttyUSB*`. Obudowa przy boku PocketTerma
  z RJ45 i 4 portami USB (wszystkie wolne z zewnątrz; zajęte tylko USB-C zasilania i micro HDMI ekranu): krótki kabel USB + krótki patchcord do
  portu testera. GPIO i UART-y Pi zostają wolne (R503, transoptor GPIO17), miernik baterii zostaje na pinach 1/3/5/6. J4 (odczepy PoE Pi) usunięte
  2026-12-18: zastąpił je transformator 802.3bt na płytce. Pierwsza seria: 24 końcówki ID.
- **Serie** (plan Piotra 2026-12-18): 2 szt. prototyp, 2 szt. poprawki, 10 szt.; szacunek razem ok. 11–12 tys. zł z VAT (po inspekcji 8i; ok. 1100–1200 zł/szt.
  końcowej serii, sama seria 10 szt. ok. 640–690 zł/szt.; części ok. 102 USD z podsłuchem, 86 USD bez). **Podsłuch ruchu w trybie miernika od 1. serii** (decyzja Piotra
  2026-12-18, przegląd 8g): RTL8367SC + T2 + gniazdo MONITOR do portu testera, część wyłączalna; prototyp: obie płytki pełne, jedna przerobiona na wersję bez podsłuchu (8j).
  Schemat blokowy: `docs/przystawka/schemat-blokowy.html` (generuje `schemat-blokowy.py`; artefakt claude.ai bcf6cacd-30de-49ba-9cb4-5a3b0a8b7e4a):
  U28 po stronie kabla, sterowany z Pico (SMI), przetwornica izolowana 5 W VRB0505S-5WR3, K13–K22 przekaźniki podsłuchu (przegląd 8h, 8i).
- **Inspekcja schematu blokowego** (2026-12-18, przegląd 8i) – poprawki, nie cofać: INA237 na osobnej masie pomiarowej (B0505S-1WR3 + HT7533-1,
  I²C przez ISO1540, masa INA kotwiczona przez BAS70-06 + 2 × GAQY do niższej z żył 1/4, GP16) – na wspólnej masie wejścia INA schodziły do −0,74 V
  (test PoE) i −4,3 V (miernik), a granica to −0,3 V; stara kotwica 200 kΩ usunięta. T2 dołączany do J3 przez K19–K22 (wyłączony U28 psuł link).
  Inwerter DTR# (74LVC1G04), nadzorca MAX810M → OE bufora obciążenia (przekaźniki nie mogą puszczać pod prądem), GAQY na ekranie (tylko mapa).
  PoE pasywne 48 V: najwyżej 1,2 A na środek T1 (ok. 55 W). Podsłuch: ok. 0,87 A z USB, bateria testera ok. −40%; zanik zasilania = kamera
  traci PoE na kilka ms i link na ok. 3 s.
- **Trzy wersje montażu z jednej płytki** (pomysł Piotra 2026-12-18, przegląd 8j; „wersja 1–3”, bo W1–W8 to żyły): 1 „PoE” (J1, test portu PoE
  bez linku, mapa) ok. 65 USD części, 2 „+ przelot” (J3, K9–K12: kamera w linii, testy LAN, PoE z linkiem) ok. 74 USD, 3 „+ podsłuch” ok. 102 USD.
  W wersjach 1 i 2 zworki 0 Ω zamiast K13–K18; wersję program czyta z rezystorów na P13/P14 ekspandera. JLCPCB = jedna lista elementów
  na zamówienie, więc w praktyce „baza” (wersję 2 dolutowuje się ręcznie do 1) i „pełna”; osobne zamówienie bazy opłaca się od ok. 6 płytek.
- Główne decyzje (nie cofać bez powodu): Pico (RP2040) jako moduł za barierą izolacji (ISO7721 + przetwornica 2 W); dwa gniazda WEJŚCIE/WYJŚCIE
  z przekaźnikami przelotowymi (styki spoczynkowe = zwykły kabel); boczniki w żyłach 1,2,4,5 + 4× INA237 (8i: osobna masa) wspólne dla trybu miernika i testu PoE;
  TPS2372-4 zawsze prosi o klasę 8 i odczytuje przydział z TPH/TPL/BT; obciążenie 5 stopni rezystorów cementowych (800/400/200/100/50 Ω),
  do 90% przydziału przez ok. 1 s; mapa żył przez 2× 74HC4067 i 2× ADS1115, końcówki ID 10–300 kΩ (512 numerów z sumą kontrolną);
  rzeczy niebezpieczne po zawieszeniu programu tylko na nóżkach Pico; płytka 4-warstwowa, tory par 100 Ω, pas izolacji ≥ 4 mm.
- **Elementy z JLCPCB dobrane** (2026-12-18): `docs/przystawka/elementy-jlcpcb.md` – lista z kodami LCSC i zmiany wymuszone magazynem: TPS2373-4
  (TPS2372-4 brak; VC_IN z VDD przez 22 kΩ + Zener 12 V, inaczej TPH/TPL/BT migają), INA237 (INA228 brak), FQD13N10L + bufor 74AHCT541 na 5 V
  (brak tranzystora 100 V sterowanego 3,3 V), stopnie 750/390/200/100/50 Ω. Stan magazynu sprawdzać API JLCPCB
  Przegląd założeń 2026-12-18 (`przeglad-2026-12-18.md`): końcówka ID + 3 rezystory łączące pary, każdy z diodą (inaczej skrzyżowanie T568A/B = poprawny kabel z innym numerem;
  diody wszystkie w jedną stronę = końcówka niewidoczna dla pomiaru pojemności przy zaporze, wzór Fluke, rozbita para i długość z końcówką – 8e),
  grupa Mapa na GAQY210S, 4 × INA237, wybór klasy 8/6/4, BAV199, ochrona ESD żył do doboru.
  (`POST jlcpcb.com/api/overseas-pcb-order/v1/shoppingCart/smtGood/selectSmtComponentList`, `{"keyword":…}`); jlcsearch.tscircuit.com gubi części.
- Do sprawdzenia na prototypie: nagrzewanie i przeciążenie rezystorów cementowych (karta katalogowa), kalibracja długości kablem 8,1 m.
- **LLDP z prośbą o moc** (decyzja Piotra 2026-12-18, `przeglad-2026-12-18.md` 8c): wyjątek od „lldpd tylko słucha” – tylko w teście PoE przystawki,
  gdy switch mówi LLDP i przydział sprzętowy jest za mały; własny nadajnik w silniku przystawki, minimum TLV (bez nazwy i opisu), TTL 20 s, na koniec TTL 0.
- **Ładowanie testera z PoE – odrzucone** (decyzja Piotra 2026-12-17): moduł PD (np. Ag5405) na złączu PoE Pi + luty do VBUS USB-C dawałby tylko
  „jest PoE / nie ma”, a zabrałby J4. Zostaje pełna przystawka: kabel w WEJŚCIE, patchcord z WYJŚCIA do portu testera = wszystkie testy bez przepinania
  (po kolei). **Od 2026-12-18 (decyzja Piotra): transformator 802.3bt T1 (H2415G) na płytce** – test PoE do 71 W idzie razem z linkiem 1 Gb/s
  (przez T1 na WYJŚCIE), J4 usunięte (`przeglad-2026-12-18.md`, 8b).

## Otwarte tematy (stan na 2026-12-14)
- **Zabezpieczenie włączonego testera** (przegląd 2026-12-16): sejf chroni wyłączony tester i wyjętą kartę; włączony jest otwarty (budzenie bez PIN-u,
  Ctrl+Q → pulpit, pełne sudo bez hasła z Raspberry Pi OS). Piotr myśli o **czytniku linii papilarnych**: odcisk nie zastąpi PIN-u przy włączeniu
  (szyfrowanie potrzebuje tajnego klucza, czytnik mówi tylko „pasuje”), ale może odblokowywać ekran po bezczynności i Ctrl+Q. Wybrany (2026-12-16): moduł UART
  z dopasowaniem w module **R503** (3,3 V) – czytniki USB „nano” działają w Linuksie tylko z łatanym libfprint; wtedy też skróty labwc (terminal) do usunięcia.
- **Lista dla Piotra do zrobienia przy sprzęcie: `PRZY_SPRZECIE.md`** – dopisywać na bieżąco wszystko, czego nie da się sprawdzić zdalnie (prośba Piotra).
- **Porównanie z testerami fabrycznymi** (Fluke i 4 inne), lista „możemy / wymaga elektroniki / nie da się”: `POROWNANIE.md` – nie szukać ponownie.
- **Następne funkcje** (do uzgodnienia): test w wybranym VLAN-ie. IPv6 w teście Wi-Fi zrobione 2026-12-15 (sieć Piotra: „sieć bez IPv6”, test 23 s).
  Zrobione: szczegóły DHCP, zewnętrzny IP/operator, traceroute, nazwy gniazd, długi ping z wykresem, prędkość (internet, iperf3), IPv6, nagrywanie ruchu (PCAP), raport PDF, wybrane urządzenia z listy sąsiadów.
- **Karta sieciowa USB (RTL8153, `r8152`)** – sprawdzona 2026-12-25 na laptopie (karta w `ip netns` jako eth0, silnik bez zmian), pod kątem testera na innym
  komputerze: 12 testów OK w 13 s, liczniki, autonegocjacja, VLAN (`tcpdump` widzi tagi mimo rx-vlan-offload), test w VLAN-ach, inna adresacja, „Co zniknęło?”,
  czuwanie. Ping do bramy ok. 0,4 ms dłuższy niż na karcie wbudowanej. **Nie usypiać PHY (BMCR 0x0800)**: przy trwającym nadawaniu karta się zawiesza (błędy USB,
  „No such device”). Dlatego `Mii.sleep()` na układzie Realteka (`maker`, rejestr 2 = 0x001C) nic nie robi – link gasi samo ponowne uzgodnienie (0x1200);
  na Broadcomie Raspberry Pi bez zmian. `tdr` odmawia na innym układzie niż Broadcom. Sprawdzone 2026-12-26 na karcie przy stałym nadawaniu (mruganie 34 s,
  3 × `cable_probe`, 0 błędów) i w aplikacji (`testy/test_karta_usb.py` bez sprzętu). Na Raspberry Pi sprawdzone tylko udawanymi rejestrami.
  Przejściówka łączyła się tylko jako USB 2.0: 360 / 326 Mb/s, przy pobieraniu karta gubiła ramki; pełny 1 Gb/s wymaga USB 3.0.
- **Maszyna wirtualna z kartą USB** (próba 2026-12-26 na laptopie, QEMU/KVM, Debian 13, przekazana RTL8153 jako USB 2.0; pliki w `~/maszyny/lantester-vm`,
  poza repo): 12 testów OK, VLAN, inna adresacja, „Co zniknęło?”, mruganie, `cable_probe` działają. Ping do bramy ok. 2,1 ms (na samym laptopie 1,2), wysyłanie
  ok. 270 Mb/s, **pobieranie tylko ok. 105–120 Mb/s** (powyżej karta gubi ramki). Czuwanie samo bez fałszywych przerw, ale razem z szukaniem innych adresacji
  pokazało przerwy bramy 3 s, których bez maszyny nie było. Długa próba 6 h (2026-12-26): 0 przerw bramy i internetu,
  0 zaników linku, 0 błędów karty; ping do bramy 2,1 ms (karta wbudowana w tym czasie 0,8 ms, też bez strat). Nazwa eth0 przez plik `.link`, stały profil NetworkManagera z `autoconnect-retries 0`,
  pakiet `firmware-realtek`. VirtualBox / VMware na Windowsie i USB 3.0 niesprawdzone.
- **Koncentrator Baseus z gniazdem sieciowym** (2026-12-26, przez tę samą przejściówkę, USB 2.0): w środku też RTL8153 (`r8152`), za dwoma rozgałęźnikami USB.
  12 testów OK na laptopie i w maszynie wirtualnej, ping do bramy 1,2 / 2,1 ms, na laptopie 352 / 322 Mb/s (jak sama karta), w maszynie 160–240 Mb/s w obie strony, mruganie, `cable_probe`
  przy ruchu, VLAN, inna adresacja, „Co zniknęło?” i czuwanie działają, 0 błędów USB.
- **TDR**: narzędzie uLAN-Cable-Tester (github gali-master) przez MDIO, na testerze w `~/uLAN-Cable-Tester` (poza repo); `ULAN_PHY_ADDR=1`,
  kalibracja 93,8 jedn./m (z 97,4 z uLAN aplikacja pokazała 7,8 m na kablu 8,1 m – poprawione 2026-12-16). Pomiar resetuje PHY i zostawia ogłaszanie tylko 10 Mb/s – po nim `ethtool -s eth0 autoneg on advertise 0x03f`.
  Kabel 8,1 m (2026-12-16): koniec wolny → 4 pary OPEN, 738 / 820 jedn. = 7,6 / 8,4 m (krok ok. 0,84 m, czyli ±0,5 m; kalibracja dobra),
  powtarzalne. Koniec w switchu 100 Mb/s: pary 1,2 i 3,6 OPEN bez długości (0xFFFF), 4,5 i 7,8 INVALID – z urządzeniem na końcu wynik
  bezużyteczny; w porcie 1 Gb/s wszystkie pary INVALID bez długości (raz „OK” na jednej). Czyli TDR tylko bez linku (wolny albo przerwany
  kabel). Pusty port testera: 4 × OPEN z długością 0 w każdym pomiarze → „Nic nie jest wpięte w tester” (2026-12-16).
- **Wi-Fi**: porównanie dwóch sieci Piotra zrobione 2026-12-20 – ten sam AP i kanały (5 GHz kan. 40/80 MHz, 2,4 GHz kan. 6), sygnał ok. −60 dBm, brama 4,5 / 4,9 ms, 0% strat, pobieranie ok. 106 Mb/s; różnica tylko w zabezpieczeniach (główna WPA2/WPA3, druga WPA2). Zamknięte.
- **Pendrive**: sprawdzić kopiowanie nagrania na prawdziwy pendrive (dotąd tylko wykrywanie na sucho i zgoda polkit).
- **IPv6 na żywo**: sprawdzić test przy okazji w cudzej sieci z IPv6 (dotąd tylko symulacja w `ip netns`); Piotr zapisze tam gniazdo.
  U siebie IPv6 nie włączamy i nie pytamy operatora (decyzja Piotra 2026-12-14).
- **Oszczędzanie energii – inspekcja 2026-12-19**: w spoczynku procesor zajęty ok. 0,2% (aplikacja < 1%), 91% czasu na 600 MHz;
  USB 3 usypia się samo, drugie HDMI wyłączone, usługi w tle nic nie robią – programem niewiele do zyskania. Około połowy z 6 W to sam Pi.
  Zrobione: jasność i przygaszanie ekranu (Ustawienia → Ekran). **Bluetooth wyłączony poza skanem BT** (decyzja Piotra 2026-12-19): `set_bt` przez
  `sudo rfkill block/unblock bluetooth` (sudoers), 10 s po skanie i po starcie aplikacji; silnik skanu sam go włącza; stan rfkill przeżywa restart.
  **Usypianie portu bez kabla** (APD BCM54213PE): okazało się włączone od startu (shadow 0x0A = 0x021, SCR3 pozwala uśpić DLL, odczyt 2026-12-19);
  jedyny reset układu (TDR) zapisuje i przywraca te rejestry (`Mii.shadow`, `APD_SHADOWS`). Zysk nie zmierzony (wymaga odpięcia kabla, a SSH idzie po kablu).
- **Bateria**: ekran gaśnie po 3 min bez dotykania, tylko na baterii (`check_idle`, `IDLE_DARK_S`); budzi klawisz, dotyk (czytany wprost z
  `/dev/input`), zmiana linku, każdy komunikat i ładowarka. Długi ping idzie dalej po ciemku. Wyświetlacz pokazuje obraz ok. 3 s po `wlopm --on` (zmierzone 2026-12-15), dlatego przez `WAKE_IGNORE_S` = 4 s po przebudzeniu dotyk i klawisze nic nie wybierają (wcześniej 0,4 s – Piotr klikał w niewidoczny ekran). Zmierzone 2026-12-14 skokami napięcia (5× wł./wył., całość ok. 187 mV ≈ 6 W): ekran 39 mV (21%),
  Wi-Fi 15 mV (8%), Bluetooth < 1%, LAN 1000→100 6 mV (3%), LAN bez kabla 16 mV (9%), procesor 100% +194 mV (pobór ×2).
- **Całkowite odcięcie zasilania przy zamykaniu systemu** (do zrobienia, wymaga lutowania): transoptor PC817 równolegle do przycisku,
  dioda przez 330 Ω z GPIO17 (pin 11) do masy (pin 9); skrypt w `/usr/lib/systemd/system-shutdown/` tylko dla `poweroff` robi dwa kliknięcia
  (`pinctrl`) po odmontowaniu dysków. `dtoverlay=gpio-poweroff` trzyma drugi impuls bez puszczenia – skrypt jest pewniejszy.
  Wolne są wszystkie piny poza GPIO2/3/4 (I2C, przerwanie dotyku); ekran idzie przez HDMI. Modułu zasilania nie widać na I2C.
  Najpierw: Piotr mierzy napięcie na stykach przycisku (gdzie plus) i robi zdjęcie; sprawdzić 2× klik z ładowarką.
- **EEPROM** (2026-12-14): `WAKE_ON_GPIO=0`, `POWER_OFF_ON_HALT=1` – po zamknięciu systemu Pi wyłącza swój układ zasilania; start tylko po
  odcięciu i podaniu zasilania przyciskiem. Kopia: `~/eeprom-przed-2026-12-14.txt` na testerze. Do sprawdzenia przy urządzeniu: włączenie
  po zamknięciu, zachowanie ekranu, czy moduł sam się wyłączy przy małym poborze, ile baterii ubywa przez kilka godzin.
  Zmieniać z podaniem obrazu tej samej wersji, bo samo `--apply PLIK` przy okazji aktualizuje bootloader.
- System tylko do odczytu (overlay) na koniec – wtedy journal i logi do RAM, raporty w osobnym miejscu.
- Nakładka PoE – odłożona (złącze PoE Pi jest wolne; przystawka go nie używa).
