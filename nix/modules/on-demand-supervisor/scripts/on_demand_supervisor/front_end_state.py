import subprocess


class FrontEndAsleep(Exception):
    pass


def front_end_asleep(unit):
    if not unit:
        return False
    return subprocess.run(["systemctl", "is-active", "--quiet", unit]).returncode != 0
