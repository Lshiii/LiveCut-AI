"""Opt-in SenseVoiceSmall CPU weights, converted by the sherpa-onnx project.

Original model by Alibaba Group, FunAudioLLM / FunASR team.
https://huggingface.co/FunAudioLLM/SenseVoiceSmall
https://github.com/QwenAudio/SenseVoice/blob/995f3f014d60436dd3f0272b1cad4daa6a46d35c/MODEL_LICENSE.md
"""

import hashlib
import http.client
import os
import shutil
import sys
import tarfile
import tempfile
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

from .asr import ASRError

PACKAGE = "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17"
CACHE = Path("~/.cache/livecut-ai") / PACKAGE
URL = f"https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/{PACKAGE}.tar.bz2"
ARCHIVE_BYTES = 163_002_883
ARCHIVE_SHA = "7d1efa2138a65b0b488df37f8b89e3d91a60676e416f515b952358d83dfd347e"
FILES = {
    "model.int8.onnx": (239_233_841, "c71f0ce00bec95b07744e116345e33d8cbbe08cef896382cf907bf4b51a2cd51"),
    "tokens.txt": (315_894, "f449eb28dc567533d7fa59be34e2abca8784f771850c78a47fb731a31429a1dc"),
}
RUNTIME = "2.0.4"


class _ReleaseRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        url = urlsplit(newurl)
        if (url.scheme != "https" or url.netloc not in
                {"github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com"}):
            raise ASRError("MODEL_DOWNLOAD_FAILED", "Unexpected release location")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def model_ready(directory: Path) -> bool:
    if directory.is_symlink() or (directory.exists() and not directory.is_dir()):
        raise ASRError("INVALID_MODEL", "Use a private directory for the speech model")
    missing = False
    for name, (size, sha) in FILES.items():
        file = directory / name
        if not file.exists() and not file.is_symlink():
            missing = True
            continue
        if file.is_file() and not file.is_symlink() and file.stat().st_size == size:
            with file.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() == sha:
                    continue
        raise ASRError("INVALID_MODEL", f"{name} did not pass verification. Use a fresh --model-dir")
    return not missing


def _download(path: Path) -> None:
    opener = urllib.request.build_opener(_ReleaseRedirect())
    request = urllib.request.Request(URL, headers={"User-Agent": "LiveCut-AI/local-speech"})
    digest = hashlib.sha256()
    size = 0
    deadline = time.monotonic() + 900
    with path.open("xb") as target, opener.open(request, timeout=45) as response:
        while size <= ARCHIVE_BYTES:
            if time.monotonic() >= deadline:
                raise TimeoutError
            block = response.read1(min(1024 * 1024, ARCHIVE_BYTES + 1 - size))
            if not block:
                break
            digest.update(block)
            target.write(block)
            if (size + len(block)) // 2**24 != size // 2**24:
                print(f"Downloaded {(size + len(block)) // 2**20} / 156 MiB", file=sys.stderr, flush=True)
            size += len(block)
    if size != ARCHIVE_BYTES or digest.hexdigest() != ARCHIVE_SHA:
        raise ASRError("INVALID_MODEL", "The model archive is incomplete or changed. No weights were installed")


def _unpack(archive: Path, staging: Path) -> None:
    with tarfile.open(archive, "r|bz2") as stream:
        for member in stream:
            name = member.name.removeprefix(PACKAGE + "/")
            if name not in FILES or member.name != PACKAGE + "/" + name:
                continue
            if not member.isfile() or member.size != FILES[name][0]:
                raise ASRError("INVALID_MODEL", "Unexpected model archive contents")
            with stream.extractfile(member) as data, (staging / name).open("xb") as output:
                shutil.copyfileobj(data, output)
    if not model_ready(staging):
        raise ASRError("INVALID_MODEL", "Missing weights in model archive")


def prepare_model(directory: Path, download: bool) -> None:
    if model_ready(directory):
        return
    if not download:
        raise ASRError("MODEL_REQUIRED", "Use --download-model once or supply a verified --model-dir")
    print("Downloading SenseVoiceSmall by Alibaba Group FunAudioLLM / FunASR via sherpa-onnx (156 MiB)…",
          file=sys.stderr, flush=True)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        with tempfile.TemporaryDirectory(dir=directory) as tmp:
            staging = Path(tmp)
            archive = staging / "speech.tar.bz2"
            _download(archive)
            _unpack(archive, staging)
            for name in FILES:
                try:
                    os.link(staging / name, directory / name)
                except FileExistsError:
                    pass
    except (OSError, ValueError, http.client.HTTPException, tarfile.TarError):
        raise ASRError("MODEL_DOWNLOAD_FAILED",
                       "Check network and disk space, or use a manually prepared --model-dir") from None
    if not model_ready(directory):
        raise ASRError("INVALID_MODEL", "Model directory changed. Use a fresh --model-dir")


def dependencies():
    try:
        import numpy
        import sherpa_onnx
    except (ImportError, OSError):
        return None
    if sherpa_onnx.__version__ != RUNTIME:
        return None
    return numpy, sherpa_onnx


def recognizer(directory: Path, language: str, modules):
    _, sherpa = modules
    try:
        return sherpa.OfflineRecognizer.from_sense_voice(
            model=str(directory / "model.int8.onnx"), tokens=str(directory / "tokens.txt"),
            num_threads=4, provider="cpu", language=language, use_itn=True,
        )
    except (ValueError, OSError, RuntimeError):
        raise ASRError("MODEL_LOAD_FAILED", "The local CPU recognizer could not start") from None
