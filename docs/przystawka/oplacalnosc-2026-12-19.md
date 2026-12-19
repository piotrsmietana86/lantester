# Czy budować przystawkę? Koszty, rynek, gotowe urządzenia (2026-12-18/19)

**Stan: decyzja Piotra otwarta.** Piotr uznał, że hobbystycznie (potrzebna jedna sztuka) wydatek ok. 10 tys. zł nie ma sensu.
Rada Claude'a: nie zamawiać płytek, kupić gotowy sprzęt, projekt zostawić w dokumentach. Nic nie zostało zamówione.

## Koszt dojścia do 2 sprawnych pełnych płytek
Trzy rzuty po 2 szt. wersji 3, sama produkcja w JLCPCB, szacunek górny:
- jeden rzut ok. 630 USD, z VAT i odprawą ok. 780 USD (ok. 3100 zł);
- trzy rzuty i 24 końcówki ID: do ok. **10 tys. zł**, realnie może 7–8 tys. zł. Ewentualny czwarty rzut: + ok. 3 tys. zł;
- bez obudów, kabli, przyrządów i pracy.

## Sprzedaż
Ocena Claude'a, bez badania rynku: słabe szanse. Nisza, po jednej stronie tanie chińskie testery, po drugiej znane marki.
Dochodzą CE/EMC (zgrubnie 10–20 tys. zł), BDO, gwarancja i wsparcie; zwrot kosztów zgrubnie po 30–50 szt.
Przed jakimkolwiek wydatkiem sprawdzić popyt u instalatorów.

## Gotowe urządzenia
Dane ze stron sklepów i producentów (wyniki wyszukiwarki), ceny z USA bez VAT; nic nie sprawdzone w praktyce.

| Funkcja | Urządzenie | Cena | Do sprawdzenia |
| --- | --- | --- | --- |
| Obciążenie portu do 90 W, klasa | Trend Networks PoE Pro | ok. 710–990 USD | mapa, długość i numery końcówek |
| jw. | Softing CableMaster PoE | nieznana | cena; może być tańszy od PoE Pro |
| jw. | Fluke LinkIQ | ok. 3100–4400 USD | – |
| Pobór w linii | TRENDnet TC-NTP1 | ok. 65–75 USD | opinie, że w linii nie przepuszcza danych |
| Podsłuch, przepuszcza PoE, zasilanie z USB | Dualcomm ETAP-2003 | ok. 210 USD | czy jedno gniazdo podglądu daje oba kierunki |
| Podsłuch przez USB 3.0, przepuszcza PoE | Profitap ProfiShark 1G+ | nieznana | dostępność; sterownik na Raspberry Pi |
| Pobór i ruch w jednym | Lineeye LE-8500X, Fluke NetTool Series II (starszy) | nieznana | dostępność, obsługa 802.3bt |

- Najtańszy znaleziony zestaw o zbliżonych funkcjach: PoE Pro + TC-NTP1 + ETAP-2003 ok. 1270 USD, do tego nagrywanie w testerze.
- Test PoE pod obciążeniem **nie jest** unikalny dla naszego projektu (wcześniejsze stwierdzenie Claude'a było błędne).
- Zostaje po naszej stronie: jedno wpięcie, pobór i ruch na jednym wykresie, wyniki od razu w gnieździe i raporcie PDF.

## Gdyby wrócić do projektu
- Zacząć od wersji 1 (przegląd 8j): najprostsza i najtańsza.
- Przystawka może działać z komputerem i telefonem z Androidem (USB-C, CH340), bez testów sieci i podsłuchu.
  Do sprawdzenia: zasilanie z telefonu.
- Propozycja techniczna: cała logika testów w programie Pico, jeden protokół przez USB; tester, komputer i telefon tylko pokazują wyniki.
  Wyjątek: LLDP i testy sieci wymagają portu sieciowego testera.
