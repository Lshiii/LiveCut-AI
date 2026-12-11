"""Regression coverage for the Workbench's standalone local SRT helper."""

import argparse
import contextlib
import csv
import hashlib
import importlib.util
import io
import os
import shutil
import struct
import subprocess
import tempfile
import unittest
import urllib.error
import wave
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parent.parent / "transcribe-local.py"
SPEC = importlib.util.spec_from_file_location("transcribe_local", SCRIPT)
TRANSCRIBE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(TRANSCRIBE)


class WhisperModelCacheTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="livecut-model-cache-")
        self.addCleanup(directory.cleanup)
        self.cache = Path(directory.name) / "local models"
        self.payload = b"pinned test model"
        checksum = hashlib.sha256(self.payload).hexdigest()
        self.target = self.cache / f"ggml-base-{checksum[:12]}.bin"
        model_pin = patch.multiple(TRANSCRIBE, DEFAULT_MODEL_BYTES=len(self.payload), DEFAULT_MODEL_SHA256=checksum)
        model_pin.start()
        self.addCleanup(model_pin.stop)

    def test_publishes_only_verified_bytes_and_reuses_without_network(self):
        with patch.object(TRANSCRIBE.urllib.request, "build_opener") as opener, contextlib.redirect_stdout(io.StringIO()):
            opener.return_value.open.return_value = io.BytesIO(self.payload)
            self.assertEqual(TRANSCRIBE.download_whisper_model(self.cache), self.target)
            self.assertEqual(TRANSCRIBE.download_whisper_model(self.cache), self.target)
            opener.return_value.open.assert_called_once()
            self.assertEqual(opener.return_value.open.call_args.args[0].full_url, TRANSCRIBE.DEFAULT_MODEL_URL)
        self.assertEqual(self.target.read_bytes(), self.payload)
        self.assertEqual(list(self.cache.iterdir()), [self.target])

    def test_bad_or_interrupted_download_never_publishes(self):
        for payload in (self.payload[:-1], self.payload + b"x", bytes(len(self.payload))):
            with self.subTest(payload=payload), patch.object(TRANSCRIBE.urllib.request, "build_opener") as opener, \
                    contextlib.redirect_stdout(io.StringIO()):
                opener.return_value.open.return_value = io.BytesIO(payload)
                with self.assertRaisesRegex(TRANSCRIBE.TranscriptionError, "expected size and SHA-256"):
                    TRANSCRIBE.download_whisper_model(self.cache)
                self.assertEqual(list(self.cache.iterdir()), [])
        with patch.object(TRANSCRIBE.urllib.request, "build_opener") as opener, contextlib.redirect_stdout(io.StringIO()):
            opener.return_value.open.side_effect = urllib.error.URLError("network lost")
            with self.assertRaisesRegex(TRANSCRIBE.TranscriptionError, "Could not complete"):
                TRANSCRIBE.download_whisper_model(self.cache)
        self.assertEqual(list(self.cache.iterdir()), [])

    def test_corrupt_cache_is_reported_and_concurrent_valid_publication_is_reused(self):
        self.cache.mkdir()
        self.target.write_bytes(b"existing unverified file")
        with patch.object(TRANSCRIBE.urllib.request, "build_opener") as opener:
            with self.assertRaisesRegex(TRANSCRIBE.TranscriptionError, "cached Whisper model failed verification"):
                TRANSCRIBE.download_whisper_model(self.cache)
            opener.assert_not_called()
        self.assertEqual(self.target.read_bytes(), b"existing unverified file")
        self.target.unlink()

        def competing_writer(_temporary, target):
            target.write_bytes(self.payload)
            raise FileExistsError

        with patch.object(TRANSCRIBE.urllib.request, "build_opener") as opener, \
                patch.object(TRANSCRIBE, "publish_file", side_effect=competing_writer), contextlib.redirect_stdout(io.StringIO()):
            opener.return_value.open.return_value = io.BytesIO(self.payload)
            self.assertEqual(TRANSCRIBE.download_whisper_model(self.cache), self.target)
        self.assertEqual(self.target.read_bytes(), self.payload)
        self.assertEqual(list(self.cache.iterdir()), [self.target])


class DockerTranscriptionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="livecut-docker-asr-")
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        source = root / "中文, source.mp4"
        model = root / "model weights.bin"
        source.touch()
        model.touch()
        self.output = root / "中文 subtitles.srt"
        self.args = argparse.Namespace(video=source, model=model, output=self.output, language="zh", resume=True)
        self.image_id = "sha256:" + "a" * 64

    def test_builds_once_and_uses_only_the_explicit_mounts_offline(self):
        engine = "npipe:////./pipe/dockerDesktopLinuxEngine" if os.name == "nt" else "unix:///var/run/docker.sock"
        calls = []
        cached = False

        def docker(command, **options):
            nonlocal cached
            self.assertEqual(command[:3], ["docker", "--host", engine])
            self.assertNotIn("BUILDX_BUILDER", options["env"])
            self.assertNotIn("DOCKER_HOST", options["env"])
            args = command[3:]
            calls.append(args)
            if args[0] == "info":
                return subprocess.CompletedProcess(command, 0, 'linux ["name=seccomp"]\n')
            if args[:2] == ["image", "inspect"]:
                return subprocess.CompletedProcess(command, 0 if cached else 1, self.image_id if cached else "")
            if args[0] == "build":
                self.assertEqual(options["env"]["DOCKER_BUILDKIT"], "1")
                self.assertEqual(args[:4], ["build", "-f", TRANSCRIBE.DOCKERFILE, "-t"])
                self.assertRegex(args[4], r"^livecut-local-asr:[a-f0-9]{24}$")
                self.assertEqual(args[5:], ["."])
                self.assertEqual(options["cwd"], SCRIPT.parents[1])
                cached = True
                return subprocess.CompletedProcess(command, 0)
            self.assertEqual(args[0], "run")
            self.assertEqual(args[args.index("--network") + 1], "none")
            self.assertTrue({"--rm", "--init", "--read-only", "--pull=never"} <= set(args))
            mounts = [next(csv.reader([args[index + 1]]))
                      for index, value in enumerate(args) if value == "--mount"]
            self.assertEqual(mounts, [
                ["type=bind", f"source={self.args.video.resolve()}", "target=/input/source.mp4", "readonly"],
                ["type=bind", f"source={self.args.model.resolve()}", "target=/input/model.bin", "readonly"],
                ["type=bind", f"source={self.output.parent.resolve()}", "target=/output"],
            ])
            self.assertEqual(args[args.index(self.image_id) + 1:], [
                "/input/source.mp4", "--model", "/input/model.bin", "--output",
                "/output/中文 subtitles.srt", "--language", "zh", "--resume",
            ])
            return subprocess.CompletedProcess(command, 0)

        with patch.dict(os.environ, {"DOCKER_HOST": engine, "BUILDX_BUILDER": "other"}, clear=True), \
                patch.object(TRANSCRIBE.subprocess, "run", side_effect=docker), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(TRANSCRIBE.transcribe_with_docker(self.args), 0)
            self.assertEqual(TRANSCRIBE.transcribe_with_docker(self.args), 0)
        self.assertEqual(sum(command[0] == "build" for command in calls), 1)
        self.assertEqual(sum(command[0] == "run" for command in calls), 2)

    def test_does_not_open_a_remote_engine_or_replace_an_output(self):
        with patch.dict(os.environ, {"DOCKER_HOST": "ssh://example.invalid"}, clear=True), \
                patch.object(TRANSCRIBE.subprocess, "run") as docker:
            with self.assertRaisesRegex(TRANSCRIBE.TranscriptionError, "Select a local Docker context"):
                TRANSCRIBE.transcribe_with_docker(self.args)
            self.output.write_bytes(b"existing SRT")
            with self.assertRaisesRegex(TRANSCRIBE.TranscriptionError, "already exists"):
                TRANSCRIBE.transcribe_with_docker(self.args)
            docker.assert_not_called()
        self.assertEqual(self.output.read_bytes(), b"existing SRT")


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

    def test_checkpoint_lock_rejects_contention_and_reopens_after_exit(self):
        with tempfile.TemporaryDirectory() as directory:
            checkpoint = Path(directory) / "video.srt.livecut-chunks"
            with TRANSCRIBE.checkpoint_lock(checkpoint):
                with self.assertRaisesRegex(TRANSCRIBE.TranscriptionError, "Another transcription"):
                    with TRANSCRIBE.checkpoint_lock(checkpoint):
                        self.fail("A second lock owner was admitted")
            with TRANSCRIBE.checkpoint_lock(checkpoint):
                self.assertTrue(checkpoint.is_dir())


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

    def run_resume(self, recognize, *, on_extract=None):
        whisper = self.root / "fixture-whisper"
        if not whisper.exists():
            whisper.write_bytes(b"synthetic whisper executable identity")
        self.args.whisper = str(whisper)
        self.args.resume = True
        original_run = TRANSCRIBE.run_tool

        def run(arguments, **kwargs):
            if arguments[0] != str(whisper):
                result = original_run(arguments, **kwargs)
                if on_extract and kwargs["step"] == "Audio extraction":
                    with wave.open(arguments[-1], "rb") as audio:
                        on_extract(audio.readframes(audio.getnframes()))
                return result
            wav = arguments[arguments.index("--file") + 1]
            stub = Path(arguments[arguments.index("--output-file") + 1]).with_suffix(".srt")
            with wave.open(wav, "rb") as audio:
                self.assertEqual((audio.getnchannels(), audio.getsampwidth(), audio.getframerate()), (1, 2, 16000))
                pcm = audio.readframes(audio.getnframes())
            recognize(pcm, stub)
            return b""

        with (patch.object(TRANSCRIBE, "CHUNK_SECONDS", 1),
              patch.object(TRANSCRIBE, "executable", side_effect=lambda tool: tool),
              patch.object(TRANSCRIBE, "run_tool", side_effect=run), contextlib.redirect_stdout(io.StringIO())):
            TRANSCRIBE.transcribe(self.args)

    def test_resume_skips_finished_chunk_and_keeps_original_audio_clock(self):
        self.fixture(audio=True)
        output = self.source.with_suffix(".srt")
        checkpoint = output.with_name(output.name + ".livecut-chunks")
        first = b"1\n00:00:00,510 --> 00:00:01,000\nFirst chunk.\n"
        second = b"1\n00:00:00,000 --> 00:00:00,200\nSecond chunk.\n"
        extracted = []
        attempted = []

        def interrupted(pcm, stub):
            attempted.append(pcm)
            if len(attempted) == 1:
                stub.write_bytes(first)
            else:
                stub.write_bytes(second)
                raise TRANSCRIBE.TranscriptionError("Fixture interruption.")

        with self.assertRaisesRegex(TRANSCRIBE.TranscriptionError, r"Chunk 2/2:.*Rerun the same command to resume"):
            self.run_resume(interrupted, on_extract=extracted.append)
        self.assertEqual(attempted, [extracted[0][:32000], extracted[0][32000:]])
        first_tone = next(index for index, (value,) in enumerate(struct.iter_unpack("<h", attempted[0])) if abs(value) > 256)
        self.assertGreater(first_tone, 16000 * .48)
        self.assertLess(first_tone, 16000 * .53)
        self.assertEqual((checkpoint / "chunk-01.srt").read_bytes(), first)
        self.assertFalse((checkpoint / "chunk-02.srt").exists())
        self.assertFalse(output.exists())

        retried = []

        def finish(pcm, stub):
            retried.append(pcm)
            stub.write_bytes(second)

        self.run_resume(finish, on_extract=extracted.append)
        self.assertEqual(len(extracted), 2)
        self.assertEqual(extracted[1], extracted[0])
        self.assertEqual(retried, [attempted[1]])
        self.assertEqual(output.read_bytes(),
                         first + b"\n2\n00:00:01,000 --> 00:00:01,200\nSecond chunk.\n")
        self.assertFalse(checkpoint.exists())

    def test_resume_rejects_changed_model_and_source_before_recognition(self):
        self.fixture(audio=True)
        output = self.source.with_suffix(".srt")
        checkpoint = output.with_name(output.name + ".livecut-chunks")
        first = b"1\n00:00:00,510 --> 00:00:00,910\nSaved cue.\n"
        completed_first = False

        def interrupted(pcm, stub):
            nonlocal completed_first
            if completed_first:
                raise TRANSCRIBE.TranscriptionError("Fixture interruption.")
            completed_first = True
            stub.write_bytes(first)

        with self.assertRaisesRegex(TRANSCRIBE.TranscriptionError, "Fixture interruption"):
            self.run_resume(interrupted)
        for path, change in ((self.model, b"changed model bytes"),
                             (self.source, struct.pack(">I4s4s", 12, b"free", b"test"))):
            with self.subTest(path=path.name):
                original = path.read_bytes()
                path.write_bytes(original + change)
                try:
                    with self.assertRaisesRegex(TRANSCRIBE.TranscriptionError, "different input or model"):
                        self.run_resume(lambda *_: self.fail("Changed input reached Whisper"))
                finally:
                    path.write_bytes(original)
                self.assertEqual((checkpoint / "chunk-01.srt").read_bytes(), first)
                self.assertFalse(output.exists())

    def test_resume_keeps_empty_chunk_until_nonempty_result_is_published(self):
        self.fixture(audio=True)
        output = self.source.with_suffix(".srt")
        checkpoint = output.with_name(output.name + ".livecut-chunks")
        payloads = iter((b"", b"1\n00:00:00,100 --> 00:00:00,300\nOnly cue.\n"))

        with patch.object(TRANSCRIBE, "save_srt", side_effect=TRANSCRIBE.TranscriptionError("Fixture save failure.")):
            with self.assertRaisesRegex(TRANSCRIBE.TranscriptionError, "Fixture save failure"):
                self.run_resume(lambda pcm, stub: stub.write_bytes(next(payloads)))
        self.assertFalse(output.exists())
        self.assertEqual((checkpoint / "chunk-01.srt").read_bytes(), b"")
        self.assertTrue((checkpoint / "chunk-02.srt").is_file())
        self.run_resume(lambda *_: self.fail("Completed chunks were transcribed again"))
        self.assertEqual(output.read_bytes(), b"1\n00:00:01,100 --> 00:00:01,300\nOnly cue.\n")
        self.assertFalse(checkpoint.exists())

    def test_resume_never_publishes_an_empty_transcript(self):
        self.fixture(audio=True)
        output = self.source.with_suffix(".srt")
        with self.assertRaisesRegex(TRANSCRIBE.TranscriptionError, "No subtitle cues"):
            self.run_resume(lambda pcm, stub: stub.write_bytes(b""))
        self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
