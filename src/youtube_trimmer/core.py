"""Core business logic for downloading and trimming YouTube clips."""

from __future__ import annotations

import dataclasses
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse


class TrimError(RuntimeError):
    """Raised when the trim workflow fails."""


TIMESTAMP_PATTERN = re.compile(r"^(?:(\d+):)?([0-5]?\d):([0-5]?\d)$")
SECONDS_PATTERN = re.compile(r"^\d+(?:\.\d+)?$")
SAFE_FILENAME_PATTERN = re.compile(r"[^A-Za-z0-9._-]+")
BEST_FORMAT_SELECTOR = (
    "bestvideo[protocol!=m3u8]+bestaudio[protocol!=m3u8]/"
    "best[protocol!=m3u8]/"
    "bv*+ba/b"
)
ANDROID_FALLBACK_FORMAT_SELECTOR = "best[ext=mp4][protocol=https]/best[protocol=https]/best"
ANDROID_DIRECT_FORMAT_SELECTOR = (
    "bestvideo[protocol=https][height>=1080]+bestaudio[protocol=https]/"
    "best[protocol=https][height>=1080]"
)


def parse_timecode(raw_value: str) -> float:
    """Parse a timestamp in seconds, MM:SS, or HH:MM:SS format."""
    value = raw_value.strip()
    if not value:
        raise ValueError("Time value cannot be empty.")

    if SECONDS_PATTERN.fullmatch(value):
        seconds = float(value)
        if seconds < 0:
            raise ValueError("Time value cannot be negative.")
        return seconds

    match = TIMESTAMP_PATTERN.fullmatch(value)
    if not match:
        raise ValueError(
            "Invalid time format. Use seconds, MM:SS, or HH:MM:SS."
        )

    hours_text, minutes_text, seconds_text = match.groups()
    hours = int(hours_text or 0)
    minutes = int(minutes_text)
    seconds = int(seconds_text)
    return float((hours * 3600) + (minutes * 60) + seconds)


