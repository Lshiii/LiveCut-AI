"""Optional authored YouTube captions; no new HTTP transport or credential source."""

import hashlib
import re
import time
from http.cookiejar import DefaultCookiePolicy
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

MAX_SUBTITLE_BYTES = 1024 * 1024
SUBTITLE_FILE = "source.subtitle"
_LANGUAGE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def subtitle_descriptor(value):
    """Validate the exact, credential-free journal/header descriptor."""
    if (not isinstance(value, dict) or set(value) != {"format", "language", "sha256", "size_bytes"}
            or value["format"] not in ("srt", "vtt") or not isinstance(value["language"], str)
            or not 2 <= len(value["language"]) <= 35 or not _LANGUAGE.fullmatch(value["language"])
            or not isinstance(value["sha256"], str) or not re.fullmatch(r"[a-f0-9]{64}", value["sha256"])
            or type(value["size_bytes"]) is not int or not 1 <= value["size_bytes"] <= MAX_SUBTITLE_BYTES):
        raise ValueError("Invalid linked subtitle descriptor")
    return dict(value)


def _timedtext(url, video_id, language, format):
    parsed = urlsplit(url)
    if (len(url) > 16_384 or parsed.scheme != "https" or parsed.hostname not in {"www.youtube.com", "youtube.com"}
            or parsed.path != "/api/timedtext" or parsed.port not in (None, 443)
            or parsed.username or parsed.password or parsed.fragment):
        raise ValueError
    query = parse_qs(parsed.query, keep_blank_values=True, strict_parsing=True)
    if (any(len(values) != 1 for values in query.values()) or query.get("v") != [video_id]
            or query.get("lang", [""])[0].lower() != language or query.get("fmt") != [format]
            or "tlang" in query or query.get("kind", [""])[0] not in ("", "standard")
            or query.get("caps") == ["asr"]):
        raise ValueError
    # Alternate formats of one track may differ only in fmt; multiple original tracks are ambiguous.
    return parsed.hostname, parsed.path, tuple(sorted((key, values[0]) for key, values in query.items() if key != "fmt"))


def _single_track(info, source_url):
    video_id = parse_qs(urlsplit(source_url).query).get("v", [None])[0]
    subtitles = info.get("subtitles")
    if (info.get("extractor_key") != "Youtube" or not isinstance(video_id, str)
            or not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id) or info.get("id") != video_id
            or not isinstance(subtitles, dict) or len(subtitles) != 1):
        return None
    language, rows = next(iter(subtitles.items()))
    if (not isinstance(language, str) or not 2 <= len(language) <= 35
            or not _LANGUAGE.fullmatch(language.lower()) or language.lower().endswith("-orig")
            or not isinstance(rows, list) or not 1 <= len(rows) <= 32):
        return None
    language = language.lower()
    tracks, candidates = set(), []
    for row in rows:
        if not isinstance(row, dict) or row.get("ext") not in ("srt", "vtt"):
            continue
        try:
            key = _timedtext(row["url"], video_id, language, row["ext"])
        except (ValueError, TypeError, KeyError, AttributeError):
            return None
        tracks.add(key)
        candidates.append(row)
    if len(tracks) != 1 or not candidates:
        return None
    selected = min(candidates, key=lambda row: row["ext"] != "vtt")
    return video_id, language, selected["ext"], selected["url"]


class _NoCookies(DefaultCookiePolicy):
    def set_ok(self, *args):
        return False

    def return_ok(self, *args):
        return False


def _valid_bytes(data, format):
    text = data.decode("utf-8-sig")
    if not text.strip() or any(ord(char) < 32 and char not in "\r\n\t" for char in text):
        raise ValueError
    first = text.replace("\r\n", "\n").split("\n", 1)[0]
    if format == "vtt" and not re.fullmatch(r"WEBVTT(?:[ \t].*)?", first):
        raise ValueError
    if format == "srt" and not re.match(r"(?:[0-9]+\r?\n)?[0-9]{2,4}:[0-5][0-9]:[0-5][0-9][,.][0-9]{3} +-->", text):
        raise ValueError


def optional_subtitle(ydl, info, source_url, directory, request_type):
    """Use the caller's guarded UrllibRH, with a separate non-persistent, empty cookie jar."""
    path = Path(directory) / SUBTITLE_FILE
    try:
        selected = _single_track(info, source_url)
        if selected is None:
            return None
        from yt_dlp.cookies import YoutubeDLCookieJar

        video_id, language, format, url = selected
        request = request_type(url, headers={"Accept": "text/vtt,application/x-subrip,text/plain"},
            extensions={"timeout": 5, "cookiejar": YoutubeDLCookieJar(policy=_NoCookies())})
        deadline, chunks, size = time.monotonic() + 10, [], 0
        with ydl.urlopen(request) as response:
            _timedtext(response.url, video_id, language, format)
            length = response.headers.get("Content-Length")
            if length and (not length.isdigit() or not 1 <= int(length) <= MAX_SUBTITLE_BYTES):
                return None
            while True:
                if time.monotonic() >= deadline:
                    return None
                chunk = response.read(min(64 * 1024, MAX_SUBTITLE_BYTES + 1 - size))
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_SUBTITLE_BYTES:
                    return None
                chunks.append(chunk)
        data = b"".join(chunks)
        _valid_bytes(data, format)
        descriptor = subtitle_descriptor({"format": format, "language": language,
            "sha256": hashlib.sha256(data).hexdigest(), "size_bytes": len(data)})
        with path.open("xb") as output:
            output.write(data)
        return descriptor
    except Exception:
        # A missing, blocked, malformed or unavailable caption never changes the media result.
        return None


def verified_subtitle(value, directory):
    """Recheck child bytes before the final video completion can publish a descriptor."""
    descriptor = subtitle_descriptor(value)
    path = Path(directory) / SUBTITLE_FILE
    if path.is_symlink() or not path.is_file() or path.stat().st_size != descriptor["size_bytes"]:
        raise ValueError("Invalid linked subtitle file")
    with path.open("rb") as source:
        data = source.read(MAX_SUBTITLE_BYTES + 1)
    if len(data) != descriptor["size_bytes"] or hashlib.sha256(data).hexdigest() != descriptor["sha256"]:
        raise ValueError("Linked subtitle bytes changed")
    _valid_bytes(data, descriptor["format"])
    return descriptor
