"""Loads the history that the training split leaves for each card, without the rest of the parity.

After it the API knows the cards of the dataset. It can run again, and changes nothing then. If any
card has another history, such as one with later transactions, nothing is written. Run it with the
updaters stopped, see `load_histories`.
"""

import argparse
import logging
import sys
from pathlib import Path

from fraud_platform.features.online_store import OnlineStore, OnlineStoreError, load_histories
from fraud_platform.features.schema import CARD_ID
from fraud_platform.ingestion.split import DEFAULT_TARGET as DEFAULT_SPLITS
from fraud_platform.ingestion.splits import (
    TRAIN,
    SplitFileError,
    manifest_checksums,
    read_split,
)
from fraud_platform.streaming.parity import DEFAULT_SETTINGS, SECONDS, load_settings

logger = logging.getLogger(__name__)


def main() -> None:
    parser = argparse.ArgumentParser(description="Load the histories of the training split")
    parser.add_argument("--splits", type=Path, default=DEFAULT_SPLITS)
    parser.add_argument("--settings", type=Path, default=DEFAULT_SETTINGS)
    arguments = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    # The client writes the address of each call.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        address = load_settings(arguments.settings).store
        checksum = manifest_checksums(arguments.splits, [TRAIN])[TRAIN]
        train = read_split(arguments.splits, TRAIN, checksum)
        with OnlineStore(address, SECONDS) as store:
            loaded = load_histories(store, train)
    except (OnlineStoreError, SplitFileError) as error:
        logger.error("%s", error)
        sys.exit(1)
    logger.info("%d histories loaded, %d already there", loaded, train[CARD_ID].nunique() - loaded)


if __name__ == "__main__":
    main()
