import io

import pytest
import yt_dlp
from mutagen import MutagenError
from mutagen.id3 import ID3
from yt_dlp.utils import DownloadError

import config
from services import downloader
from services.downloader import (
    ConverterError,
    ProgressTracker,
    build_options,
    check_limits,
    check_size,
    convert,
    cover_urls,
    download_name,
    fetch_cover,
    friendly_error,
    has_own_sound,
    normalize_url,
    resolve_url,
    tag_mp3,
    validate_options,
)

VIDEO_ID = "aqz-KE-bpKQ"
JPEG = b"\xff\xd8 picture"
CANONICAL = f"https://www.youtube.com/watch?v={VIDEO_ID}"


@pytest.mark.parametrize("url", [
    CANONICAL,
    f"  http://youtube.com/watch?v={VIDEO_ID}  ",
    f"https://m.youtube.com/watch?list=PL123&v={VIDEO_ID}&t=10s",
    f"https://music.youtube.com/watch?v={VIDEO_ID}",
    f"https://youtu.be/{VIDEO_ID}?si=abc",
    f"https://www.youtube.com/shorts/{VIDEO_ID}",
    f"https://WWW.YOUTUBE.COM/live/{VIDEO_ID}",
])
def test_valid_urls_become_canonical(url):
    assert normalize_url(url) == CANONICAL


@pytest.mark.parametrize("url", [
    "",
    "not a url",
    "https://",
    "https://[bad",
    f"ftp://youtube.com/watch?v={VIDEO_ID}",
    f"file:///watch?v={VIDEO_ID}",
    f"https://example.com/watch?v={VIDEO_ID}",
    f"https://youtube.com.evil.com/watch?v={VIDEO_ID}",
    f"https://evilyoutube.com/watch?v={VIDEO_ID}",
    f"https://youtube.com@evil.com/watch?v={VIDEO_ID}",
    f"https://user@youtube.com/watch?v={VIDEO_ID}",
    f"https://youtube.com:8080/watch?v={VIDEO_ID}",
    f"https://youtube.com:bad/watch?v={VIDEO_ID}",
    "https://www.youtube.com/",
    "https://www.youtube.com/watch",
    "https://www.youtube.com/watch?v=short",
    "https://www.youtube.com/playlist?list=PL123",
    "https://youtu.be/",
    "https://www.tiktok.com/",
    "https://www.tiktok.com/@someone",
    "https://www.tiktok.com/@someone/video/abc",
    "https://www.tiktok.com/@someone/photo/7668090902816017671",
    "https://www.tiktok.com/t/",
    "https://vm.tiktok.com/",
    "https://vm.tiktok.com/a/b",
    "https://vm.tiktok.com/bad-code",
    "https://tiktok.com.evil.com/@a/video/7668090902816017671",
    "https://eviltiktok.com/@a/video/7668090902816017671",
    "https://vm.tiktok.com@evil.com/ZTR45GpSF",
])
def test_invalid_urls_are_rejected(url):
    with pytest.raises(ConverterError) as exc:
        normalize_url(url)
    assert exc.value.code == "invalid_url"


TIKTOK = "https://www.tiktok.com/@/video/7668090902816017671"


@pytest.mark.parametrize("url,expected", [
    ("https://www.tiktok.com/@some.one/video/7668090902816017671?lang=en", TIKTOK),
    ("http://m.tiktok.com/@a/video/7668090902816017671/", TIKTOK),
    (TIKTOK, TIKTOK),
    ("https://vm.tiktok.com/ZTR45GpSF", "https://vm.tiktok.com/ZTR45GpSF/"),
    ("https://VT.tiktok.com/ZSe4FqkKd/?x=1", "https://vt.tiktok.com/ZSe4FqkKd/"),
    ("https://tiktok.com/t/ZTRC5xgJp/", "https://www.tiktok.com/t/ZTRC5xgJp/"),
])
def test_tiktok_urls_become_canonical(url, expected):
    assert normalize_url(url) == expected
    assert normalize_url(expected) == expected


@pytest.fixture
def redirect(monkeypatch):
    def install(target):
        def urlopen(self, request):
            if isinstance(target, Exception):
                raise target
            response = io.BytesIO()
            response.url = target
            return response

        monkeypatch.setattr(yt_dlp.YoutubeDL, "urlopen", urlopen)

    return install


