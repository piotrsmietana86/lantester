# Porównanie z testerami fabrycznymi (2026-12-14)

Porównane z materiałami producentów: Fluke LinkIQ / LinkIQ Duo, NetAlly LinkRunner AT 4000, Pockethernet 2, TREND NaviTEK NT Pro,
Platinum Tools Net Chaser (starszy; B&H oznacza go jako wycofany). Wybór własny – wiarygodnego rankingu popularności nie znaleziono.

✓ jest · ◐ częściowo · ✗ nie ma · – brak informacji w przeczytanych materiałach

| Funkcja | LinkIQ | LinkRunner AT 4000 | Pockethernet 2 | NaviTEK NT Pro | Net Chaser | lantester |
|---|---|---|---|---|---|---|
| Mapa żył | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ |
| Długość i miejsce usterki | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ (plan: TDR) |
| Jakość kabla pod obciążeniem | ✓ do 10 Gb/s | ✓ 1 Gb/s | ✓ | ✓ | ✓ 1 Gb/s | ◐ (liczniki błędów, iperf3) |
| PoE pod obciążeniem | ✓ 90 W | ✓ 90 W | ✓ | ✓ | ✓ | ✗ |
| Sygnał do szukania kabla | ✓ | ✓ | ✓ | ✓ | – | ✗ |
| Mruganie portem | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Nazwa switcha i port (LLDP/CDP) | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Wykrywanie VLAN | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Praca w wybranym VLAN | – | ✓ | ✓ | ✓ | – | ✗ |
| Wykrywanie 2,5–10 Gb/s | ✓ | ✓ | ✓ | ✗ | ✗ | ✗ |
| IPv6 | ✓ | – | ✓ | ✓ | ✗ | ✓ |
| Ping do własnego adresu | ✓ | ✓ | ✓ | – | ✓ | ✗ |
| Stały adres IP testera | ✓ | – | ✓ | – | – | ✗ |
| Lista urządzeń w sieci | – | ✓ | – | ✓ | – | ✓ |
| Traceroute | – | ✓ | – | ✓ | ✓ | ✓ |
| iperf3 | – | ✓ | – | – | – | ✓ |
| Nagrywanie ruchu | – | ✓ 1 Gb/s | – | – | – | ✓ do 300 Mb/s |
| 802.1X | – | ✓ | – | ✓ | – | ✗ |
| Światłowód | – | ✓ | – | ✓ | – | ✗ |
| Analiza Wi-Fi | ✓ (Duo, do 6E) | ◐ z przystawką | – | – | – | ✓ 2,4 i 5 GHz |
| Raport PDF | ✓ (LinkWare PC) | ◐ przez chmurę | ✓ | ✓ | ✓ | ✓ |

## Możemy zrobić programowo (od najbardziej przydatnych)
1. ~~Raport PDF dla klienta z zapisanych gniazd.~~ Zrobione 2026-12-14.
2. ~~Własne cele testu: adres lub nazwa, ping albo port (rejestrator, drukarka, strona).~~ Zrobione 2026-12-14.
3. TDR przez rejestry PHY (długość, przerwa, zwarcie); sterownik jądra tego nie obsługuje, wynik niepewny – próba na kablu 10 m.
4. ~~Stały adres IP testera (sieci bez DHCP, np. same kamery).~~ Zrobione 2026-12-15, z propozycją adresu z podsłuchu.
5. ~~Porównanie z poprzednim skanem: co przybyło, co zniknęło.~~ Zrobione 2026-12-15 (spis sieci, `spis.py`). Nazwy urządzeń – zrobione 2026-12-15 (`nazwy.py`).
6. Długie obciążenie kabla z licznikiem błędów (laptop na drugim końcu).
7. ~~Duże pakiety (MTU) po IPv4 – dziś tylko po IPv6.~~ Zrobione 2026-12-15.
8. 802.1X i praca w wybranym VLAN – Piotr z VLAN-ów nie korzysta, mały priorytet.
9. ~~Odczyt PoE z ogłoszeń LLDP, jeśli switch je wysyła (USW-Flex-Mini Piotra nie wysyła).~~ Zrobione 2026-12-15 (sprawdzone na udawanym switchu).

