# Program klawiatury PocketTerm35 (RP2040, CircuitPython)

Pochodzenie: `code.py`, `pt35-kbd` i `LICENSE` z projektu therezor/PocketTerm35-OS
(https://github.com/therezor/PocketTerm35-OS, katalog `firmware/` i `scripts/`, commit 29c239ef0b62),
licencja MIT (plik `LICENSE`). W `pt35-kbd` zmienione tylko ścieżki: przeróbka leży obok skryptu,
oryginał w `~/klawiatura-oryginal/code.py` na testerze.

Co zmienia przeróbka względem fabrycznego programu Waveshare:
- przyciski nad klawiaturą wysyłają własne kody: L = F13, R = F14, X = F15, Y = F16, B = F17, A = F18,
  Select = F21, Start = F22 (fabrycznie litery l r x y b a oraz Print Screen i Pause – nie do odróżnienia od klawiatury);
  Fn+Select = Print Screen, Fn+Start = Pause;
- jasność przez port `/dev/ttyACM0`: `B<5-100>` lub `B?` + nowa linia, odpowiedź `PT35 B=<procent>`;
  Fn+minus / Fn+równa się działają dalej (najciemniej 5%);
- Fn+klawisze głośności wysyłają zwykłe kody głośności;
- program nic nie wypisuje sam z siebie (fabryczny wypisywał np. `bl_pwm:`).

Wgranie (na testerze, nie przez sieć – port jest lokalny):

    python3 ~/lantester/system/klawiatura/pt35-kbd flash      # przeróbka
    python3 ~/lantester/system/klawiatura/pt35-kbd restore    # oryginał z ~/klawiatura-oryginal
    python3 ~/lantester/system/klawiatura/pt35-kbd dump code.py > /tmp/code.py

Kopia fabrycznego programu (odczytana z klawiatury testera 2026-12-19) jest w prywatnym repo raportów,
`klawiatura/oryginal-2026-12-19/` – program producenta bez licencji, więc nie w tym publicznym repo.

Uwaga: port klawiatury otwierać zawsze w trybie surowym, bez echa. Zwykłe ustawienia odsyłają każdy znak z powrotem,
fabryczny program ich nie czyta i zapchany bufor blokuje potem przerwanie programu (2026-12-19).
Nigdy nie ustawiać 1200 bodów – to przełącza RP2040 w tryb wgrywania.
