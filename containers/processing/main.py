"""Worker Y-Transit (placeholder de reconstruction)."""
from __future__ import annotations

import logging
import time

from containers.bootstrap.config.settings import Settings
from containers.bootstrap.init_bootstrap.init import initialize

logger = logging.getLogger(__name__)


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    initialize(Settings.from_env())
    logger.info("Worker Y-Transit démarré (placeholder)")
    while True:
        time.sleep(60)


if __name__ == "__main__":
    main()
