"""Run all enabled scrapers to top up library/."""
from __future__ import annotations

from rich import print as rprint

from src.config import load_config
from src.discover import refresh


def main() -> None:
    cfg = load_config()
    results = refresh(cfg)
    for source, count in results.items():
        rprint(f"  {source}: +{count} new")


if __name__ == "__main__":
    main()
