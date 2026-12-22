# -*- coding: utf-8 -*-
"""Download everything the pipeline can download.

    python scrape.py

Covers the automatable sources -- the eurostat monthly and yearly tables and the
E-Control monthly electricity CSV, which land in the git-ignored
`data_raw/eurostat/` and `data_raw/e_control/` because this script reproduces
them; the eurostat full energy balance, behind a one-request probe per missing
year (`download/energy_balance.py`); and the Statistik Austria vehicle and
household-survey workbooks, found by scraping their landing pages
(`download/statistik_austria.py`). Those land in the *tracked*
`data_raw/statistik_austria/`: Statistik Austria does not keep old editions
online, so git stays their only backup.

Two things it deliberately does **not** do:

* re-fetch an energy-balance year it already has. eurostat revises past years;
  `python -m download.energy_balance <year>` picks a revision up.
* the manual drops -- the Umweltbundesamt
  Klimadashboard export, the EEA inventory, the hand-transcribed NIR tables.
  There is no API for any of them. They are tracked in git because git is their
  only backup; `sources/*.py` name what goes where.
"""

from loguru import logger

from download import econtrol, energy_balance, eurostat, statistik_austria


def scrape_all():
    eurostat.download_all()
    econtrol.download_monthly_electricity()
    energy_balance.download_new()
    statistik_austria.download_all()
    logger.info("Scrape finished.")


if __name__ == "__main__":
    scrape_all()
