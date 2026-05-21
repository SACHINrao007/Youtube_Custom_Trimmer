import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from youtube_trimmer import cli


class CliTests(unittest.TestCase):
    @mock.patch("youtube_trimmer.cli.trim_video", return_value=Path("/tmp/out.mp4"))
    def test_main_success(self, _mock_trim):
        stdout = io.StringIO()
        with redirect_stdout(stdout):
            code = cli.main(["https://youtu.be/abc", "00:00:02", "00:00:05"])
        self.assertEqual(code, 0)
        self.assertIn("/tmp/out.mp4", stdout.getvalue())

    def test_main_invalid_time(self):
        stderr = io.StringIO()
        with redirect_stderr(stderr):
            code = cli.main(["https://youtu.be/abc", "bad", "5"])
        self.assertEqual(code, 1)
        self.assertIn("Invalid time format", stderr.getvalue())

    @mock.patch("youtube_trimmer.cli.trim_video", side_effect=RuntimeError("unexpected"))
    def test_main_propagates_unexpected_error(self, _mock_trim):
        with self.assertRaises(RuntimeError):
            cli.main(["https://youtu.be/abc", "1", "5"])


if __name__ == "__main__":
    unittest.main()
