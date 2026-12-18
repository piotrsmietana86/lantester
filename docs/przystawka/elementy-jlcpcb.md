# Elementy z magazynu JLCPCB – wersja A

Stan magazynu sprawdzony 2026-12-17/18 (wyszukiwarka JLCPCB). Ceny w USD za sztukę przy 1–9 szt., bez montażu.
„Podst.” = element podstawowy JLCPCB (bez opłaty za załadowanie), „rozsz.” = rozszerzony (ok. 3 USD za każdy
rodzaj przy zamówieniu z montażem). Numeracja jak w `projekt-elektryczny.md`; nowe elementy mają oznaczenia od U18, R99, C23, D48, Q12.
Lista uwzględnia decyzje z przeglądu `przeglad-2026-12-18.md` (grupa Mapa półprzewodnikowa, 4 × INA237, wybór klasy, BAV199, końcówka z rezystorami łączącymi pary,
podsłuch 8g/8h i poprawki z inspekcji schematu blokowego 8i: osobna masa pomiarowa INA, K19–K22, inwerter DTR, nadzorca napięcia, GAQY na ekranie).

## Zmiany w projekcie wynikające z doboru

| Było | Jest | Dlaczego | Co to zmienia |
| --- | --- | --- | --- |
| TPS2372-4 | **TPS2373-4** (C470963) | TPS2372-4 i TPS2372-3: brak w magazynie (0 / 251 szt., a -3 to tylko do klasy 6) | Ta sama obudowa VQFN-20, te same nóżki VDD, DEN, CLSA, CLSB, REF, AMPS_CTL, MPS_DUTY, RTN, PG, TPH, TPL, BT; ten sam wewnętrzny tranzystor 0,1 Ω i ograniczenie 2,2 A; ta sama tabela klas (63,4 / 90,9 Ω = klasa 8) i ta sama tabela TPH/TPL/BT (nota TI SLUSCD1C, tab. 1 i 2). Inne nóżki: 10 = APD (łączymy z RTN), 14 = VC_OUT (1 µF do RTN), 15 = VC_IN, 16 = UVLO_SEL (wolna). |
| – | VC_IN zasilane z VDD: R99 22 kΩ 1206 + D48 Zener 12 V do RTN, C23 100 nF i C24 1 µF | W TPS2373 wyjścia TPH/TPL/BT gasną, gdy VC_OUT spadnie poniżej progu; bez przetwornicy za odbiornikiem nic go nie podtrzymuje i odczyt przydziału by migał | Pobór ok. 2 mA z PoE, 0,1 W na rezystorze. Na prototypie sprawdzić, czy TPH/TPL/BT trzymają stan przez cały test |
| INA228 | **INA237** (C2864837) | INA228: 0 szt. | Ta sama obudowa i nóżki, napięcie do 85 V, te same adresy (0x40, 0x41). Przetwornik 16 bit zamiast 20 bit: rozdzielczość 25 µA na boczniku 50 mΩ – wystarcza. Nie ma licznika energii (niepotrzebny) |
| Tranzystory obciążenia sterowane wprost 3,3 V z Pico | **FQD13N10L** (100 V, DPAK) + bufor **74AHCT541** zasilany 5 V (U18) | W magazynie nie ma tranzystora 100 V z gwarantowaną rezystancją przy 3,3 V na bramce | Pico → rezystor 100 kΩ do masy → wejście bufora → wyjście 5 V → 100 kΩ → bramka (z 1 MΩ i Zenerem jak dotąd). Bufor tylko powtarza sygnał, więc zasada „niebezpieczne rzeczy tylko na nóżkach Pico” zostaje: po restarcie Pico rezystory ściągają wejścia i obciążenie się wyłącza |
| Stopnie 800 / 400 / 200 / 100 / 50 Ω | **750 / 390 / 200 / 100 / 50 Ω** | Te wartości są w magazynie | Program i tak liczy moc z rzeczywistych rezystancji. Wszystkie naraz: 25,7 Ω. Patrz „Rezystory obciążenia” niżej |
| 4 × BAS70 | 1 × **BAS70-06** (dwie diody ze wspólną anodą) | Dostępne i mniej elementów | Po inspekcji (8i) stara kotwica masy odpada; jedna sztuka kotwiczy masę INA do niższej z żył 1 i 4 (wspólna anoda = masa INA) |
| Izolowana przetwornica 2 W, ≥ 3 kV | **VRB0505S-5WR3** (C22751226; najpierw F0505S-2WR3) | Podsłuch (18 cewek + U28) bierze ok. 3,4 W (8h, 8i) | Stabilizowana, 1,5 kV – tyle co izolacja portu Ethernet wg 802.3 |

