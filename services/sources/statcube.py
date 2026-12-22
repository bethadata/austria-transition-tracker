# -*- coding: utf-8 -*-
"""StatCube (Statistik Austria) food-balance exports: meat and milk consumption.

Manual CSV exports from StatCube. Three things are taken off the files rather
than assumed, because each has already changed once:

* **Which product an export is, from its title line** ("Versorgungsbilanz fuer
  Fleisch ..." / "... fuer Milch ..."), not its filename. The exports were
  renamed by hand to `meat_consumption_StatCube_table_<date>.csv` and
  `milk-consumption_...`; the December 2026 one arrived as StatCube names it,
  `table_<date>.csv`, which matched neither prefix and would have been ignored.
  Any `*.csv` in the directory whose header says STATcube is considered.
* **The layout.** Up to 2024 StatCube wrote a long table, one row per
  product x measure x year (`Produkte;Werte;Jahr;Anzahl`). The December 2026
  export is a pivot: one block per product headed by its name, a `Jahr` row
  whose columns are years (2021-2025 first, then 1995-2020, each followed by an
  `Anmerkungen` column), then one row per measure. Both are read into the same
  long rows here; the choice of export option in StatCube should not matter.
* **Which export supplies each year, newest first.** The 2026 export starts in
  1995 where the 2024 ones started in 1994, the vehicles-yearbook trap again:
  newest-file-wins would have silently dropped 1994. Every export is walked
  newest-first by the date in its filename and each year taken from the first
  that still reports it -- which also means a revised figure replaces the old
  one (the 2026 export marks 2025 `1)`, "revidierte Ergebnisse").

Both products are the same read: pick the rows for a product and a measure
("Werte"), divide by a unit factor. Meat additionally gets an "Other" residual
against its own total; milk has no total row to subtract from, which is the only
real difference between them and is why `total` is a parameter rather than two
functions.
"""

import csv
import os
import re
from datetime import datetime

import numpy as np
import pandas as pd

from paths import DATA_RAW

import series as S

STATCUBE_DIR = DATA_RAW + "/statistik_austria"

#: Product label -> the German value in StatCube's "Produkte" column. Order is
#: palette order; the total, where there is one, is named separately.
MEAT_TYPES = {
    "Total": "Fleisch insgesamt",
    "Chicken / Poultry": "Geflügelfleisch",
    "Pigmeat": "Schweinefleisch",
    "Cows / cattle": "Rind- und Kalbfleisch",
}

MILK_TYPES = {
    "Milk": "Konsummilch",
    "Cheese": "Käse",
    "Butter": "Butter",
    "Cream": "Obers und Rahm",
}


#: The title line names the product; the export date is in the filename.
_KINDS = {"meat": "Versorgungsbilanz für Fleisch", "milk": "Versorgungsbilanz für Milch"}
_DATE_RE = re.compile(r"(\d{4}-\d{2}-\d{2})(?:_(\d{2}-\d{2}-\d{2}))?")
_YEAR_RE = re.compile(r"^\s*(\d{4})")


def _lines(path):
    with open(path, encoding="cp1252", newline="") as fp:
        return [[c.strip() for c in row] for row in csv.reader(fp, delimiter=";")]


def _exports(kind):
    """Every StatCube export of `kind` on disk, newest first."""
    found = []
    for entry in os.listdir(STATCUBE_DIR):
        if not entry.lower().endswith(".csv"):
            continue
        path = STATCUBE_DIR + "/" + entry
        head = [r[0] for r in _lines(path)[:4] if r]
        if not head or head[0] != "STATcube":
            continue
        if not any(h.startswith(_KINDS[kind]) for h in head):
            continue
        m = _DATE_RE.search(entry)
        if not m:
            raise ValueError("%s: no export date in the filename; keep the name "
                             "StatCube gives it" % entry)
        found.append((m.group(1), m.group(2) or "", path))
    if not found:
        raise FileNotFoundError(
            "no StatCube %s export (a CSV titled '%s ...') in %s -- it is a manual "
            "download, see data_raw/MANUAL_DOWNLOADS.md" % (kind, _KINDS[kind], STATCUBE_DIR))
    return [path for _, _, path in sorted(found, reverse=True)]


def _number(cell):
    """A published figure; `-` (none reported) and blanks are gaps, not zeros."""
    try:
        return float(cell.replace(".", "").replace(",", ".")) if "," in cell else float(cell)
    except ValueError:
        return np.nan


def _rows(path):
    """{(product, measure, year): value} from either export layout."""
    lines = _lines(path)
    out = {}
    header = next((i for i, r in enumerate(lines) if r[:3] == ["Produkte", "Werte", "Jahr"]), None)
    if header is not None:
        # Long layout: one row per product x measure x year.
        for r in lines[header + 1:]:
            if len(r) >= 4 and _YEAR_RE.match(r[2]):
                out[(r[0], r[1], int(_YEAR_RE.match(r[2]).group(1)))] = _number(r[3])
        return out

    # Pivot layout: "<product>" / "Jahr";<years...> / "Werte"; / one row per measure.
    product, years = None, None
    for i, r in enumerate(lines):
        cells = [c for c in r if c]
        if r and r[0] == "Jahr" and i > 0:
            product = " ".join(lines[i - 1]).strip()
            # Year columns only; "2025 (1))" is a footnoted year, the
            # "<year> - Anmerkungen" columns are skipped.
            years = {j: int(_YEAR_RE.match(c).group(1)) for j, c in enumerate(r)
                     if j and _YEAR_RE.match(c) and "Anmerkung" not in c}
        elif not cells:
            product, years = None, None
        elif product and years and r[0] != "Werte":
            for j, year in years.items():
                if j < len(r):
                    out[(product, r[0], year)] = _number(r[j])
    if not out:
        raise ValueError("%s: neither the long nor the pivot StatCube layout" % path)
    return out


def _consumption(kind, types, measure, factor, total=None):
    # Newest export first; a year is taken from the first export that has it.
    merged = {}
    for path in _exports(kind):
        for key, value in _rows(path).items():
            merged.setdefault(key, value)

    out = []
    for label, german in types.items():
        by_year = {y: v for (p, m, y), v in merged.items() if p == german and m == measure}
        if not by_year:
            # A relabelled product or measure upstream; loud rather than a
            # chart that quietly loses a series.
            raise ValueError("StatCube %s: no rows for %r / %r" % (kind, german, measure))
        times = pd.date_range(start=datetime(min(by_year), 1, 1),
                              end=datetime(max(by_year), 1, 1), freq="YS")
        values = [by_year.get(t.year, np.nan) for t in times]
        out.append((label, S.series(times, np.array(values) / factor)))

    data = S.wrap(out)
    if total is not None:
        # "Other" is what the named products do not account for. The residual
        # rather than a category, because StatCube reports a total and four
        # products and nothing in between.
        data = S.residual(data, "Other", of=total)
    return data


def meat_consumption(measure="Menschlicher Verzehr", factor=1):
    return _consumption("meat",
                        MEAT_TYPES, measure, factor, total="Total")


def milk_consumption(measure="NAHRUNGSVERBRAUCH", factor=1):
    return _consumption("milk",
                        MILK_TYPES, measure, factor)
