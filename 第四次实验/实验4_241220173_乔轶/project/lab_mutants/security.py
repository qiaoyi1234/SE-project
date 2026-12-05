"""M1-M3: seeded weaknesses; scan only, never run shell_search in any test."""

import hashlib
import random
import subprocess


def weak_password(password: str) -> str:
    return hashlib.md5(password.encode()).hexdigest()


def reservation_token() -> str:
    return str(random.randint(100000, 999999))


def shell_search(keyword: str) -> bytes:
    return subprocess.check_output("echo " + keyword, shell=True)
