# Funkcje i testy przystawki

Stan projektu po przeglądzie z 2026-12-18. Oznaczenia:

- **[S]**: sprzęt w projekcie wystarcza, potrzebny tylko program;
- **[P]**: sprzęt jest, ale działanie trzeba potwierdzić na prototypie;
- **[N]**: nie da się, z powodu podanego w uwagach.

Połączenie do większości testów: kabel ze ściany w WEJŚCIE, patchcord z WYJŚCIA do portu testera.

## A. Bezpieczeństwo i rozpoznanie gniazda (zawsze pierwsze, nic nie podaje na kabel)

| Test | Wynik | Stan |
| --- | --- | --- |
| Napięcie na kablu, grupa par A (1-2/3-6) i B (4-5/7-8), 0–85 V | „brak napięcia” / „48,2 V na parach 4-5/7-8” | S |
| Biegunowość (która grupa ma plus, MDI/MDI-X) | „plus na 4-5, minus na 7-8” | S |
| PoE pasywne 12/24/48 V (napięcie bez żadnych uzgodnień) | „PoE pasywne 24 V – nie podłączaj laptopa bez ostrożności” | S |
| Switch z PoE szuka odbiornika (impulsy 2,7–10 V) | „port PoE gotowy, czeka na odbiornik” | P (impulsy trwają kilkadziesiąt ms; przetwornik 860 pomiarów/s powinien je złapać) |
| Blokada mapy przy napięciu > 2 V | mapa się nie uruchamia, tester mówi dlaczego | S |

## B. PoE: tester jako odbiornik (switch zasila przystawkę)

Moce w tej tabeli to moc **w odbiorniku**, na końcu kabla. Switch daje więcej: 15,4 / 30 / 60 / 90 W na swoim porcie (af / at / bt Type 3 / bt Type 4), a różnica to
zapas norm na straty w 100 m kabla. Odbiornik, także tester, może wziąć najwyżej 12,95 / 25,5 / 51 / 71,3 W, niezależnie od długości kabla. Gdy weźmie więcej,
switch może odciąć port. Moc po stronie switcha tester pokazuje jako wyliczenie: moc w odbiorniku + I² × rezystancja pętli.

| Test | Wynik | Stan |
| --- | --- | --- |
| Wykrycie i załączenie przez switch | „switch wykrył odbiornik i załączył zasilanie” albo „nie załączył” | S |
| Standard i przydzielona moc (TPH/TPL/BT) | 802.3af 12,95 W / at 25,5 W / bt Type 3 51 W / bt Type 4 71 W | S |
| Wybór klasy 8 → 6 → 4 | „switch daje 25,5 W, klasy 8 nie przyjmuje” | S |
| Zasilanie 2 czy 4 pary | „4 pary (bt)” / „2 pary, tryb B” | S |
| Napięcie bez obciążenia i pod obciążeniem, spadek | „53,1 V → 50,8 V przy 46 W” | S |
| Pełny test obciążenia: 90% przydziału przez ok. 1 s, w 3 krokach | „switch utrzymał 46 W” albo „odciął przy 30 W” | P (nagrzewanie rezystorów) |
| Rezystancja pętli kabla z dwóch kroków obciążenia | „pętla 9,8 Ω” → zły styk, za cienki kabel, kabel CCA (aluminium) przy znanej długości z TDR | S |
| Nierówny prąd w żyłach pary (4 × INA237) | „żyła 2 niesie 30% mniej niż żyła 1 – zły styk” | S |
| Podtrzymanie zasilania przy małym poborze | stałe lekkie obciążenie 750 Ω, obserwacja przez dowolny czas | S |
| Każdy test PoE razem z linkiem 1 Gb/s, do 71 W (transformator T1 na płytce) | „pod obciążeniem 64 W link 1000, bez błędów, prędkość 930 Mb/s” – wykrywa porty, które przy obciążeniu gubią pakiety | P (link na 90 m przez dwa transformatory) |
| Zapotrzebowanie mocy przez LLDP (switche, które dają 25,5 W dopiero po LLDP, np. część Cisco) | sprzętowo możliwe: link działa w czasie testu PoE | S – decyzja Piotra 2026-12-18: tester prosi o moc w LLDP tylko w czasie testu PoE i tylko gdy trzeba, minimum ramek (przegląd, 8c) |
| PoE pasywne 12/24/48 V pod obciążeniem (obejście Q14) | „zasilacz 24 V utrzymał 18 W, spadek 1,1 V” – obciążenie rośnie do spadku 10% albo do 90% wpisanej mocy zasilacza; najwyżej ok. 5,6 W przy 12 V, 22 W przy 24 V, ok. 55 W przy 48 V (do 1,2 A na środek uzwojenia T1 – przegląd 8i) | S |
| Test zabezpieczenia portu: celowe przeciążenie do 130% przydziału, krokami po 150 ms (osobny test, po ostrzeżeniu; przegląd 8d) | „odciął przy 28,4 W po 62 ms, wrócił po 5 s” / „nie odciął do 33 W” | S (przy klasie 8 wynik może być niejednoznaczny) |

