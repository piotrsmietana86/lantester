# Przystawka pomiarowa PoE i mapa gniazd – specyfikacja

> Źródło: dokument „Przystawka pomiarowa PoE i mapa gniazd” w claude.ai (stan na 2026-12-16), eksport do Markdown.
> Rysunki blokowe zostały w dokumencie; tutaj w ich miejscu są linie *Diagram: …* z opisem.
> Od tej chwili projekt zmieniamy w tym repozytorium.

Dec 16, 2026 · @Piotr

## Cel i założenia

Przystawka dodaje do testera LAN dwie funkcje, których nie da się zrobić przez port sieciowy Raspberry Pi: pełny pomiar PoE (pasywne, 802.3af, 802.3at, 802.3bt) oraz mapę żył z numerowanymi końcówkami ID do mapowania gniazd całej instalacji naraz.

- Tester: Waveshare PocketTerm35-Pi4 (Raspberry Pi 4B 2 GB). Ekran idzie przez micro HDMI, więc złącze GPIO jest prawie wolne (zajęte: I²C-1 na GPIO2/3 – dotyk 0x5d i miernik baterii 0x36, GPIO4 – przerwanie dotyku).
- Przystawka jest dopinana z tyłu obudowy, gdy jest potrzebna, i zdejmowana bez narzędzi.
- Przystawka ma dwa gniazda: WEJŚCIE (kabel ze ściany) i WYJŚCIE, połączone przekaźnikami przelotowymi. Na WYJŚCIE wpina się kamerę (miernik poboru w linii) albo krótki patchcord do portu testera: wtedy wszystkie testy idą z jednego wpięcia. Port Pi sam nie wystarcza, bo przez jego transformatory nie da się zmierzyć napięcia stałego ani podać prądu na pojedyncze żyły.
- Tester ma działać samodzielnie w każdej sieci, bez konfiguracji po stronie switcha.

## Wymagania funkcjonalne

### PoE

- Pasywny pomiar bez obciążenia (przez dzielnik o dużej rezystancji), zawsze jako pierwszy krok: napięcie na grupie par A (1-2/3-6) i B (4-5/7-8), polaryzacja, wykrycie PoE pasywnego 12/24/48 V.
- Udawanie odbiornika PoE (PD): sygnatura 25 kΩ, klasyfikacja 802.3af/at oraz wielozdarzeniowa 802.3bt (klasy 0–8, Type 3 i 4).
- Wynik: jaki standard i klasę przydzielił switch, na ilu parach (2 czy 4), napięcie bez obciążenia i pod obciążeniem, spadek napięcia.
- Test pod obciążeniem: ok. 90% mocy przydzielonej przez switch (do ok. 64 W przy klasie 8) przez ok. 1 s, nigdy powyżej przydziału.
- Zakres pomiaru napięcia: 0–60 V.

### Mapa żył

- Wykrywanie: przerwa, zwarcie, zamienione żyły, odwrócona para, brak ekranu (jeśli kabel ekranowany).
- Ograniczenie: rozbitej pary (split pair) metoda stałoprądowa nie wykrywa – to osobny, późniejszy temat.

### Końcówki ID

- Mapowanie gniazd: końcówki z numerami w gniazdach w pomieszczeniach, tester w szafie sprawdza port po porcie.
- Cel: kilkaset rozróżnialnych końcówek (patrz sekcja o kodowaniu).

### Długość kabla

- Pomiar pojemności pary otwartej na końcu (ok. 50 pF/m), gdy nie ma linku. Uzupełnia TDR z PHY Raspberry Pi.

## Architektura

*Diagram: Wszystko, co dotyka kabla, jest za barierą izolacji (architektura przystawki · strona Pi, bariera izolacji, strona kabla)*

Pi łączy się z przystawką tylko przez izolator danych i izolowaną przetwornicę. Mikrokontroler, pomiar PoE, obciążenie i przekaźniki są po stronie kabla, a gniazdo pomiarowe jest w spoczynku podłączone tylko do dzielnika.

## Złącze do testera

Decyzja Piotra (2026-12-16): przystawka wpina się wprost w złącze GPIO 2×20 przez prostokątny otwór w pleckach i wystaje poza obudowę. W razie potrzeby można ją odsunąć gotowym przedłużaczem GPIO 40-żyłowym (gniazdo–wtyk).

