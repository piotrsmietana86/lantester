# Do sprawdzenia przy sprzęcie

Rzeczy, których nie da się zrobić zdalnie. Dopisywać na bieżąco, zrobione skreślać z datą.

## Szybkie (kilka minut)
- [x] ~~**Ustawić PIN**~~ – ustawiony 2026-12-14 (zapisać go w domu, nie da się odzyskać).
- [x] ~~**Nowy klucz do repozytorium raportów**~~ – 2026-12-14: nowy powstał już w sejfie, stary usunięty z GitHuba i z karty, wolne miejsce zgłoszone karcie (`fstrim`).
- [x] **Po ustawieniu PIN-u**: wyłączyć i włączyć tester, podać PIN, sprawdzić, czy są zapisane gniazda. – 2026-12-19 OK.
- [x] **Pendrive** – 2026-12-19: po poprawce wykrywania raport PDF skopiowany i otwarty na komputerze. Nagranie ruchu też skopiowane i otwarte w Wiresharku.
- [x] ~~**Wysyłka gniazda i raportu PDF** na GitHub~~ – działa, 2026-12-14.
- [x] **Dotyk na zgaszonym ekranie**: tester na baterii, 3 min bez dotykania, potem palec – ekran ma się zapalić. – 2026-12-15: budzi się, przez 4 s nic nie wybiera (OK).
- [ ] **Sąsiedzi**: LAN → kafelek Sąsiedzi → dotknąć urządzenia albo Start (ping), L = dodaj do wybranych. Dodać rejestrator i drukarkę, powtórzyć test (A).
  Sprawdzić też palcem: przewijanie listy nie może włączać pingu. Rejestrator także z portem: R „Wpisz” → `adres:554`.
- [ ] **Test Wi-Fi z IPv6**: Wi-Fi → test – 12 kafelków, przedostatnie „IPv6” (u Ciebie „sieć bez IPv6”), ostatnie „DNS i porty”.
- [x] **Nazwy urządzeń**: test LAN → kafelek Sąsiedzi – na liście nazwy (np. „NAS”), producent w drugiej linijce. – 2026-12-15 OK (z nazwami z UniFi i najbliższym switchem z LLDP).
- [x] **Raport PDF z 1–2 gniazd** – 2026-12-19: 2 gniazda na jednej stronie, z uwagą o kamerze Hikvision.
- [x] **Gest „wstecz”**: przesunąć palcem w lewo lub w prawo w szczegółach, na liście i na kafelkach; przewijanie w pionie ma dalej działać. – 2026-12-16 OK.
- [x] **Wi-Fi z wyborem sieci**: skan, połączenie z hasłem, test; po wyjściu Wi-Fi ma się wyłączyć. – 2026-12-16: połączenie z hasłem i test OK (aplikacja uruchomiona z menu), profil tylko w pamięci.
  Profil z hasłem tylko w pamięci (`/run`), po teście usunięty, na karcie nic – sprawdzone 2026-12-16.
  Jeśli w okolicy jest sieć z polską literą w nazwie – nazwa ma wyglądać normalnie (wcześniej „\xc5\xbc” zamiast „ż”).
- [x] **Wypięcie kabla zaraz po teście** (poprawka 2026-12-16; sprawdzone 2026-12-16: wynik 12 × OK został, dopisek „bez wybranych urządzeń”, zapis S i wysyłka OK): gdy wszystkie 12 kafelków jest już kolorowych, a sekundy jeszcze lecą,
  wypiąć kabel – wynik ma zostać na kafelku LAN i dać się zapisać (S). Z wybranymi urządzeniami: dopisek „bez wybranych urządzeń”.

## Dłuższe
- [x] ~~**Aktualizacje systemu**~~ – 2026-12-14: 51 pakietów, restart, test LAN 12×OK. Bootloadera nie zmieniano (jest nowszy; mógłby ruszyć ustawienia EEPROM).
- [ ] **Włączanie po zamknięciu systemu** (nowe ustawienia EEPROM): `sudo poweroff`, zielona dioda przestaje mrugać, 2× przycisk, włączyć ponownie.
  Przy okazji: co robi ekran, czy moduł zasilania sam się wyłączy, ile baterii ubywa przez kilka godzin.
