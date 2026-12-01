"""Normalisation used for deduplication.

LinkedIn publishes the same role under several job ids, often with small differences in the
title ("Junior Data Engineer (m/f/d)" vs "Junior Data Engineer") or the company name
("Northwind Analytics, Lda." vs "Northwind Analytics"). The dedupe key is a hash of the
normalised company and title, so those variants collide on purpose.

The rules are deliberately conservative: removing too much (e.g. a city name) would merge
two genuinely different postings, which is worse than sending one duplicate.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata

# Gender / inclusivity markers common in EU postings: (m/f/d), (h/m), (m/w/d), (f/m/x), m/f ...
_GENDER_TAG = re.compile(r"\(?\b[mfhwdx]\s*/\s*[mfhwdx](\s*/\s*[mfhwdx])?\b\)?", re.IGNORECASE)
_BRACKETS = re.compile(r"[\(\[\{][^\)\]\}]*[\)\]\}]")
_NON_ALNUM = re.compile(r"[^a-z0-9]+")
_ABBREVIATIONS = {"jr": "junior", "sr": "senior"}

# Legal-form suffixes removed from company names (PT, EN, ES, DE, FR).
_LEGAL_SUFFIXES = {
    "lda",
    "limitada",
    "sa",
    "s a",
    "unipessoal",
    "sgps",
    "inc",
    "ltd",
    "limited",
    "llc",
    "plc",
    "gmbh",
    "ag",
    "sl",
    "sarl",
    "sas",
    "bv",
    "nv",
    "corp",
    "corporation",
    "co",
}


def strip_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def normalize_title(title: str | None) -> str:
    if not title:
        return ""
    text = strip_accents(title).lower()
    text = _GENDER_TAG.sub(" ", text)
    text = _BRACKETS.sub(" ", text)
    words = _NON_ALNUM.sub(" ", text).split()
    return " ".join(_ABBREVIATIONS.get(w, w) for w in words)


def normalize_company(company: str | None) -> str:
    if not company:
        return ""
    text = strip_accents(company).lower()
    words = _NON_ALNUM.sub(" ", text).split()
    # Remove legal suffixes from the end only ("Co Data Lda" keeps the leading "co").
    while words and words[-1] in _LEGAL_SUFFIXES:
        words.pop()
    # "s a" (from "S.A.") is two tokens after punctuation removal.
    if len(words) >= 2 and words[-2:] == ["s", "a"]:
        words = words[:-2]
    return " ".join(words)


def dedupe_key(company: str | None, title: str | None) -> str | None:
    """sha256 of 'company|title' after normalisation, or None if either part is missing."""
    c, t = normalize_company(company), normalize_title(title)
    if not c or not t:
        return None
    return hashlib.sha256(f"{c}|{t}".encode()).hexdigest()
