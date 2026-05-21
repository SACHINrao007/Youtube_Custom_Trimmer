# YouTube Trimmer

A small Python CLI app that downloads a YouTube video at the best available quality and exports only the clip between your chosen start and end times.

## Features

- Accepts a YouTube link plus `start` and `end` timestamps.
- Supports timestamps in `seconds`, `MM:SS`, or `HH:MM:SS`.
- Downloads the highest available quality through `yt-dlp`.
- Trims the final clip into an `.mp4` file.
- Validates common edge cases before downloading.

## Install

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

The app needs `ffmpeg`. It will use:

1. A system `ffmpeg` if one is installed.
2. The `imageio-ffmpeg` bundled binary otherwise.

## Usage

```bash
youtube-trimmer "https://www.youtube.com/watch?v=VIDEO_ID" 00:01:00 00:01:30
```

Optional flags:

```bash
youtube-trimmer "https://youtu.be/VIDEO_ID" 90 120 --output-dir clips --name intro_clip
```

Quality controls:

```bash
youtube-trimmer "https://www.youtube.com/watch?v=VIDEO_ID" 0 45 --min-height 1080
youtube-trimmer "https://www.youtube.com/watch?v=VIDEO_ID" 0 45 --min-height 2160 --po-token YOUR_ANDROID_GVS_PO_TOKEN
```

- By default, the app now requires the final clip to be at least `1080p`.
- If YouTube only allows low-quality fallback streams, the app fails instead of silently saving a poor-quality clip.
- For some videos, true premium partial downloads require a YouTube Android `GVS PO token`.

## Running Tests

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

## Notes

- The local environment where this project was created did not have `yt-dlp` or `ffmpeg` preinstalled, so the included tests focus on validation and workflow edge cases rather than a live YouTube download.
- If a video is unavailable, age-restricted, or blocked in your region, `yt-dlp` will surface that error at runtime.