- [x] **Prędkość 1 Gb/s**: laptop z iperf3 na kablu – 2026-12-15 zdalnie: 934 / 941 Mb/s, 0 retransmisji. Zostaje: powtórzyć na ekranie (LAN → T).
- [x] **TDR (długość kabla)** – 2026-12-16: kafelek „Kabel”, kabel 8,1 m z wolnym końcem; mnożnik poprawiony z 7,7–7,8 m na ok. 8,1 m. Z urządzeniem na końcu wyniku nie ma (tylko bez linku). Pusty port: 4 × OPEN z długością 0 → „Nic nie jest wpięte w tester” (poprawione 2026-12-16).
- [ ] **Wi-Fi**: porównanie Twojej sieci głównej i sieci smart home.
- [x] **Pełne rozładowanie z obecnymi ustawieniami ekranu** (30% / 5% po minucie / wygaszenie po 3 min) – 2026-12-19: od odłączenia ładowarki (ok. 18:30, 93%) do samoczynnego wyłączenia (21:53, 8%) **3 h 23 min** przy intensywnych próbach (kilka restartów, testy, skany, kopie na pendrive); ostrzeżenie 26% o 21:19, czyli 34 min przed końcem.
- [ ] **Przyciski po porządkach (2026-12-19)**: na 12 kafelkach R = nagrywanie; w Gniazdach Y = PDF na pendrive; Ustawienia → „PIN i zapisane dane”; hasło Wi-Fi: X pokazuje; litery z klawiatury inne niż L R X Y A B nic nie robią; napisy na ekranach podają tylko te przyciski.
- [ ] **Nowe funkcje 2026-12-20**: na kafelkach LAN przycisk B „Testy” (lista wszystkich testów na życzenie, Start uruchamia); kafelek Sąsiedzi pokazuje rodzaje urządzeń (kamery, automatyka…), a lista rodzaj przy każdym; Switch · L „Rozgłoszenia na żywo”; Brama · X „Czuwanie” – zostawić na godzinę, w tym czasie wypiąć i wpiąć jakieś urządzenie i na chwilę kabel bramy, sprawdzić zdarzenia; potem zapisać gniazdo i zobaczyć czuwanie w raporcie PDF.
- [ ] **802.1X i pętla na prawdziwym sprzęcie** (u klienta albo na switchu zarządzalnym): port z 802.1X ma dać na kafelku Switch „802.1X: logowanie”; pętla (kabel dwoma końcami w ten sam prosty switch, na chwilę) ma dać „PĘTLA?”.
- [ ] **Bluetooth wyłączany poza skanem** (2026-12-19): po skanie BT i wyjściu z listy radio ma zgasnąć po ok. 10 s; ponowny skan ma działać normalnie.
- [ ] **Pomiar kabla (Kabel) po zmianie 2026-12-19**: pomiar ma działać jak dawniej, a po nim wpięcie kabla od razu startuje test LAN.

## Lutowanie (odcięcie zasilania)
- [ ] Zmierzyć napięcie na stykach przycisku (gdzie plus), zrobić zdjęcie, sprawdzić 2× klik z ładowarką.

