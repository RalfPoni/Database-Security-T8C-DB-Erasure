"""Synthetic data subjects (Faker). No real personal data is used."""
from __future__ import annotations

import random
import string

from faker import Faker

LOCALES = ["en_US", "en_GB", "de_DE", "it_IT", "fr_FR"]


class SubjectFactory:
    def __init__(self, seed: int):
        self.fake = Faker(LOCALES)
        self.fake.seed_instance(seed)
        self.rng = random.Random(seed)
        self._emails: set[str] = set()
        self._phones: set[str] = set()
        self._ibans: set[str] = set()

    def _token(self, n=4):
        return "".join(self.rng.choice(string.ascii_lowercase + string.digits) for _ in range(n))

    def person(self) -> dict:
        f = self.fake
        loc = self.rng.choice(LOCALES)
        lf = f[loc]
        first, last = lf.first_name(), lf.last_name()
        while True:
            local = f"{first}.{last}.{self._token()}".lower()
            local = "".join(c for c in local if c.isascii() and (c.isalnum() or c == "."))
            email = f"{local}@{lf.free_email_domain()}"
            if email not in self._emails:
                self._emails.add(email)
                break
        while True:
            phone = lf.phone_number()
            if len("".join(ch for ch in phone if ch.isdigit())) >= 8 and phone not in self._phones:
                self._phones.add(phone)
                break
        while True:
            iban = f.iban()
            if iban not in self._ibans:
                self._ibans.add(iban)
                break
        return {
            "full_name": f"{first} {last}",
            "first_name": first,
            "email": email,
            "phone": phone,
            "birth_date": f.date_of_birth(minimum_age=18, maximum_age=85).isoformat(),
            "iban": iban,
            "street": lf.street_address().replace("\n", " "),
            "city": lf.city(),
            "postcode": lf.postcode(),
            "country": loc.split("_")[1],
        }

    def ticket(self, p: dict) -> dict:
        subj = self.rng.choice(["Order not delivered", "Wrong item", "Refund request", "Change address", "Invoice copy"])
        msg = (f"Hello, {self.fake.sentence(nb_words=10)} You can reach me at {p['email']} "
               f"or call {p['phone']}. Kind regards, {p['first_name']}")
        return {"subject": subj, "message": msg}

    def review(self, p: dict) -> dict:
        return {"rating": self.rng.randint(1, 5), "body": f"{self.fake.sentence(nb_words=12)} -- {p['full_name']}"}

    def items(self) -> list[dict]:
        return [{"product_id": self.rng.randint(1, 200), "qty": self.rng.randint(1, 3)} for _ in range(self.rng.randint(1, 3))]


def identifiers(p: dict) -> dict:
    return {"email": p["email"], "phone": p["phone"], "iban": p["iban"]}
