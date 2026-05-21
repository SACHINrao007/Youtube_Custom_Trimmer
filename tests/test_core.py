import tempfile
import unittest
from pathlib import Path
from unittest import mock

from youtube_trimmer.core import (
    ClipRequest,
    TrimError,
    _download_with_yt_dlp_binary,
    build_output_path,
    find_ffmpeg,
    format_timecode,
    get_media_height,
    parse_timecode,
    sanitize_filename,
    trim_local_file,
    validate_youtube_url,
)


class ParseTimecodeTests(unittest.TestCase):
    def test_parse_seconds(self):
        self.assertEqual(parse_timecode("90"), 90.0)

    def test_parse_decimal_seconds(self):
        self.assertEqual(parse_timecode("1.25"), 1.25)

    def test_parse_mm_ss(self):
        self.assertEqual(parse_timecode("02:30"), 150.0)

    def test_parse_hh_mm_ss(self):
        self.assertEqual(parse_timecode("1:02:03"), 3723.0)

    def test_reject_invalid_timestamp(self):
        with self.assertRaises(ValueError):
            parse_timecode("1:75")

    def test_reject_empty_timestamp(self):
        with self.assertRaises(ValueError):
            parse_timecode("  ")


class FormatTimecodeTests(unittest.TestCase):
    def test_format_integer_seconds(self):
        self.assertEqual(format_timecode(65), "00:01:05")

    def test_format_fractional_seconds(self):
        self.assertEqual(format_timecode(65.125), "00:01:05.125")


class UrlValidationTests(unittest.TestCase):
    def test_accept_youtube_url(self):
        self.assertEqual(
            validate_youtube_url("https://www.youtube.com/watch?v=abc"),
            "https://www.youtube.com/watch?v=abc",
        )

    def test_reject_non_youtube_url(self):
        with self.assertRaises(ValueError):
            validate_youtube_url("https://example.com/video")


