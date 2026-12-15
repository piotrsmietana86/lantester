"""Sejf: dane pomiarowe zaszyfrowane PIN-em (gocryptfs, bez roota).

Zaszyfrowane pliki: ~/.local/share/lantester/sejf.enc, po podaniu PIN-u widoczne w …/sejf. Dotychczasowe
foldery (~/raporty, ~/nagrania, gniazda, kopia repozytorium raportów, klucz do niego, klient, własne cele)
to wtedy dowiązania do sejfu. Bez PIN-u prowadzą donikąd: zapis się nie uda, zamiast trafić na kartę jawnie.

PIN nie jest nigdzie zapisany – zapomnianego nie da się odzyskać.
  python3 sejf.py                stan: brak / zamknięty / otwarty (kod 2 / 1 / 0)
"""
import filecmp
import os
import shutil
import subprocess
import sys

HOME = os.path.expanduser("~")
DATA = os.path.join(HOME, ".local/share/lantester")
CIPHER, MOUNT = os.path.join(DATA, "sejf.enc"), os.path.join(DATA, "sejf")
CONF = os.path.join(HOME, ".config/lantester")
DIRS = {os.path.join(HOME, "raporty"): "raporty", os.path.join(HOME, "nagrania"): "nagrania",
        os.path.join(DATA, "gniazda"): "gniazda", os.path.join(HOME, "lantester-raporty"): "lantester-raporty",
        os.path.join(DATA, "spis"): "spis"}
# pliki w podfolderach: bez PIN-u podfolderu nie ma, więc nic nie powstanie obok sejfu
FILES = {os.path.join(CONF, "raport.json"): "ustawienia/raport.json", os.path.join(CONF, "cele.json"): "ustawienia/cele.json",
         os.path.join(HOME, ".ssh/lantester_raporty"): "klucze/lantester_raporty"}
LAZY = {"lantester-raporty", "klucze/lantester_raporty"}      # gdy ich nie ma, nie tworzyć pustych
SCRYPT = "18"              # 256 MB i ok. 2 s na jedną próbę PIN-u na Raspberry Pi 4
MIN_LEN = 4
GUESSES = 100              # tyle prób na sekundę zakładamy u kogoś z mocnym komputerem


class Error(Exception):
    """Błąd z komunikatem dla użytkownika."""


class WrongPin(Error):
    pass


def configured():
    return os.path.exists(os.path.join(CIPHER, "gocryptfs.conf"))


def is_open():
    return os.path.ismount(MOUNT)


def locked():
    return configured() and not is_open()


def strength(pin):
    """Ile potrwa zgadnięcie PIN-u na komputerze, gdy ktoś wyjmie kartę: (sekundy, tekst)."""
    if not pin:
        return 0, ""
    n = sum(size for size, has in ((10, str.isdigit), (26, str.islower), (26, str.isupper),
                                   (30, lambda c: not c.isalnum())) if any(has(c) for c in pin))
    steps = {(ord(b) - ord(a)) for a, b in zip(pin, pin[1:])}
    if len(set(pin)) <= 2 or len(steps) == 1 and steps <= {-1, 0, 1}:        # 1111, 1212, 1234
        return 1, "od razu"
    s = n ** len(pin) / 2 / GUESSES
    for limit, text in ((60, "niecała minuta"), (3600, "minuty"), (86400, "godziny"), (30 * 86400, "dni"),
                        (365 * 86400, "miesiące"), (100 * 365 * 86400, "lata")):
        if s < limit:
            return s, text
    return s, "ponad 100 lat"