## Lista elementów (na jedną przystawkę)

### Układy scalone i moduły

| Oznaczenie | Element | Kod LCSC | Obudowa | Szt. | W magazynie | Typ | Cena |
| --- | --- | --- | --- | --- | --- | --- | --- |
| A1 | Raspberry Pi Pico | C7203002 | moduł | 1 | 947 | rozsz. | 7,11 |
| U1, U9, U10 | ADS1115IDGSR | C37593 | VSSOP-10 | 3 | 50 120 | rozsz. | 1,23 |
| U2 | MCP6001T-I/OT | C116490 | SOT-23-5 | 1 | 89 265 | rozsz. | 0,32 |
| U3 | TPS2373-4RGWR | C470963 | VQFN-20 | 1 | 3 159 | rozsz. | 4,65 |
| U4A–U4D | INA237AIDGSR (żyły 1, 2, 4, 5; 0x40–0x43; na osobnej masie pomiarowej – 8i) | C2864837 | VSSOP-10 | 4 | 11 246 | rozsz. | 1,84 |
| U5–U8 | EL357N(C)(TA)-G | C42379244 | SOP-4 | 4 | 524 565 | rozsz. | 0,05 |
| U11, U12 | 74HC4067PW-Q100J | C547039 | TSSOP-24 | 2 | 1 665 | rozsz. | 1,20 |
| U13 | LM4040AIM3X-2.5 (0,1%) | C111866 | SOT-23 | 1 | 21 633 | rozsz. | 0,87 |
| U14 | ISO7721DR | C366164 | SOIC-8 | 1 | 20 882 | rozsz. | 0,82 |
| U15 | **VRB0505S-5WR3** (5→5 V, 5 W, stabilizowana, 1,5 kV) – zamiast F0505S-2WR3, bo podsłuch (18 cewek + U28) bierze ok. 3,4 W (8i) | C22751226 | SIP, 22×9,5 | 1 | 920 | rozsz. | 6,00 |
| U16 | TPS22918DBVR | C131941 | SOT-23-6 | 1 | 13 701 | rozsz. | 0,35 |
| U17 | TCA9535PWR | C130204 | TSSOP-24 | 1 | 15 057 | rozsz. | 1,33 |
| U18 | SN74AHCT541PWR (nowy) | C50989 | TSSOP-20 | 1 | 100 005 | rozsz. | 0,32 |
| T1, T2, T3 | Transformator 1000BASE-T 4 pary, 802.3bt (H2415G, E-NETTR); T2, T3 = podsłuch | C4154999 | SMD-24, 18,2×13 | 3 | 2 754 | rozsz. | 1,25 |
| U19–U26, U35, U36, U37 | GAQY210S – przekaźnik półprzewodnikowy 350 V: grupa Mapa (zamiast K5–K8), U35 ekran SH (8i), U36–U37 kotwica masy INA (8i) | C7435113 | SOP-4 | 11 | 2 911 | rozsz. | 0,66 |
| U28 | RTL8367SC-CG – switch 1 Gb/s z PHY, podsłuch (8g); rdzeń z wbudowanej przetwornicy (dławik wg projektu wzorcowego) | C5121505 | LQFP-128-EP | 1 | 1 366 | rozsz. | 3,63 |
| U29 | ISO1540DR – izolator I²C do INA237 (8i) | C179739 | SOIC-8 | 1 | 25 084 | rozsz. | 0,90 |
| U30 | B0505S-1WR3 – przetwornica izolowana 1 W, zasilanie masy pomiarowej INA (8i) | C512048 | SIP-4 | 1 | 7 577 | rozsz. | 0,67 |
| U31 | HT7533-1 – stabilizator 3,3 V, wejście do 30 V (za U30, 8i) | C14289 | SOT-89 | 1 | 234 443 | podst. | 0,13 |
| U32 | MAX810M – nadzorca 5 V strony kabla, próg 4,38 V, wyjście aktywne wysokim → OE U18 (8i) | C7202990 | SOT-23 | 1 | 5 926 | rozsz. | 0,09 |
| U33 | 74LVC1G04GW – inwerter DTR# → EN U16 (8i) | C52140432 | SOT-353 | 1 | 9 469 | rozsz. | 0,07 |
| U34 | TLV62569DBVR – przetwornica 3,3 V dla U28, EN z ekspandera P11 (8i) | C141836 | SOT-23-5 | 1 | 557 092 | rozsz. | 0,08 |