## Lutowanie (pomiar prądu baterii)
- [ ] **INA260 zamiast MAX17048** (decyzja Piotra 2026-12-18: mało miejsca, INA260 mierzy prąd i napięcie). Kolejność:
  1. `sudo poweroff`, zielona dioda przestaje mrugać, 2× przycisk, **odłączyć ogniwo** od modułu UPS.
  2. ~~Sprawdzić omomierzem~~ – zrobione 2026-12-20: minus ogniwa ↔ pin 6 = 0 Ω, VBus ↔ VIN+ ≈ 0 Ω (drucik niepotrzebny).
     Dalej czeka na czas Piotra (stan 2026-12-23: nie lutowane).
  3. Wylutować MAX17048 (cztery przewody na pinach 1, 3, 5, 6 zostają dla INA260).
  4. Plus: ogniwo → **VIN+**, **VIN−** → wejście „+” baterii w module UPS (przewód ≥ 0,5 mm², krótko). Minus ogniwa bez zmian.
  5. Logika: VCC → pin 1 (3,3 V), GND → pin 6, SDA → pin 3, SCL → pin 5. Alert nie podłączać. Adres 0x40 (wolny na szynie).
  6. Zaizolować (koszulka termokurczliwa), podłączyć ogniwo, włączyć. Zdalnie sprawdzę `i2cdetect` (0x40, bez 0x36) i odczyt.
  Rysunek: `docs/ina260-polaczenia.png`.
  Potem: nowy kod baterii (procent z napięcia wg tabeli z dotychczasowych rozładowań, a po pierwszym pełnym cyklu – z ładunku), cykl uczący.

## Czytnik linii papilarnych (odblokowanie ekranu i Ctrl+Q)
- [ ] Czy **R503** wejdzie do obudowy: otwór ok. 25 mm, kołnierz ok. 28 mm, za ścianką ok. 25–30 mm miejsca (z wtyczką),
  grubość ścianki pod nakrętkę; najlepiej blisko złącza GPIO. Wymiary z pamięci – porównać z rysunkiem sprzedawcy.
  Zdjęcie wnętrza z zaznaczonym miejscem → rozpiszę podłączenie (3,3 V, masa, TX, RX).
- [ ] Zakup R503 (decyzja 2026-12-16). Czytniki USB „nano” działają w Linuksie tylko z łatanym sterownikiem; jedyny pewny na USB
  to używany DigitalPersona U.are.U 4500 (05ba:000a, 65 × 36 mm na kablu) – tylko gdy R503 się nie zmieści.

## W toku
- [x] **Próba baterii** (2026-12-14/15): zgaszony ekran, test LAN co 10 min – 91 → 33% w 3 h 10 min, 19/19 testów OK;
  urwana przy 33% (zasilanie odcięte bez zamknięcia systemu, ok. 2:32). Szacunek całości ok. 4 h 15 min.
- [x] Powtórka do 8% (2026-12-15 rano): **3 h 52 min** od odłączenia ładowarki, 23/23 testów OK, system zamknął się sam przy 8%
  i nie wstał sam przez 4 h (do włączenia przyciskiem).

## Przy okazji u kogoś
- [ ] Sieć z **IPv6** – test i zapis gniazda.
- [ ] Switch **Cisco / Extreme** – czy pokazuje nazwę i port.
- [ ] **Sieć bez DHCP, cicha (obiekt z BMS)** – kabel z komputera BMS w tester; po teście kafelek Adres IP ma pokazać „znaleziono sieć …” (ok. 30 s),
  Enter → Ustaw → nowy test z listą Sąsiedzi. Zapisać gniazdo. Porównać z adresami, które znasz z komputera BMS.
- [x] **Inna adresacja przy DHCP** – 2026-12-19 w sieci Piotra: kamera Hikvision 192.168.254.x znaleziona (S i protokół SADP), ping i usługi przez drugi adres OK. (jak u klienta 2026-12-18): LAN → Sąsiedzi → **S** (ok. 30 s) → na dole sekcja „Inna adresacja”; Enter na urządzeniu
  = ping (tester dokłada na chwilę adres w jego sieci, po Esc go zdejmuje). Zapisać gniazdo.
- [ ] Sieć **bez DHCP** (np. kamery): kafelek Adres IP → Enter → propozycja adresu → Ustaw; po wypięciu kabla tester sam wraca do DHCP.
- [ ] **Porównanie sąsiadów**: z PIN-em test LAN w domu dziś i jutro (po 12 h) – kafelek Sąsiedzi „nowe / brak”, a na liście zaznaczone nowe i brakujące.
- [ ] Switch **z PoE** wysyłający PoE portu w LLDP (Cisco, Aruba, HP, Extreme, Dell) – czy kafelek Switch pokazuje PoE i moc portu. USW-Flex (2026-12-15) PoE portu nie wysyła – szczegóły to wyjaśniają.

