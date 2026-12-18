# Projekt elektryczny

> Źródło: dokument „Przystawka pomiarowa PoE i mapa gniazd” w claude.ai (stan na 2026-12-16), eksport do Markdown.
> Rysunki blokowe zostały w dokumencie; tutaj w ich miejscu są linie *Diagram: …* z opisem.
> Od tej chwili projekt zmieniamy w tym repozytorium.

W spoczynku do żył kabla podłączone są tylko dzielniki o rezystancji 2,2 MΩ; obwody PoE i mapy żył dołączają przekaźniki, dopiero gdy pomiar pasywny potwierdzi, że to bezpieczne. Projekt powstaje blok po bloku; ta wersja opisuje blok 1 (wejście RJ45), blok 2 (odbiornik PoE), blok 3 (obciążenie), blok 4 (mapa żył) i blok 5 (Pico, izolacja, zasilanie, złącze).

## Przegląd projektu

Projekt ma sześć bloków (z blokiem 1A: drugie gniazdo i wspólny pomiar prądu) i ok. 190 elementów; przegląd z 16 grudnia nie wykazał błędów w zasadzie działania, przyniósł jedną poprawkę i jedno sprawdzenie przed schematem.

| Blok | Co robi | Kluczowe elementy |
| --- | --- | --- |
| 1. Wejście RJ45 | mierzy napięcie na kablu, łączy żyły z PoE albo z mapą | dzielniki 2,2 MΩ, ADS1115, 8 przekaźników, blokada |
| 1A. Przelot i pomiar prądu | drugie gniazdo, miernik w linii, wspólny pomiar prądu dla wszystkich trybów | 4 przekaźniki przelotowe, 4 boczniki, 2 × INA228, kotwica masy |
| 2. Odbiornik PoE | udaje urządzenie klasy 8, odczytuje przydział | TPS2372-4, 2 mostki, transoptory |
| 3. Obciążenie | pobiera 90% przydziału przez ok. 1 s | 5 stopni rezystorów cementowych, tranzystory |
| 4. Mapa żył | mapa, numer końcówki, ekran, długość | 2 multipleksery, 2 × ADS1115, wzorce |
| 5. Pico i izolacja | steruje wszystkim, rozmawia z testerem przez barierę | Pico, ISO7721, przetwornica 2 W, ekspander |

**Wyniki przeglądu**

- Poprawka: linia ekranu SH jest podłączona na stałe, bez przekaźnika. Przy ekranie połączonym z uziemieniem i nietypowym zasilaczu PoE pasywnym przez jej rezystor mógłby płynąć prąd do ok. 6 mA; zamiast 10 kΩ w jednej obudowie są teraz dwa rezystory 4,7 kΩ, jak na pozostałych liniach.
- Do sprawdzenia przed schematem: czy nóżki GPIO12/13 wybrane na UART nie służą w PocketTermie do dźwięku (jest zapas: UART4).
- Sprawdzone bez zmian: dzielniki nie psują sygnatury PoE (24,6 kΩ); wyłączona przystawka nie włączy PoE, bo przekaźniki bez zasilania są rozwarte; zawieszony program nie zostawi włączonego obciążenia.

**Świadome ograniczenia pierwszej wersji**

- Testy idą po kolei z jednego wpięcia (WYJŚCIE patchcordem do portu testera); obciążenie PoE i link 1 Gb/s w tej samej chwili tylko do 25,5 W, przez odczepy w gnieździe Pi (pkt 1A.4). Pełna moc 802.3bt równocześnie z linkiem wymagałaby własnych transformatorów o większym prądzie – temat na wersję B.
- Pełna moc tylko przez ok. 1 s, potem 30 s przerwy.
- Rozbitej pary (split pair) mapa nie wykrywa.
- Wielkość: szacunkowo płytka ok. 100 × 70 mm, głównie przez sześć rezystorów cementowych i przekaźniki.
- Na prototypie trzeba potwierdzić: nagrzewanie rezystorów, krótkotrwałe przeciążenie wg karty katalogowej, kalibrację długości kablem 10 m.

## 1.0 Schemat blokowy

*Diagram: W spoczynku kabel widzi tylko dzielniki 2,2 MΩ (blok 1 · gniazdo, dzielniki, dwie grupy przekaźników)*

Żyły z gniazda idą trzema drogami: do dzielników (zawsze), przez grupę PoE do bloku 2 albo przez grupę Mapa do bloku 4. Pico steruje przekaźnikami dwoma sygnałami i odczytuje przetwornik przez I²C.

## 1.1 Pomiar pasywny

Cztery dzielniki o łącznej rezystancji ok. 2,3 MΩ między grupami par mierzą napięcie na kablu w zakresie ±85 V, nie pobierając z niego praktycznie prądu i nie wyzwalając PoE w switchu.

**Połączenia**

- Gniazdo J1: zwykłe RJ45 **bez transformatorów** (bez „magnetyki”), żyły W1–W8 i ekran SH.
- Każda żyła przez rezystor 2,2 MΩ (dwa 1,1 MΩ w szeregu, obudowa 1206) do węzła swojej pary: W1, W2 → N12; W3, W6 → N36; W4, W5 → N45; W7, W8 → N78. Dwie żyły pary równolegle dają 1,1 MΩ na węzeł.
- Każdy węzeł przez 27 kΩ do napięcia odniesienia VREF = 1,65 V oraz kondensatorem 10 nF do masy (filtr zakłóceń, stała czasowa ok. 0,5 ms).
- Węzły N12, N36, N45, N78 idą na wejścia AIN0–AIN3 przetwornika U1 (ADS1115, adres 0x4A), każde przez 1 kΩ i podwójną diodę BAT54S do zasilania i masy (ochrona przed przepięciem).
- VREF: dzielnik 2× 10 kΩ z 3,3 V, wtórnik na wzmacniaczu MCP6001, kondensator 1 µF.

**Obliczenia**

- Przekładnia dzielnika: 27 kΩ / (1,1 MΩ + 27 kΩ) = 0,024. Napięcie na wejściu: VREF + 0,024 × (napięcie węzła kabla względem VREF).
- PoE 57 V między grupą A i B: kabel „pływa”, więc ustawia się symetrycznie wokół VREF, wejścia przetwornika widzą 1,65 V ± 0,68 V, czyli 0,97–2,33 V. Gdy pracuje odbiornik PoE (blok 2), kabel jest odniesiony do masy i najwyższy węzeł ma do 57 V: 1,65 + 0,024 × 55,4 = 2,98 V. Oba przypadki mieszczą się w zakresie 0–3,3 V.
- Pomiar różnicowy AIN0–AIN1 daje napięcie trybu A (pary 1-2 i 3-6), AIN2–AIN3 trybu B (pary 4-5 i 7-8). Przy zakresie ±2,048 V pełna skala to ±85 V na kablu, rozdzielczość ok. 2,6 mV.
- Pobór z kabla przy 57 V: 57 V / 2,3 MΩ = ok. 25 µA. Switch szuka sygnatury 19–26,5 kΩ, a widzi 2,3 MΩ, więc nie załączy PoE przez sam pomiar.
- Polaryzacja: znak wyniku różnicowego mówi, która grupa par ma plus (MDI czy MDI-X, PoE pasywne zwykle plus na 4-5).

## 1.2 Przekaźniki i sterowanie

Osiem przekaźników dwustykowych Omron G6K-2F-Y 5 V tworzy dwie grupy po cztery: „PoE” i „Mapa”. Obie grupy są w spoczynku rozwarte, a prosta blokada sprzętowa nie pozwala włączyć ich naraz.

**Połączenia**

