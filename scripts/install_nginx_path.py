#!/usr/bin/env python3
"""Insert deploy/nginx-memory.location.conf into an existing Nginx HTTPS server block."""
import argparse
import os
from datetime import datetime
from pathlib import Path

REPO_DIR = Path(__file__).resolve().parent.parent
DEFAULT_SNIPPET = REPO_DIR / "deploy" / "nginx-memory.location.conf"


def main() -> None:
    parser = argparse.ArgumentParser(description="Insert /memory/ location block into an Nginx config.")
    parser.add_argument("--conf", default=os.environ.get("NGINX_CONF", ""), help="Path to Nginx server conf file.")
    parser.add_argument("--snippet", default=str(DEFAULT_SNIPPET), help="Path to location snippet file.")
    parser.add_argument(
        "--anchor",
        default=os.environ.get("NGINX_LOCATION_ANCHOR", "    location / {"),
        help="Anchor line before which the location snippet is inserted.",
    )
    args = parser.parse_args()

    if not args.conf:
        raise SystemExit(
            "NGINX_CONF or --conf is required, e.g.:\n"
            "  python3 scripts/install_nginx_path.py --conf /etc/nginx/conf.d/site.conf"
        )

    conf = Path(args.conf)
    if not conf.exists():
        raise SystemExit(f"nginx config not found: {conf}")

    snippet = Path(args.snippet).read_text(encoding="utf-8")
    text = conf.read_text(encoding="utf-8")
    if "location /memory/" in text:
        print("nginx_memory_path_already_present")
        return

    if args.anchor not in text:
        raise SystemExit(
            f"anchor {args.anchor!r} not found in {conf}; pass --anchor or insert {args.snippet} manually"
        )

    backup = conf.with_suffix(conf.suffix + ".bak-" + datetime.now().strftime("%Y%m%d-%H%M%S"))
    backup.write_text(text, encoding="utf-8")
    updated = text.replace(args.anchor, snippet.rstrip() + "\n\n" + args.anchor, 1)
    conf.write_text(updated, encoding="utf-8")
    print(f"nginx_config_updated backup={backup}")


if __name__ == "__main__":
    main()
