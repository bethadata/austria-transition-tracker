# -*- coding: utf-8 -*-
"""Download the Statistik Austria workbooks the pipeline reads.

    python -m download.statistik_austria

Five kinds of file, found by scraping three landing pages rather than by a
fixed URL -- the same approach as `austria_population/pipeline/sources.py`,
because Statistik Austria renames its downloads (the 2026 `DE2_` prefix and the
.xlsx -> .ods move both arrived unannounced):

* vehicles, into `Fahrzeuge/`: the cumulative new-registrations workbook
  ("Jaenner bis <Monat> <Jahr>"), the preliminary monthly stock snapshot
  ("BestandFahrzeuge<Monat><Jahr>VorlaeufigeDaten") and the stock yearbook
  ("kfz-bestand_<Jahr>")
* the biennial household survey, into `statistik_austria/`: heating systems
  ("Heizungen<von>Bis<bis>...") and air conditioners
  ("SanierungsmassnahmenKlimaanlagen<von><bis>")

**A link is recognised with the reader's own regex** (`sources.vehicles`,
`sources.statistik_austria`), never
with one of its own. A downloader with its own pattern can save a file under a
name the reader does not match, and a file the reader does not match is not an
error -- the charts just stop moving.

**Only a file that would become the newest of its kind is fetched.** The pages
also list every past year as .ods, and the years already on disk are .xlsx;
fetching those would put two workbooks per year side by side with nothing to
choose between them. Nothing on disk is deleted: superseded workbooks stay, as
`data_raw/MANUAL_DOWNLOADS.md` requires, and the readers rank by filename.

Failures warn rather than raise, as in `download/econtrol.py`: a scrape that
loses this source should still refresh the others, and the files already on
disk keep the charts where they were.
"""

import os
import re

import requests
from loguru import logger

from sources.statistik_austria import (AIR_CONDITIONING_DIR, HEATING_DIR,
                                       HEATING_RE, _AIR_CONDITIONING_RE)
from sources.vehicles import (BESTAND_RE, FAHRZEUGE_DIR, GERMAN_MONTHS,
                              REGISTRATIONS_RE, YEARBOOK_RE)

BASE = "https://www.statistik.at"
PAGES = {
    "registrations": BASE + "/statistiken/tourismus-und-verkehr/fahrzeuge/kfz-neuzulassungen",
    "stock": BASE + "/statistiken/tourismus-und-verkehr/fahrzeuge/kfz-bestand",
    "households": BASE + "/statistiken/energie-und-umwelt/energie/energieeinsatz-der-haushalte",
}

#: Where each kind lands. The readers look in these directories and nowhere else.
TARGETS = {
    "registrations": FAHRZEUGE_DIR,
    "preliminary stock": FAHRZEUGE_DIR,
    "yearbook": FAHRZEUGE_DIR,
    "heating survey": HEATING_DIR,
    "air conditioners": AIR_CONDITIONING_DIR,
}
USER_AGENT = ("austria-transition-tracker/1.0 "
              "(+https://github.com/bethadata/austria-transition-tracker)")

_LINK_RE = re.compile(r'href="(/fileadmin/pages/\d+/([^"/]+))"')


def _get(url):
    response = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=120)
    response.raise_for_status()
    return response


def _rank(name):
    """(kind, key, rank) for a filename the readers accept, else None.

    `key` groups files that compete with each other; within a key the highest
    `rank` is the one the reader uses.
    """
    m = REGISTRATIONS_RE.match(name)
    if m and m.group(1) in GERMAN_MONTHS:
        year = int(m.group(2))
        return "registrations", year, GERMAN_MONTHS[m.group(1)]
    m = BESTAND_RE.match(name)
    if m and m.group(1) in GERMAN_MONTHS:
        return "preliminary stock", None, (int(m.group(2)), GERMAN_MONTHS[m.group(1)])
    m = YEARBOOK_RE.match(name)
    if m:
        return "yearbook", None, int(m.group(1))
    # The surveys rank by their last year, then by the *earlier* first year: an
    # edition that restates more history beats one covering the same end.
    m = HEATING_RE.match(name)
    if m:
        return "heating survey", None, (int(m.group(2)), -int(m.group(1)))
    m = _AIR_CONDITIONING_RE.match(name)
    if m:
        return "air conditioners", None, (int(m.group(2)), -int(m.group(1)))
    return None


def download_all():
    best_on_disk = {}
    for directory in sorted(set(TARGETS.values())):
        os.makedirs(directory, exist_ok=True)
        for name in os.listdir(directory):
            ranked = _rank(name)
            # A file counts only in the directory its reader looks in.
            if ranked and TARGETS[ranked[0]] == directory:
                kind, key, rank = ranked
                best_on_disk[(kind, key)] = max(rank, best_on_disk.get((kind, key), rank))

    offered = {}
    for page, url in PAGES.items():
        try:
            html = _get(url).text
        except requests.RequestException as exc:
            logger.warning("Statistik Austria %s page unreachable: %s" % (page, exc))
            continue
        for path, name in _LINK_RE.findall(html):
            ranked = _rank(name)
            if not ranked:
                continue
            kind, key, rank = ranked
            current = offered.get((kind, key))
            if current is None or rank > current[0]:
                offered[(kind, key)] = (rank, path, name)

    fetched = []
    for (kind, key), (rank, path, name) in sorted(offered.items(), key=str):
        on_disk = best_on_disk.get((kind, key))
        if on_disk is not None and rank <= on_disk:
            continue
        # A newer year than any on disk is a new group, and is fetched too --
        # except for old years that were simply never downloaded, which would
        # add a stray workbook below the ones already in use.
        if on_disk is None and kind == "registrations":
            newest_year = max((k for (c, k) in best_on_disk if c == kind), default=None)
            if newest_year is not None and key < newest_year:
                continue
        try:
            content = _get(BASE + path).content
        except requests.RequestException as exc:
            logger.warning("Statistik Austria download failed for %s: %s" % (name, exc))
            continue
        with open(TARGETS[kind] + "/" + name, "wb") as fp:
            fp.write(content)
        logger.info("Statistik Austria %s: %s" % (kind, name))
        fetched.append(name)

    if not fetched:
        logger.info("Statistik Austria: nothing newer than what is on disk")
    return fetched


if __name__ == "__main__":
    download_all()
