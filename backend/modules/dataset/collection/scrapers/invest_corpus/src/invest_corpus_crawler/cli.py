from __future__ import annotations

import argparse
import json
from pathlib import Path

from .config import CrawlConfig, load_config, override_source
from .crawler import CorpusCrawler


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "export":
        export_text(Path(args.input), Path(args.output))
        return 0

    config = load_config(args.config)
    selected_sources = select_sources(config, args.source, args.max_pages, args.max_depth, args.no_robots)
    crawler = CorpusCrawler(config, output_dir=args.output_dir)
    stats = crawler.run(selected_sources, dry_run=args.dry_run)
    print(json.dumps({"stats": stats.by_source, "total": stats.__dict__ | {"by_source": stats.by_source}}, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Crawl investment research/advisory corpus sources.")
    subparsers = parser.add_subparsers(dest="command")

    parser.add_argument("--config", default="configs/sources.example.json", help="Path to JSON source config.")
    parser.add_argument("--output-dir", default=None, help="Directory for corpus.jsonl and logs.")
    parser.add_argument("--source", action="append", help="Source name to crawl. Repeat for multiple sources.")
    parser.add_argument("--max-pages", type=int, default=None, help="Override max pages per selected source.")
    parser.add_argument("--max-depth", type=int, default=None, help="Override max crawl depth per selected source.")
    parser.add_argument("--no-robots", action="store_true", help="Disable robots.txt checks.")
    parser.add_argument("--dry-run", action="store_true", help="Print candidate start URLs without fetching.")

    export_parser = subparsers.add_parser("export", help="Export JSONL corpus to plain text.")
    export_parser.add_argument("--input", default="data/corpus.jsonl")
    export_parser.add_argument("--output", default="data/corpus.txt")

    return parser


def select_sources(
    config: CrawlConfig,
    names: list[str] | None,
    max_pages: int | None,
    max_depth: int | None,
    no_robots: bool,
):
    sources = config.sources
    if names:
        wanted = set(names)
        sources = [source for source in sources if source.name in wanted]
        missing = wanted - {source.name for source in sources}
        if missing:
            raise SystemExit(f"Unknown source(s): {', '.join(sorted(missing))}")

    respect_robots = False if no_robots else None
    return [
        override_source(
            source,
            max_pages=max_pages,
            max_depth=max_depth,
            respect_robots=respect_robots,
        )
        for source in sources
    ]


def export_text(input_path: Path, output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with input_path.open("r", encoding="utf-8") as src, output_path.open("w", encoding="utf-8") as dst:
        for line in src:
            record = json.loads(line)
            title = record.get("title") or ""
            url = record.get("url") or ""
            text = record.get("text") or ""
            dst.write(f"# {title}\n")
            dst.write(f"{url}\n\n")
            dst.write(text.strip())
            dst.write("\n\n")
            count += 1
    print(f"Exported {count} records to {output_path}")

