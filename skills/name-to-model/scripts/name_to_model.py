#!/usr/bin/env python3
"""Inspect, derive and apply vehicle models for CSV/JSON product listings.

Commands:
    inspect <file>                 Show format, field mapping and row statistics.
    derive  <file> [--out FILE]    Produce a draft model mapping (agent must review it).
    apply   <file> <mapping.json>  Fill only empty model fields, in place.

The apply command is conservative:
  * CSV: replaces only the model field's character span, preserving BOM, CRLF,
    delimiter, quoting and every other byte.
  * JSON: preserves key order and all other values; re-serializes with the
    original indentation style.
  * Every write is verified field by field. Any change outside the model field
    aborts the write and leaves the original file untouched.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import re
import shutil
from pathlib import Path

# ---------------------------------------------------------------------------
# Text / format handling
# ---------------------------------------------------------------------------

NAME_CANDIDATES = [
    "产品名称", "产品名", "商品名称", "标题", "名称",
    "product_name", "product_title", "title", "name",
]
MODEL_CANDIDATES = [
    "型号", "型号(Model)", "型号（Model）", "model", "model_name", "vehicle_model",
]


def read_text(path: str | Path) -> dict:
    raw = Path(path).read_bytes()
    had_bom = raw.startswith(b"\xef\xbb\xbf")
    encoding = "utf-8"
    text = None
    if had_bom:
        try:
            text = raw.decode("utf-8-sig")
            encoding = "utf-8-sig"
        except UnicodeDecodeError:
            pass
    if text is None:
        for enc in ("utf-8", "gb18030"):
            try:
                text = raw.decode(enc)
                encoding = enc
                break
            except UnicodeDecodeError:
                continue
    if text is None:
        raise SystemExit("无法识别文件编码（尝试了 utf-8-sig / utf-8 / gb18030）")
    return {"text": text, "encoding": encoding, "had_bom": had_bom, "raw": raw}


def detect_format(text: str) -> str:
    stripped = text.lstrip("\ufeff \t\r\n")
    return "json" if stripped[:1] in "[{" else "csv"


def sniff_delimiter(text: str) -> str:
    sample = text[:8192]
    try:
        return csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
    except csv.Error:
        # Fall back to the delimiter with the most occurrences in the header.
        header = sample.splitlines()[0] if sample.splitlines() else ""
        counts = {d: header.count(d) for d in [",", ";", "\t", "|"]}
        return max(counts, key=counts.get)


def parse_csv_spans(text: str, delimiter: str = ",") -> list[dict]:
    """Return rows with field character spans.

    Quoted newlines are handled: newlines inside quotes do not end a row.
    """
    rows: list[dict] = []
    field_start = 0
    fields: list[tuple[int, int]] = []
    i = 0
    n = len(text)
    in_quotes = False
    row_start = 0
    while i < n:
        ch = text[i]
        if in_quotes:
            if ch == '"':
                if i + 1 < n and text[i + 1] == '"':
                    i += 2
                    continue
                in_quotes = False
            i += 1
            continue
        if ch == '"':
            in_quotes = True
            i += 1
            continue
        if ch == delimiter:
            fields.append((field_start, i))
            field_start = i + 1
            i += 1
            continue
        if ch in "\r\n":
            fields.append((field_start, i))
            rows.append({"start": row_start, "end": i, "fields": fields})
            if ch == "\r" and i + 1 < n and text[i + 1] == "\n":
                i += 1
            i += 1
            row_start = i
            field_start = i
            fields = []
            continue
        i += 1
    if field_start < n or fields:
        fields.append((field_start, n))
        rows.append({"start": row_start, "end": n, "fields": fields})
    return rows


def csv_rows(text: str, delimiter: str) -> list[list[str]]:
    return list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter))


# ---------------------------------------------------------------------------
# Field detection
# ---------------------------------------------------------------------------


def _norm_key(s: str) -> str:
    return re.sub(r"[\s_\-（）()]+", "", s).lower()


def find_field(keys: list[str], candidates: list[str]) -> list[str]:
    norm = {_norm_key(k): k for k in keys}
    found = []
    for c in candidates:
        k = norm.get(_norm_key(c))
        if k is not None and k not in found:
            found.append(k)
    return found


def detect_fields_csv(header: list[str]) -> dict:
    names = find_field(header, NAME_CANDIDATES)
    models = find_field(header, MODEL_CANDIDATES)
    return _field_map(names, models, header)


def detect_fields_json(records: list[dict]) -> dict:
    keys: list[str] = []
    for r in records[:20]:
        for k in r.keys():
            if k not in keys:
                keys.append(k)
    names = find_field(keys, NAME_CANDIDATES)
    models = find_field(keys, MODEL_CANDIDATES)
    return _field_map(names, models, keys)


def _field_map(names: list[str], models: list[str], keys: list[str]) -> dict:
    out = {
        "name_key": names[0] if names else None,
        "model_key": models[0] if models else None,
        "name_candidates": names,
        "model_candidates": models,
        "keys": keys,
        "confidence": "high" if names and models else "needs_confirmation",
    }
    if len(names) > 1:
        out["confidence"] = "needs_confirmation"
        out["reason"] = f"多个产品名称候选: {names}"
    if len(models) > 1:
        out["confidence"] = "needs_confirmation"
        out["reason"] = f"多个型号候选: {models}"
    if not names:
        out["reason"] = "找不到产品名称字段"
    if not models:
        out["reason"] = "找不到型号字段"
    return out


# ---------------------------------------------------------------------------
# Normalisation
# ---------------------------------------------------------------------------

DASH_RE = re.compile(r"[\u2010\u2011\u2012\u2013\u2014\u2015\u2212]")
QUOTE_RE = re.compile(r"[\u2018\u2019\u201c\u201d]")


def normalize_text(s: str) -> str:
    s = DASH_RE.sub("-", s)
    s = QUOTE_RE.sub("'", s)
    s = s.replace("\u00a0", " ")
    return re.sub(r"\s+", " ", s).strip()


BRAND_ALIASES: list[tuple[str, str]] = [
    ("Toyota", "Toyota"), ("Toy-OTA", "Toyota"), ("Toyo-ta", "Toyota"), ("Toy-ota", "Toyota"),
    ("Honda", "Honda"), ("Ho-nda", "Honda"), ("Hon-da", "Honda"),
    ("Hyundai", "Hyundai"), ("Hyu-ndai", "Hyundai"),
    ("Nissan", "Nissan"), ("NIS-san", "Nissan"), ("Niss-an", "Nissan"),
    ("Jeep", "Jeep"), ("Je-ep", "Jeep"),
    ("Chrysler", "Chrysler"), ("Chry-sler", "Chrysler"),
    ("Dodge", "Dodge"), ("Do-dge", "Dodge"), ("Doge", "Dodge"),
    ("Volkswagen", "Volkswagen"), ("Volks-wagen", "Volkswagen"), ("VW", "Volkswagen"),
    ("Ford", "Ford"), ("Fo-rd", "Ford"),
    ("Mazda", "Mazda"), ("Maz-da", "Mazda"),
    ("GMC", "GMC"), ("G-MC", "GMC"), ("GM-C", "GMC"),
    ("Hummer", "Hummer"), ("Hum-mer", "Hummer"),
    ("Chevrolet", "Chevrolet"), ("Chevy", "Chevrolet"),
    ("Mercedes-Benz", "Mercedes-Benz"), ("Mercedes", "Mercedes-Benz"),
    ("BMW", "BMW"),
    ("Lexus", "Lexus"),
    ("Acura", "Acura"),
    ("Cadillac", "Cadillac"),
    ("Buick", "Buick"),
    ("Chrysler", "Chrysler"),
    ("Land Rover", "Land Rover"),
    ("Ram", "Ram"),
    ("Subaru", "Subaru"),
    ("Kia", "Kia"),
    ("Tesla", "Tesla"),
    ("Infiniti", "Infiniti"),
    ("Mitsubishi", "Mitsubishi"),
    ("Volvo", "Volvo"),
    ("Porsche", "Porsche"),
    ("Lincoln", "Lincoln"),
    ("Genesis", "Genesis"),
    ("Pontiac", "Pontiac"),
    ("Saturn", "Saturn"),
    ("Scion", "Scion"),
    ("Mini", "Mini"),
    ("Jaguar", "Jaguar"),
    ("Saab", "Saab"),
    ("Isuzu", "Isuzu"),
    ("Suzuki", "Suzuki"),
    ("Alfa Romeo", "Alfa Romeo"),
    ("Fiat", "Fiat"),
]


def _token_regex(key: str) -> str:
    """Turn a human key into a separator-tolerant regex fragment."""
    tokens = re.split(r"([\s\-&.]+)", key)
    out = []
    for t in tokens:
        if not t:
            continue
        if t.strip() == "&":
            out.append(r"\s*&\s*")
        elif t.strip() in ("-", ".", " "):
            out.append(r"[\s\-.]*")
        else:
            out.append(re.escape(t))
    return "".join(out)


def _build_alternation(items: list[tuple[str, str]]) -> tuple[re.Pattern, dict]:
    """items = [(key, canonical_or_brand)]. Longest key first."""
    items = sorted(items, key=lambda x: len(x[0]), reverse=True)
    lookup: dict[str, str] = {}
    parts = []
    for key, canonical in items:
        norm = re.sub(r"[^a-z0-9]", "", key.lower())
        lookup[norm] = canonical
        parts.append(_token_regex(key))
    pattern = re.compile(
        r"(?<![A-Za-z0-9])(?:" + "|".join(parts) + r")(?![A-Za-z0-9])",
        re.IGNORECASE,
    )
    return pattern, lookup


BRAND_PATTERN, BRAND_LOOKUP = _build_alternation(BRAND_ALIASES)


def find_brands(text: str) -> list[dict]:
    out = []
    for m in BRAND_PATTERN.finditer(text):
        norm = re.sub(r"[^a-z0-9]", "", m.group(0).lower())
        out.append({"start": m.start(), "end": m.end(), "brand": BRAND_LOOKUP[norm]})
    return out


# ---------------------------------------------------------------------------
# Model knowledge base
# ---------------------------------------------------------------------------
# (key, brand, canonical model)
MODELS: list[tuple[str, str, str]] = []


def M(key: str, brand: str, canonical: str | None = None) -> None:
    MODELS.append((key, brand, canonical or key))


# Toyota
for k in ["Tacoma", "Tundra", "4Runner", "Camry", "Corolla", "RAV4", "RAV-4",
          "Highlander", "Sienna", "Land Cruiser", "bZ4X", "Sequoia", "Prius",
          "C-HR", "Avalon", "Yaris", "Matrix", "Crown"]:
    M(k, "Toyota", "RAV4" if k == "RAV-4" else None)
M("Grand Highlander", "Toyota", "Highlander")
M("Corolla Cross", "Toyota", "Corolla")
M("Land Cruiser Prado", "Toyota", "Land Cruiser")

# Honda
for k in ["Civic", "Accord", "CR-V", "CRV", "HR-V", "HRV", "Pilot", "Passport",
          "Odyssey", "Ridgeline", "Element", "Insight"]:
    canon = {"CRV": "CR-V", "HRV": "HR-V"}.get(k)
    M(k, "Honda", canon)

# Ford
for k in ["F-150", "F150", "F-250", "F250", "F-350", "F350", "F-450", "F450",
          "F-550", "F550", "Super Duty", "Ranger", "Maverick", "Explorer",
          "Escape", "Edge", "Fusion", "Focus", "Mustang", "Bronco",
          "Expedition", "Excursion", "EcoSport", "Taurus", "Fiesta"]:
    canon = {"F150": "F-150", "F250": "F-250", "F350": "F-350",
             "F450": "F-450", "F550": "F-550"}.get(k)
    M(k, "Ford", canon)
M("Mustang Mach-E", "Ford", "Mustang")
M("Bronco Sport", "Ford", "Bronco")
M("F-150 Lightning", "Ford", "F-150")
M("F150 Lightning", "Ford", "F-150")

# Chevrolet
for k in ["Silverado", "Colorado", "Tahoe", "Suburban", "Trax", "Trailblazer",
          "Equinox", "Blazer", "Cruze", "Malibu", "Impala", "Camaro",
          "Corvette", "Traverse", "Spark", "Sonic", "Bolt", "Express", "S10"]:
    M(k, "Chevrolet")
M("Silverado 1500", "Chevrolet")
M("Silverado 1500 LD", "Chevrolet", "Silverado 1500")
M("Silverado 2500", "Chevrolet")
M("Silverado 2500HD", "Chevrolet", "Silverado 2500")
M("Silverado 3500", "Chevrolet")
M("Silverado 3500HD", "Chevrolet", "Silverado 3500")
M("Silverado EV", "Chevrolet", "Silverado")
M("Blazer EV", "Chevrolet", "Blazer")
M("Blazer RS", "Chevrolet", "Blazer")
M("Equinox EV", "Chevrolet", "Equinox")
M("Avalanche", "Chevrolet")
M("Avalanche 1500", "Chevrolet")
M("Avalanche 2500", "Chevrolet")
M("Silveado", "Chevrolet", "Silverado")
M("Silveado 1500", "Chevrolet", "Silverado 1500")

# GMC
for k in ["Sierra", "Canyon", "Yukon", "Yukon XL", "Acadia", "Terrain",
          "Envoy", "Jimmy", "Savana"]:
    M(k, "GMC")
M("Sierra 1500", "GMC")
M("Sierra 1500 Limited", "GMC", "Sierra 1500")
M("Sierra 2500", "GMC")
M("Sierra 2500HD", "GMC", "Sierra 2500")
M("Sierra 3500", "GMC")
M("Sierra 3500HD", "GMC", "Sierra 3500")

# Jeep
for k in ["Grand Cherokee", "Wrangler", "Gladiator", "Compass", "Patriot",
          "Liberty", "Cherokee", "Renegade", "Wagoneer", "Grand Wagoneer",
          "Commander", "Grand Cherokee L", "Grand Cherokee WK2",
          "Wrangler JL", "Wrangler JK"]:
    canon = {
        "Grand Cherokee L": "Grand Cherokee",
        "Grand Cherokee WK2": "Grand Cherokee",
        "Wrangler JL": "Wrangler",
        "Wrangler JK": "Wrangler",
    }.get(k)
    M(k, "Jeep", canon)

# Dodge
for k in ["Challenger", "Charger", "Durango", "Grand Caravan", "Caravan",
          "Journey", "Avenger", "Caliber", "Nitro", "Dakota", "Magnum"]:
    M(k, "Dodge")
M("Ram 1500 Classic", "Ram", "Ram 1500")

# Ram
for k in ["Ram 1500", "Ram 2500", "Ram 3500", "Ram 4500", "Ram 5500",
          "ProMaster"]:
    M(k, "Ram")
M("Ram 2500HD", "Ram", "Ram 2500")
M("Ram 3500HD", "Ram", "Ram 3500")

# Nissan
for k in ["Frontier", "Rogue", "Sentra", "Altima", "Maxima", "Pathfinder",
          "Murano", "Kicks", "Versa", "Titan", "Armada", "Xterra"]:
    M(k, "Nissan")
M("Rogue Sport", "Nissan", "Rogue")

# Hyundai
for k in ["Tucson", "Santa Fe", "Santa Cruz", "Sonata", "Elantra", "Palisade",
          "Kona", "Ioniq", "Ioniq 5", "Ioniq 6", "Ioniq 9", "Accent",
          "Veloster", "Veracruz", "Nexo"]:
    M(k, "Hyundai")
M("Elan-tra", "Hyundai", "Elantra")

# Kia
for k in ["Sportage", "Sorento", "Telluride", "Seltos", "Soul", "Forte",
          "K5", "K4", "Stinger", "Niro", "EV6", "EV9", "Carnival", "Sedona",
          "Rio", "Optima", "Cadenza"]:
    M(k, "Kia")

# Subaru
for k in ["Forester", "Outback", "Crosstrek", "Impreza", "Legacy", "Ascent",
          "Solterra", "WRX", "BRZ", "Baja", "Tribeca"]:
    M(k, "Subaru")

# Mazda
for k in ["CX-5", "CX5", "CX-9", "CX9", "CX-30", "CX30", "CX-50", "CX-90",
          "Mazda 3", "Mazda3", "Mazda 6", "Mazda6", "MX-5", "Miata", "Tribute"]:
    canon = {"CX5": "CX-5", "CX9": "CX-9", "CX30": "CX-30",
             "Mazda3": "Mazda 3", "Mazda6": "Mazda 6"}.get(k)
    M(k, "Mazda", canon)

# Tesla
for k in ["Model 3", "Model Y", "Model S", "Model X", "Cybertruck", "Roadster"]:
    M(k, "Tesla")
M("Model 3 Highland", "Tesla", "Model 3")
M("Model Y Juniper", "Tesla", "Model Y")
M("Model Y L", "Tesla", "Model Y")
M("Model YL", "Tesla", "Model Y")
M("Model X Plaid", "Tesla", "Model X")
M("Model S Plaid", "Tesla", "Model S")

# Volkswagen
for k in ["Jetta", "Passat", "Tiguan", "Atlas", "Taos", "Golf", "Beetle",
          "ID.4", "ID. Buzz", "Touareg", "Routan", "Rabbit"]:
    M(k, "Volkswagen")
M("Tiguan Rlin", "Volkswagen", "Tiguan")
M("Atlas Cross Sport", "Volkswagen", "Atlas")
M("Golf R", "Volkswagen", "Golf")
M("GTI", "Volkswagen", "Golf")

# BMW
for k in ["i3", "i4", "i5", "i7", "iX", "X1", "X2", "X3", "X4", "X5", "X6", "X7"]:
    M(k, "BMW")
M("i3s", "BMW", "i3")

# Lexus
for k in ["RX", "NX", "ES", "GX", "IS", "RC", "LS", "UX"]:
    M(k, "Lexus")
for k in ["RX350", "RX350h", "RX450h", "RX500h"]:
    M(k, "Lexus", "RX")
for k in ["NX250", "NX350", "NX350h", "NX450h"]:
    M(k, "Lexus", "NX")
for k in ["ES350", "ES300h"]:
    M(k, "Lexus", "ES")

# Acura
for k in ["MDX", "RDX", "TLX", "ILX", "Integra"]:
    M(k, "Acura")

# Cadillac
for k in ["XT4", "XT5", "XT6", "Escalade", "CT4", "CT5", "CTS", "ATS", "SRX"]:
    M(k, "Cadillac")
M("Escalade ESV", "Cadillac", "Escalade")

# Buick
for k in ["Envision", "Enclave", "Encore", "Envista", "LaCrosse", "Regal", "Verano"]:
    M(k, "Buick")
M("Envision S", "Buick", "Envision")
M("Encore GX", "Buick", "Encore")

# Chrysler
for k in ["Town & Country", "Pacifica", "Sebring", "Concorde"]:
    M(k, "Chrysler")

# Land Rover
for k in ["Range Rover", "Discovery", "Defender", "Freelander"]:
    M(k, "Land Rover")
M("Range Rover Sport", "Land Rover", "Range Rover")
M("Range Rover Velar", "Land Rover", "Range Rover")
M("Range Rover Evoque", "Land Rover", "Range Rover")
M("Discovery Sport", "Land Rover", "Discovery")

# Hummer
for k in ["H1", "H2", "H3", "H3T"]:
    M(k, "Hummer")

MODEL_PATTERN, MODEL_LOOKUP = _build_alternation([(k, (b, c)) for k, b, c in MODELS])


def find_models(text: str) -> list[dict]:
    out = []
    for m in MODEL_PATTERN.finditer(text):
        norm = re.sub(r"[^a-z0-9]", "", m.group(0).lower())
        brand, canonical = MODEL_LOOKUP[norm]
        out.append({
            "start": m.start(),
            "end": m.end(),
            "key": m.group(0),
            "brand": brand,
            "canonical": canonical,
        })
    return out


# ---------------------------------------------------------------------------
# Year extraction
# ---------------------------------------------------------------------------

YEAR_MIN, YEAR_MAX = 1990, 2035


def _expand2(y: int) -> int | None:
    if 0 <= y <= 35:
        return 2000 + y
    if 90 <= y <= 99:
        return 1900 + y
    return None


def _expand2_near(y2: int, y4: int) -> int:
    cand = (y4 // 100) * 100 + y2
    if cand < y4 - 50:
        cand += 100
    elif cand > y4 + 50:
        cand -= 100
    return cand


def _valid_year(y: int) -> bool:
    return YEAR_MIN <= y <= YEAR_MAX


def extract_year_tokens(text: str) -> list[dict]:
    """Return [{start,end,years:set,open:bool}] with part numbers excluded."""
    s = DASH_RE.sub("-", text)
    tokens: list[dict] = []
    occupied: list[tuple[int, int]] = []

    def overlaps(a: int, b: int) -> bool:
        return any(not (b <= x or a >= y) for x, y in occupied)

    # Open ended 2026+
    for m in re.finditer(r"(?<![A-Za-z0-9])((?:19|20)\d{2})\s*\+", s):
        y = int(m.group(1))
        if _valid_year(y):
            tokens.append({"start": m.start(), "end": m.end(), "years": {y}, "open": True})
            occupied.append((m.start(), m.end()))

    # Ranges: 2019-2026, 2014-18, 11-19, 01-06, 99-06
    range_re = re.compile(
        r"(?<![A-Za-z0-9])((?:19|20)\d{2}|\d{1,2})\s*-\s*"
        r"((?:19|20)\d{2}|\d{1,2})(?![A-Za-z0-9])"
    )
    for m in range_re.finditer(s):
        if overlaps(m.start(), m.end()):
            continue
        a_raw, b_raw = m.group(1), m.group(2)
        a4, b4 = len(a_raw) == 4, len(b_raw) == 4
        a, b = int(a_raw), int(b_raw)
        if a4 and b4:
            ya, yb = a, b
        elif a4 and not b4:
            ya, yb = a, _expand2_near(b, a)
        elif not a4 and b4:
            ya, yb = _expand2_near(a, b), b
        else:
            ya, yb = _expand2(a), _expand2(b)
        if ya is None or yb is None or not _valid_year(ya) or not _valid_year(yb):
            continue
        lo, hi = sorted((ya, yb))
        tokens.append({"start": m.start(), "end": m.end(), "years": set(range(lo, hi + 1)), "open": False})
        occupied.append((m.start(), m.end()))

    # Single 4-digit years
    for m in re.finditer(r"(?<![A-Za-z0-9])((?:19|20)\d{2})(?![A-Za-z0-9])", s):
        if overlaps(m.start(), m.end()):
            continue
        y = int(m.group(1))
        if _valid_year(y):
            tokens.append({"start": m.start(), "end": m.end(), "years": {y}, "open": False})
            occupied.append((m.start(), m.end()))

    # Standalone 2-digit years after Limited/Classic (e.g. "Sierra 1500 Limited 19")
    for m in re.finditer(r"(?i)\b(?:Limited|Classic)\s+(\d{2})(?![A-Za-z0-9])", s):
        if overlaps(m.start(1), m.end(1)):
            continue
        y = _expand2(int(m.group(1)))
        if y is not None and _valid_year(y):
            tokens.append({"start": m.start(1), "end": m.end(1), "years": {y}, "open": False})
            occupied.append((m.start(1), m.end(1)))

    tokens.sort(key=lambda t: t["start"])
    return tokens


def normalize_years(years: set[int], open_ended: bool = False) -> str:
    if not years:
        return ""
    ys = sorted(y for y in years if _valid_year(y))
    if not ys:
        return ""
    runs: list[tuple[int, int]] = []
    start = prev = ys[0]
    for y in ys[1:]:
        if y == prev + 1:
            prev = y
            continue
        runs.append((start, prev))
        start = prev = y
    runs.append((start, prev))

    def fmt(a: int, b: int) -> str:
        return str(a) if a == b else f"{a}-{b}"

    parts = [fmt(a, b) for a, b in runs]
    if open_ended:
        parts[-1] = parts[-1] + "+"
    return ", ".join(parts)


def suspicious_years(years: set[int]) -> bool:
    ys = sorted(y for y in years if _valid_year(y))
    if len(ys) < 2:
        return False
    span = ys[-1] - ys[0]
    max_gap = max(b - a for a, b in zip(ys, ys[1:]))
    return max_gap > 8 and span > 12


# ---------------------------------------------------------------------------
# Derivation
# ---------------------------------------------------------------------------

STOP_PHRASES = [
    "Accessories", "Accessoreis", "Mud Flap", "MudFlap", "Mudflap",
    "Splash Guard", "Mud Guard", "Body Kit", "Fender Flare",
]


def _nearest_brand(text: str, model_start: int) -> str | None:
    window_start = max(0, model_start - 48)
    brands = find_brands(text[window_start:model_start])
    return brands[-1]["brand"] if brands else None


def _pre_model_year_spans(text: str, matches: list[dict], year_tokens: list[dict],
                          first_canonical: str) -> list[tuple[int, int]]:
    """Spans of years that belong to a different model's pre-model slot.

    Example: "2014-2018 Silverado 1500 and 2015-2018 Silverado 2500"
    -> the second range belongs to the 2500 and must not leak into the 1500.
    The first model's own pre-model years (e.g. "2019-2024 Ram 1500") are kept.
    """
    spans: list[tuple[int, int]] = []
    for idx, m in enumerate(matches):
        if m["canonical"] == first_canonical:
            continue
        # Only years immediately adjacent to this model (allowing separators)
        # are its pre-model slot. This avoids stealing a year range that sits
        # right after the first model but far before the second one.
        prefix_start = max(0, m["start"] - 40)
        prefix = text[prefix_start:m["start"]]
        for t in year_tokens:
            if t["end"] <= prefix_start or t["end"] > m["start"]:
                continue
            gap = text[t["end"]:m["start"]]
            # Remove a brand token from the gap, then only separators may remain.
            gap = BRAND_PATTERN.sub(" ", gap)
            if re.fullmatch(r"[\s,;&/()\-]*", gap):
                spans.append((t["start"], t["end"]))
    return spans


def _label(brand: str, canonical: str) -> str:
    """Join brand and model without duplicating a brand already in the model."""
    b, c = brand.strip(), canonical.strip()
    if not b:
        return c
    if c.lower() == b.lower() or c.lower().startswith(b.lower() + " "):
        return c
    return f"{b} {c}"


def _exclusion_year_spans(text: str, year_tokens: list[dict]) -> list[tuple[int, int]]:
    """Years inside exclusion clauses, e.g. "(NOT for 2025 Forester)"."""
    spans: list[tuple[int, int]] = []
    excl_word = re.compile(r"(?i)\b(?:not|excl\.?|except|without|won'?t|doesn'?t)\b")
    # Parenthesised / bracketed exclusions
    for pm in re.finditer(r"\([^)]*\)|\[[^\]]*\]", text):
        if not excl_word.search(pm.group(0)):
            continue
        for t in year_tokens:
            if t["start"] >= pm.start() and t["end"] <= pm.end():
                spans.append((t["start"], t["end"]))
    # Inline exclusions without brackets: "Not for 2025", "Not Fit 2021"
    inline = re.compile(
        r"(?i)\b(?:not\s+(?:for|fit|fits)|excl\.?|except|won'?t\s+fit|doesn'?t\s+fit)\b"
    )
    for em in inline.finditer(text):
        for t in year_tokens:
            if em.end() <= t["start"] <= em.end() + 30:
                if "," not in text[em.end():t["start"]]:
                    spans.append((t["start"], t["end"]))
    return spans


def derive_name(name: str) -> dict:
    text = normalize_text(name)
    matches = find_models(text)
    if not matches:
        return {
            "brand": "", "canonical": "", "years": "", "result": "",
            "confidence": "low", "reason": "no vehicle model",
            "matches": [],
        }

    first = matches[0]
    canonical = first["canonical"]
    brand = _nearest_brand(text, first["start"]) or first["brand"]

    # Ram models always use the Ram brand, even when the title says Dodge Ram.
    if canonical.startswith("Ram "):
        brand = "Ram"

    year_tokens = extract_year_tokens(text)
    if not year_tokens:
        return {
            "brand": brand, "canonical": canonical, "years": "", "result": _label(brand, canonical),
            "confidence": "medium", "reason": "missing year",
            "matches": matches,
        }

    excluded = _pre_model_year_spans(text, matches, year_tokens, canonical)
    excluded += _exclusion_year_spans(text, year_tokens)
    excluded_set = set(excluded)

    def in_excluded(t: dict) -> bool:
        return any(t["start"] >= a and t["end"] <= b for a, b in excluded_set)

    years: set[int] = set()
    open_ended = False
    for i, m in enumerate(matches):
        if m["canonical"] != canonical:
            continue
        prev_end = 0
        for j in range(i - 1, -1, -1):
            if matches[j]["canonical"] != canonical:
                prev_end = matches[j]["end"]
                break
        next_start = len(text)
        for j in range(i + 1, len(matches)):
            if matches[j]["canonical"] != canonical:
                next_start = matches[j]["start"]
                break
        for t in year_tokens:
            if t["start"] < next_start and t["end"] > prev_end and not in_excluded(t):
                years |= t["years"]
                open_ended = open_ended or t["open"]

    confidence = "high"
    reason = ""
    if not years:
        # Fallback: a group of models followed by one shared year range,
        # e.g. "Chevy Colorado GMC Canyon 2015-2022".
        comma_between = "," in text[first["end"]:max((t["end"] for t in year_tokens), default=first["end"])]
        if not comma_between:
            for t in year_tokens:
                if not in_excluded(t):
                    years |= t["years"]
                    open_ended = open_ended or t["open"]
            if years:
                confidence = "medium"
                reason = "year range appears after a model group"
        if not years:
            return {
                "brand": brand, "canonical": canonical, "years": "", "result": _label(brand, canonical),
                "confidence": "medium", "reason": "missing year",
                "matches": matches,
            }

    if suspicious_years(years):
        return {
            "brand": brand, "canonical": canonical, "years": normalize_years(years, open_ended),
            "result": "", "confidence": "low",
            "reason": f"suspicious year(s): {normalize_years(years, open_ended)}",
            "matches": matches,
        }

    years_str = normalize_years(years, open_ended)
    result = (_label(brand, canonical) + (f" {years_str}" if years_str else "")).strip()
    return {
        "brand": brand, "canonical": canonical, "years": years_str, "result": result,
        "confidence": confidence, "reason": reason,
        "matches": matches,
    }


# ---------------------------------------------------------------------------
# Inspect
# ---------------------------------------------------------------------------


def _load_records(path: str | Path) -> dict:
    info = read_text(path)
    text = info["text"]
    fmt = detect_format(text)
    if fmt == "json":
        data = json.loads(text)
        records, container = _json_records(data)
        fields = detect_fields_json(records)
        return {"info": info, "format": "json", "text": text, "data": data,
                "records": records, "container": container, "fields": fields}
    delimiter = sniff_delimiter(text)
    rows = csv_rows(text, delimiter)
    if not rows:
        raise SystemExit("CSV 为空")
    header = rows[0]
    fields = detect_fields_csv(header)
    return {"info": info, "format": "csv", "text": text, "delimiter": delimiter,
            "rows": rows, "header": header, "fields": fields}


def _json_records(data) -> tuple[list[dict], str | None]:
    if isinstance(data, list):
        return data, None
    if isinstance(data, dict):
        for key in ("data", "list", "items", "rows", "records", "results"):
            if isinstance(data.get(key), list):
                return data[key], key
        return [data], None
    raise SystemExit("JSON 顶层既不是数组也不是对象")


def cmd_inspect(args) -> None:
    loaded = _load_records(args.file)
    fields = loaded["fields"]
    out = {
        "path": str(Path(args.file).resolve()),
        "format": loaded["format"],
        "encoding": loaded["info"]["encoding"],
        "has_bom": loaded["info"]["had_bom"],
        "field_map": fields,
    }
    if loaded["format"] == "csv":
        rows = loaded["rows"]
        out["delimiter"] = repr(loaded["delimiter"])
        out["row_count"] = len(rows) - 1
        out["column_count"] = len(loaded["header"])
        if fields["model_key"]:
            idx = loaded["header"].index(fields["model_key"])
            out["model_empty"] = sum(1 for r in rows[1:] if len(r) > idx and not r[idx].strip())
            out["model_filled"] = out["row_count"] - out["model_empty"]
    else:
        records = loaded["records"]
        out["row_count"] = len(records)
        out["container"] = loaded["container"]
        if fields["model_key"]:
            out["model_empty"] = sum(1 for r in records if not str(r.get(fields["model_key"], "") or "").strip())
            out["model_filled"] = out["row_count"] - out["model_empty"]
    if loaded["format"] == "csv" and fields["name_key"] and fields["model_key"]:
        header = loaded["header"]
        ni, mi = header.index(fields["name_key"]), header.index(fields["model_key"])
        names = [r[ni] if len(r) > ni else "" for r in loaded["rows"][1:]]
        out["problems"] = _problem_summary(names)
    elif loaded["format"] == "json" and fields["name_key"]:
        names = [str(r.get(fields["name_key"], "") or "") for r in loaded["records"]]
        out["problems"] = _problem_summary(names)
    print(json.dumps(out, ensure_ascii=False, indent=2))


def _problem_summary(names: list[str]) -> dict:
    no_model, no_year, brand_missing, multi, two_digit, en_dash = [], [], [], [], [], []
    for i, raw in enumerate(names, 1):
        text = normalize_text(raw)
        ms = find_models(text)
        ys = sorted({y for t in extract_year_tokens(text) for y in t["years"]})
        if not ms:
            no_model.append(i)
        if not ys:
            no_year.append(i)
        if ms and not _nearest_brand(text, ms[0]["start"]):
            brand_missing.append(i)
        if len({m["canonical"] for m in ms}) > 1:
            multi.append(i)
        if re.search(r"(?<![A-Za-z0-9])\d{1,2}\s*-\s*\d{1,2}(?![A-Za-z0-9])", text):
            two_digit.append(i)
        if "\u2013" in raw or "\u2014" in raw:
            en_dash.append(i)
    return {
        "no_vehicle_model": no_model,
        "no_year": no_year,
        "brand_needs_inference": brand_missing,
        "multiple_models": multi,
        "two_digit_years": two_digit,
        "en_dash": en_dash,
    }


# ---------------------------------------------------------------------------
# Derive
# ---------------------------------------------------------------------------


def cmd_derive(args) -> None:
    loaded = _load_records(args.file)
    fields = loaded["fields"]
    if fields["confidence"] != "high" or not fields["name_key"] or not fields["model_key"]:
        raise SystemExit(
            "字段不确定，先确认字段映射：\n" + json.dumps(fields, ensure_ascii=False, indent=2)
        )
    rows_out = []
    mapping = {}
    skipped = []
    if loaded["format"] == "csv":
        header = loaded["header"]
        ni, mi = header.index(fields["name_key"]), header.index(fields["model_key"])
        for i, r in enumerate(loaded["rows"][1:], 1):
            key = _csv_row_key(r, header, i)
            name = r[ni] if len(r) > ni else ""
            d = derive_name(name)
            rows_out.append({"key": key, "name": name, **{k: d[k] for k in ("brand", "canonical", "years", "result", "confidence", "reason")}})
            if d["result"]:
                mapping[key] = d["result"]
            else:
                skipped.append({"key": key, "name": name, "reason": d["reason"]})
    else:
        for i, r in enumerate(loaded["records"], 1):
            key = str(r.get("#", i)).strip() or str(i)
            name = str(r.get(fields["name_key"], "") or "")
            d = derive_name(name)
            rows_out.append({"key": key, "name": name, **{k: d[k] for k in ("brand", "canonical", "years", "result", "confidence", "reason")}})
            if d["result"]:
                mapping[key] = d["result"]
            else:
                skipped.append({"key": key, "name": name, "reason": d["reason"]})

    result = {
        "format": loaded["format"],
        "field_map": fields,
        "row_count": len(rows_out),
        "mapping": mapping,
        "skipped": skipped,
        "rows": rows_out,
    }
    if args.out:
        Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"已写入 {args.out}：{len(mapping)} 行可填，{len(skipped)} 行待确认")
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))


def _csv_row_key(row: list[str], header: list[str], index: int) -> str:
    if "#" in header:
        idx = header.index("#")
        if len(row) > idx and row[idx].strip():
            return row[idx].strip()
    return str(index)


# ---------------------------------------------------------------------------
# Apply: CSV
# ---------------------------------------------------------------------------


def _csv_quote(value: str, delimiter: str, original: str) -> str:
    needs_quote = (
        original.startswith('"')
        or any(ch in value for ch in (delimiter, '"', "\r", "\n"))
    )
    if needs_quote:
        return '"' + value.replace('"', '""') + '"'
    return value


def apply_csv(path: Path, mapping: dict, overwrite: bool = False, backup: bool = False) -> dict:
    info = read_text(path)
    text = info["text"]
    delimiter = sniff_delimiter(text)
    spans = parse_csv_spans(text, delimiter)
    rows = csv_rows(text, delimiter)
    if len(spans) != len(rows):
        raise SystemExit(f"CSV 解析不一致: spans={len(spans)} rows={len(rows)}")
    header = rows[0]
    fields = detect_fields_csv(header)
    if fields["confidence"] != "high":
        raise SystemExit("字段不确定，拒绝写入：\n" + json.dumps(fields, ensure_ascii=False, indent=2))
    ni = header.index(fields["name_key"])
    mi = header.index(fields["model_key"])

    original_snapshot = [list(r) for r in rows]
    replacements: list[tuple[int, int, str]] = []
    applied = 0
    skipped_filled = 0
    missing_keys = []

    for i in range(1, len(rows)):
        row = rows[i]
        key = _csv_row_key(row, header, i)
        if key not in mapping:
            continue
        if len(row) <= mi:
            missing_keys.append(key)
            continue
        current = row[mi]
        value = mapping[key]
        if isinstance(value, dict):
            value = value.get("model", value.get("result", ""))
        value = str(value).strip()
        if not value:
            continue
        if current.strip() and not overwrite:
            skipped_filled += 1
            continue
        start, end = spans[i]["fields"][mi]
        original_field = text[start:end]
        new_field = _csv_quote(value, delimiter, original_field)
        replacements.append((start, end, new_field))
        applied += 1

    if not replacements:
        return {"format": "csv", "applied": 0, "skipped_filled": skipped_filled,
                "missing_keys": missing_keys, "written": False}

    new_text = text
    for start, end, field in sorted(replacements, reverse=True):
        new_text = new_text[:start] + field + new_text[end:]

    # Verify every other field before writing.
    new_rows = csv_rows(new_text, delimiter)
    if len(new_rows) != len(rows):
        raise SystemExit("写入校验失败：行数变化")
    replaced_map: dict[int, str] = {}
    for i in range(1, len(rows)):
        key = _csv_row_key(rows[i], header, i)
        if key in mapping:
            v = mapping[key]
            if isinstance(v, dict):
                v = v.get("model", v.get("result", ""))
            replaced_map[i] = str(v).strip()
    for i, (old, new) in enumerate(zip(rows, new_rows)):
        if len(old) != len(new):
            raise SystemExit(f"写入校验失败：第 {i+1} 行列数变化")
        for j, (a, b) in enumerate(zip(old, new)):
            if j == mi and i > 0:
                expected = replaced_map.get(i, a)
                if expected and b != expected:
                    raise SystemExit(f"写入校验失败：第 {i+1} 行型号不符")
                continue
            if a != b:
                raise SystemExit(f"写入校验失败：第 {i+1} 行第 {j+1} 列被改动")

    if backup:
        shutil.copy2(path, str(path) + ".bak")
    tmp = path.with_suffix(path.suffix + ".tmp")
    out_bytes = (b"\xef\xbb\xbf" if info["had_bom"] else b"") + new_text.encode("utf-8")
    tmp.write_bytes(out_bytes)
    os.replace(tmp, path)

    return {"format": "csv", "applied": applied, "skipped_filled": skipped_filled,
            "missing_keys": missing_keys, "written": True}


# ---------------------------------------------------------------------------
# Apply: JSON
# ---------------------------------------------------------------------------


def _json_indent(text: str) -> int | str | None:
    if re.search(r"\n\t+\"", text):
        return "\t"
    m = re.search(r"\n( +)\"", text)
    if m:
        return len(m.group(1))
    return None


def apply_json(path: Path, mapping: dict, overwrite: bool = False, backup: bool = False) -> dict:
    info = read_text(path)
    text = info["text"]
    data = json.loads(text)
    records, container = _json_records(data)
    fields = detect_fields_json(records)
    if fields["confidence"] != "high":
        raise SystemExit("字段不确定，拒绝写入：\n" + json.dumps(fields, ensure_ascii=False, indent=2))
    name_key, model_key = fields["name_key"], fields["model_key"]

    applied = 0
    skipped_filled = 0
    for i, r in enumerate(records, 1):
        if not isinstance(r, dict):
            continue
        key = str(r.get("#", i)).strip() or str(i)
        if key not in mapping:
            continue
        value = mapping[key]
        if isinstance(value, dict):
            value = value.get("model", value.get("result", ""))
        value = str(value).strip()
        if not value:
            continue
        current = str(r.get(model_key, "") or "")
        if current.strip() and not overwrite:
            skipped_filled += 1
            continue
        r[model_key] = value
        applied += 1

    if not applied:
        return {"format": "json", "applied": 0, "skipped_filled": skipped_filled, "written": False}

    indent = _json_indent(text)
    new_text = json.dumps(data, ensure_ascii=False, indent=indent)
    if text.endswith("\n"):
        new_text += "\n"

    # Verify: all values except the model key must be unchanged.
    new_data = json.loads(new_text)
    new_records, _ = _json_records(new_data)
    if len(new_records) != len(records):
        raise SystemExit("写入校验失败：记录数变化")
    for i, (a, b) in enumerate(zip(records, new_records), 1):
        for k in set(a.keys()) | set(b.keys()):
            if k == model_key:
                continue
            if a.get(k) != b.get(k):
                raise SystemExit(f"写入校验失败：第 {i} 条记录的 {k} 被改动")

    if backup:
        shutil.copy2(path, str(path) + ".bak")
    tmp = path.with_suffix(path.suffix + ".tmp")
    out_bytes = (b"\xef\xbb\xbf" if info["had_bom"] else b"") + new_text.encode("utf-8")
    tmp.write_bytes(out_bytes)
    os.replace(tmp, path)

    return {"format": "json", "applied": applied, "skipped_filled": skipped_filled, "written": True}


# ---------------------------------------------------------------------------
# Apply command
# ---------------------------------------------------------------------------


def cmd_apply(args) -> None:
    path = Path(args.file)
    mapping_raw = json.loads(Path(args.mapping).read_text(encoding="utf-8"))
    mapping = mapping_raw.get("mapping", mapping_raw) if isinstance(mapping_raw, dict) else mapping_raw
    if not isinstance(mapping, dict):
        raise SystemExit("mapping 文件必须是 {行号: 型号} 或 {mapping: {...}}")
    loaded = _load_records(path)
    if loaded["format"] == "json":
        res = apply_json(path, mapping, overwrite=args.overwrite, backup=args.backup)
    else:
        res = apply_csv(path, mapping, overwrite=args.overwrite, backup=args.backup)
    print(json.dumps(res, ensure_ascii=False, indent=2))


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------


def _record_items(loaded: dict) -> list[tuple[str, str, str]]:
    fields = loaded["fields"]
    if fields["confidence"] != "high" or not fields["name_key"] or not fields["model_key"]:
        raise SystemExit("字段不确定，无法生成报告：\n" + json.dumps(fields, ensure_ascii=False, indent=2))
    items: list[tuple[str, str, str]] = []
    if loaded["format"] == "csv":
        header = loaded["header"]
        ni, mi = header.index(fields["name_key"]), header.index(fields["model_key"])
        for i, r in enumerate(loaded["rows"][1:], 1):
            key = _csv_row_key(r, header, i)
            items.append((key, r[ni] if len(r) > ni else "", r[mi] if len(r) > mi else ""))
    else:
        for i, r in enumerate(loaded["records"], 1):
            key = str(r.get("#", i)).strip() or str(i)
            items.append((key, str(r.get(fields["name_key"], "") or ""), str(r.get(fields["model_key"], "") or "")))
    return items


def cmd_report(args) -> None:
    loaded = _load_records(args.file)
    items = _record_items(loaded)
    filled = [x for x in items if x[2].strip()]
    empty = [x for x in items if not x[2].strip()]
    no_year = [x for x in filled if not re.search(r"\b(?:19|20)\d{2}\b", x[2])]
    counts = {}
    for _, _, model in filled:
        counts[model] = counts.get(model, 0) + 1
    duplicates = [{"model": m, "count": c} for m, c in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])) if c > 1]
    out = {
        "format": loaded["format"],
        "row_count": len(items),
        "filled": len(filled),
        "empty": len(empty),
        "unique_models": len(counts),
        "empty_rows": [{"key": k, "name": n} for k, n, _ in empty],
        "filled_without_year": [{"key": k, "model": m, "name": n} for k, n, m in no_year],
        "duplicate_models": duplicates,
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main() -> None:
    p = argparse.ArgumentParser(description="从产品名称推导汽车型号，并原地回填型号字段")
    sub = p.add_subparsers(dest="cmd", required=True)

    pi = sub.add_parser("inspect", help="检查格式、字段和问题行")
    pi.add_argument("file")
    pi.set_defaults(func=cmd_inspect)

    pd = sub.add_parser("derive", help="生成型号草稿（需人工复核）")
    pd.add_argument("file")
    pd.add_argument("--out", help="草稿 JSON 输出路径")
    pd.set_defaults(func=cmd_derive)

    pa = sub.add_parser("apply", help="原地回填型号字段")
    pa.add_argument("file")
    pa.add_argument("mapping", help="mapping JSON")
    pa.add_argument("--overwrite", action="store_true", help="覆盖已有型号（默认只填空）")
    pa.add_argument("--backup", action="store_true", help="写入前生成 .bak")
    pa.set_defaults(func=cmd_apply)

    pr = sub.add_parser("report", help="统计已填/留空/缺年份/重复型号")
    pr.add_argument("file")
    pr.set_defaults(func=cmd_report)

    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