def test_share_link_leads_to_its_video(redirect):
    redirect("https://www.tiktok.com/@a.b/video/7668090902816017671?_r=1&share_id=2")
    assert resolve_url("https://vm.tiktok.com/ZTR45GpSF/") == TIKTOK


@pytest.mark.parametrize("target,code", [
    ("https://www.tiktok.com/?_r=1", "unavailable"),  # what TikTok does with a dead link
    ("https://vm.tiktok.com/ZTR45GpSF/", "unavailable"),
    ("https://evil.example/@a/video/7668090902816017671", "unavailable"),
    ("http://127.0.0.1/", "unavailable"),
    (CANONICAL, "unavailable"),
    (OSError("timed out"), "network"),
])
def test_share_link_can_only_lead_to_tiktok(redirect, target, code):
    redirect(target)
    with pytest.raises(ConverterError) as exc:
        resolve_url("https://vm.tiktok.com/ZTR45GpSF/")
    assert exc.value.code == code


def test_other_links_are_not_looked_up(redirect):
    redirect(AssertionError("no request expected"))
    assert resolve_url(CANONICAL) == CANONICAL
    assert resolve_url(TIKTOK) == TIKTOK


def tiktok_format(name, width, height, vcodec):
    return {"format_id": name, "url": "https://x/", "ext": "mp4", "width": width, "height": height,
            "vcodec": vcodec, "acodec": "aac"}


UPRIGHT = [
    {"format_id": "audio", "url": "https://x/", "ext": "m4a", "vcodec": "none", "acodec": "aac"},
    tiktok_format("download", None, None, "h264"),
    tiktok_format("small", 576, 1024, "h264"),
    tiktok_format("mid", 720, 1280, "h265"),
    tiktok_format("big", 1080, 1920, "h265"),
]


@pytest.mark.parametrize("fmt,quality,formats,expected", [
    ("mp4", "480", UPRIGHT, "small"),
    ("mp4", "720", UPRIGHT, "small"),
    ("mp4", "1080", UPRIGHT, "big"),
    ("mp4", "720", [tiktok_format("wide", 1280, 720, "h264")], "wide"),
    ("mp4", "480", [tiktok_format("big", 1080, 1920, "h265")], "big"),
    ("mp3", "192", UPRIGHT[:3], "small"),
    ("mp3", "192", UPRIGHT[:1], "audio"),
])
def test_tiktok_format_choice(tmp_path, fmt, quality, formats, expected):
    options = build_options(fmt, quality, tmp_path, tiktok=True)
    with yt_dlp.YoutubeDL(options) as ydl:
        info = {"id": "1", "title": "t", "extractor": "TikTok", "formats": [dict(f) for f in formats]}
        assert ydl.process_video_result(info, download=False)["format_id"] == expected


@pytest.mark.parametrize("info,expected", [
    ({"track": "original sound", "artist": "Me", "channel": "Me", "uploader": "me1"}, True),
    ({"track": "original sound - Me", "artist": "Me", "channel": "Me"}, True),
    ({"track": "original sound", "artist": "Someone Else", "channel": "Me"}, False),
    ({"track": "A Song", "artist": "Me", "channel": "Me"}, False),
    ({"track": "original sound"}, False),
    ({}, False),
])
def test_when_tiktoks_audio_file_is_trusted(info, expected):
    assert has_own_sound(info) is expected


def test_original_audio_is_not_converted(tmp_path):
    options = build_options("mp3", "320", tmp_path, original=True)
    assert options["postprocessors"] == [{"key": "FFmpegExtractAudio", "preferredcodec": "best"}]


def test_errors_name_the_right_site():
    assert "TikTok" in friendly_error("HTTP Error 403", TIKTOK).message
    assert "YouTube" in friendly_error("HTTP Error 403", CANONICAL).message


def test_cover_comes_from_the_right_site():
    assert cover_urls(TIKTOK, {"thumbnail": "https://cdn/x"}) == ["https://cdn/x"]
    assert cover_urls(TIKTOK, {}) == []
    assert all(VIDEO_ID in u for u in cover_urls(CANONICAL, {"thumbnail": "https://cdn/x"}))


@pytest.mark.parametrize("fmt,quality,code", [
    ("wav", "192", "invalid_format"),
    ("mp3", "720", "invalid_quality"),
    ("mp4", "192", "invalid_quality"),
])
def test_invalid_options(fmt, quality, code):
    with pytest.raises(ConverterError) as exc:
        validate_options(fmt, quality)
    assert exc.value.code == code