class ClipRequestTests(unittest.TestCase):
    def test_duration_is_computed(self):
        request = ClipRequest(
            url="https://youtu.be/abc",
            start=5,
            end=10,
        )
        self.assertEqual(request.duration, 5)

    def test_end_must_be_greater_than_start(self):
        with self.assertRaises(ValueError):
            ClipRequest(url="https://youtu.be/abc", start=10, end=10)

    def test_output_dir_cannot_be_file(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            file_path = Path(tmp_dir) / "not_a_dir"
            file_path.write_text("x", encoding="utf-8")
            with self.assertRaises(ValueError):
                ClipRequest(
                    url="https://youtu.be/abc",
                    start=0,
                    end=5,
                    output_dir=file_path,
                )

    def test_min_height_must_be_positive(self):
        with self.assertRaises(ValueError):
            ClipRequest(
                url="https://youtu.be/abc",
                start=0,
                end=5,
                min_height=0,
            )


class FilenameTests(unittest.TestCase):
    def test_sanitize_filename(self):
        self.assertEqual(sanitize_filename("A title / with * symbols"), "A_title_with_symbols")

    def test_build_output_path_uses_custom_name(self):
        request = ClipRequest(
            url="https://youtu.be/abc",
            start=3,
            end=8,
            output_dir=Path("/tmp/demo"),
            output_name="custom_clip",
        )
        self.assertEqual(
            build_output_path(request, "ignored"),
            Path("/tmp/demo/custom_clip.mp4"),
        )

    def test_build_output_path_sanitizes_custom_name(self):
        request = ClipRequest(
            url="https://youtu.be/abc",
            start=3,
            end=8,
            output_dir=Path("/tmp/demo"),
            output_name="../custom clip",
        )
        self.assertEqual(
            build_output_path(request, "ignored"),
            Path("/tmp/demo/custom_clip.mp4"),
        )


class FfmpegTests(unittest.TestCase):
    @mock.patch("youtube_trimmer.core.shutil.which", return_value="/usr/bin/ffmpeg")
    def test_find_ffmpeg_prefers_system_binary(self, _mock_which):
        self.assertEqual(find_ffmpeg(), "/usr/bin/ffmpeg")

    @mock.patch("youtube_trimmer.core.shutil.which", return_value=None)
    @mock.patch.dict("sys.modules", {"imageio_ffmpeg": None})
    def test_find_ffmpeg_raises_when_missing(self, _mock_which):
        with self.assertRaises(TrimError):
            find_ffmpeg()

    @mock.patch("youtube_trimmer.core.subprocess.run")
    def test_trim_local_file_invokes_ffmpeg(self, mock_run):
        mock_run.return_value = mock.Mock(returncode=0, stderr="")
        output = trim_local_file(
            input_path=Path("/tmp/input.mp4"),
            output_path=Path("/tmp/output.mp4"),
            start=2,
            end=4,
            ffmpeg_path="/usr/bin/ffmpeg",
        )
        self.assertEqual(output, Path("/tmp/output.mp4"))
        command = mock_run.call_args.args[0]
        self.assertEqual(command[0], "/usr/bin/ffmpeg")
        self.assertIn("00:00:02", command)
        self.assertIn("00:00:04", command)

    @mock.patch("youtube_trimmer.core.subprocess.run")
    def test_trim_local_file_raises_on_ffmpeg_failure(self, mock_run):
        mock_run.return_value = mock.Mock(returncode=1, stderr="boom")
        with self.assertRaises(TrimError):
            trim_local_file(
                input_path=Path("/tmp/input.mp4"),
                output_path=Path("/tmp/output.mp4"),
                start=2,
                end=4,
                ffmpeg_path="/usr/bin/ffmpeg",
            )

    @mock.patch("youtube_trimmer.core.subprocess.run")
    def test_get_media_height_reads_ffprobe_json(self, mock_run):
        mock_run.return_value = mock.Mock(
            returncode=0,
            stdout='{"streams":[{"height":2160}]}',
            stderr="",
        )
        self.assertEqual(get_media_height(Path("/tmp/input.mp4")), 2160)


class YtDlpLookupTests(unittest.TestCase):
    @mock.patch.dict("sys.modules", {"yt_dlp": None})
    @mock.patch("youtube_trimmer.core.shutil.which", return_value="/opt/homebrew/bin/yt-dlp")
    def test_get_yt_dlp_falls_back_to_binary(self, _mock_which):
        from youtube_trimmer.core import _get_yt_dlp

        self.assertEqual(_get_yt_dlp(), "/opt/homebrew/bin/yt-dlp")


class YtDlpBinaryTests(unittest.TestCase):
    @mock.patch("youtube_trimmer.core.subprocess.run")
    def test_download_with_binary_requests_only_selected_section(self, mock_run):
        metadata = mock.Mock(returncode=0, stdout='{"title":"Demo"}', stderr="")
        download = mock.Mock(returncode=0, stdout="", stderr="")
        mock_run.side_effect = [metadata, download]

        with tempfile.TemporaryDirectory() as tmp_dir:
            temp_path = Path(tmp_dir)
            media_path = temp_path / "Demo.mp4"
            media_path.write_text("x", encoding="utf-8")
            request = ClipRequest(
                url="https://www.youtube.com/watch?v=abc",
                start=0,
                end=45,
            )
            title, downloaded_path = _download_with_yt_dlp_binary(
                yt_dlp_binary="/opt/homebrew/bin/yt-dlp",
                request=request,
                ffmpeg_path="/opt/homebrew/bin/ffmpeg",
                temp_dir=temp_path,
            )

        self.assertEqual(title, "Demo")
        self.assertEqual(downloaded_path, media_path)
        command = mock_run.call_args_list[1].args[0]
        self.assertIn("--download-sections", command)
        self.assertIn("*00:00:00-00:00:45", command)

    @mock.patch("youtube_trimmer.core.subprocess.run")
    def test_download_with_binary_retries_with_android_client(self, mock_run):
        metadata = mock.Mock(returncode=0, stdout='{"title":"Demo"}', stderr="")
        first_download = mock.Mock(returncode=1, stdout="", stderr="primary failed")
        second_download = mock.Mock(returncode=0, stdout="", stderr="")
        mock_run.side_effect = [metadata, first_download, second_download]

        with tempfile.TemporaryDirectory() as tmp_dir:
            temp_path = Path(tmp_dir)
            media_path = temp_path / "Demo.mp4"
            media_path.write_text("x", encoding="utf-8")
            request = ClipRequest(
                url="https://www.youtube.com/watch?v=abc",
                start=0,
                end=45,
            )
            _download_with_yt_dlp_binary(
                yt_dlp_binary="/opt/homebrew/bin/yt-dlp",
                request=request,
                ffmpeg_path="/opt/homebrew/bin/ffmpeg",
                temp_dir=temp_path,
            )

        fallback_command = mock_run.call_args_list[2].args[0]
        self.assertIn("--extractor-args", fallback_command)
        self.assertIn("youtube:player_client=android;formats=missing_pot", fallback_command)

    @mock.patch("youtube_trimmer.core.subprocess.run")
    def test_download_with_binary_uses_po_token_when_provided(self, mock_run):
        metadata = mock.Mock(returncode=0, stdout='{"title":"Demo"}', stderr="")
        first_download = mock.Mock(returncode=1, stdout="", stderr="primary failed")
        second_download = mock.Mock(returncode=0, stdout="", stderr="")
        mock_run.side_effect = [metadata, first_download, second_download]

        with tempfile.TemporaryDirectory() as tmp_dir:
            temp_path = Path(tmp_dir)
            media_path = temp_path / "Demo.mp4"
            media_path.write_text("x", encoding="utf-8")
            request = ClipRequest(
                url="https://www.youtube.com/watch?v=abc",
                start=0,
                end=45,
                po_token="secret-token",
            )
            _download_with_yt_dlp_binary(
                yt_dlp_binary="/opt/homebrew/bin/yt-dlp",
                request=request,
                ffmpeg_path="/opt/homebrew/bin/ffmpeg",
                temp_dir=temp_path,
            )

        fallback_command = mock_run.call_args_list[2].args[0]
        self.assertIn("youtube:player_client=android;po_token=android.gvs+secret-token", fallback_command)


if __name__ == "__main__":
    unittest.main()