## Do ogarnięcia w aplikacji (zdalnie, gdy Piotr wróci do tematu)
- [ ] **Dostęp zdalny przez internet – Tailscale** (temat odłożony przez Piotra 2026-12-23). Propozycja: Tailscale na testerze domyślnie
  wyłączony, włączany w Ustawieniach („Dostęp zdalny”), po restarcie znowu wyłączony (u klienta łączy się z internetem – wyjątek od
  „tylko słucha”); zapora wpuszcza z `tailscale0` tylko SSH, logowanie kluczem; zmiana zapory z samoczynnym cofnięciem. Piotr: konto
  Tailscale, instalacja na laptopie (sam wpisuje hasło), jedno kliknięcie linku logowania testera. Raspberry Pi Connect nie wystarcza (brak SSH dla Claude'a).
- [x] ~~**Raport PDF przy 1–2 gniazdach** na jednej stronie~~ – 2026-12-15: gdy całość się mieści, jedna strona z mniejszymi odstępami (1–2 gniazda), inaczej jak dawniej.


## Funkcje z Nmapa (2026-12-19) – do sprawdzenia przy okazji
- [x] **Usługi urządzenia** – 2026-12-19 w sieci Piotra działa (też kamera z innej adresacji przez drugi adres). Zostaje u klienta: lista Sąsiedzi, zaznaczyć urządzenie, przycisk A. Najciekawsze u klienta: kamery, rejestratory, sterowniki BMS (Modbus, BACnet, SNMP).
- [x] **Porty wychodzące** – 2026-12-19 w sieci Piotra wszystkie przechodzą. Zostaje: kafelek „DNS i porty”, przycisk L w sieci firmowej z zaporą.
- **PPPoE i DHCPv6:** sprawdzone tylko na udawanych serwerach. Przy okazji wpiąć tester w kabel z modemu/ONT z PPPoE (kafelek Serwery DHCP ma pokazać „łącze PPPoE”) i w sieć z IPv6.
- **Kamery ONVIF:** w sieci Piotra żadne urządzenie nie odpowiedziało na WS-Discovery – u klienta z kamerami sprawdzić, czy lista Sąsiedzi pokazuje model.

## Nowe funkcje 2026-12-20 (druga partia)
- Na liście Sąsiedzi wybierz urządzenie i naciśnij B: czy widać historię, potem L i wpisz własną nazwę – po powrocie lista ma pokazać tę nazwę.
- Na liście Sąsiedzi wiersz „Szukaj na liście…” na górze: wpisz np. „kamera” i sprawdź, czy lista się zawęża; Start na tym wierszu pokazuje wszystko.
- Na samym dole listy Sąsiedzi „Lista na pendrive”: z włożonym pendrive’em, potem otwórz plik w Excelu (polskie litery, kolumny).
- Usługi urządzenia (A), potem L „Wszystkie porty”: czy widać postęp w procentach i wynik po około pół minuty.
- Kafelek VLAN, L „Test w VLAN-ie”: na porcie z VLAN-ami (np. port do punktu dostępowego) wpisz numery i sprawdź, czy znajduje DHCP.
- Kafelek Internet, X „Trasa”, oraz DNS i porty, R „Porównaj DNS”: czy wyniki wyglądają rozsądnie.

## Do wgrania i sprawdzenia po świętach (kod z 2026-12-24)
- [ ] **Najpierw aktualizacja** testera (był wyłączony, gdy to powstało): `bash ~/lantester/update.sh`, potem ponowne uruchomienie.
- [ ] **Port 100 Mb/s:** wpiąć tester dobrym kablem w switch, który umie tylko 100 Mb/s – Link i Autonegocjacja mają być zielone.
- [ ] **Kabel na dwóch parach** w porcie 1 Gb/s – ma zostać żółte „switch umie 1000, sprawdź kabel”.
- [ ] **Prędkość portu z LLDP:** kafelek Switch, wiersz „Prędkość portu (wg switcha)” – czy Twoje switche to podają.
- [ ] **Sieć zamknięta:** ustawić stały adres bez bramy w sieci bez DHCP (np. obiekt z BMS) – Brama, Internet, DNS i porty mają być szare.
- [ ] **Zgodność czasu:** kafelek „DNS i porty”, przycisk X – u Ciebie ma wyjść „czas w porządku”. U klienta z rejestratorem sprawdzić, czy pokazuje serwer czasu z DHCP.
- [ ] **Zegar kamery:** lista Sąsiedzi, wybrać kamerę, A – wiersz „Zegar urządzenia” porównać z godziną na obrazie.
- [ ] **Oprogramowanie urządzeń:** na kafelkach B „Testy”, pozycja „Oprogramowanie urządzeń” – mają być kamery i rejestrator UniFi z wersjami.
- [ ] **Podszyty punkt:** skan Wi-Fi u siebie – żadna z Twoich sieci nie ma być oznaczona. Próba: telefon jako punkt dostępowy z nazwą Twojej sieci, bez hasła – ma się pojawić czerwone „Możliwe podszywanie”.
- [ ] **Izolacja gości:** najpierw test LAN po kablu, potem skan Wi-Fi, sieć gości, Start, X „Izolacja gości”. Drugi raz z telefonem w tej samej sieci (wpisać jego adres): raz na tym samym punkcie dostępowym co tester, raz na innym.
- [ ] **Aktualizacje:** po pierwszej ręcznej aktualizacji wejść w Ustawienia → Aktualizacje, X „To moja sieć”, A „Sprawdź”, z ładowarką A „Zainstaluj”, na końcu „Uruchom ponownie”. Potem sprawdzić: czas startu, dotyk, jasność ekranu, test LAN i czy przy następnym włączeniu w domu tester sam sprawdza.
- [ ] **Co zniknęło?** Lista Sąsiedzi, na samym dole „Co zniknęło?…”. Poczekać na „Teraz coś odłącz”, odłączyć przełącznik albo punkt Wi-Fi: lista ma się pojawić po ok. 5–10 s, a po podłączeniu wszystko ma wrócić. Sprawdzić też Y „Nazwij próbę”, A „Nowa próba” i wiersz w raporcie PDF.

## Sieć gości w UniFi (Piotr, w ustawieniach)
- [x] **mDNS:** wyłączyć przekazywanie ogłoszeń do sieci gości (chyba że goście mają wyświetlać filmy na projektorze). – 2026-12-24: zrobione, zmierzone z laptopa.
- [x] **Zapora:** z sieci gości zablokować porty zarządzania routera (22, 80, 443, 8080, 8443); DNS i DHCP zostawić, bez nich goście nie mają internetu. – 2026-12-24: zrobione, zmierzone; internet gości działa.
- [x] **Po próbach:** wyłączyć „Lock to AP” dla Shelly i włączyć z powrotem sieć Wi-Fi urządzeń domowych; sprawdzić, czy wszystkie wróciły. – 2026-12-24: zrobione, wszystkie 12 urządzeń odpowiada.
- [x] **Potem pomiar kontrolny** funkcją „Izolacja gości” (tester albo laptop): bez uwag o routerze i nazwach z innej sieci. – 2026-12-24: zrobione z laptopa, bez uwag.
- [x] **Urządzenie operatora przed routerem:** druga reguła zapory, z sieci gości do strefy „Zewnętrzne”, na adres tego urządzenia, TCP, wszystkie porty. – 2026-12-24: zrobione, zmierzone z laptopa; internet gości działa.
- [ ] **Do rozważenia:** „Device Isolation (ACL)” – goście na dwóch różnych punktach dostępowych; najpierw sprawdzić, czy przełączniki Flex i Flex Mini to obsługują. W domu niekonieczne.

## Laptop: samoczynny start po zaniku prądu (ustawiony 2026-12-24)
Sam restart sprawdzony: logowanie i wznowienie obu rozmów w ok. 40 s. Zostaje próba z wtyczką, gdy Piotr jest przy laptopie i żadna rozmowa nie pracuje:
- [ ] Zamknąć system z menu, poczekać aż zgaśnie, wyjąć wtyczkę na pół minuty, włożyć bez naciskania przycisku. Laptop ma włączyć się sam (ustawienie BIOS-u „AC Power Recovery”). Jeśli nie: włączanie codziennie o stałej godzinie.
- [ ] To samo z przerwą co najmniej półtorej godziny – czy Claude wznawia rozmowę bez pytania o streszczenie.
- [ ] Na koniec raz wyjąć wtyczkę przy włączonym laptopie (tak wygląda prawdziwy zanik).

## Karta sieciowa USB na laptopie (testy zaczęte 2026-12-25)
- [ ] Pomiar pełnej prędkości: dopiero na docelowym laptopie, który ma złącze USB-C (decyzja Piotra 2026-12-26: przejściówki nie kupujemy). Na laptopie z Linuksem obecna przejściówka z USB-C na USB-A daje tylko USB 2.0, a po obróceniu wtyczki karty nie widać.
- [x] Wyjąć i włożyć kabel sieciowy w trakcie czuwania – 2026-12-26: zanik i powrót zgłoszone, przerwa 18 s, 1 Gb/s i ten sam adres wróciły same, brama odpowiadała 3 s po powrocie łącza, 0 błędów karty.
- [x] To samo dla koncentratora Baseus – 2026-12-26: po 10 s bez kabla 1 Gb/s i ten sam adres wróciły same, bez strat (czuwanie było wtedy wyłączone, więc samego zapisu zdarzeń na Baseusie nie ma; na karcie z tym samym układem działa).
- Gniazdo laptopa jest oznaczone SS (USB 3.0), a karta i Baseus łączą się w nim przez przejściówkę jako USB 2.0 – najpewniej ogranicza przejściówka z USB-C na A. Potwierdzić można pendrive'em USB 3.0 wpiętym wprost w to gniazdo.
- [ ] Na testerze po aktualizacji: X „Mrugaj” i pomiar kabla („Kabel (TDR)”) mają działać jak dotąd (zmieniony wspólny kod, 2026-12-26).
- [ ] Na docelowym laptopie z Windowsem: maszyna wirtualna z kartą wpiętą wprost w USB-C – 12 testów i prędkość (w próbie na Linuksie pobieranie tylko ok. 120 Mb/s).
- [ ] Na testerze po aktualizacji: czuwanie zostawione na co najmniej godzinę (Brama, X) – urządzenia Wi-Fi nie powinny seryjnie „znikać” i „wracać” (poprawka 2026-12-26).

## Obchód z Wi-Fi (napisany 2026-12-26, na testerze niesprawdzony)
- [ ] Wi-Fi, lista sieci, wybrana sieć, Y „Obchód”, hasło. Zmierzyć kilka miejsc na różnych piętrach: czy sygnał na żywo się zmienia, czy tester przechodzi na bliższy punkt (inna litera nadajnika).
- [ ] Jedno miejsce bez zasięgu: ma być „brak połączenia”, a po powrocie w zasięg tester ma sam się połączyć.
- [ ] To samo bez hasła (puste pole): sama siła sygnału.
- [ ] Porównać w jednym miejscu z telefonem. Sprawdzić, czy w dobrym miejscu nie pojawia się „giną pakiety” (na testerze ekran zakłóca Wi-Fi).
- [ ] Select dwa razy, potem Gniazda i R „Raport PDF”: tabela miejsc od najsłabszego. Poprzednie Wi-Fi ma wrócić.
- [ ] Czuwanie: wyjąć kabel na 20 s i włożyć. Ma być zanik i powrót łącza, bez „brama nie odpowiada”.