## C. Miernik w linii (kamera / AP na WYJŚCIU, przelot zwarty)

| Test | Wynik | Stan |
| --- | --- | --- |
| Pobór urządzenia: prąd, napięcie, moc | „kamera 6,3 W, 48,9 V” | S |
| Wykres poboru w czasie, szczyt i średnia, energia (Wh) | np. skok przy włączeniu podczerwieni w nocy | S (licznik energii w programie Pico) |
| Restarty urządzenia lub odcięcia przez switch | „3 przerwy zasilania w 2 h” (jak długi ping, ale dla zasilania) | S |
| Klasa, o którą prosi urządzenie, i liczba zdarzeń klasyfikacji ze switcha | „kamera prosi o klasę 4, switch dał 2 zdarzenia = 25,5 W” | P: prądy klasyfikacji to 1–44 mA przez kilkadziesiąt ms; INA237 przy najkrótszym czasie pomiaru powinien je zobaczyć |
| Zapas mocy: pobór względem przydziału | „kamera bierze 6,3 z 12,95 W” | S |
| Ruch sieciowy urządzenia (podsłuch, gniazdo MONITOR – przegląd 8g) | „kamera 192.168.x.x (Hikvision), 6,2 Mb/s do NVR, chmura: nie, 0 strat”; nagranie do pliku; ruch razem z wykresem poboru | P (od serii 1, na jednej z dwóch płytek prototypu). Wypięcie USB albo zamknięcie programu w czasie podsłuchu: kamera traci zasilanie na kilka ms i link na ok. 3 s – część kamer się zrestartuje (8i) |

## D. Kabel bez zasilania: mapa żył (z końcówką ID na drugim końcu)

| Test | Wynik | Stan |
| --- | --- | --- |
| Przerwa żyły | „przerwa żyły 3” | S |
| Zwarcie żył | „zwarcie 4–5” | S |
| Odwrócona para | „para 1-2 odwrócona” | S |
| Zamienione żyły między parami | „3↔6” | S |
| Zamienione całe pary, skrzyżowanie T568A/B | „kabel skrzyżowany (A z jednej strony, B z drugiej)” – dzięki rezystorom łączącym pary w końcówce | S |
| Ciągłość ekranu (kabel i końcówka ekranowane) | „ekran ciągły” / „brak ekranu” | S |
| Rozbita para (split pair): macierz pojemności 28 kombinacji żył – żyły skręcone razem mają ok. 2 × większą pojemność; partnerka żyły ≠ żyła z pary według T568 = rozbita | „para 3-6 rozbita (3 skręcona z 4, 6 z 5)”; dodatkowo wskazówka z linku: mapa dobra, a 1 Gb/s nie wstaje lub dużo błędów | P: sprzęt ten sam co do długości; działa z końcówką ID na końcu (diody w zaporze, jak u Fluke – przegląd 8e) i przy wolnym końcu, od kilku metrów kabla; przy urządzeniu na końcu niemożliwe; próba na źle zarobionym kablu 10 m |