## Wymaga dodatkowej elektroniki
- **Mapa żył**: osobne gniazdo RJ45 z układem pomiarowym i końcówka na drugi koniec – gotowy projekt WireHound (niżej). Piotr najpewniej odpuszcza (2026-12-14): robi to jego
  Fluke MicroScanner PoE, a lutowanie to za dużo zachodu. Nie proponować ponownie bez pytania; wrócić, gdyby pojawił się gotowy moduł.
  Obudowa ma osłabienie do wyłamania przy złączu GPIO, więc dostęp z zewnątrz jest możliwy.
- **Sygnał do szukania kabla**: generator na żyłach i sonda; generator mógłby być w tym samym układzie co mapa żył.
- **Pomiar PoE**: układ udający odbiornik i sztuczne obciążenie.

## Szukanie gotowej nakładki (2026-12-14)
Gotowej nakładki (HAT) z mapą żył ani z pomiarem PoE nie znaleziono. Najbliższe projekty:
- **WireHound** (https://github.com/tstavley/wirehound, MIT): ręczny tester na Raspberry Pi 4B. Mapa żył z gotowych modułów na płytce uniwersalnej:
  2× ADS1115 (I2C 0x48, 0x49), 8× 2,2 kΩ, 8× 4,7 kΩ, 16× BAT85, gniazdo RJ45 **bez transformatora**; końcówka bierna: 8 rezystorów 1%
  (1 / 1,5 / 2,2 / 3,3 / 4,7 / 6,8 / 10 / 15 kΩ) w gwiazdę. Jest schemat połączeń, modele obudów i kod (`software/netprobe/checks/wiremap.py`).
  Autor: płytki **niesprawdzone w sprzęcie**, tylko symulacja; nie mierzy długości, nie widzi rozdzielonych par; port tylko do kabli bez napięcia.
  U nas: adresy I2C nie kolidują (0x36, 0x5d), GPIO 17/27/22/23/24/25/16/19 wolne, ale GPIO17 był planowany na transoptor zasilania – przenieść.
  4,7 kΩ przy pasywnym 48 V wydziela ok. 0,4 W – dać 10 kΩ / 0,5 W i poprawić obliczenia.
- **uLAN Cable Tester** (https://github.com/gali-master/uLAN-Cable-Tester, MIT): TDR na wbudowanym gnieździe; autor podaje sprawdzenie na Raspberry Pi 4
  z prawdziwym kablem. Bez dodatkowego sprzętu. Długość przybliżona, wymaga kalibracji.
- **Network Goblin ND-2** (https://github.com/MostlyWithinSpec/Network-Goblin-ND-2): przystawka USB z TDR (LAN7801 + 88E1512), koszt wg autora ok. 160 USD + wysyłka za
  5 płytek, w tym 2 zmontowane. Zbędna, jeśli uLAN zadziała.
- **PoE**: tylko samodzielne mierniki przelotowe (np. PoE-T100), bez podłączenia do Raspberry. Piotr ma Fluke MicroScanner PoE
  (klasa PoE, mapa żył, długość, sygnał, 7 końcówek, sonda).

## Nie da się na tym sprzęcie
- Ocena kabla do 10 Gb/s, porty 2,5–10 Gb/s, światłowód: port w Raspberry Pi 4 to miedziane 1 Gb/s.
- Nagrywanie pełnego 1 Gb/s bez strat (zapis na kartę).
- Wi-Fi 6 GHz: karta obsługuje tylko 2,4 i 5 GHz.

## Źródła
- https://www.farnell.com/datasheets/3816818.pdf (LinkIQ IE)
- https://mm.digikey.com/Volume0/opasdata/d220001/medias/docus/6854/LIQ-DUO-IE.pdf (LinkIQ Duo)
- https://www.netally.com/wp-content/uploads/LinkRunner-AT-4000-Product-Data-Sheet.pdf
- https://pockethernet.com/
- https://instrumentchoice.com.au/cdn/shop/files/NaviTEK_NT_brochure_US_rev4_LR.pdf
- https://assets.rs-online.com/v1699816295/Datasheets/deabcfef67e5f0bbfa3b8929303d0af7.pdf (Net Chaser)
- https://www.broadcom.com/products/ethernet-connectivity/copper-phy/gigabitphy/bcm54213pe (diagnostyka kabla w układzie PHY)