### Przekaźniki, tranzystory, diody

| Oznaczenie | Element | Kod LCSC | Obudowa | Szt. | W magazynie | Typ | Cena |
| --- | --- | --- | --- | --- | --- | --- | --- |
| K1–K4, K9–K22 | Omron G6K-2F-Y DC5 (dawne K5–K8 odpadają; K13–K18 podsłuch 8h, K19–K22 odłączają T2 od J3 – 8i; płytka bez podsłuchu: bez K19–K22) | C326376 | SMD 10×6,5 | 18 | 3 504 | rozsz. | 2,08 |
| Q1, Q2, Q10, Q12, Q13 | AO3400A (Q12, Q13 = wybór klasy) | C20917 | SOT-23 | 5 | 1 347 381 | podst. | 0,08 |
| Q3 | 2N7002 | C8545 | SOT-23 | 1 | 4 756 188 | podst. | 0,02 |
| Q4 | BSS123LT1G (100 V) | C78755 | SOT-23 | 1 | 111 522 | rozsz. | 0,05 |
| Q5–Q9, Q14 (obejście dla PoE pasywnego) | FQD13N10LTM (100 V, 10 A) | C37552 | DPAK | 6 | 5 670 | rozsz. | 0,44 |
| D1–D4 | BAT54S | C8592 | SOT-23 | 4 | 234 572 | rozsz. | 0,02 |
| D27–D35 | BAV199 (przeciek 5 nA) | C12740 | SOT-23 | 9 | 124 709 | rozsz. | 0,04 |
| D5–D8 (K1–K4), D38–D41 | 1N4148W | C81598 | SOD-123 | 8 | 2 962 913 | podst. | 0,01 |
| D13–D20 | SS310B (100 V, 3 A Schottky) | C14281 | SMB | 8 | 72 140 | rozsz. | 0,06 |
| D21 | SMAJ58A | C10762 | SMA | 1 | 6 801 | rozsz. | 0,08 |
| D22–D26, D48, D49 | BZT52C12 (Zener 12 V) | C43491 | SOD-123 | 7 | 168 015 | rozsz. | 0,02 |
| D36 | SMF3.3A (TVS 3,3 V) | C283866 | SOD-123FL | 1 | 193 100 | rozsz. | 0,05 |
| D37, D50 (blokada obejścia) | B5819W | C8598 | SOD-123 | 2 | 1 597 758 | podst. | 0,02 |
| D42 | BAS70-06 (podwójna) – kotwica masy INA do niższej z żył 1 i 4 (8i) | C8651 | SOT-23 | 1 | 2 312 | rozsz. | 0,08 |
| TH1 | NTC 10 kΩ 1% (NCP18XH103F03RB) | C13564 | 0603 | 1 | 417 049 | rozsz. | 0,04 |

