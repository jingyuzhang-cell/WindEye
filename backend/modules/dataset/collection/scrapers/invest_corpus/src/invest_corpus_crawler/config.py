from __future__ import annotations

from dataclasses import dataclass, field, replace
import json
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class SourceConfig:
    name: str
    start_urls: list[str]
    allowed_domains: list[str]
    include_patterns: list[str] = field(default_factory=list)
    exclude_patterns: list[str] = field(default_factory=list)
    max_pages: int = 50
    max_depth: int = 2
    delay_seconds: float = 1.0
    respect_robots: bool = True


@dataclass(frozen=True)
class CrawlConfig:
    sources: list[SourceConfig]
    user_agent: str = "InvestCorpusCrawler/0.1"
    output_dir: str = "data"
    min_text_chars: int = 250
    keywords: list[str] = field(default_factory=list)
    timeout_seconds: float = 20.0
    save_raw_files: bool = True


def load_config(path: str | Path) -> CrawlConfig:
    config_path = Path(path)
    with config_path.open("r", encoding="utf-8") as file:
        payload = json.load(file)

    sources = [_source_from_dict(item) for item in payload.get("sources", [])]
    if not sources:
        raise ValueError(f"No sources configured in {config_path}")

    return CrawlConfig(
        sources=sources,
        user_agent=payload.get("user_agent", CrawlConfig.user_agent),
        output_dir=payload.get("output_dir", CrawlConfig.output_dir),
        min_text_chars=int(payload.get("min_text_chars", CrawlConfig.min_text_chars)),
        keywords=list(payload.get("keywords", [])),
        timeout_seconds=float(payload.get("timeout_seconds", CrawlConfig.timeout_seconds)),
        save_raw_files=bool(payload.get("save_raw_files", CrawlConfig.save_raw_files)),
    )


def override_source(
    source: SourceConfig,
    *,
    max_pages: int | None = None,
    max_depth: int | None = None,
    respect_robots: bool | None = None,
) -> SourceConfig:
    updates: dict[str, Any] = {}
    if max_pages is not None:
        updates["max_pages"] = max_pages
    if max_depth is not None:
        updates["max_depth"] = max_depth
    if respect_robots is not None:
        updates["respect_robots"] = respect_robots
    return replace(source, **updates)


def _source_from_dict(payload: dict[str, Any]) -> SourceConfig:
    required = ["name", "start_urls", "allowed_domains"]
    missing = [key for key in required if key not in payload]
    if missing:
        raise ValueError(f"Source is missing required keys: {', '.join(missing)}")

    return SourceConfig(
        name=str(payload["name"]),
        start_urls=list(payload["start_urls"]),
        allowed_domains=list(payload["allowed_domains"]),
        include_patterns=list(payload.get("include_patterns", [])),
        exclude_patterns=list(payload.get("exclude_patterns", [])),
        max_pages=int(payload.get("max_pages", 50)),
        max_depth=int(payload.get("max_depth", 2)),
        delay_seconds=float(payload.get("delay_seconds", 1.0)),
        respect_robots=bool(payload.get("respect_robots", True)),
    )

