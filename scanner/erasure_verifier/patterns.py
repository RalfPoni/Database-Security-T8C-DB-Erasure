"""Searches buffers for subject identifiers (Aho-Corasick).

Each identifier (email, phone, IBAN) is searched as:
  plain   case-insensitive text
  url     percent-encoded, e.g. '@' -> '%40'
  base64  base64 at all three byte alignments
"""
import base64
import math
from dataclasses import dataclass
from urllib.parse import quote

import ahocorasick

IDENTS = ("email", "phone", "iban")


@dataclass(frozen=True)
class Tag:
    subject: int
    ident: str
    variant: str


def b64_fragments(value: bytes):
    """The part of the base64 text that is the same wherever the value starts."""
    out = []
    for k in range(3):
        enc = base64.b64encode(b"\x00" * k + value).decode().rstrip("=")
        frag = enc[math.ceil(8 * k / 6):(8 * (k + len(value))) // 6]
        if len(frag) >= 12:
            out.append(frag)
    return out


class Matcher:
    def __init__(self, subjects):
        ci, cs = {}, {}   # case-insensitive and case-sensitive patterns
        for idx, s in enumerate(subjects):
            for name in IDENTS:
                v = s["identifiers"].get(name)
                if not v:
                    continue
                ci.setdefault(v.lower(), set()).add(Tag(idx, name, "plain"))
                u = quote(v, safe="").lower()
                if u != v.lower():
                    ci.setdefault(u, set()).add(Tag(idx, name, "url"))
                for frag in b64_fragments(v.encode()):
                    cs.setdefault(frag, set()).add(Tag(idx, name, "base64"))
        self.ci = self._build(ci)
        self.cs = self._build(cs)

    @staticmethod
    def _build(patterns):
        if not patterns:
            return None
        a = ahocorasick.Automaton()
        for k, tags in patterns.items():
            a.add_word(k, tuple(tags))
        a.make_automaton()
        return a

    def scan(self, data: bytes):
        """Occurrences per tag in a byte buffer."""
        counts = {}
        if not data:
            return counts
        text = data.decode("latin-1")
        for automaton, haystack in ((self.ci, text.lower()), (self.cs, text)):
            if automaton is None:
                continue
            for _, tags in automaton.iter(haystack):
                for t in tags:
                    counts[t] = counts.get(t, 0) + 1
        return counts