## E. Końcówki ID i mapa gniazd

| Test | Wynik | Stan |
| --- | --- | --- |
| Numer końcówki 0–511 z sumą kontrolną | „gniazdo nr 17” | S |
| Brudny styk / zły odczyt | „powtórz pomiar” | S |
| Mapa gniazd: port w szafie → numer końcówki, nazwy pomieszczeń, zapis do gniazd i raportu PDF | lista 24 portów | S (program na Pi) |
| Wiele końcówek naraz w różnych pokojach | tester sprawdza port po porcie, końcówki zostają na miejscu | S |

## F. Kabel bez zasilania: co jest na drugim końcu (bez końcówki)

| Test | Wynik | Stan |
| --- | --- | --- |
| Nic (kabel otwarty) | długość z pojemności pary (ok. ±5–10%; z pojemności także z końcówką ID – przegląd 8e) i z TDR Pi (±0,5 m) | P (kalibracja kablem 8,1 m) |
| Switch, komputer, drukarka (transformatory zwierają każdą parę dla prądu stałego) | „na końcu jest urządzenie sieciowe” | S |
| Niezasilony odbiornik PoE (kamera, AP): mostki i ok. 25 kΩ między grupami par | „na końcu jest urządzenie PoE” | S |
| Zwarcie lub przerwa w kablu prowadzącym do urządzenia | z mapy i TDR | S |

## G. Testy sieciowe przez przystawkę (to, co tester robi dziś)

Przelot zwarty, patchcord do portu testera: wszystkie testy LAN (12 kafelków, prędkość, długi ping, nagrywanie, mruganie portem) działają bez przepinania.
TDR z Pi mierzy razem z patchcordem i płytką – program odejmuje stałą długość.

**Jedno wpięcie, pełny raport gniazda:** napięcie → (końcówka? mapa i numer) albo (PoE? standard, moc, obciążenie) → przelot → test LAN → zapis gniazda.

## H. Własne testy przystawki

| Test | Stan |
| --- | --- |
| Kalibracja przed każdym pomiarem (wzorzec 100 kΩ 0,1% i 1 nF) | S |
| Sprawdzenie przekaźników (napięcie i rezystancja na żyłach w różnych stanach) | S |
| Temperatura rezystorów obciążenia, blokada powyżej 70°C | S |
| Wykrycie wpiętej przystawki (PRESENT) i odsłonięcie kafelków | S |
| Test patchcordu: patchcord w WEJŚCIE, na drugim końcu łącznik (beczka) z końcówką ID | S |

## Czego przystawka nie zrobi (rzeczy dla testerów certyfikujących, np. Fluke DSX)

Przesłuchy (NEXT), tłumienie i odbicia w paśmie do 250/500 MHz, certyfikacja kategorii kabla, 10 Gb/s. Szczegóły:
`POROWNANIE.md` w głównym katalogu repo.

## Wersje montażu (przegląd 8j)

Jedna płytka, trzy wersje różniące się wlutowanymi elementami:

- **wersja 1 „PoE”** (ok. 65 USD części): napięcie na żyłach, test portu PoE z obciążeniem do 71 W (bez linku – switch, który daje więcej mocy
  dopiero po LLDP, pokaże mniej), mapa żył, numer gniazda, długość, rozbita para, ekran. Testy LAN po przełożeniu kabla do testera.
- **wersja 2 „PoE + przelot”** (ok. 74 USD): wszystko z wersji 1, a do tego gniazdo WYJŚCIE, pobór kamery w linii, testy LAN bez przepinania,
  test PoE z linkiem 1 Gb/s i z prośbą o moc przez LLDP. Da się dolutować ręcznie do wersji 1.
- **wersja 3 „+ podsłuch”** (ok. 102 USD): wszystko z wersji 2, a do tego ruch kamery na gnieździe MONITOR.
