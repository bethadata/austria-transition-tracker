# -*- coding: utf-8 -*-
"""Commit and push what the pipeline produced, and nothing else.

    python publish.py

Was `publish_github.py`.
"""

import subprocess

from loguru import logger

import check_contract
from paths import BASEPATH


# The publish branch. A refresh fired from any other checkout used to push that
# checkout -- four "Automatic dashboard update" commits landed on a refactor
# branch that way, because the old code ran `git add .` and `git push` against
# whatever HEAD happened to be.
PUBLISH_BRANCH = "main"

# Named instead of `git add .` for the same reason: the pipeline commits its own
# output and nothing else. Anything else dirty in the tree is the author's, and
# an automated run has no business deciding to commit it.
PUBLISH_PATHS = [
    "public/data",
    "public/images",
    "services/data_raw",
]


def run(cmd, check=True):
    result = subprocess.run(cmd, cwd=BASEPATH, capture_output=True, text=True)
    # git failures are silent otherwise: a rejected commit still fell through to
    # `git push`, which then reported success for having pushed nothing.
    if check and result.returncode != 0:
        raise RuntimeError(
            "%s failed (%d): %s" % (" ".join(cmd), result.returncode, result.stderr.strip())
        )
    return result


def current_branch():
    return run(["git", "rev-parse", "--abbrev-ref", "HEAD"]).stdout.strip()


def sync():
    """Bring the checkout up to date with origin before a build.

    Manual drops reach the home server through git: they are committed and pushed
    from the desktop, and the server builds from its own clone. Without a pull
    first, the nightly run builds on whatever drops the clone last saw -- a stale
    chart that looks exactly like a source with no new data -- and its push is
    rejected as non-fast-forward the first time the desktop has pushed since.

    --rebase, because an earlier run whose push failed leaves a local
    "Automatic dashboard update" commit that has to go on top of origin.
    --autostash, because the same checkout may be a desktop with uncommitted work
    in the tree; that work is put back, never discarded. A conflict aborts the
    rebase and raises, so the caller skips the run instead of building on a
    half-rebased tree.
    """
    branch = current_branch()
    if branch != PUBLISH_BRANCH:
        raise RuntimeError(
            "Refusing to sync '%s' -- only '%s' is built and published." % (branch, PUBLISH_BRANCH)
        )
    logger.info("Pulling from github ...")
    try:
        result = run(["git", "pull", "--rebase", "--autostash"])
    except RuntimeError:
        run(["git", "rebase", "--abort"], check=False)
        raise
    logger.info(result.stdout.strip() or "Up to date.")


def publish():
    branch = current_branch()
    if branch != PUBLISH_BRANCH:
        logger.error(
            "Refusing to publish from '%s' -- only '%s' is published. "
            "Switch branches and re-run if this refresh was intended." % (branch, PUBLISH_BRANCH)
        )
        return False

    # Scoped to PUBLISH_PATHS so an unrelated edit elsewhere in the tree neither
    # triggers a publish nor produces an empty commit.
    status = run(["git", "status", "--porcelain", "--"] + PUBLISH_PATHS)

    if status.stdout.strip() == "":
        logger.info("No changes, no push.")
        return False

    # The gate. This commits unattended on the home server, and every class of
    # bug check_contract catches -- a chart without a data file, a manifest
    # series absent from the data, an all-null series, a missing locale key --
    # renders as a blank or quietly wrong chart, not as an error. Refusing here
    # leaves the build uncommitted in the tree; the next night's pull autostashes
    # it and the pipeline overwrites it.
    charts, problems = check_contract.check()
    if problems:
        logger.error(
            "Contract check failed, not publishing: %d problem(s) across %d charts\n  - %s"
            % (len(problems), len(charts), "\n  - ".join(problems))
        )
        return False

    logger.info("Pushing to github ...")
    run(["git", "add", "--"] + PUBLISH_PATHS)
    run(["git", "commit", "-m", "Automatic dashboard update"])
    run(["git", "push"])
    logger.info("Pushed changes to github")
    return True


if __name__ == "__main__":
    publish()
