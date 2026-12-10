"""Regression coverage for the Workbench's standalone local SRT helper."""

import argparse
import contextlib
import importlib.util
import io
import shutil
import struct
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parent.parent / "transcribe-local.py"
SPEC = importlib.util.spec_from_file_location("transcribe_local", SCRIPT)
TRANSCRIBE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(TRANSCRIBE)


class SubtitleValidationTests(unittest.TestCase):
    def test_renumbers_utf8_and_rounds_only_the_final_tick(self):
        incoming = ("\ufeff4\r\n00:00:00.300 --> 00:00:01.005\r\n 你好呀！ \r\n\r\n"
                    "8\r\n00:00:01,005 --> 00:00:02,200\r\nSecond cue.\r\n").encode()
        expected = ("1\n00:00:00,300 --> 00:00:01,005\n你好呀！\n\n"
                    "2\n00:00:01,005 --> 00:00:02,181\nSecond cue.\n").encode()
        self.assertEqual(TRANSCRIBE.checked_srt(incoming, 2181), (expected, 2))

    def test_reports_bad_subtitles(self):
        for bad, reason in (
            (b"", "No subtitle cues"),
            (b"\xff", "UTF-8"),
            (b"1\n00:00:00,000 --> 00:00:00,999\nBad\0text\n", "control characters"),
            (b"1\n00:99:00,000 --> 00:00:00,999\nhi\n", "invalid timestamp"),
            (b"1\n00:00:00,000 --> 00:00:02,021\nhi\n", "outside"),
            (b"1\n00:00:02,000 --> 00:00:02,020\nhi\n", "outside"),
            (b"1\n00:00:00,000 --> 00:00:02,000\nhi\n\n2\n00:00:01,500 --> 00:00:01,800\nhi\n", "overlaps"),
            (b"1\n00:00:00,500 --> 00:00:00,500\nhi\n", "no playback range"),
            (b"1\n00:00:00,000 --> 00:00:01,000\nhi\n2\n00:00:01,100 --> 00:00:01,800\nthere\n", "missing a separator"),
            (("1\n00:00:00,000 --> 00:00:00,999\n" + "𐀀" * 1001).encode(), "2,000 characters"),
            (b" " * (1024 * 1024 + 1), "1 MiB"),
        ):
            with self.subTest(reason=reason), self.assertRaisesRegex(TRANSCRIBE.TranscriptionError, reason):
                TRANSCRIBE.checked_srt(bad, 2000)

    def test_cue_count_limit(self):
        cue = b"1\n00:00:00,000 --> 00:00:01,000\nhello\n\n"
        with self.assertRaisesRegex(TRANSCRIBE.TranscriptionError, "10,000 cues"):
            TRANSCRIBE.checked_srt(cue * 10_001, 2000)

    def test_does_not_replace_an_existing_destination(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "video.srt"
            TRANSCRIBE.save_srt(target, b"existing")
            with self.assertRaisesRegex(TRANSCRIBE.TranscriptionError, "already exists"):
                TRANSCRIBE.save_srt(target, b"new")
            self.assertEqual(target.read_bytes(), b"existing")
            self.assertEqual(list(Path(directory).iterdir()), [target])

    def test_media_limit_checks_exact_duration_before_rounding(self):
        stream_info = b'{"streams":[{"codec_type":"audio"},{"codec_type":"video"}],"format":{"duration":"9000"}}'
        with patch.object(TRANSCRIBE, "run_tool", return_value=stream_info):
            self.assertEqual(TRANSCRIBE.probe_duration("ffprobe", Path("video.mp4")), 9_000_000)
        with patch.object(TRANSCRIBE, "run_tool", return_value=stream_info.replace(b'"9000"', b'"9000.0001"')):
            with self.assertRaisesRegex(TRANSCRIBE.TranscriptionError, "150-minute"):
                TRANSCRIBE.probe_duration("ffprobe", Path("video.mp4"))


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg is not available")
class AudioClockTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="livecut-srt-qa-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.source = self.root / "sample video.mp4"
        self.model = self.root / "model weights.bin"
        self.model.write_bytes(b"synthetic fixture")
        self.args = argparse.Namespace(video=self.source, model=self.model, output=None,
                                       ffmpeg="ffmpeg", ffprobe="ffprobe", whisper="fixture-whisper", language="en")

    def fixture(self, *, audio: bool):
        command = ["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi",
                   "-i", "color=c=black:s=32x32:r=10:d=2"]
        if audio:
            command += ["-itsoffset", "0.50375", "-f", "lavfi", "-i", "sine=frequency=600:sample_rate=48000:d=1",
                        "-f", "lavfi", "-i", "sine=frequency=1100:sample_rate=48000:d=2",
                        "-map", "0:v:0", "-map", "1:a:0", "-map", "2:a:0", "-c:a", "aac"]
        TRANSCRIBE.run_tool([*command, "-c:v", "mpeg4", str(self.source)], step="Build fixture", seconds=20)

    def test_first_audio_stream_keeps_its_leading_offset_and_publication_is_atomic(self):
        self.fixture(audio=True)
        original_run = TRANSCRIBE.run_tool
        original_executable = TRANSCRIBE.executable

        def executable(tool):
            return tool if tool == "fixture-whisper" else original_executable(tool)

        def run(arguments, **kwargs):
            if arguments[0] != "fixture-whisper":
                return original_run(arguments, **kwargs)
            wav = arguments[arguments.index("--file") + 1]
            with wave.open(wav, "rb") as audio:
                self.assertEqual((audio.getnchannels(), audio.getsampwidth(), audio.getframerate()), (1, 2, 16000))
                pcm = list(struct.iter_unpack("<h", audio.readframes(audio.getnframes())))
            first_tone = next(index for index, value in enumerate(pcm) if abs(value[0]) > 256)
            self.assertGreater(first_tone, 16000 * .48)
            self.assertLess(first_tone, 16000 * .53)
            self.assertEqual(arguments[arguments.index("--model") + 1], str(self.model))
            self.assertIn("--no-gpu", arguments)
            stub = Path(arguments[arguments.index("--output-file") + 1]).with_suffix(".srt")
            stub.write_text("1\n00:00:00,510 --> 00:00:01,500\nExample speech.\n", encoding="utf-8")

        with (patch.object(TRANSCRIBE, "executable", side_effect=executable),
              patch.object(TRANSCRIBE, "run_tool", side_effect=run), contextlib.redirect_stdout(io.StringIO())):
            TRANSCRIBE.transcribe(self.args)
        self.assertEqual(self.source.with_suffix(".srt").read_bytes(),
                         b"1\n00:00:00,510 --> 00:00:01,500\nExample speech.\n")

    def test_no_audio_never_dispatches_whisper_or_leaves_srt(self):
        self.fixture(audio=False)
        with patch.object(TRANSCRIBE, "executable", side_effect=lambda tool: tool):
            with self.assertRaisesRegex(TRANSCRIBE.TranscriptionError, "video track and an audio track"):
                TRANSCRIBE.transcribe(self.args)
        self.assertFalse(self.source.with_suffix(".srt").exists())

    def test_missing_or_invalid_tool_output_never_becomes_a_published_srt(self):
        self.fixture(audio=True)
        original_run = TRANSCRIBE.run_tool

        for payload, reason in ((None, "did not create an SRT"), (b"not an SRT", "invalid timestamp")):
            def run(arguments, **kwargs):
                if arguments[0] != "fixture-whisper":
                    return original_run(arguments, **kwargs)
                if payload is not None:
                    stub = Path(arguments[arguments.index("--output-file") + 1]).with_suffix(".srt")
                    stub.write_bytes(payload)

            with (self.subTest(reason=reason), patch.object(TRANSCRIBE, "executable", side_effect=lambda tool: tool),
                  patch.object(TRANSCRIBE, "run_tool", side_effect=run), contextlib.redirect_stdout(io.StringIO())):
                with self.assertRaisesRegex(TRANSCRIBE.TranscriptionError, reason):
                    TRANSCRIBE.transcribe(self.args)
            self.assertFalse(self.source.with_suffix(".srt").exists())


if __name__ == "__main__":
    unittest.main()