- Na przystawce: gniazdo 2×20 (2,54 mm), łączone są tylko potrzebne piny; I²C-1 (piny 3 i 5) zostaje niepodłączone.
- Miernik baterii nie może przeszkadzać: jego 4 przewody (piny 1/3/5/6) lutujemy od spodu płytki Pi do lutów złącza GPIO, więc z wierzchu złącze jest wolne. Bez lutowania zapas: niskie podwyższenie GPIO 2×20 (gniazdo–wtyk) na stałe w testerze, przewody miernika przylutowane do jego nóżek z boku.
- Wpinanie: w pierwszej wersji przy wyłączonym testerze. Ryzyko to wpięcie przesunięte o jeden rząd (5 V na pinie GPIO), dlatego obudowa przystawki ma prowadnicę pasującą do otworu, a zasilanie przystawki startuje wyłączone (PWR\_EN) i ma mały kondensator na wejściu.
- Linie (ok. 8): 3,3 V, 5 V, 2× masa, magistrala danych (2 linie), przerwanie, wykrycie obecności przystawki.
- Magistrala: osobna, nie I²C-1. Decyzja: UART (dodatkowy port Pi 4, np. UART3/4 na wolnych pinach) – prosty izolator, odporność na wpinanie na gorąco, możliwość testów przystawki z laptopa przez przejściówkę USB–UART. Usterka przystawki nie może wyłączyć dotyku ani miernika baterii.
- Wymiary do zmierzenia suwmiarką: otwór w pleckach (szerokość, wysokość, położenie względem złącza GPIO) i głębokość od zewnętrznej strony plecków do wierzchu plastiku złącza; od tego zależy długość styków gniazda i kształt prowadnicy.

## Końcówki ID: kodowanie i budowa

Każda końcówka koduje numer na czterech parach: trzy pary niosą cyfry, czwarta sumę kontrolną. Daje to 512 numerów i wykrywa każdy błędny odczyt.

- Na każdej parze (1-2, 3-6, 4-5, 7-8) końcówka ma diodę szeregowo z rezystorem ID, tylko między żyłami tej pary. Między różnymi parami nie ma żadnego połączenia.
- Tester mierzy wszystkie 28 kombinacji żył w obu kierunkach. Kierunek diody pokazuje odwróconą parę, przewodzenie między „obcymi” żyłami pokazuje zamienione żyły, brak przewodzenia – przerwę.
- Na jednej parze pewnie rozróżnimy 8 wartości rezystora 1%, oddalonych o ok. ×1,6: 10 · 16 · 27 · 43 · 68 · 110 · 180 · 300 kΩ.
- Pary 1-2, 3-6, 4-5 = trzy cyfry ósemkowe (8³ = 512 numerów), para 7-8 = suma kontrolna (suma cyfr modulo 8).
- Rezystancja kabla (ok. 20 Ω na 100 m pętli) i styków to ok. 0,2% przy najmniejszej wartości – dużo poniżej odstępu między wartościami.
- Końcówka jest bezpieczna przy PoE: brak połączenia między parami oznacza, że switch nie wykryje odbiornika, a PoE pasywne nie popłynie przez końcówkę.

**Budowa:** płytka ok. 20×15 mm z 4 diodami (SOD-323) i 4 rezystorami (0603), krótki odcinek kabla z wtykiem RJ45, koszulka termokurczliwa, naklejka z numerem. Koszt części poniżej 5 zł za sztukę przy zamówieniu płytek z montażem.

## Proponowane układy

To pierwsza propozycja do prototypu; każdy wybór może się zmienić po próbach na płytce stykowej.

| Funkcja | Propozycja | Uwagi |
| --- | --- | --- |
| Mikrokontroler (strona kabla) | RP2040 | Dużo wyprowadzeń, tani, dobrze znany; ma tylko 4 wejścia ADC, więc pomiary idą przez zewnętrzny przetwornik |
| Przetwornik ADC | ADS1115 (16 bit, 4 kanały, I²C) | Pomiar rezystancji ID i napięć pasywnych; ewentualnie szybszy ADS1219 |
| Kontroler odbiornika PoE | TI TPS2372-4 | 802.3bt Type 3/4, klasyfikacja wielozdarzeniowa, sygnały o przydzielonej mocy |
| Mostki prostownicze PoE | 2 mostki diodowe (grupa A i B) | Dla 4-parowego bt oba mostki łączone na wyjściu |
| Pomiar napięcia i prądu PoE | INA228 | Napięcie wspólne do 85 V, wystarcza na PoE do 57 V |
| Obciążenie | 5 stopni rezystorów mocy (800, 400, 200, 100, 50 Ω) przełączanych tranzystorami MOSFET | 90% mocy przydzielonej (do ok. 64 W) przez ok. 1 s |
| Przełączanie trybów | Przekaźniki sygnałowe | Domyślnie odłączają obwody mapy od gniazda; odporne na 57 V |
| Izolacja danych | ISO7721 (UART, 2 kanały jednokierunkowe) | Jedna bariera między Pi a stroną kabla |
| Izolacja zasilania | Izolowana przetwornica 5 V → 5 V, 2 W | Zasila stronę kabla także bez PoE (potrzebne do mapy) |
| Zabezpieczenia gniazda | Diody TVS na każdej żyle + bezpieczniki polimerowe | Na przypadkowe PoE i wyładowania elektrostatyczne |
| Końcówki ID | Diody 1N4148WS (SOD-323) + rezystory 1% 0603 | 4 diody i 4 rezystory na końcówkę |