def _run(args, text="", timeout=60):
    try:
        return subprocess.run(args, input=text, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        raise Error("Brak programu gocryptfs – uruchom install.sh") from None
    except subprocess.TimeoutExpired:
        raise Error("Sejf nie odpowiada – spróbuj ponownie") from None


def _check_pin(pin):
    if len(pin) < MIN_LEN:
        raise Error(f"PIN musi mieć co najmniej {MIN_LEN} znaki")
    if any(ord(c) < 32 for c in pin):
        raise Error("PIN zawiera niedozwolony znak")


def create(pin):
    """Nowy sejf z podanym PIN-em; dotychczasowe dane przenosi do środka."""
    _check_pin(pin)
    if configured():
        raise Error("Sejf już istnieje")
    new = CIPHER + ".nowy"
    shutil.rmtree(new, ignore_errors=True)                # pozostałość po przerwanej próbie
    os.makedirs(new, mode=0o700)
    r = _run(["gocryptfs", "-q", "-init", "-xchacha", "-scryptn", SCRYPT, new], pin + "\n")
    if r.returncode:
        raise Error("Nie udało się utworzyć sejfu\n" + r.stderr.strip()[-100:])
    os.sync()
    if os.path.isdir(CIPHER) and not os.listdir(CIPHER):
        os.rmdir(CIPHER)
    os.rename(new, CIPHER)
    unlock(pin)


def unlock(pin):
    if not is_open():
        os.makedirs(MOUNT, mode=0o700, exist_ok=True)
        r = _run(["gocryptfs", "-q", CIPHER, MOUNT], pin + "\n")
        if r.returncode == 12:
            raise WrongPin("Zły PIN")
        if r.returncode or not is_open():
            raise Error("Nie udało się otworzyć sejfu\n" + r.stderr.strip()[-100:])
    adopt()


def lock():
    if is_open():
        r = _run(["fusermount3", "-u", MOUNT])
        if r.returncode:
            raise Error("Sejf jest jeszcze używany")


def change(old, new):
    _check_pin(new)
    r = _run(["gocryptfs", "-q", "-passwd", "-scryptn", SCRYPT, CIPHER], f"{old}\n{new}\n")
    if r.returncode == 12:
        raise WrongPin("Zły dotychczasowy PIN")
    if r.returncode:
        raise Error("Nie udało się zmienić PIN-u\n" + r.stderr.strip()[-100:])
    os.sync()


# ---------------------------------------------------------------- przenoszenie danych
def _same(a, b):
    if not os.path.isdir(a):
        return os.path.islink(a) or filecmp.cmp(a, b, shallow=False)
    return all(os.path.lexists(os.path.join(b, n)) and _same(os.path.join(a, n), os.path.join(b, n)) for n in os.listdir(a))


def _remove(p):
    if os.path.isdir(p) and not os.path.islink(p):
        shutil.rmtree(p)
    elif os.path.lexists(p):
        os.remove(p)


def adopt():
    """Przenosi do sejfu wszystko, co jeszcze leży jawnie. Przerwane (np. brak prądu) dokończy następne otwarcie:
    oryginał znika dopiero, gdy kopia w sejfie jest zapisana i porównana."""
    for src, name in {**DIRS, **FILES}.items():
        dst, old = os.path.join(MOUNT, name), src + ".do-usuniecia"
        os.makedirs(os.path.dirname(dst), mode=0o700, exist_ok=True)
        if os.path.lexists(src) and not os.path.islink(src):
            if os.path.isdir(src):
                shutil.copytree(src, dst, symlinks=True, dirs_exist_ok=True)
            else:
                shutil.copy2(src, dst)
            os.sync()
            if not _same(src, dst):
                raise Error(f"Kopia w sejfie różni się od oryginału: {name}")
            _remove(old)
            os.rename(src, old)
        if not os.path.lexists(src) and (name not in LAZY or os.path.lexists(dst)):
            if name in DIRS.values():
                os.makedirs(dst, mode=0o700, exist_ok=True)
            os.makedirs(os.path.dirname(src), exist_ok=True)
            os.symlink(dst, src)
        if os.path.islink(src):
            _remove(old)
    os.sync()


if __name__ == "__main__":
    state = 2 if not configured() else 0 if is_open() else 1
    print(("otwarty", "zamknięty", "brak (dane nie są zaszyfrowane)")[state])
    sys.exit(state)
