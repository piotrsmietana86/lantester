#!/usr/bin/env python3
"""Zapis stanu baterii co 5 min (cron użytkownika) do ~/.local/state/lantester/battery.csv.
Kolumny pozwalają przypisać zużycie: ekran/RPi Connect/łącza/obciążenie."""
import fcntl
import os
import subprocess
import time

LOG = os.path.expanduser("~/.local/state/lantester/battery.csv")
HEAD = "czas,proc,napiecie_V,crate_proc_h,load1,temp_C,eth_link,wifi_ip,rpi_connect_ekran,aplikacja\n"


def reg(fd, r):
    os.write(fd, bytes([r]))
    b = os.read(fd, 2)
    return (b[0] << 8) | b[1]


def battery():
    fd = os.open("/dev/i2c-1", os.O_RDWR)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)        # aplikacja czyta ten sam układ; bez blokady rejestry się mieszały
        fcntl.ioctl(fd, 0x0703, 0x36)
        v = reg(fd, 0x02) * 78.125e-6
        soc = reg(fd, 0x04) / 256
        c = reg(fd, 0x16)
        c = (c - 0x10000 if c & 0x8000 else c) * 0.208
        if not 2.5 < v < 4.5:
            raise OSError("odczyt bez sensu")
        return soc, v, c
    finally:
        os.close(fd)


def read(path, default=""):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return default


def running(pattern):
    return subprocess.run(["pgrep", "-f", pattern], capture_output=True).returncode == 0


def main():
    try:
        soc, v, c = battery()
    except OSError:
        return
    temp = int(read("/sys/class/thermal/thermal_zone0/temp", "0")) / 1000
    load1 = read("/proc/loadavg", "0").split()[0]
    eth = read("/sys/class/net/eth0/carrier", "0") == "1"
    wifi = " inet " in subprocess.run(["ip", "-4", "-o", "addr", "show", "dev", "wlan0"],
                                      capture_output=True, text=True).stdout
    row = (f"{time.strftime('%Y-%m-%d %H:%M:%S')},{soc:.1f},{v:.3f},{c:+.1f},{load1},{temp:.1f},"
           f"{int(eth)},{int(wifi)},{int(running('wayvnc'))},{int(running('lan_gui.py'))}\n")
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    new = not os.path.exists(LOG)
    with open(LOG, "a") as f:
        if new:
            f.write(HEAD)
        f.write(row)
        f.flush()
        os.fsync(f.fileno())
    # przytnij do ok. 2 tygodni (12 wpisów/h)
    if os.path.getsize(LOG) > 400_000:
        with open(LOG) as f:
            lines = f.readlines()
        with open(LOG, "w") as f:
            f.writelines([HEAD] + lines[-4000:])


if __name__ == "__main__":
    main()