## Bezpieczeństwo i zabezpieczenia

Najważniejsza zasada: zanim przystawka cokolwiek poda na żyły, najpierw pasywnie mierzy napięcie. Jeśli jakiekolwiek jest, mapa się nie uruchamia.

- Stan spoczynkowy: przekaźniki odłączają obwody mapy i obciążenie od gniazda. Podłączony jest tylko dzielnik pomiarowy o dużej rezystancji.
- Izolacja: wszystko, co dotyka kabla, jest za barierą (izolator danych + izolowana przetwornica). Pi nigdy nie ma galwanicznego połączenia z żyłami.
- Napięcie: elementy po stronie kabla dobrane na co najmniej 60 V.
- Obciążenie: ograniczenie czasu impulsu i temperatury (termistor przy rezystorach mocy), wyłączenie przy przegrzaniu.
- Gniazdo: diody TVS i bezpieczniki polimerowe na każdej żyle.
- Złącze do testera: masa łączy się pierwsza, linie danych przez rezystory szeregowe.

## Oprogramowanie i integracja z testerem

Przystawka zachowuje się jak kolejny silnik testera: dostaje polecenie, odsyła wyniki w formacie JSON Lines (plan → result → done), tak jak `lan_autotest.py`.

- Program mikrokontrolera: wykonuje pomiary i zwraca surowe wyniki oraz rozpoznany stan (np. „802.3at, klasa 4, 4 pary, 53,1 V”).
- Nowy silnik po stronie Pi, np. `probe_autotest.py`, uruchamiany przez sudo z dokładną regułą w `install.sh`.
- GUI: nowe kafelki „PoE”, „Mapa żył”, „Końcówka ID”, „Długość”. Wykrycie wpiętej przystawki odsłania kafelki.
- Mapa gniazd: lista „port w szafie → numer końcówki”, do której dopisujesz nazwy gniazd; zapis do pliku i raportu.
- Kabel wpinasz albo w gniazdo przystawki (PoE, mapa, długość), albo w port testera (testy sieciowe). Wpięcie w gniazdo przystawki uruchamia jej autotest, zaczynając od pasywnego pomiaru napięcia.

## Plan prototypów

Najpierw wszystko na gotowych modułach i płytce stykowej, własna płytka dopiero po potwierdzeniu pomiarów.

1. Końcówki ID i mapa: moduł RP2040 + ADS1115 + kilka końcówek na płytce uniwersalnej. Sprawdzenie rozróżniania 8 wartości na kablu 1 m, 10 m i najdłuższym dostępnym.
2. Pasywny pomiar PoE: dzielnik + ADC, próby na Twoich switchach z PoE (UniFi) i na zasilaczu PoE pasywnym, jeśli jest pod ręką.
3. Udawanie odbiornika PoE: płytka ewaluacyjna TPS2372-4 albo gotowy moduł PD + INA228. Sprawdzenie, co przydziela switch (af/at/bt).
4. Obciążenie: bank 5 rezystorów cementowych kluczowanych MOSFET-ami, 90% przydziału przez ok. 1 s; pomiar spadku napięcia i nagrzewania (projekt elektryczny, blok 3).
5. Złącze: gniazdo 2×20 wpinane przez otwór w pleckach; próba pasowania i prowadnicy.
6. Izolacja: izolator danych + izolowana przetwornica, połączenie z silnikiem na Pi.
7. Własna płytka (KiCad, produkcja z montażem np. JLCPCB) i obudowa przystawki.
8. Seria 24 końcówek ID z numerami (typowy switch 24-portowy, decyzja Piotra 2026-12-16).

## Otwarte pytania i pomiary do zrobienia

- [ ] Zmierzyć suwmiarką otwór w pleckach i głębokość do złącza GPIO (patrz „Złącze do testera”).
- [x] Wolne piny GPIO: wszystkie poza GPIO2/3/4 (dotyk, I²C); ekran idzie przez HDMI.
- [x] Magistrala do przystawki: UART5 (GPIO12/13).
- [x] Złącze: gniazdo 2×20 wprost na GPIO przez otwór w pleckach.
- [x] Przystawka dopinana z tyłu, wystaje poza obudowę; opcjonalnie na przedłużaczu GPIO.
- [x] Test pod obciążeniem: pełny, 90% przydziału przez ok. 1 s (decyzja Piotra; test ciągły niepotrzebny).
- [x] Pierwsza seria: 24 końcówki ID.
- [ ] Przełożyć przewody miernika baterii na luty od spodu Pi (przed pierwszym wpięciem przystawki).

Projekt elektryczny, blok po bloku: Projekt elektryczny