def format_timecode(seconds: float) -> str:
    """Format seconds for ffmpeg."""
    if seconds < 0:
        raise ValueError("Time cannot be negative.")
    whole_seconds = int(seconds)
    fraction = seconds - whole_seconds
    hours, remainder = divmod(whole_seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    base = f"{hours:02d}:{minutes:02d}:{secs:02d}"
    if fraction:
        millis = int(round(fraction * 1000))
        if millis == 1000:
            whole_seconds += 1
            hours, remainder = divmod(whole_seconds, 3600)
            minutes, secs = divmod(remainder, 60)
            base = f"{hours:02d}:{minutes:02d}:{secs:02d}"
            millis = 0
        return f"{base}.{millis:03d}"
    return base


def sanitize_filename(value: str, fallback: str = "clip") -> str:
    """Create a filesystem-safe filename stem."""
    cleaned = SAFE_FILENAME_PATTERN.sub("_", value).strip("._-")
    return cleaned or fallback


def validate_youtube_url(url: str) -> str:
    """Ensure the URL looks like a supported YouTube URL."""
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("URL must start with http:// or https://.")
    if parsed.netloc.lower() not in {
        "youtube.com",
        "www.youtube.com",
        "m.youtube.com",
        "youtu.be",
    }:
        raise ValueError("URL must point to youtube.com or youtu.be.")
    return url.strip()


def find_ffmpeg() -> str:
    """Locate an ffmpeg executable."""
    system_ffmpeg = shutil.which("ffmpeg")
    if system_ffmpeg:
        return system_ffmpeg

    try:
        import imageio_ffmpeg
    except ImportError as exc:
        raise TrimError(
            "ffmpeg was not found. Install ffmpeg or add imageio-ffmpeg."
        ) from exc

    return imageio_ffmpeg.get_ffmpeg_exe()


@dataclasses.dataclass(frozen=True)
class ClipRequest:
    """User-provided trim parameters."""

    url: str
    start: float
    end: float
    output_dir: Path = dataclasses.field(default_factory=lambda: Path.cwd() / "downloads")
    output_name: Optional[str] = None
    min_height: int = 1080
    po_token: Optional[str] = None

    def __post_init__(self) -> None:
        validated_url = validate_youtube_url(self.url)
        if self.start < 0 or self.end < 0:
            raise ValueError("Start and end times must be non-negative.")
        if self.end <= self.start:
            raise ValueError("End time must be greater than start time.")
        if self.min_height <= 0:
            raise ValueError("Minimum height must be greater than zero.")
        output_dir = Path(self.output_dir)
        if output_dir.exists() and not output_dir.is_dir():
            raise ValueError("Output directory path must be a directory.")
        object.__setattr__(self, "url", validated_url)
        object.__setattr__(self, "output_dir", output_dir)

    @property
    def duration(self) -> float:
        return self.end - self.start


def build_output_path(request: ClipRequest, title: str) -> Path:
    """Construct the final output path."""
    if request.output_name:
        stem = sanitize_filename(request.output_name)
    else:
        stem = f"{sanitize_filename(title)}_{int(request.start)}_{int(request.end)}"
    return request.output_dir / f"{stem}.mp4"


def trim_local_file(
    input_path: Path,
    output_path: Path,
    start: float,
    end: float,
    ffmpeg_path: Optional[str] = None,
) -> Path:
    """Trim a local media file with ffmpeg."""
    ffmpeg_executable = ffmpeg_path or find_ffmpeg()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    command = [
        ffmpeg_executable,
        "-y",
        "-ss",
        format_timecode(start),
        "-to",
        format_timecode(end),
        "-i",
        str(input_path),
        "-c:v",
        "copy",
        "-c:a",
        "copy",
        str(output_path),
    ]
    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise TrimError(result.stderr.strip() or "ffmpeg failed to trim the clip.")
    return output_path


def get_media_height(input_path: Path, ffprobe_path: str = "ffprobe") -> Optional[int]:
    """Return the primary video stream height, if available."""
    command = [
        ffprobe_path,
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=height",
        "-of",
        "json",
        str(input_path),
    ]
    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        return None
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError:
        return None
    streams = payload.get("streams") or []
    if not streams:
        return None
    height = streams[0].get("height")
    return int(height) if height is not None else None


def _get_yt_dlp() -> object:
    try:
        import yt_dlp
    except ImportError as exc:
        yt_dlp_binary = shutil.which("yt-dlp")
        if yt_dlp_binary:
            return yt_dlp_binary
        raise TrimError(
            "yt-dlp is not installed. Install the Python package or the yt-dlp binary."
        ) from exc
    return yt_dlp


def _download_with_yt_dlp_binary(
    yt_dlp_binary: str,
    request: ClipRequest,
    ffmpeg_path: str,
    temp_dir: Path,
) -> tuple[str, Path]:
    metadata_command = [
        yt_dlp_binary,
        "--dump-json",
        "--no-playlist",
        request.url,
    ]
    metadata_result = subprocess.run(
        metadata_command,
        capture_output=True,
        text=True,
        check=False,
    )
    if metadata_result.returncode != 0:
        raise TrimError(metadata_result.stderr.strip() or "yt-dlp failed to fetch video metadata.")

    try:
        info = json.loads(metadata_result.stdout)
    except json.JSONDecodeError as exc:
        raise TrimError("yt-dlp returned unreadable metadata.") from exc

    output_template = str(temp_dir / "%(title)s.%(ext)s")
    download_command = [
        yt_dlp_binary,
        "--no-playlist",
        "-f",
        BEST_FORMAT_SELECTOR,
        "--download-sections",
        f"*{format_timecode(request.start)}-{format_timecode(request.end)}",
        "--force-keyframes-at-cuts",
        "--merge-output-format",
        "mp4",
        "--ffmpeg-location",
        ffmpeg_path,
        "-o",
        output_template,
        request.url,
    ]
    download_result = subprocess.run(
        download_command,
        capture_output=True,
        text=True,
        check=False,
    )
    if download_result.returncode != 0:
        extractor_args = "youtube:player_client=android"
        if request.po_token:
            extractor_args = f"{extractor_args};po_token=android.gvs+{request.po_token}"
        else:
            extractor_args = f"{extractor_args};formats=missing_pot"
        fallback_command = [
            yt_dlp_binary,
            "--extractor-args",
            extractor_args,
            "--no-playlist",
            "-f",
            ANDROID_DIRECT_FORMAT_SELECTOR,
            "--download-sections",
            f"*{format_timecode(request.start)}-{format_timecode(request.end)}",
            "--force-keyframes-at-cuts",
            "--merge-output-format",
            "mp4",
            "--ffmpeg-location",
            ffmpeg_path,
            "-o",
            output_template,
            request.url,
        ]
        download_result = subprocess.run(
            fallback_command,
            capture_output=True,
            text=True,
            check=False,
        )
        if download_result.returncode != 0 and not request.po_token:
            low_quality_fallback = [
                yt_dlp_binary,
                "--extractor-args",
                "youtube:player_client=android",
                "--no-playlist",
                "-f",
                ANDROID_FALLBACK_FORMAT_SELECTOR,
                "--download-sections",
                f"*{format_timecode(request.start)}-{format_timecode(request.end)}",
                "--force-keyframes-at-cuts",
                "--merge-output-format",
                "mp4",
                "--ffmpeg-location",
                ffmpeg_path,
                "-o",
                output_template,
                request.url,
            ]
            download_result = subprocess.run(
                low_quality_fallback,
                capture_output=True,
                text=True,
                check=False,
            )
        if download_result.returncode != 0:
            raise TrimError(download_result.stderr.strip() or "yt-dlp failed to download the video.")

    matches = sorted(path for path in temp_dir.glob("*") if path.is_file())
    if not matches:
        raise TrimError("yt-dlp did not produce a media file.")

    title = info.get("title") or "clip"
    return title, matches[0]


def trim_video(request: ClipRequest) -> Path:
    """Download the best quality version of a YouTube video and trim it."""
    yt_dlp_or_binary = _get_yt_dlp()
    ffmpeg_path = find_ffmpeg()
    request.output_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="youtube-trimmer-") as tmp_dir:
        temp_dir = Path(tmp_dir)
        if isinstance(yt_dlp_or_binary, str):
            title, downloaded_path = _download_with_yt_dlp_binary(
                yt_dlp_binary=yt_dlp_or_binary,
                request=request,
                ffmpeg_path=ffmpeg_path,
                temp_dir=temp_dir,
            )
        else:
            yt_dlp = yt_dlp_or_binary
            output_template = str(temp_dir / "%(title)s.%(ext)s")
            options = {
                "format": BEST_FORMAT_SELECTOR,
                "outtmpl": output_template,
                "merge_output_format": "mp4",
                "quiet": True,
                "noplaylist": True,
                "ffmpeg_location": ffmpeg_path,
            }

            with yt_dlp.YoutubeDL(options) as downloader:
                info = downloader.extract_info(request.url, download=True)
                title = info.get("title") or "clip"
                downloaded_path = Path(downloader.prepare_filename(info))
                if downloaded_path.suffix.lower() != ".mp4":
                    candidate = downloaded_path.with_suffix(".mp4")
                    if candidate.exists():
                        downloaded_path = candidate
                if not downloaded_path.exists():
                    matches = sorted(temp_dir.glob("*"))
                    if not matches:
                        raise TrimError("yt-dlp did not produce a media file.")
                    downloaded_path = matches[0]

        output_path = build_output_path(request, title)
        final_path = trim_local_file(
            input_path=downloaded_path,
            output_path=output_path,
            start=request.start,
            end=request.end,
            ffmpeg_path=ffmpeg_path,
        )
        height = get_media_height(final_path)
        if height is None:
            raise TrimError("Could not verify the downloaded clip quality.")
        if height < request.min_height:
            raise TrimError(
                f"Downloaded clip quality is only {height}p, below the required minimum of {request.min_height}p."
            )
        return final_path
