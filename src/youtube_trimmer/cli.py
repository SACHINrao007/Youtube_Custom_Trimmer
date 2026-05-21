"""Command-line interface for the YouTube trimmer app."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .core import ClipRequest, TrimError, parse_timecode, trim_video


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Download and trim a YouTube video segment at the highest available quality."
    )
    parser.add_argument("url", help="YouTube video URL.")
    parser.add_argument("start", help="Clip start time in seconds, MM:SS, or HH:MM:SS.")
    parser.add_argument("end", help="Clip end time in seconds, MM:SS, or HH:MM:SS.")
    parser.add_argument(
        "-o",
        "--output-dir",
        default="downloads",
        help="Directory for the final trimmed clip.",
    )
    parser.add_argument(
        "-n",
        "--name",
        default=None,
        help="Optional output filename without extension.",
    )
    parser.add_argument(
        "--min-height",
        type=int,
        default=1080,
        help="Only keep the clip if the final video height is at least this value. Default: 1080.",
    )
    parser.add_argument(
        "--po-token",
        default=None,
        help="Optional YouTube Android GVS PO token for premium/direct high-quality streams.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        request = ClipRequest(
            url=args.url,
            start=parse_timecode(args.start),
            end=parse_timecode(args.end),
            output_dir=Path(args.output_dir),
            output_name=args.name,
            min_height=args.min_height,
            po_token=args.po_token,
        )
        output_path = trim_video(request)
    except (TrimError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print(f"Saved trimmed clip to: {output_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