### Rezystory obciążenia (przewlekane, lutowane ręcznie)

| Oznaczenie | Element | Kod LCSC | Szt. | W magazynie | Moc przy 57 V | Cena |
| --- | --- | --- | --- | --- | --- | --- |
| R46 | 750 Ω 5 W cementowy CR-L5W | C714751 | 1 | 448 | 4,3 W (może pracować stale) | 0,09 |
| R47 | 390 Ω 5 W cementowy CR-L5W | C714784 | 1 | 259 | 8,3 W = 1,7 × przez ≤ 1 s | 0,10 |
| R48 | 200 Ω 5 W cementowy CR-L5W | C334295 | 1 | 1 276 | 16,2 W = 3,2 × przez ≤ 1 s | 0,13 |
| R49–R51 | 100 Ω 10 W cementowy CR-M10W (stojący) | C5110275 | 3 | 1 814 | 32,5 W = 3,3 × przez ≤ 1 s | 0,40 |

Przeciążenie: typowa próba krótkotrwałego przeciążenia rezystorów cementowych to 2,5 × napięcie znamionowe (czyli 6,25 × moc) przez 5 s.
Nasze ≤ 3,3 × przez ≤ 1 s mieści się z zapasem, ale karta katalogowa tych serii nie jest w JLCPCB – potwierdzić na prototypie
(pomiar rezystancji przed i po 20 testach, temperatura termistorem). Energia jednego pełnego testu ok. 64 J rozkłada się na kilka rezystorów.

### Rezystory SMD

| Oznaczenie | Wartość | Kod LCSC | Obudowa | Szt. | Typ |
| --- | --- | --- | --- | --- | --- |
| R1–R16 | 1,1 MΩ 1% | C83722 | 1206 | 16 | rozsz. |
| R17–R20 | 27 kΩ 1% | C22967 | 0603 | 4 | podst. |
| R21–R24, R27–R29 (bramki), R80 | 1 kΩ 1% | C21190 | 0603 | 8 | podst. |
| R25, R26, R62, R52–R56, R109 (bramki Q5–Q9, Q14 – 8i) | 10 kΩ 1% | C25804 | 0603 | 9 | podst. |
| R27–R29 (ściągające), R36, R57–R61, R110 (bramki Q5–Q9, Q14 do masy – 8i), R84, R87, R100–R104 (wejścia U18), R107, R108 (bramki Q12, Q13) | 100 kΩ 1% | C25803 | 0603 | 19 | podst. |
| R30 (2 szt.) | 4,7 kΩ 1% | C17936 | 1206 | 2 | podst. |
| R_SH1–R_SH4 | 50 mΩ 1% 1 W | C601088 | 1206 | 4 | rozsz. |
| R97 | 1 MΩ 1% | C17927 | 1206 | 1 | podst. |
| R98 | 51 kΩ 1% | C23196 | 0603 | 1 | podst. |
| R31 | 24,9 kΩ 1% | C25962 | 0603 | 1 | rozsz. |
| R32 | 63,4 Ω 1% | C23223 | 0603 | 1 | rozsz. |
| R33 | 249 Ω 1% (CLSB, klasa 6) | C22919 | 0603 | 1 | rozsz. |
| R105 | 143 Ω 1% (z Q12 → klasa 8) | C22802 | 0603 | 1 | rozsz. |
| R106 | 86,6 Ω 1% (z Q13 → klasa 4) | C23122 | 0603 | 1 | rozsz. |
| R34 | 49,9 kΩ 1% | C23184 | 0603 | 1 | podst. |
| R35 | 1,3 kΩ 1% | C17384 | 0805 | 1 | rozsz. |
| R37–R40, R99 | 22 kΩ 1% | C25830 | 1206 | 5 | rozsz. |
| R41–R44 | 47 kΩ 1% | C25819 | 0603 | 4 | podst. |
| R63–R78 | 4,7 kΩ 0,1% 25 ppm | C351460 | 1206 | 16 | rozsz. |
| R79 | 10 kΩ 0,1% | C95204 | 0603 | 1 | rozsz. |
| R81 | 100 kΩ 0,1% (wzorzec) | C122538 | 0603 | 1 | rozsz. |
| R82, R83, R115, R116 (I²C po stronie INA, 8i) | 4,7 kΩ 1% | C23162 | 0603 | 4 | podst. |
| R85, R86 | 100 Ω 1% | C22775 | 0603 | 2 | podst. |
| R111–R114 | 75 Ω 1% (zakończenie środków T1 od strony WYJŚCIA) | C4275 | 0603 | 4 | podst. |