@pytest.mark.parametrize("raw,code", [
    ("ERROR: [youtube] x: Private video. Sign in if you've been granted access", "private"),
    ("Sign in to confirm your age. This video may be inappropriate", "age_restricted"),
    ("Sign in to confirm you're not a bot", "blocked"),
    ("unable to download video data: HTTP Error 403: Forbidden", "blocked"),
    ("This video is unavailable", "unavailable"),
    ("<urlopen error [Errno 11001] getaddrinfo failed>", "network"),
    ("[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed", "network"),
    ("Postprocessing: ffprobe and ffmpeg not found", "ffmpeg"),
    ("Your IP address is blocked from accessing this post", "unavailable"),
    ("You do not have permission to view this post. Log into an account", "private"),
    ("TikTok is requiring login for access to this content", "blocked"),
    ("something nobody has seen before", "failed"),
])
def test_friendly_errors(raw, code):
    assert friendly_error(raw).code == code


@pytest.mark.parametrize("info,code", [
    ({"duration": config.MAX_DURATION_SECONDS + 1}, "too_long"),
    ({"is_live": True}, "live"),
    ({"live_status": "is_upcoming"}, "live"),
])
def test_limits(info, code):
    with pytest.raises(ConverterError) as exc:
        check_limits(info)
    assert exc.value.code == code


def test_duration_at_limit_is_allowed():
    check_limits({"duration": config.MAX_DURATION_SECONDS})


def test_caller_can_set_a_shorter_limit():
    check_limits({"duration": 600}, 600)
    with pytest.raises(ConverterError, match="10-minute"):
        check_limits({"duration": 601}, 600)


def test_known_oversize_is_rejected_before_download(monkeypatch):
    monkeypatch.setattr(config, "MAX_FILESIZE_MB", 1)
    check_size([{"filesize": 1024 * 1024}, {}])
    with pytest.raises(ConverterError) as exc:
        check_size([{"filesize": 1024 * 1024}, {"filesize_approx": 1}])
    assert exc.value.code == "too_large"


@pytest.mark.parametrize("title", ["../../etc/passwd", 'a/b\\c:d*e?"<>|', "x" * 500, "...", "", None])
def test_download_name_is_safe(title):
    name = download_name(title, "mp3")
    assert name.endswith(".mp3") and 4 < len(name) <= 124
    assert not set(name) & set('/\\:*?"<>|')


def test_every_conversion_uses_the_same_format_sort(tmp_path):
    # Different values would leak between threads; see _base_options.
    options = [downloader._base_options()] + [
        build_options(fmt, quality, tmp_path)
        for fmt, qualities in downloader.QUALITIES.items()
        for quality in qualities
    ]
    assert all(o["format_sort"] == options[0]["format_sort"] for o in options)


def event(stream, done, total, status="downloading"):
    return {
        "status": status,
        "info_dict": {"format_id": stream},
        "downloaded_bytes": done,
        "total_bytes": total,
    }


def test_progress_is_weighted_across_streams():
    seen = []
    streams = [{"format_id": "v", "filesize": 900}, {"format_id": "a", "filesize": 100}]
    tracker = ProgressTracker(streams, seen.append)
    tracker.on_download(event("v", 450, 900))
    tracker.on_download(event("v", 900, 900, "finished"))
    tracker.on_download(event("a", 0, 100))
    tracker.on_download(event("a", 100, 100, "finished"))
    tracker.on_postprocess({"status": "started", "postprocessor": "Merger"})
    assert [p.percent for p in seen] == [45.0, 90.0, 90.0, 100.0, 100.0]
    assert seen[-1].status == "converting"


def test_download_stops_past_size_limit(monkeypatch):
    monkeypatch.setattr(config, "MAX_FILESIZE_MB", 1)
    tracker = ProgressTracker([{"format_id": "a"}], lambda _: None)
    with pytest.raises(ConverterError) as exc:
        tracker.on_download(event("a", 2 * 1024 * 1024, None))
    assert exc.value.code == "too_large"