- Grupa PoE, K1–K4 (jeden przekaźnik na parę, oba styki zwierne): W1+W2 → P12, W3+W6 → P36, W4+W5 → P45, W7+W8 → P78. Węzły P idą do mostków odbiornika PoE (blok 2). Zwarcie dwóch żył pary jest tu poprawne: dla prądu stałego para działa jak jeden przewód.
- Grupa Mapa, K5–K8: każda żyła osobno do linii M1–M8 (blok 4).
- Sterowanie: Pico daje dwa sygnały, EN\_POE i EN\_MAP. Każdy włącza tranzystor (AO3400A), który zasila cewki czterech przekaźników z 5 V strony izolowanej. Przy każdej cewce dioda gasząca 1N4148W.
- Blokada: gdy EN\_POE jest aktywny, dodatkowy tranzystor (2N7002) zwiera bramkę tranzystora grupy Mapa do masy. Nawet przy błędzie programu nie da się podłączyć mapy do obwodu PoE.

**Dlaczego G6K-2F-Y**

- Styki: maks. 60 V DC i 1 A ([Omron, nota katalogowa](<https://sy-dep-epc-lpc.web.cern.ch/components/datasheets/epc-lpc%20(converters)/G6K%20-%20SMD%20Relay%20-%20OMRON.pdf>)). PoE ma do 57 V, a przy pełnym teście (ok. 1,5 A) na jeden styk przypada ok. 0,4 A (pkt 1A.3).
- Cewka ok. 100 mW (5 V, 237 Ω, ok. 21 mA) ([dane](https://www.buerklin.com/en/p/29G8436)). Cztery naraz: ok. 0,4 W z izolowanej przetwornicy, tylko na czas pomiaru.
- Wersja Y jest odporna na udary do 2500 V ([dane](https://uk.rs-online.com/web/p/signal-relays/3650355)).
- Jest w magazynie JLCPCB (C326376, „G6K-2F-Y DC5”), więc fabryka go zamontuje.

60 V to blisko 57 V PoE, dlatego obowiązuje zasada: styków nie przełączamy pod obciążeniem (pkt 1.3).

## 1.3 Zasady pracy

Każdy pomiar zaczyna się od pomiaru pasywnego, a przekaźniki przełączają się tylko bez prądu płynącego przez styki.

1. Po włączeniu zasilania program Pico od razu ustawia EN\_POE i EN\_MAP w stan nieaktywny. Rezystory 100 kΩ na bramkach trzymają tranzystory wyłączone, zanim program wystartuje.
2. Po wpięciu kabla: pomiar pasywny trybu A i B.
3. Napięcie poniżej 2 V w obu trybach przez 0,5 s: można włączyć grupę Mapa (blok 4).
4. Napięcie powyżej 2 V: mapa zablokowana, tester pokazuje „na kablu jest napięcie”, jego wartość i polaryzację (to już wynik dla PoE pasywnego).
5. Pomiar PoE ze switchem: włączenie grupy PoE przy braku napięcia. Switch dopiero wtedy wykrywa odbiornik i załącza zasilanie, więc styki są już zwarte, gdy pojawia się prąd.
6. Koniec pomiaru: najpierw wyłączenie obciążenia (blok 3) i odbiornika PoE (blok 2), dopiero potem otwarcie przekaźników.
7. Przy PoE pasywnym grupę PoE można zamknąć pod napięciem: za mostkami jest tylko kondensator ok. 0,1 µF, a obciążenie startuje dopiero po zamknięciu styków.

## 1.4 Lista elementów bloku 1

Dostępność w magazynie JLCPCB potwierdzona dla przekaźnika; pozostałe to typowe elementy, do sprawdzenia przy tworzeniu schematu.

| Oznaczenie | Element | Wartość / typ | Obudowa | Szt. |
| --- | --- | --- | --- | --- |
| J1 | Gniazdo RJ45 bez transformatorów, ekranowane | 8P8C | THT | 1 |
| R1–R16 | Rezystor dzielnika | 1,1 MΩ 1% | 1206 | 16 |
| R17–R20 | Rezystor dzielnika | 27 kΩ 1% | 0603 | 4 |
| R21–R24 | Rezystor szeregowy wejścia ADC | 1 kΩ | 0603 | 4 |
| R25, R26 | Dzielnik VREF | 10 kΩ 1% | 0603 | 2 |
| R27–R29 | Rezystory bramek / ściągające | 1 kΩ i 100 kΩ | 0603 | 6 |
| C1–C4 | Filtr węzłów | 10 nF | 0603 | 4 |
| C5, C6 | VREF, odsprzęganie U1 | 1 µF, 100 nF | 0603 | 2 |
| D1–D4 | Ochrona wejść ADC | BAT54S | SOT-23 | 4 |
| D5–D12 | Diody gaszące cewek | 1N4148W | SOD-123 | 8 |
| U1 | Przetwornik ADC 16 bit, 4 kanały | ADS1115, adres 0x4A | MSOP-10 | 1 |
| U2 | Wtórnik VREF | MCP6001 | SOT-23-5 | 1 |
| K1–K8 | Przekaźnik sygnałowy DPDT | Omron G6K-2F-Y 5 V | SMD 10×6,5 mm | 8 |
| Q1, Q2 | Sterowanie grup przekaźników | AO3400A | SOT-23 | 2 |
| Q3 | Blokada Mapa przy PoE | 2N7002 | SOT-23 | 1 |
| R30 | Rezystor linii ekranu SH do bloku 4 | 2 × 4,7 kΩ w szeregu | 1206 | 2 |

## 1.5 Do omówienia i kolejne bloki

- [x] Ekran kabla: sprawdzamy ciągłość. Ekran SH idzie przez dwa rezystory 4,7 kΩ (1206) w szeregu prosto do bloku 4, bez przekaźnika: w normalnej pracy nie ma na nim napięcia, a rezystor z diodami w bloku 4 chroni wejście.
- [x] Próg blokady mapy: 2 V na kablu, mierzone przez 0,5 s. Napięcia indukowane na długich kablach to zwykle ułamki wolta, więc nie zablokują mapy bez powodu. Switch z PoE sprawdza port impulsami 2,7–10 V, a pomiar przez 0,5 s je złapie i zablokuje mapę na porcie, który właśnie szuka odbiornika.
- [x] Przekaźniki zwykłe (bez podtrzymania): po zaniku zasilania same się rozwierają.

Kolejne bloki, po omówieniu bloku 1:

1. Blok 2: odbiornik PoE (TPS2372-4), mostki, ochrona TVS.
2. Blok 3: obciążenie – źródło prądowe na MOSFET-cie, ograniczenie czasu i temperatury.
3. Blok 4: mapa żył – sterowanie 8 liniami, przetworniki ADC, ochrona do 60 V.
4. Blok 5: Pico, bariera izolacji, zasilanie i złącze do testera.

# Blok 1A – przelot i wspólny pomiar prądu

## 1A.0 Uproszczony schemat jednej żyły

*Diagram: Bocznik przed rozgałęzieniem widzi każdy prąd ze switcha (uproszczony schemat jednej żyły: bocznik, węzeł, przelot i trzy odgałęzienia)*

Bocznik stoi między gniazdem WEJŚCIE a węzłem żyły, przed wszystkimi odgałęzieniami. Dlatego ten sam pomiar widzi prąd kamery na WYJŚCIU i prąd własnego obciążenia w teście PoE.

## 1A.1 Tryby pracy

Przystawka ma dwa gniazda: WEJŚCIE (kabel ze ściany) i WYJŚCIE (kamera albo krótki patchcord do portu testera). Trzy grupy przekaźników ustalają, ktędy płynie prąd, a boczniki tuż za WEJŚCIEM widzą każdy prąd ze switcha.

| Tryb | Przelot K9–K12 | Grupa PoE K1–K4 | Grupa Mapa K5–K8 | Ktędy płynie prąd |
| --- | --- | --- | --- | --- |
| Przystawka wyłączona | zwarty | rozwarta | rozwarta | WEJŚCIE → WYJŚCIE, jak zwykły kabel |
| Miernik w linii (kamera na WYJŚCIU) | zwarty | rozwarta | rozwarta | switch → boczniki → przelot → kamera; tester mierzy prąd i napięcie |
| Testy sieciowe (patchcord do testera) | zwarty | rozwarta | rozwarta | dane switch → przelot → port testera |
| Test PoE | rozwarty | zwarta | rozwarta | switch → boczniki → K1–K4 → mostki → obciążenie |
| Mapa żył | rozwarty | rozwarta | zwarta | mikroampery z multiplekserów przez końcówkę ID |

**Jedno wpięcie, wszystkie testy:** kabel ze ściany w WEJŚCIE, WYJŚCIE patchcordem do portu testera. Tester sam przechodzi kolejno: pomiar napięcia, potem mapa żył (gdy nie ma napięcia i jest końcówka) albo test PoE (gdy switch zasila port), na końcu zamyka przelot i robi testy sieciowe.

## 1A.2 Połączenia

**Gniazda i przelot**

- J1 = WEJŚCIE, J3 = WYJŚCIE, oba RJ45 bez transformatorów. Każda żyła biegnie z J1 przez bocznik (pary 1-2 i 4-5) albo bez niego (pary 3-6 i 7-8) do węzła żyły, a stamtąd przez styk spoczynkowy przekaźnika przelotowego do J3.
- Przekaźniki przelotowe K9–K12: Omron G6K-2F-Y 5 V, jeden na parę. Bez zasilania cewki styk jest zwarty, więc wyłączona przystawka zachowuje się jak kawałek kabla. Taki układ (mechaniczne przekaźniki przełączające sygnał gigabitowy między portami) stosuje się w kartach sieciowych z funkcją obejścia.
- Do węzłów żył dołączone są dotychczasowe obwody bloku 1: dzielniki pomiaru napięcia (zawsze), grupa PoE K1–K4 i grupa Mapa K5–K8.
- Tory par na płytce prowadzone jak w kablu: impedancja różnicowa 100 Ω, równe długości w parze, jak najkrótsze odgałęzienia. Wymaga płytki 4-warstwowej z kontrolą impedancji.

**Wspólny pomiar prądu**

- Boczniki 50 mΩ w obu żyłach par 1-2 i 4-5 (R\_SH1–R\_SH4), żeby nie rozstroić podziału prądu w parze. Pary 3-6 i 7-8 są drugą połową obwodu i niosą ten sam prąd w przeciwną stronę, więc tam boczników nie trzeba.
- U4A (INA228, adres 0x40) mierzy bocznik w żyle 1, U4B (INA228, 0x41) w żyle 4. Prąd pary = 2 × odczyt, prąd całkowity = suma obu par. Znak odczytu pokazuje polaryzację.
- Ten sam pomiar działa w trybie miernika (prąd kamery) i w teście PoE (prąd naszego obciążenia). Zastępuje dotychczasowy U4 z bloku 2.
- Napięcie: dzielniki z bloku 1, bez zmian.

**Kotwica masy**

- W trybie miernika mostki są odłączone, więc masa przystawki musi zostać przyklejona do ujemnego bieguna PoE inaczej: z każdej żyły rezystor 200 kΩ do węzła pary, a z każdego z czterech węzłów dioda Schottky BAS70 (70 V) do masy (anoda na masie). Masa ustawia się ok. 0,2 V nad najbardziej ujemną parą (przy mikroamperach dioda Schottky ma mały spadek), więc INA228 pracuje w swoim zakresie (od −0,3 V).
- Rezystory 200 kΩ są dla sygnału sieciowego niewidoczne (tor ma 100 Ω).

**Blokada sprzętowa**

- Cewki grup PoE i Mapa wracają do masy przez ten sam tranzystor Q10, który zasila cewki przelotu (EN\_BYP z Pico). Grupa PoE lub Mapa może się włączyć tylko przy otwartym przelocie: kamera ani port testera nigdy nie dostaną prądu mapy ani naszego obciążenia.

## 1A.3 Obliczenia i lista elementów

- **Boczniki:** pełny test klasy 8 (ok. 1,5 A) albo kamera 71 W przy 42,5 V (ok. 1,7 A) to ok. 0,8 A na grupę par i ok. 0,42 A na żyłę: 21 mV na boczniku 50 mΩ (zakres INA228 ±40,96 mV) i 9 mW strat.
- **Dokładność prądu:** ok. ±3%, bo podział prądu między żyły pary zależy od samego kabla (asymetria rezystancji żył w parze); nasze boczniki są symetryczne i jej nie pogarszają.
- **Przekaźniki przelotowe:** ok. 0,42 A na styk przy kamerze 71 W, styki do 1 A.
- **Kotwica masy:** płynie przez nią tylko prąd dzielników (dziesiątki µA).
- **Zasilanie cewek:** przelot dokłada 4 cewki (ok. 0,42 W), tylko w czasie mapy i testu PoE.

| Oznaczenie | Element | Wartość / typ | Obudowa | Szt. |
| --- | --- | --- | --- | --- |
| J3 | Gniazdo WYJŚCIE, RJ45 bez transformatorów | 8P8C | THT | 1 |
| K9–K12 | Przekaźniki przelotowe | Omron G6K-2F-Y 5 V | SMD 10×6,5 mm | 4 |
| D38–D41 | Diody gaszące cewek przelotu | 1N4148W | SOD-123 | 4 |
| Q10 | Sterowanie przelotu i blokada | AO3400A | SOT-23 | 1 |
| R87 | Ściąganie bramki Q10 | 100 kΩ | 0603 | 1 |
| R\_SH1–R\_SH4 | Boczniki w żyłach 1, 2, 4, 5 | 50 mΩ 1% | 1206 | 4 |
| U4A, U4B | Pomiar prądu, adresy 0x40 i 0x41 | INA228 | VSSOP-10 | 2 |
| C21, C22 | Odsprzęganie U4A, U4B | 100 nF | 0603 | 2 |
| R88–R95 | Rezystory kotwicy masy | 200 kΩ | 1206 | 8 |
| D42–D45 | Diody kotwicy masy | BAS70 (70 V) | SOT-23 | 4 |

Z bloku 2 odpadają U4, R45 i C8 (pomiar prądu przeniesiony tutaj).

## 1A.4 Wejście PoE z portu testera (odczepy Raspberry Pi)

> **Nieaktualne (2026-12-18):** J4 zastąpił transformator 802.3bt na płytce – patrz `przeglad-2026-12-18.md`, punkt 8b.

Raspberry Pi 4 ma przy gnieździe Ethernet 4-pinowe złącze z odczepami środkowymi transformatorów (TR0–TR3). Podłączone do odbiornika PoE przystawki pozwalają obciążyć port switcha równocześnie z działającym linkiem 1 Gb/s na porcie testera.

- **Zakres:** do 25,5 W (802.3at). Na tyle jest sprawdzone gniazdo Pi (oficjalna nakładka PoE+ to klasa 4, 25,5 W). Pełny test 802.3bt zostaje na gnieździe WEJŚCIE.
- **Wybór źródła:** dwa przekaźniki przełączne K13, K14 (G6K-2F-Y) przed mostkami BR1 i BR2. W spoczynku mostki są połączone z grupą PoE (WEJŚCIE), po zasileniu cewek z odczepami TR0–TR3. Dwa źródła PoE nigdy nie są połączone naraz.
- **Pomiar w tym trybie:** boczniki w żyłach WEJŚCIA nie widzą tego prądu. Tester mierzy napięcie VDD dzielnikiem 1 MΩ / 51 kΩ na wejście ADC2 Pico (GP28), a prąd liczy z napięcia i znanej rezystancji włączonych stopni obciążenia. Rezystancje stopni tester sam dokładnie wyznacza podczas zwykłego testu PoE na WEJŚCIU (tam mierzą boczniki). Dokładność ok. ±2%.
- **Złącze J4:** osobna 4-żyłowa wtyczka na złącze PoE Pi, dostępne przez wycięcie w radiatorze. To strona kabla (do 57 V): J4 jest po stronie kabla bariery izolacji, z dala od złącza J2 (strona Pi), z odstępem jak na barierze. Przewody w izolacji, wtyczka nie może dotykać radiatora; złącze w Pi jest delikatne (element SMD), więc przewód bez naciągu.
- **Sterowanie:** EN\_TAP z Pico (GP20), tranzystor Q11 z rezystorem ściągającym. Cewki K13, K14 wracają przez ten sam tranzystor przelotu Q10, więc tryb odczepów działa tylko przy otwartym przelocie i wyłączonej grupie Mapa (blokada w programie i sprzętowa).

| Oznaczenie | Element | Wartość / typ | Obudowa | Szt. |
| --- | --- | --- | --- | --- |
| J4 | Złącze do odczepów PoE Pi | 4 styki, z przewodem | – | 1 |
| K13, K14 | Przekaźniki wyboru źródła PoE | Omron G6K-2F-Y 5 V | SMD 10×6,5 mm | 2 |
| Q11 | Sterowanie K13, K14 | AO3400A | SOT-23 | 1 |
| D46, D47 | Diody gaszące cewek | 1N4148W | SOD-123 | 2 |
| R96 | Ściąganie bramki Q11 | 100 kΩ | 0603 | 1 |
| R97, R98 | Dzielnik VDD na ADC2 | 1 MΩ i 51 kΩ 1% | 1206 / 0603 | 2 |

**Podłączenie do Pi a miernik baterii:** MAX17048 zajmuje piny 1, 3, 5 i 6 (3,3 V, SDA, SCL, masa; I²C-1, adres 0x36). Złącze J2 przystawki używa pinów 2 (5 V), 15, 16, 17, 30, 32, 33 i 34. Przystawka ma pełne gniazdo 2×20 wpinane przez otwór w pleckach (decyzja 2026-12-16), dlatego przewody miernika przechodzą na luty od spodu płytki Pi; piny 3 i 5 na przystawce zostają niepodłączone. Przystawka ma własną magistralę I²C za barierą i nie dotyka I²C-1.

# Blok 2 – odbiornik PoE

## 2.0 Schemat blokowy

*Diagram: Tester prosi o klasę 8, switch przydziela tyle, ile może (blok 2 · mostki, TPS2372-4, transoptory, INA228)*

Pary z grupy PoE trafiają przez dwa mostki na kontroler TPS2372-4. Wynik przydziału mocy idzie przez transoptory do Pico, a prąd mierzą boczniki w żyłach (blok 1A).

## 2.1 Jak tester odczytuje moc przydzieloną przez switch

Tester zawsze prosi switch o najwyższą klasę (8, 71 W), a switch przydziela tyle, ile może. Układ TPS2372-4 podaje wynik na trzech wyjściach TPH, TPL i BT, więc tester odczytuje typ switcha i przydzieloną moc bez żadnych obliczeń ([TI, nota TPS2372, tabela 2](https://ti.com/document-viewer/TPS2372/datasheet/tph-tpl-and-bt-pse-type-indicators-sluscd15837)).

| TPH | TPL | BT | Wynik na kafelku | Moc przydzielona przy odbiorniku |
| --- | --- | --- | --- | --- |
| wysoki | wysoki | wysoki | 802.3af (Type 1) | 12,95 W |
| wysoki | niski | wysoki | 802.3at (Type 2), PoE+ | 25,5 W |
| wysoki | wysoki | niski | 802.3bt, przydzielone jak af | 12,95 W |
| wysoki | niski | niski | 802.3bt, przydzielone jak at | 25,5 W |
| niski | wysoki | niski | 802.3bt Type 3 | 51 W |
| niski | niski | niski | 802.3bt Type 4 | 71 W |

- Liczba par z zasilaniem (2 czy 4) i polaryzacja wynikają z pomiaru pasywnego w bloku 1: dzielniki pracują także wtedy, gdy odbiornik jest załączony.
- Prąd pod obciążeniem mierzą boczniki w żyłach (blok 1A), napięcie dzielniki (blok 1), obciążenie daje blok 3.
- PoE pasywne nie przechodzi przez żadną klasyfikację: rozpoznaje je sam pomiar pasywny (napięcie obecne, zanim odbiornik się przedstawi).

## 2.2 Połączenia

Cały blok 2 opiera się na typowej aplikacji z noty TPS2372; masa strony kabla (GND) jest połączona z ujemną szyną odbiornika VSS.

**Mostki i ochrona**

- Mostek BR1 z 4 diod Schottky 100 V, 3 A: wejścia P12 i P36 (tryb A). Mostek BR2: P45 i P78 (tryb B). Wyjścia obu mostków połączone: plus = VDD, minus = VSS. Dwa mostki obsługują dowolną polaryzację i zasilanie 2- lub 4-parowe.
- Między VDD i VSS: dioda TVS SMAJ58A i kondensator 0,1 µF 100 V, jak w nocie.

**TPS2372-4 (U3)**

- DEN: rezystor 24,9 kΩ 1% do VDD (sygnatura dla switcha). Tranzystor Q4 (BSS123, 100 V) od DEN do VSS, sterowany z Pico: domyślnie włączony przez rezystor 100 kΩ do 3,3 V, więc odbiornik jest wyłączony, dopóki program go nie zwolni.
- CLSA: 63,4 Ω do VSS, CLSB: 90,9 Ω do VSS, czyli żądanie klasy 8 ([tabela klas](https://ti.com/document-viewer/TPS2372/datasheet/clsa-and-clsb-classification-autcls-sluscd12625)).
- REF: 49,9 kΩ 1% do VSS. AUTCLS: niepodłączony (bez Autoclass). IRSHDL\_EN: niepodłączony (opóźnienie PG ok. 81,5 ms).
- AMPS\_CTL: 1,3 kΩ do VSS (automatyczne podtrzymanie zasilania, gdy pobór jest mały). MPS\_DUTY: zwarty do VSS (12,5%, największy zapas).
- RTN: powrót obciążenia. Podkładka termiczna: do VSS, z dużą powierzchnią miedzi.

**Odczyt wyników: transoptory**

- TPH, TPL, BT i PG to wyjścia z otwartym drenem względem RTN, wytrzymujące do 100 V. Każde steruje diodą transoptora (np. EL357N) przez rezystor 22 kΩ od VDD.
- Strona tranzystorowa transoptora: do wejścia Pico z rezystorem podciągającym 47 kΩ do 3,3 V. Przed załączeniem RTN „pływa”, dlatego TI zaleca tu transoptory zamiast bezpośredniego połączenia.

**Pomiar prądu**

- Prąd mierzą boczniki w żyłach za gniazdem WEJŚCIE (blok 1A); ten sam pomiar służy trybowi miernika. Obciążenie (blok 3) jest podłączone między VDD a RTN.
-
- INA228 mierzy do 85 V i ma 20-bitowy przetwornik ([TI, nota INA228](https://www.ti.com/lit/gpn/ina228)).

**Masa = VSS**

- Pico, przetworniki i INA228 mają wspólną masę z VSS. Przy pracującym odbiorniku cała strona kabla „siedzi” na potencjale PoE, ale od Pi oddziela ją bariera izolacji (blok 5).
- Z tego powodu w bloku 1 zmieniłem dzielniki z 47 kΩ na 27 kΩ: przy masie połączonej z VSS na węźle może być pełne 57 V, a wejście przetwornika musi zostać poniżej 3,3 V.

## 2.3 Obliczenia

- **Sygnatura:** switch uznaje odbiornik, gdy widzi 23,7–26,3 kΩ ([TI, wykrywanie](https://www.ti.com/document-viewer/TPS2372/datasheet/detection-sluscd18358)). Równolegle do 24,9 kΩ są dzielniki z bloku 1, ok. 2,25 MΩ na jeden tryb: 24,9 kΩ ∥ 2,25 MΩ = 24,6 kΩ, w zakresie.
- **Transoptory:** prąd diody (57 V − 1,2 V) / 22 kΩ = 2,5 mA, przy 42 V ok. 1,9 mA. Moc rezystora przy 57 V: 0,15 W, więc obudowa 1206 (0,25 W). Wyjście z podciąganiem 47 kΩ potrzebuje tylko 70 µA, duży zapas wzmocnienia transoptora.
- **Pomiar prądu: przeniesiony do bloku 1A (boczniki w żyłach, po ok. 0,42 A na żyłę przy pełnym teście).**
- **Podtrzymanie zasilania (MPS):** switch wyłącza port, gdy odbiornik pobiera za mało. TPS2372 sam dokłada impulsy prądu, gdy pobór jest poniżej ok. 28 mA; TI zaleca 1,3 kΩ na AMPS\_CTL ([TI, MPS](https://ti.com/document-viewer/TPS2372/datasheet/amps-ctl-mps-duty-and-automatic-mps-x8967)).
- **Q4:** przy zablokowanym odbiorniku płynie przez niego 57 V / 24,9 kΩ = 2,3 mA. Napięcie do 57 V, dlatego BSS123 (100 V), a nie 2N7002 (60 V).

## 2.4 Lista elementów bloku 2

Numeracja kontynuuje blok 1. Dostępność w magazynie JLCPCB do sprawdzenia przy tworzeniu schematu.

| Oznaczenie | Element | Wartość / typ | Obudowa | Szt. |
| --- | --- | --- | --- | --- |
| D13–D20 | Dioda Schottky mostków BR1, BR2 | 100 V, 3 A | SMB | 8 |
| D21 | Dioda TVS | SMAJ58A | SMA | 1 |
| C7 | Kondensator VDD–VSS | 0,1 µF, 100 V | 1206 | 1 |
| U3 | Kontroler odbiornika PoE | TPS2372-4 | VQFN-20 | 1 |
| R31 | Sygnatura DEN | 24,9 kΩ 1% | 0603 | 1 |
| R32 | Klasa CLSA | 63,4 Ω 1% | 0603 | 1 |
| R33 | Klasa CLSB | 90,9 Ω 1% | 0603 | 1 |
| R34 | REF | 49,9 kΩ 1% | 0603 | 1 |
| R35 | AMPS\_CTL (MPS) | 1,3 kΩ | 0805 | 1 |
| Q4 | Blokada odbiornika (DEN) | BSS123, 100 V | SOT-23 | 1 |
| R36 | Podciąganie bramki Q4 | 100 kΩ | 0603 | 1 |
| U5–U8 | Transoptory TPH, TPL, BT, PG | EL357N | SOP-4 | 4 |
| R37–R40 | Rezystory diod transoptorów | 22 kΩ | 1206 | 4 |
| R41–R44 | Podciąganie wyjść transoptorów | 47 kΩ | 0603 | 4 |

## 2.5 Do omówienia

- [x] Stałe żądanie klasy 8 w pierwszej wersji; switch sam obniża przydział.
- [x] Mostki z diod Schottky (ok. 1 V spadku, ok. 1,8 W ciepła przez 1 s pełnego testu).

# Blok 3 – obciążenie

## 3.0 Schemat blokowy

*Diagram: Pięć stopni daje 31 poziomów obciążenia, do 90% przydziału (blok 3 · pięć stopni rezystorów mocy przełączanych tranzystorami)*

Prąd z VDD płynie przez włączone rezystory i tranzystory do RTN. Pico wybiera kombinację stopni do 90% przydziału i pilnuje czasu (ok. 1 s) oraz temperatury z termistora.

## 3.1 Zasada

Obciążenie pobiera ok. 90% mocy przydzielonej przez switch – do ok. 64 W przy klasie 8 – przez ok. 1 s. To pełny test, jak w profesjonalnych testerach, a krótki czas pozwala na zwykłe rezystory.

- Pięć stopni rezystorów o wartościach podwajanych: 800, 400, 200, 100 i 50 Ω (50 Ω to dwa rezystory 100 Ω równolegle). Każdy stopień włącza tranzystor pracujący jako wyłącznik.
- 31 kombinacji: przewodność rośnie równymi krokami od 800 Ω do 25,8 Ω (wszystkie naraz). Pico mierzy napięcie bez obciążenia i wybiera kombinację najbliższą 90% przydziału, nigdy powyżej.
- Całe ciepło wydziela się w rezystorach cementowych o dużej masie; tranzystory tylko włączają.
- Moc spada lekko, gdy napięcie siada pod obciążeniem (P = U²/R), więc test nie przekroczy przydziału. Rzeczywistą moc tester liczy z prądu (blok 1A) i napięcia (blok 1).

| Przydział switcha | Cel testu (90%) | Kombinacja przy 50 V | Rezystancja | Moc przy 50 V |
| --- | --- | --- | --- | --- |
| 12,95 W (af) | 11,7 W | 800 + 400 Ω | 267 Ω | 9,4 W |
| 25,5 W (at) | 23 W | 800 + 400 + 200 Ω | 114 Ω | 21,9 W |
| 51 W (bt Type 3) | 46 W | 400 + 200 + 100 Ω | 57 Ω | 43,8 W |
| 71 W (bt Type 4) | 64 W | 200 + 50 Ω | 40 Ω | 62,5 W |

## 3.2 Połączenia i ochrona bramek

Każdy stopień to rezystor mocy od VDD do drenu tranzystora, a źródło tranzystora do RTN odbiornika PoE.

- Rezystory cementowe, przewlekane (lutowane ręcznie), z odstępem od reszty płytki: R46 = 800 Ω 5 W, R47 = 400 Ω 10 W, R48 = 200 Ω 10 W, R49 = 100 Ω 10 W, R50 i R51 = 100 Ω 10 W równolegle.
- Tranzystory Q5–Q9: N-MOSFET 100 V, co najmniej 3 A, rezystancja włączenia ok. 0,1 Ω lub mniej przy napięciu bramki 2,5–3,3 V (sterowanie wprost z Pico). Konkretny model wybierzemy przy schemacie z magazynu JLCPCB.
- Bramki sterowane z Pico przez rezystor 100 kΩ, z rezystorem 1 MΩ bramka–źródło (tranzystor wyłączony, gdy program jeszcze nie działa).
- Między bramką a źródłem każdego tranzystora: dioda Zenera 12 V (katoda na bramce).
- Czujnik temperatury: termistor NTC 10 kΩ między rezystorami, z rezystorem 10 kΩ do 3,3 V, na wejście analogowe Pico (ADC0).
- Ścieżki prądu obciążenia (VDD, bocznik, rezystory, RTN) prowadzone szeroko, na co najmniej 2 A.

**Dlaczego dioda Zenera.** Źródła tranzystorów są na RTN, a RTN przed załączeniem odbiornika „pływa” i może się znaleźć nawet 57 V nad masą, przy bramce na 0 V. Bez ochrony napięcie bramka–źródło (dopuszczalne ok. ±20 V) zniszczyłoby tranzystor. Dioda przewodzi i trzyma bramkę przy źródle, a rezystor 100 kΩ ogranicza prąd do ok. 0,6 mA.

## 3.3 Obliczenia

- **Prąd:** największy przy klasie 8 i niskim napięciu: 64 W / 42 V = ok. 1,5 A. Bez kontroli programu (wszystkie stopnie przy 57 V) byłoby 57 V / 25,8 Ω = 2,2 A – tyle i tak ogranicza TPS2372-4.
- **Przekaźniki (styki do 1 A):** przy 4 parach na jeden styk przypada ok. 1,5 A / 4 = 0,38 A. Gdy prąd idzie tylko jedną grupą par, ok. 0,75 A na styk – wciąż poniżej 1 A.
- **Energia jednego testu:** ok. 64 W × 1 s = 64 J na kilka rezystorów, czyli przyrost temperatury rzędu kilku stopni.
- **Przeciążenie rezystorów:** największe dla 100 Ω przy 57 V: 57² / 100 = 32,5 W przez 1 s, czyli ok. 3,3 × moc znamionowa 10 W. Krótkotrwałe przeciążenie trzeba potwierdzić w karcie katalogowej wybranego modelu rezystora.
- **Tranzystory:** 1,14 A (stopień 50 Ω przy 57 V) × 0,1 Ω × 1,14 A = 0,13 W przez 1 s – bez znaczenia.
- **Mostki:** przy 1,5 A przez jeden mostek ok. 2 diody × 0,6 V × 1,5 A = 1,8 W przez 1 s. Diody 3 A (zmiana w bloku 2).
- **Pomiar prądu: boczniki w żyłach (blok 1A), ok. 0,38 A na żyłę przy 1,5 A.**
- **Rezystancja pętli kabla:** z dwóch kroków obciążenia R = ΔU / ΔI. Pokazuje złe styki i zbyt cienki kabel, zanim padnie zasilanie.

## 3.4 Zasady programu

Obciążenie nigdy nie przekracza mocy przydzielonej przez switch: inaczej switch wyłączy port, a test pokaże błąd, którego nie ma.

1. Obciążenie dopiero po sygnale PG i odczycie przydziału (TPH, TPL, BT).
2. Pomiar napięcia bez obciążenia (dzielniki, blok 1), wybór kombinacji: największa, której moc przy tym napięciu nie przekracza 90% przydziału.
3. Narastanie w trzech krokach: ok. 25%, 50% i 90% celu, po ok. 0,3 s każdy, z odczytem napięcia i prądu. Cały test pod obciążeniem ok. 1 s.
4. Wynik: przydzielona klasa, moc pobrana, napięcie pod obciążeniem porównane z minimum dla klasy, rezystancja pętli, czy switch utrzymał zasilanie.
5. Po teście co najmniej 30 s przerwy. Termistor powyżej 70°C: obciążenie zablokowane do ostygnięcia.
6. Najmniejszy stopień (800 Ω, ok. 3 W) może pracować stale, np. jako lekkie obciążenie przy dłuższej obserwacji.
7. Wyłączanie: najpierw obciążenie, potem odbiornik (DEN), na końcu przekaźniki (blok 1).
8. Zawieszenie programu: strażnik (watchdog) restartuje Pico, rezystory 1 MΩ wyłączają tranzystory.

## 3.5 Lista elementów bloku 3

| Oznaczenie | Element | Wartość / typ | Obudowa | Szt. |
| --- | --- | --- | --- | --- |
| R46 | Rezystor mocy, stopień 800 Ω | 800 Ω (lub 820 Ω), 5 W, cementowy | THT | 1 |
| R47 | Rezystor mocy, stopień 400 Ω | 400 Ω (lub 390 Ω), 10 W, cementowy | THT | 1 |
| R48 | Rezystor mocy, stopień 200 Ω | 200 Ω, 10 W, cementowy | THT | 1 |
| R49–R51 | Rezystory mocy, stopnie 100 Ω i 50 Ω | 100 Ω, 10 W, cementowy | THT | 3 |
| Q5–Q9 | Przełączniki stopni | N-MOSFET 100 V, ≥ 3 A, sterowany 3,3 V | do wyboru | 5 |
| R52–R56 | Rezystory bramek | 100 kΩ | 0603 | 5 |
| R57–R61 | Rezystory bramka–źródło | 1 MΩ | 0603 | 5 |
| D22–D26 | Ochrona bramek | Zener 12 V (BZT52C12) | SOD-123 | 5 |
| TH1 | Termistor przy rezystorach | NTC 10 kΩ | 0603 | 1 |
| R62 | Dzielnik termistora | 10 kΩ 1% | 0603 | 1 |

- [x] Rezystory cementowe (decyzja). Sześć sztuk zajmie ok. 50 × 65 mm płytki.
- [x] Bez długiego testu stałym obciążeniem (decyzja); pełna moc przez ok. 1 s.

# Blok 4 – mapa żył

## 4.0 Schemat blokowy

*Diagram: Dwa przełączniki wybierają żyły, przetworniki mierzą wszystkie naraz (blok 4 · ochrona linii, dwa multipleksery, przetworniki)*

Każda linia przechodzi przez ochronę do swojego węzła. Multiplekser U11 podaje prąd na wybraną żyłę, U12 odbiera go z innej, a przetworniki mierzą napięcie na wszystkich węzłach.

## 4.1 Zasada pomiaru

Tester po kolei podaje mały prąd (kilka–kilkadziesiąt µA) z jednej żyły do drugiej, dla wszystkich 28 par żył i w obu kierunkach, i mierzy rezystancję każdej drogi. Z tej macierzy 56 pomiarów odczytuje mapę żył i numer końcówki.

- Końcówka ma na każdej parze diodę z rezystorem ID, więc dobra para przewodzi tylko w jednym kierunku, z rezystancją zależną od numeru.
- Między różnymi parami w końcówce nie ma połączeń: każde przewodzenie między żyłami różnych par to błąd.
- Pomiar odbywa się tylko po zamknięciu grupy Mapa w bloku 1, czyli po potwierdzeniu, że na kablu nie ma napięcia.

| Wynik w macierzy | Co to znaczy | Wynik na kafelku |
| --- | --- | --- |
| Para przewodzi w jednym kierunku, rezystancja z listy ID | para dobra | numer cyfry ID |
| Para przewodzi w kierunku odwrotnym | odwrócona para (np. 1↔2) | „para 1-2 odwrócona” |
| Żyle nie przewodzi z żadną inną | przerwa | „przerwa żyły 3” |
| Dwie żyły przewodzą w obu kierunkach z małą rezystancją | zwarcie | „zwarcie 4–5” |
| Przewodzenie między żyłami różnych par | zamienione żyły | mapa z zamianami, np. „3↔6” |
| Suma kontrolna na parze 7-8 się nie zgadza | zły odczyt (brudny styk) | „powtórz pomiar” |
| Brak przewodzenia na wszystkich żyłach | brak końcówki | długość kabla z pomiaru pojemności |

Rozbitej pary (split pair) ta metoda nie wykrywa: przy prądzie stałym jest niewidoczna.

## 4.2 Połączenia

Dwa multipleksery analogowe („przełączniki obrotowe” na 16 pozycji) wybierają, do której żyły podajemy prąd i z której go odbieramy; dwa przetworniki mierzą napięcie na wszystkich ośmiu żyłach naraz.

**Ochrona każdej linii (M1–M8 z przekaźników K5–K8)**

- Rezystor szeregowy 9,4 kΩ (dwa 4,7 kΩ 0,1% w obudowie 1206 w szeregu) między linią a węzłem pomiarowym N1–N8.
- Na każdym węźle podwójna dioda BAT54S do 3,3 V i masy: węzeł nie wyjdzie poza zakres zasilania, nawet gdy na kablu pojawi się 57 V.
- Na szynie 3,3 V dioda TVS 3,3 V, która przejmie prąd wtłaczany przez diody przy awarii.

**Multipleksery (U11, U12: 74HC4067, 16 kanałów)**

- Kanały 0–7: węzły N1–N8. Kanał 8: węzeł ekranu (SH przez 9,4 kΩ z bloku 1). Kanał 9: rezystor wzorcowy 100 kΩ 0,1% do masy. Kanał 10: kondensator wzorcowy 1 nF (C0G) do masy. Kanały 9 i 10 służą do samokalibracji przed każdym pomiarem.
- U11 (źródło): wspólne wyprowadzenie przez rezystor 10 kΩ 0,1% do napięcia wzorcowego 2,5 V (LM4040, 2,5 V). To samo wyprowadzenie idzie na wejście cyfrowe Pico (pomiar czasu ładowania do długości kabla).
- U12 (odbiór): wspólne wyprowadzenie do masy.
- Sterowanie: po 4 linie adresu i wspólne zezwolenie, razem 9 linii (przydział nóżek w bloku 5).

**Przetworniki (U9, U10: ADS1115, adresy 0x48 i 0x49)**

- Wejścia AIN0–AIN3 obu układów: węzły N1–N8, pomiar względem masy.
- Ekran (kanał 8) i wzorce czyta się przez wspólne wyprowadzenie U11, wejściem analogowym Pico (ADC1); tam wystarczy mniejsza dokładność.

**Pomiar długości kabla**

- Bez końcówki para jest otwarta na końcu i działa jak kondensator (ok. 50 pF na metr). Pico włącza źródło na jednej żyle i odbiór na drugiej, a moduł PIO mierzy czas naładowania do progu z rozdzielczością 8 ns.
- Kanał z kondensatorem 1 nF kalibruje pomiar; kabel 8,1 m (ten sam co do kalibracji TDR) posłuży do ustalenia pF na metr.

## 4.3 Końcówki ID – poprawione wartości

Wartości rezystorów ID przesuwam o dekadę w górę: 10 · 16 · 27 · 43 · 68 · 110 · 180 · 300 kΩ (wszystkie z szeregu E24). Kodowanie bez zmian: 3 pary na cyfry, para 7-8 na sumę kontrolną, 512 numerów.

- Powód: napięcie na diodzie końcówki (ok. 0,4–0,6 V, zależne od temperatury i egzemplarza) przy małych prądach wygląda jak dodatkowe kilka kΩ. Przy wartościach od 1 kΩ myliłoby sąsiednie numery, przy wartościach od 10 kΩ to już tylko kilka procent.
- Budowa pary w końcówce: anoda diody na pierwszej żyle pary (1, 3, 4, 7), katoda przez rezystor ID na drugą (2, 6, 5, 8).
- Cyfry: para 1-2 = cyfra 1, para 3-6 = cyfra 2, para 4-5 = cyfra 3, para 7-8 = (cyfra 1 + cyfra 2 + cyfra 3) modulo 8. Cyfra 0 = 10 kΩ, cyfra 7 = 300 kΩ.
- Końcówka ekranowana (opcja): ekran wtyku przez 47 kΩ do żyły 1. Tester sprawdza wtedy ciągłość ekranu.
-

## 4.4 Obliczenia

- **Ochrona przy 57 V na linii:** prąd (57 V − 3,6 V) / 9,4 kΩ = 5,7 mA, moc 0,30 W na dwa rezystory 1206 (po 0,15 W przy dopuszczalnych 0,25 W). Osiem linii naraz: do ok. 45 mA w szynę 3,3 V, które przejmuje dioda TVS. To stan awaryjny: normalnie blok 1 nie dopuści mapy przy napięciu.
- **Prąd pomiaru ID:** droga 2,5 V → 10 kΩ → 9,4 kΩ → kabel → dioda → rezystor ID → kabel → 9,4 kΩ → masa. Dla 10 kΩ: (2,5 V − 0,5 V) / 38,8 kΩ = ok. 52 µA; dla 300 kΩ: ok. 6 µA.
- **Odczyt rezystancji ID:** R = (napięcie węzła źródła − napięcie węzła odbioru) / prąd − 2 × 9,4 kΩ. Rezystory 0,1% dają błąd ok. ±19 Ω.
- **Niepewność diody (±50 mV):** przy 52 µA to ±1 kΩ wobec odstępu 6 kΩ (10 → 16 kΩ); przy 6 µA to ±8 kΩ wobec odstępu 120 kΩ (180 → 300 kΩ). Rozróżnienie pewne na całej skali.
- **Kalibracja:** przed pomiarem tester mierzy rezystor wzorcowy 100 kΩ (kanał 9), co usuwa błędy multiplekserów i obciążenia wejść przetworników.
- **Długość kabla:** ładowanie przez ok. 29 kΩ (10 kΩ + 2 × 9,4 kΩ) pojemności 50 pF/m daje stałą czasową ok. 1,45 µs na metr, 100 m = ok. 145 µs. Rozdzielczość pomiaru czasu 8 ns to teoretycznie ok. 0,5 cm; realna dokładność ok. ±5–10%, bo pojemność na metr różni się między kablami.

## 4.5 Lista elementów bloku 4 i do omówienia

| Oznaczenie | Element | Wartość / typ | Obudowa | Szt. |
| --- | --- | --- | --- | --- |
| R63–R78 | Rezystory ochronne linii (po 2 na linię) | 4,7 kΩ 0,1% | 1206 | 16 |
| D27–D35 | Diody ograniczające węzłów N1–N8 i ekranu | BAT54S | SOT-23 | 9 |
| D36 | Ochrona szyny 3,3 V | TVS 3,3 V (np. SMF3.3A) | SOD-123F | 1 |
| U11, U12 | Multipleksery analogowe 16:1 | 74HC4067 | TSSOP-24 | 2 |
| U13 | Napięcie wzorcowe | LM4040, 2,5 V | SOT-23 | 1 |
| R79 | Rezystor źródła pomiarowego | 10 kΩ 0,1% | 0603 | 1 |
| R80 | Zasilanie U13 | 1 kΩ | 0603 | 1 |
| R81 | Wzorzec rezystancji (kanał 9) | 100 kΩ 0,1% | 0603 | 1 |
| C9 | Wzorzec pojemności (kanał 10) | 1 nF 1% C0G | 0603 | 1 |
| U9, U10 | Przetworniki ADC, adresy 0x48 i 0x49 | ADS1115 | MSOP-10 | 2 |
| C10–C13 | Odsprzęganie U9–U12 | 100 nF | 0603 | 4 |

**Końcówka ID (na sztukę):** 4 diody 1N4148WS (SOD-323), 4 rezystory 1% 0603 według numeru, wtyk RJ45 z ok. 10 cm kabla; w wersji ekranowanej dodatkowo 47 kΩ.

- [x] Ekspander I/O na I²C dla linii, które nie muszą być szybkie (decyzja, szczegóły w bloku 5).
- [x] Rezystory ID 10–300 kΩ (decyzja).

# Blok 5 – Pico, izolacja, zasilanie i złącze

## 5.0 Schemat blokowy

*Diagram: Do Pi idą tylko dane i energia, przez barierę izolacji (blok 5 · złącze, bariera izolacji, Pico, magistrala I²C)*

Pi daje dane (UART5) i zasilanie włączane linią PWR\_EN; obie drogi przechodzą przez barierę. Po stronie kabla Pico steruje elementami bezpieczeństwa wprost ze swoich nóżek, a pomiary czyta przez I²C.

## 5.1 Złącze do testera

Przystawka łączy się z Raspberry Pi ośmioma liniami; żadna z nich nie dotyka strony kabla, bo wszystko przechodzi przez barierę izolacji.

| Sygnał | Pin złącza GPIO Pi | GPIO | Rola |
| --- | --- | --- | --- |
| 5 V | 2 | – | zasilanie przystawki (przez przełącznik zasilania) |
| 3,3 V | 17 | – | zasilanie strony Pi izolatora danych |
| GND | 30 | – | masa |
| GND | 34 | – | masa (styk łączący się pierwszy) |
| TX | 32 | GPIO12 (UART5) | dane z testera do przystawki |
| RX | 33 | GPIO13 (UART5) | dane z przystawki do testera |
| PWR\_EN | 15 | GPIO22 | włączenie zasilania przystawki; domyślnie wyłączone |
| PRESENT | 16 | GPIO23 | przystawka zwiera do masy = jest wpięta |

- UART5 włącza wpis `dtoverlay=uart5` w config.txt. GPIO4 (UART3) odpada, bo zajmuje go przerwanie dotyku. GPIO12/13 są wolne (ekran przez HDMI, wolne wszystkie piny poza GPIO2/3/4). UART4 (GPIO8/9) albo UART0 (GPIO14/15) zostaje dla planowanego czytnika linii papilarnych R503; GPIO17 (pin 11) dla wyłączania transoptorem.
- Gniazdo 2×20 na przystawce, podłączone tylko wybrane piny; I²C-1 (piny 3, 5) niepodłączone. Miernik baterii przylutowany od spodu Pi. Kondensator na wejściu 5 V przed TPS22918 najwyżej 1 µF (mały udar przy wpinaniu).
- Na liniach TX i RX po stronie Pi rezystory 100 Ω (ochrona przy wpinaniu).

## 5.2 Bariera izolacji i zasilanie

Przez barierę przechodzą tylko dane (izolator ISO7721) i energia (izolowana przetwornica 5 V → 5 V); przystawka bierze z baterii testera ok. 1,3 W, i to tylko w czasie pomiaru.

**Zasilanie**

- Przełącznik zasilania U16 (np. TPS22918) po stronie Pi, sterowany linią PWR\_EN; rezystor 100 kΩ do masy trzyma go wyłączonym, gdy Pi nie steruje.
- Izolowana przetwornica U15: moduł 5 V → 5 V, 2 W, izolacja co najmniej 3 kV, z kondensatorami 10 µF na wejściu i wyjściu.
- 5 V strony kabla zasila cewki przekaźników oraz Pico (wejście VSYS przez diodę Schottky, jak zaleca producent Pico, żeby nie kolidowało z zasilaniem z USB).
- 3,3 V z wbudowanego stabilizatora Pico (do ok. 300 mA) zasila przetworniki, multipleksery, INA228, ekspander i stronę kabla izolatora.

**Bariera na płytce**

- Pas szerokości co najmniej 4 mm bez miedzi na wszystkich warstwach, przechodzący pod izolatorem i przetwornicą. Po jednej stronie tylko elementy strony Pi, po drugiej wszystko, co dotyka kabla.
- Masa strony Pi i masa strony kabla (= VSS) nigdzie się nie łączą.

**Bilans mocy w czasie pomiaru**

| Odbiornik | Moc |
| --- | --- |
| Cewki 8 przekaźników (przelot + jedna grupa) | ok. 0,84 W |
| Pico | ok. 0,13 W |
| Przetworniki, INA228, multipleksery, ekspander, wzorzec, izolator | ok. 0,05 W |
| Razem po stronie kabla | ok. 1,0 W |
| Pobór z 5 V testera przy sprawności przetwornicy ok. 75% | ok. 1,3 W (ok. 0,27 A) |

Obciążenie PoE (blok 3) i transoptory (blok 2) zasila switch, nie bateria testera.

## 5.3 Pico i ekspander: przydział nóżek

Wszystko, co może być niebezpieczne po zawieszeniu programu (przekaźniki, odbiornik PoE, obciążenie), jest na nóżkach Pico: po restarcie Pico te nóżki stają się wejściami, a rezystory ściągające wyłączają tranzystory. Ekspander (U17, TCA9535, 16 linii, I²C 0x20) obsługuje tylko adresy multiplekserów, które niczego nie włączają.

| Nóżka | Funkcja | Blok |
| --- | --- | --- |
| GP0, GP1 | UART0 TX, RX (do izolatora) | 5 |
| GP2 | EN\_POE – grupa przekaźników PoE | 1 |
| GP3 | EN\_MAP – grupa przekaźników Mapa | 1 |
| GP4, GP5 | I²C0 SDA, SCL (przetworniki, INA228, ekspander) | 1, 2, 4, 5 |
| GP6 | DEN – włączenie odbiornika PoE | 2 |
| GP7–GP11 | Stopnie obciążenia 800, 400, 200, 100, 50 Ω | 3 |
| GP12–GP15 | Wejścia z transoptorów TPH, TPL, BT, PG | 2 |
| GP16 | ALERT z U4A i U4B (wspólna linia, zbyt duży prąd) | 2 |
| GP17 | Pomiar czasu ładowania (PIO) – długość kabla | 4 |
| GP18 | Przerwanie z ekspandera | 5 |
| GP19 | EN\_BYP – przekaźniki przelotowe i blokada grup PoE/Mapa | 1A |
| GP20, GP28 (ADC2) | EN\_TAP – PoE z portu testera; napięcie VDD | 1A |
| GP26 (ADC0) | Termistor obciążenia | 3 |
| GP27 (ADC1) | Wspólne wyprowadzenie U11: ekran, wzorce | 4 |
| GP21, GP22 | wolne (zapas) | – |
| Ekspander P0–P3 | Adres multipleksera U11 (źródło) | 4 |
| Ekspander P4–P7 | Adres multipleksera U12 (odbiór) | 4 |
| Ekspander P10 | Zezwolenie obu multiplekserów | 4 |
| Ekspander P11–P17 | wolne (zapas) | – |

Adresy I²C po stronie kabla: 0x20 ekspander, 0x40 i 0x41 INA228 (U4A, U4B), 0x48 i 0x49 przetworniki mapy, 0x4A przetwornik pomiaru pasywnego. Rezystory podciągające magistrali 4,7 kΩ do 3,3 V.

## 5.4 Uruchamianie, bezpieczeństwo i aktualizacja programu

Przystawka jest wyłączona, dopóki tester jej nie potrzebuje, a każdy restart sprowadza ją do stanu bezpiecznego.

1. Tester widzi wpiętą przystawkę po linii PRESENT i pokazuje jej kafelki.
2. Na początku pomiaru tester ustawia PWR\_EN: włącza się przetwornica, startuje Pico.
3. Pico ustawia wszystkie wyjścia w stan bezpieczny, kalibruje się (wzorce 100 kΩ i 1 nF) i wysyła do testera komunikat „gotowa”.
4. Pomiary według zasad bloków 1–4; wyniki w formacie JSON, jak w silnikach testera.
5. Po pomiarze tester zdejmuje PWR\_EN: przystawka nie pobiera nic z baterii.
6. Zawieszenie programu: strażnik Pico restartuje go w ułamku sekundy; gdyby to nie wystarczyło, tester wyłącza i włącza PWR\_EN, co resetuje całą stronę kabla.

**Aktualizacja programu Pico**

- Na początek przez USB Pico z laptopa (przycisk BOOTSEL). Uwaga: kabel USB z laptopa omija barierę izolacji, więc w tym czasie gniazdo pomiarowe przystawki musi być puste.
- Docelowo z testera przez UART, z własnym programem rozruchowym w Pico, bez otwierania obudowy. Zrobimy to w drugiej kolejności.

## 5.5 Lista elementów bloku 5, do omówienia i co dalej

| Oznaczenie | Element | Wartość / typ | Obudowa | Szt. |
| --- | --- | --- | --- | --- |
| A1 | Moduł mikrokontrolera | Raspberry Pi Pico (RP2040) | moduł lutowany krawędziami lub w listwach | 1 |
| U14 | Izolator danych 1 + 1 kanał | ISO7721 | SOIC-8 | 1 |
| U15 | Izolowana przetwornica | 5 V → 5 V, 2 W, izolacja ≥ 3 kV | moduł | 1 |
| U16 | Przełącznik zasilania | TPS22918 | SOT-23-6 | 1 |
| U17 | Ekspander I/O 16 linii | TCA9535, adres 0x20 | TSSOP-24 | 1 |
| D37 | Dioda zasilania VSYS | Schottky 1 A (np. B5819W) | SOD-123 | 1 |
| R82, R83 | Podciąganie I²C | 4,7 kΩ | 0603 | 2 |
| R84 | Ściąganie PWR\_EN | 100 kΩ | 0603 | 1 |
| R85, R86 | Szeregowe UART po stronie Pi | 100 Ω | 0603 | 2 |
| C14–C17 | Kondensatory przetwornicy | 10 µF | 0805 | 4 |
| C18–C20 | Odsprzęganie U14, U16, U17 | 100 nF | 0603 | 3 |
| J2 | Złącze do testera | gniazdo 2×20, raster 2,54 mm, długość styków wg pomiaru | THT | 1 |

- [x] Złącze: gniazdo 2×20 wprost na GPIO przez otwór w pleckach (2026-12-16).
- [x] Przegląd całości zrobiony (rozdział „Przegląd projektu”); po dodaniu bloku 1A ok. 200 elementów.

**Co dalej**

1. ~~Omówienie projektu i ewentualne poprawki.~~ Zrobione 2026-12-16.
2. ~~Wybór konkretnych modeli z magazynu JLCPCB.~~ Zrobione 2026-12-18: `elementy-jlcpcb.md`. Zmiany względem tego opisu (TPS2373-4 zamiast TPS2372-4, INA237 zamiast INA228, bufor 74AHCT541 przed tranzystorami obciążenia, stopnie 750/390/200/100/50 Ω, BAS70-06, przetwornica F0505S-2WR3) są tam w pierwszej tabeli i mają pierwszeństwo. Przegląd założeń z 2026-12-18 (`przeglad-2026-12-18.md`) zmienia dalej: końcówki ID, grupę Mapa, pomiar prądu i klasę – także ma pierwszeństwo.
3. Schemat w KiCadzie (laptopowy Claude) i sprawdzenie ERC.
4. Projekt płytki: rozmieszczenie z barierą izolacji, ścieżki prądowe, DRC.
5. Zamówienie wersji A, uruchomienie blok po bloku.
