"""Central logging setup."""

import logging
import sys

from deckgen.config import settings

_FORMAT = "%(asctime)s | %(levelname)-7s | %(threadName)-14s | %(name)s | %(message)s"


def setup_logging(log_file: str | None = None) -> None:
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]
    if log_file:
        handlers.append(logging.FileHandler(log_file, encoding="utf-8"))
    logging.basicConfig(level=settings.log_level, format=_FORMAT, handlers=handlers, force=True)
    # Keep SDK transport chatter out of the pipeline log
    for noisy in ("azure.core.pipeline.policies.http_logging_policy", "httpx", "httpx2", "openai"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