### Kondensatory

| Oznaczenie | Wartość | Kod LCSC | Obudowa | Szt. | Typ |
| --- | --- | --- | --- | --- | --- |
| C1–C4 | 10 nF 50 V X7R | C57112 | 0603 | 4 | podst. |
| C5, C24 (VC_OUT), C25 (wejście 5 V przed U16) | 1 µF 50 V X5R | C15849 | 0603 | 3 | podst. |
| C6, C10–C13, C18–C22, C23 (VC_IN), C26 (U18), C27, C28 (U4C, U4D) | 100 nF 50 V X7R | C14663 | 0603 | 14 | podst. |
| C7 | 100 nF 100 V X7R | C1945 | 1206 | 1 | rozsz. |
| C9 | 1 nF 50 V C0G 1% (wzorzec) | C309468 | 0603 | 1 | rozsz. |
| C29 | 1 nF 2 kV X7R (zakończenie T1 do ekranu) | C9196 | 1206 | 1 | podst. |
| C14–C17 | 10 µF 25 V X5R | C15850 | 0805 | 4 | podst. |

Przy schemacie dojdą jeszcze kondensatory odsprzęgające przy każdym układzie, którego lista nie wymienia (MCP6001, druga strona ISO7721) – ten sam C14663.

### Złącza

| Oznaczenie | Element | Kod LCSC | Szt. | W magazynie | Uwagi |
| --- | --- | --- | --- | --- | --- |
| J1, J3, J5 | RJ45 ekranowane, bez transformatorów i diod, kątowe, przewlekane; J5 = MONITOR (podsłuch), ekran J5 osobno od J1/J3 | C386756 (R-RJ45R08P-B000) | 3 | 43 585 | zwykłe gniazdo 8P8C |
| J2 | USB-C 16 pin, kątowe SMD (zamiast gniazda 2×20 w GPIO – przegląd 8f) | C165948 | 1 | 265 826 | CC1/CC2 przez 5,1 kΩ (C23186) do masy |
| U27 | CH340C – USB→UART po stronie Pi (DTR = włączenie strony pomiarowej przez U16) | C84681 | 1 | 57 226 | SOP-16, bez kwarcu |
| D51 | USBLC6-2SC6 – ochrona ESD linii USB | C2687116 | 1 | 107 400 | |

## Końcówka ID (na sztukę, seria 24 szt.)

| Element | Wartość | Kod LCSC | Szt. |
| --- | --- | --- | --- |
| Diody par i łączników (wszystkie anodą na żyłach 1, 3, 4, 7) | 1N4148WS (SOD-323) | C2128 (podst.) | 7 |
| Rezystory ID, wg cyfr numeru | 10 / 16 / 27 / 43 / 68 / 110 / 180 / 300 kΩ 1% 0603 | C25804, C4210, C22967, C23172, C23231, C25805, C22827, C23024 | 4 |
| Rezystory łączące pary (żyły 3→2, 4→6, 7→5, każdy w szereg z diodą) | 220 kΩ, 470 kΩ, 1 MΩ 1% 0603 | C22961, C23178, C22935 | 3 |

