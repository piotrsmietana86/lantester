# Do sprawdzenia przy sprzęcie

Rzeczy, których nie da się zrobić zdalnie. Dopisywać na bieżąco, zrobione skreślać z datą.

## Szybkie (kilka minut)
- [ ] **Ustawić PIN**: ekran główny → B. Najlepiej 8 znaków lub więcej, litery i cyfry; zapisać w domu w bezpiecznym miejscu (nie da się go odzyskać).
  Potem dać znać: Claude wymieni klucz do repozytorium raportów (stary leżał na karcie jawnie) i wyczyści wolne miejsce na karcie.
- [ ] **Po ustawieniu PIN-u**: wyłączyć i włączyć tester, podać PIN, sprawdzić, czy są zapisane gniazda.
- [ ] **Pendrive**: nagranie (N → L → K) i raport PDF (G → P → K) na prawdziwy pendrive.
- [ ] **Wysyłka raportu PDF** na GitHub (G → W) – dotąd tylko próba na laptopie.
- [ ] **Dotyk na zgaszonym ekranie**: tester na baterii, 3 min bez dotykania, potem palec – ekran ma się zapalić.
- [ ] **Sąsiedzi**: LAN → kafelek Sąsiedzi → dotknąć urządzenia (ping), D = dodaj do wybranych. Dodać rejestrator i drukarkę, powtórzyć test (R).
  Sprawdzić też palcem: przewijanie listy nie może włączać pingu. Rejestrator także z portem: W → `adres:554`.
- [ ] **Gest „wstecz”**: przesunąć palcem w lewo lub w prawo w szczegółach, na liście i na kafelkach; przewijanie w pionie ma dalej działać.
- [ ] **Wi-Fi z wyborem sieci**: skan, połączenie z hasłem, test; po wyjściu Wi-Fi ma się wyłączyć.

## Dłuższe
- [ ] **Aktualizacje systemu** (ok. 50, w tym ok. 15 bezpieczeństwa): z ładowarką i przy ekranie, potem restart i pełny test.
- [ ] **Włączanie po zamknięciu systemu** (nowe ustawienia EEPROM): `sudo poweroff`, zielona dioda gaśnie, 2× przycisk, włączyć ponownie.
  Przy okazji: co robi ekran, czy moduł zasilania sam się wyłączy, ile baterii ubywa przez kilka godzin.
- [ ] **Prędkość 1 Gb/s**: laptop z iperf3 na kablu, klawisz T.
- [ ] **TDR (długość kabla)**: kabel 10 m wpięty w tester, drugi koniec wolny; potem koniec w switchu. Kod jeszcze nie napisany.
- [ ] **Wi-Fi**: porównanie Twojej sieci głównej i sieci smart home.

## Lutowanie (odcięcie zasilania)
- [ ] Zmierzyć napięcie na stykach przycisku (gdzie plus), zrobić zdjęcie, sprawdzić 2× klik z ładowarką.

## Przy okazji u kogoś
- [ ] Sieć z **IPv6** – test i zapis gniazda.
- [ ] Switch **Cisco / Extreme** – czy pokazuje nazwę i port.