@pytest.fixture
def fake_download(monkeypatch):
    """Replace the network call with scripted outcomes; None means success."""
    calls = []

    def install(outcomes):
        def fake(url, options, on_progress, max_seconds):
            outcome = outcomes[len(calls)]
            calls.append(url)
            if outcome:
                raise DownloadError(outcome)
            path = options["outtmpl"]["default"].replace("%(ext)s", "mp3")
            with open(path, "wb") as out:
                out.write(b"audio")
            return {"title": "A title", "uploader": "Someone"}

        monkeypatch.setattr(downloader, "_download", fake)
        monkeypatch.setattr(downloader, "RETRY_DELAY_SECONDS", 0)
        monkeypatch.setattr(downloader, "fetch_cover", lambda urls: JPEG)
        return calls

    return install


def test_refused_link_is_retried(fake_download, tmp_path):
    calls = fake_download(["HTTP Error 403: Forbidden", None])
    result = convert(CANONICAL, "mp3", "192", tmp_path / "job", lambda _: None)
    assert result.path.read_bytes().endswith(b"audio")
    assert result.filename == "A title.mp3"
    assert len(calls) == 2


@pytest.mark.parametrize("message,code,attempts", [
    ("HTTP Error 403: Forbidden", "blocked", downloader.MAX_ATTEMPTS),
    ("This video is unavailable", "unavailable", 1),
])
def test_failure_cleans_up(fake_download, tmp_path, message, code, attempts):
    calls = fake_download([message] * downloader.MAX_ATTEMPTS)
    with pytest.raises(ConverterError) as exc:
        convert(CANONICAL, "mp3", "192", tmp_path / "job", lambda _: None)
    assert exc.value.code == code
    assert len(calls) == attempts
    assert not (tmp_path / "job").exists()


def test_cleanup_works_while_the_partial_file_is_open(monkeypatch, tmp_path):
    # Windows can't delete an open file, and the exception keeps this one open.
    def fake(url, options, on_progress, max_seconds):
        partial = open(options["outtmpl"]["default"].replace("%(ext)s", "part"), "wb")
        partial.write(b"x")
        # yt-dlp's segmented downloader keeps the file in a reference cycle that includes
        # the function that raised.
        context = {"file": partial}

        def fail():
            context["self"] = context
            raise ConverterError("too_large", "message")

        context["fail"] = fail
        fail()

    monkeypatch.setattr(downloader, "_download", fake)
    with pytest.raises(ConverterError):
        convert(CANONICAL, "mp3", "192", tmp_path / "job", lambda _: None)
    assert not (tmp_path / "job").exists()


def test_tags_are_written_and_keep_the_audio(tmp_path):
    path = tmp_path / "a.mp3"
    path.write_bytes(b"audio")
    tag_mp3(path, "Café 日本", "Someone", JPEG)
    tags = ID3(path, translate=False)
    assert tags.version == (2, 3, 0)
    assert tags["TIT2"].text == ["Café 日本"]
    assert tags["TPE1"].text == ["Someone"]
    assert tags.getall("APIC")[0].data == JPEG
    assert path.read_bytes().endswith(b"audio")


def test_mp3_is_tagged_from_the_video(fake_download, tmp_path):
    fake_download([None])
    result = convert(CANONICAL, "mp3", "192", tmp_path / "job", lambda _: None)
    tags = ID3(result.path)
    assert (tags["TIT2"].text, tags["TPE1"].text) == (["A title"], ["Someone"])


def test_tagging_failure_does_not_lose_the_file(fake_download, monkeypatch, tmp_path):
    fake_download([None])

    def fail(*_):
        raise MutagenError("bad file")

    monkeypatch.setattr(downloader, "tag_mp3", fail)
    result = convert(CANONICAL, "mp3", "192", tmp_path / "job", lambda _: None)
    assert result.path.read_bytes() == b"audio"


@pytest.mark.parametrize("answers,expected", [
    ([JPEG], JPEG),
    ([OSError("404"), JPEG], JPEG),
    ([b"<html>", JPEG], JPEG),
    ([OSError("404"), OSError("404")], None),
])
def test_cover_falls_back(monkeypatch, answers, expected):
    remaining = list(answers)

    def urlopen(self, url):
        assert url.startswith(f"https://i.ytimg.com/vi/{VIDEO_ID}/")
        answer = remaining.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return io.BytesIO(answer)

    monkeypatch.setattr(yt_dlp.YoutubeDL, "urlopen", urlopen)
    assert fetch_cover(cover_urls(CANONICAL, {})) == expected
    assert remaining == []