## Wersje montażu (przegląd 8j)

Jedna płytka, trzy listy elementów („nie montować” = pola na płytce zostają puste):

| Wersja | Nie montować | Montować dodatkowo |
| --- | --- | --- |
| 1 „PoE” | J3 z ochroną ESD, K9–K12, K13–K22, U28 z kwarcem i TLV62569, T2, T3, J5 | zworki zamiast K13–K18: 8 × 0603 0 Ω (C21189, dane T1 → J3), 4 × 1206 0 Ω (C17888, środki T1 → mostki); rezystory wersji P13/P14 |
| 2 „PoE + przelot” | K13–K22, U28 z kwarcem i TLV62569, T2, T3, J5 | te same zworki; J3 i K9–K12 (da się dolutować ręcznie do wersji 1) |
| 3 „+ podsłuch” | zworki 0 Ω (zwarłyby styki spoczynkowe K13–K18) | wszystko z listy |

Części: wersja 1 ok. 65 USD, 2 ok. 74 USD, 3 ok. 102 USD. Q10 montowany zawsze (blokada cewek K1–K4 i diod GAQY).

## Podsumowanie

- ok. 75 rodzajów elementów, ok. 270 sztuk na przystawkę. Wszystkie są w magazynie JLCPCB w ilości wystarczającej na kilka sztuk.
- Części jednej przystawki: ok. **102 USD z podsłuchem**, ok. **86 USD bez** (8i), z czego 37 USD to 18 przekaźników G6K (bez podsłuchu 14), 7 USD Pico.
- Elementów rozszerzonych ok. 50 rodzajów → przy montażu w JLCPCB jednorazowo ok. 150 USD opłat za załadowanie (niezależnie od liczby płytek w zamówieniu).
- Ręcznie: 6 rezystorów cementowych i ewentualnie Pico (montowany w listwach albo lutowany krawędziami).
- Mało w magazynie (kupić od razu z zapasem): BAS70-06 (2 312), GAQY210S (2 911; 11 na płytkę), CR-L5W 390 Ω (259) i 750 Ω (448), Pico (947), VRB0505S-5WR3 (920), RTL8367SC (1 366), 74HC4067 (1 665).

## Do sprawdzenia przy schemacie

- Poprawki z inspekcji (przegląd 8i): kondensator CT przy TPS22918 na ok. 1 ms narastania (VRB0505S nie znosi podłączania pod napięciem);
  odsprzęganie U29–U34 (ok. 8 × 100 nF, 4 × 10 µF); rezystory diod GAQY dla U35–U37; dławik i kondensatory TLV62569 i przetwornicy rdzenia U28,
  kwarc 25 MHz i rezystory konfiguracji U28 – według projektu wzorcowego Realteka.
- Komparator pomiaru pojemności (przegląd 8e): COS3201TR (C3035955, 21 716 szt., rail-to-rail, push-pull, ok. 200 ns) na wspólnym wyprowadzeniu U11,
  próg z LM4040 przez dzielnik (np. 11 kΩ C25950 + 100 kΩ C25803 – wartości do przeliczenia przy schemacie). Zapas: RS8901XF (C255492).

- TPS2373-4: VC_IN zasilane z VDD przez 22 kΩ i Zener 12 V (warunek z noty: VC_IN do RTN 0–15 V zalecane, 25 V maks.); APD do RTN; UVLO_SEL wolna.
- FQD13N10L przy 4,5 V na bramce: ok. 0,2 Ω, przy 1,14 A to 0,26 W przez 1 s – bez radiatora.
- Symbole i obudowy w KiCadzie: dla elementów bez biblioteki KiCad (G6K, VRB0505S, B0505S, TPS2373, RTL8367SC, cementowe) – rysunek z karty katalogowej albo z LCSC (EasyEDA).
