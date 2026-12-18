"""Core media inspection, streaming lookup, downloading, audio extraction, and clipping engine."""

from __future__ import annotations

import atexit
import json
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

BASE_DIR = Path(__file__).resolve().parent
DOWNLOADS_DIR = BASE_DIR / "downloads"
DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)
COOKIES_DIR = BASE_DIR / ".cookies_tmp"
COOKIES_DIR.mkdir(parents=True, exist_ok=True)

CLOUD_MODE = os.environ.get("CLOUD_MODE", "0") == "1"
ALLOWED_COOKIES_BROWSERS = {"", "chrome", "edge", "firefox", "brave", "opera"}
SUPPORTED_AUDIO_FORMATS = {"mp3", "m4a", "wav"}
SUPPORTED_QUALITIES = {"best", "2160", "1440", "1080", "720", "480", "360"}

PREVIEW_CACHE: dict[str, dict[str, Any]] = {}
PREVIEW_LOCK = threading.Lock()
PREVIEW_TTL_SECONDS = 3600

JOBS: dict[str, dict[str, Any]] = {}
JOBS_LOCK = threading.Lock()

STREAM_JOBS: dict[str, dict[str, Any]] = {}
STREAM_JOBS_LOCK = threading.Lock()
STREAM_TTL_SECONDS = 1800

PROGRESS_RE = re.compile(r"\[download\]\s+(\d+(?:\.\d+)?)%")


def resolve_binary(name: str) -> str:
    """Resolve binary path via PATH or common Windows install locations."""
    found = shutil.which(name)
    if found:
        return found

    if name in {"ffmpeg", "ffprobe"}:
        winget_root = Path.home() / "AppData" / "Local" / "Microsoft" / "WinGet" / "Packages"
        if winget_root.exists():
            matches = list(winget_root.glob(f"Gyan.FFmpeg*/**/bin/{name}.exe"))
            if matches:
                return str(matches[0])

    if name == "cloudflared":
        for candidate in (
            r"C:\Program Files (x86)\cloudflared\cloudflared.exe",
            r"C:\Program Files\cloudflared\cloudflared.exe",
        ):
            if Path(candidate).is_file():
                return candidate

    if name == "ssh":
        candidate = r"C:\Windows\System32\OpenSSH\ssh.exe"
        if Path(candidate).is_file():
            return candidate

    if name == "tailscale":
        for candidate in (
            r"C:\Program Files\Tailscale\tailscale.exe",
            r"C:\Program Files (x86)\Tailscale\tailscale.exe",
        ):
            if Path(candidate).is_file():
                return candidate

    return name


YTDLP_BIN = resolve_binary("yt-dlp")
FFMPEG_BIN = resolve_binary("ffmpeg")
NODE_BIN = shutil.which("node") or shutil.which("nodejs")
CLOUDFLARED_BIN = resolve_binary("cloudflared")
SSH_BIN = resolve_binary("ssh")

TUNNEL_LOCK = threading.Lock()
LHR_URL_RE = re.compile(r"https://[a-z0-9.-]+\.lhr\.life")
CF_URL_RE = re.compile(r"https://(?!api\.)[a-z0-9-]+\.trycloudflare\.com")
TUNNEL_STATE: dict[str, Any] = {
    "proc": None,
    "status": "stopped",
    "url": None,
    "error": None,
}


def detect_platform(url: str) -> str | None:
    """Validate and classify a URL as 'youtube' or 'instagram'."""
    try:
        parsed = urlparse(url.strip())
    except ValueError:
        return None

    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None

    host = parsed.netloc.lower().split(":")[0]
    if host.startswith("www."):
        host = host[4:]
    if host.startswith("m."):
        host = host[2:]

    if host in {"youtube.com", "youtu.be", "youtube-nocookie.com", "music.youtube.com"}:
        return "youtube"
    if host in {"instagram.com", "instagr.am"}:
        return "instagram"
    return None


def sanitize_filename(name: str, max_len: int = 80) -> str:
    """Convert a media title into a safe Windows filename stem."""
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", name or "media")
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    if not cleaned:
        cleaned = "media"
    return cleaned[:max_len].rstrip(" .")


def format_timestamp_tag(seconds: float) -> str:
    """Format seconds into a compact filename-safe timestamp like 10s or 1m05s."""
    total = max(0.0, float(seconds))
    mins = int(total // 60)
    secs = total - mins * 60
    if mins > 0:
        if abs(secs - round(secs)) < 0.05:
            return f"{mins}m{int(round(secs)):02d}s"
        return f"{mins}m{secs:04.1f}s"
    if abs(secs - round(secs)) < 0.05:
        return f"{int(round(secs))}s"
    return f"{secs:.1f}s"


def _prune_preview_cache() -> None:
    now = time.time()
    with PREVIEW_LOCK:
        expired = [k for k, v in PREVIEW_CACHE.items() if now - v["created_at"] > PREVIEW_TTL_SECONDS]
        for k in expired:
            PREVIEW_CACHE.pop(k, None)


def get_preview_entry(token: str) -> dict[str, Any] | None:
    """Retrieve cached preview stream info by token."""
    _prune_preview_cache()
    with PREVIEW_LOCK:
        return PREVIEW_CACHE.get(token)


def _pick_preview_stream(info: dict[str, Any]) -> tuple[str | None, dict[str, str]]:
    """Select the best progressive MP4 format with both video and audio for browser preview."""
    formats = info.get("formats") or []
    progressive_mp4 = [
        f
        for f in formats
        if f.get("url")
        and f.get("ext") == "mp4"
        and f.get("vcodec") not in (None, "none")
        and f.get("acodec") not in (None, "none")
        and f.get("protocol", "").startswith("http")
    ]

    if progressive_mp4:
        progressive_mp4.sort(key=lambda f: (f.get("height") or 0, f.get("tbr") or 0), reverse=True)
        # Prefer 720p or 360p for snappy scrubbing if 1080p progressive exists, otherwise highest progressive
        preferred = next((f for f in progressive_mp4 if (f.get("height") or 0) <= 720), progressive_mp4[0])
        return preferred["url"], dict(preferred.get("http_headers") or {})

    # Fallback: any progressive http format
    progressive_any = [
        f
        for f in formats
        if f.get("url")
        and f.get("vcodec") not in (None, "none")
        and f.get("acodec") not in (None, "none")
        and f.get("protocol", "").startswith("http")
    ]
    if progressive_any:
        progressive_any.sort(key=lambda f: (f.get("height") or 0, f.get("tbr") or 0), reverse=True)
        chosen = progressive_any[0]
        return chosen["url"], dict(chosen.get("http_headers") or {})

    if info.get("url") and str(info.get("protocol", "")).startswith("http"):
        return info["url"], dict(info.get("http_headers") or {})

    return None, {}


def _estimate_format_bytes(fmt: dict[str, Any] | None, duration: float) -> int:
    if not fmt:
        return 0
    exact = fmt.get("filesize") or fmt.get("filesize_approx")
    if exact and exact > 0:
        return int(exact)
    rate_kbps = fmt.get("tbr") or fmt.get("vbr") or fmt.get("abr") or 0
    if rate_kbps > 0 and duration > 0:
        return int(rate_kbps * 125 * duration)
    return 0


def format_size_approx(size_bytes: int) -> str:
    if not size_bytes or size_bytes <= 0:
        return ""
    kb = size_bytes / 1024
    if kb < 1024:
        return f"~{max(1, round(kb))} KB"
    mb = kb / 1024
    if mb < 10:
        return f"~{mb:.1f} MB"
    if mb < 1024:
        return f"~{round(mb)} MB"
    return f"~{mb / 1024:.2f} GB"


def _pick_best_audio_format(formats: list[dict[str, Any]]) -> dict[str, Any] | None:
    audio_only = [
        f for f in formats
        if f.get("acodec") not in (None, "none") and f.get("vcodec") in (None, "none")
    ]
    if not audio_only:
        return None
    audio_only.sort(
        key=lambda f: (1 if f.get("ext") == "m4a" else 0, f.get("abr") or f.get("tbr") or 0),
        reverse=True,
    )
    return audio_only[0]


def _pick_video_for_height(formats: list[dict[str, Any]], max_height: int | None) -> dict[str, Any] | None:
    candidates = [
        f for f in formats
        if f.get("height") and f.get("vcodec") not in (None, "none")
        and (max_height is None or int(f["height"]) <= max_height)
    ]
    if not candidates:
        return None
    candidates.sort(
        key=lambda f: (
            int(f.get("height") or 0),
            1 if str(f.get("vcodec") or "").startswith("avc") else 0,
            1 if f.get("ext") == "mp4" else 0,
            f.get("tbr") or 0,
        ),
        reverse=True,
    )
    return candidates[0]


def _extract_available_qualities(info: dict[str, Any]) -> list[dict[str, Any]]:
    """Build sorted video quality options with estimated MB file sizes."""
    formats = info.get("formats") or []
    duration = float(info.get("duration") or 0)
    heights = {
        int(f["height"])
        for f in formats
        if f.get("height") and f.get("vcodec") not in (None, "none")
    }

    presets = [
        ("best", "Best Available (Auto Max)", None),
        ("2160", "4K Ultra HD (2160p)", 2160),
        ("1440", "2K QHD (1440p)", 1440),
        ("1080", "Full HD (1080p)", 1080),
        ("720", "HD (720p)", 720),
        ("480", "SD (480p)", 480),
        ("360", "Data Saver (360p)", 360),
    ]

    if not heights:
        return [
            {"value": "best", "label": "Best Available (Auto Max)", "base_label": "Best Available (Auto Max)", "size_bytes": 0, "size_label": ""},
            {"value": "1080", "label": "Full HD (1080p)", "base_label": "Full HD (1080p)", "size_bytes": 0, "size_label": ""},
            {"value": "720", "label": "HD (720p)", "base_label": "HD (720p)", "size_bytes": 0, "size_label": ""},
        ]

    best_audio = _pick_best_audio_format(formats)
    audio_bytes = _estimate_format_bytes(best_audio, duration)

    max_h = max(heights)
    options: list[dict[str, Any]] = []
    for val, base_label, target_h in presets:
        if target_h is not None and target_h > max_h and val not in {"1080", "720"}:
            continue

        chosen = _pick_video_for_height(formats, target_h)
        size_bytes = 0
        if chosen:
            v_bytes = _estimate_format_bytes(chosen, duration)
            if v_bytes > 0:
                has_audio = chosen.get("acodec") not in (None, "none")
                size_bytes = v_bytes if has_audio else (v_bytes + audio_bytes)

        size_label = format_size_approx(size_bytes)
        display_label = f"{base_label} — {size_label}" if size_label else base_label
        options.append({
            "value": val,
            "label": display_label,
            "base_label": base_label,
            "size_bytes": size_bytes,
            "size_label": size_label,
        })
    return options


def _estimate_audio_sizes(info: dict[str, Any]) -> dict[str, int]:
    duration = float(info.get("duration") or 0)
    if duration <= 0:
        return {"mp3": 0, "m4a": 0, "wav": 0}
    formats = info.get("formats") or []
    best_audio = _pick_best_audio_format(formats)
    m4a_bytes = _estimate_format_bytes(best_audio, duration) or int(192 * 125 * duration)
    mp3_bytes = int(256 * 125 * duration)
    wav_bytes = int(176400 * duration)
    return {"mp3": mp3_bytes, "m4a": m4a_bytes, "wav": wav_bytes}


def _safe_cookie_path(cookie_token: str) -> Path | None:
    if not cookie_token or not re.fullmatch(r"[a-f0-9]{16,64}", cookie_token):
        return None
    target = (COOKIES_DIR / f"{cookie_token}.txt").resolve()
    if target.parent != COOKIES_DIR.resolve():
        return None
    return target


def save_cookies_txt(content: str, cookie_token: str = "") -> str:
    """Save uploaded Netscape cookies.txt content to a temporary token-scoped file."""
    cleaned = (content or "").strip()
    if not cleaned:
        raise ValueError("Cookies content is empty.")
    if len(cleaned.encode("utf-8", errors="ignore")) > 512 * 1024:
        raise ValueError("Cookies file is too large (max 512 KB).")

    token = cookie_token if _safe_cookie_path(cookie_token) else uuid.uuid4().hex
    path = _safe_cookie_path(token)
    assert path is not None
    path.write_text(cleaned + "\n", encoding="utf-8")
    return token


def resolve_cookies_file(cookie_token: str) -> Path | None:
    path = _safe_cookie_path(cookie_token)
    if path and path.is_file():
        return path
    return None


def delete_cookies_file(cookie_token: str) -> bool:
    path = _safe_cookie_path(cookie_token)
    if path and path.is_file():
        path.unlink()
        return True
    return False


def cleanup_stale_files(max_age_seconds: int = 1800) -> int:
    """Remove temporary downloads and expired cookies older than max_age_seconds."""
    now = time.time()
    removed = 0
    for folder, ttl in ((DOWNLOADS_DIR, max_age_seconds), (COOKIES_DIR, 86400)):
        if not folder.exists():
            continue
        for item in folder.iterdir():
            if item.is_file():
                try:
                    if now - item.stat().st_mtime > ttl:
                        item.unlink()
                        removed += 1
                except OSError:
                    pass
    return removed


def schedule_file_cleanup(filename: str, delay_seconds: int = 30) -> None:
    """Delete a downloaded file after a short delay so mobile/browser transfers complete."""
    def _delete() -> None:
        time.sleep(max(1, delay_seconds))
        target = resolve_downloaded_file(filename)
        if target:
            try:
                target.unlink()
            except OSError:
                pass

    threading.Thread(target=_delete, daemon=True).start()


def _base_ytdlp_cmd(cookies_browser: str, cookie_token: str = "", extra_args: list[str] | None = None) -> list[str]:
    cmd = [YTDLP_BIN, "--no-playlist", "--no-warnings", "-4", "--socket-timeout", "15"]
    if FFMPEG_BIN and os.path.sep in FFMPEG_BIN:
        cmd.extend(["--ffmpeg-location", str(Path(FFMPEG_BIN).parent)])
    if NODE_BIN:
        cmd.extend(["--js-runtimes", f"node:{NODE_BIN}"])
    cookie_path = resolve_cookies_file(cookie_token)
    if cookie_path:
        cmd.extend(["--cookies", str(cookie_path)])
    elif not CLOUD_MODE and cookies_browser and cookies_browser in ALLOWED_COOKIES_BROWSERS:
        cmd.extend(["--cookies-from-browser", cookies_browser])
    if extra_args:
        cmd.extend(extra_args)
    return cmd


def _run_inspect_cmd(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def _is_cookie_db_error(err_text: str) -> bool:
    lower = (err_text or "").lower()
    return (
        ("could not copy" in lower and "cookie" in lower)
        or "dpapi" in lower
        or "app-bound" in lower
        or "failed to decrypt" in lower
    )


def inspect_media(url: str, cookies_browser: str = "", cookie_token: str = "") -> dict[str, Any]:
    """Fetch video metadata and a temporary stream token without downloading the whole file."""
    platform = detect_platform(url)
    if not platform:
        raise ValueError("Please enter a valid YouTube or Instagram link.")

    if CLOUD_MODE:
        cleanup_stale_files()

    clean_url = url.strip()
    cmd = _base_ytdlp_cmd(cookies_browser, cookie_token=cookie_token) + ["--dump-single-json", clean_url]
    proc = _run_inspect_cmd(cmd)

    # If Windows browser locks its cookie DB (e.g. Chrome is open), retry cleanly without browser cookies
    if proc.returncode != 0 and cookies_browser and _is_cookie_db_error(proc.stderr or proc.stdout or ""):
        proc_no_cookie = _run_inspect_cmd(_base_ytdlp_cmd("", cookie_token=cookie_token) + ["--dump-single-json", clean_url])
        if proc_no_cookie.returncode == 0:
            proc = proc_no_cookie
            cookies_browser = ""

    # Fallback to android/tv/web player clients if default YouTube client fails
    if proc.returncode != 0 and platform == "youtube":
        first_err = (proc.stderr or proc.stdout or "").lower()
        if "player response" in first_err or "unable to extract" in first_err or "sign in" in first_err:
            fallback_cmd = _base_ytdlp_cmd(
                cookies_browser,
                cookie_token=cookie_token,
                extra_args=["--extractor-args", "youtube:player_client=android,tv,web"],
            ) + ["--dump-single-json", clean_url]
            proc_fb = _run_inspect_cmd(fallback_cmd)
            if proc_fb.returncode == 0:
                proc = proc_fb

    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "Failed to inspect URL.").strip()
        if _is_cookie_db_error(err):
            raise RuntimeError(
                "Your browser locks its cookie database while open on Windows. "
                "Switch 'Browser Cookies' to 'None (Public links)' for public videos, or use cookies.txt / Firefox for private links."
            )
        if (
            "cookies" in err.lower()
            or "login" in err.lower()
            or "sign in" in err.lower()
            or "bot" in err.lower()
            or "player response" in err.lower()
        ):
            hint = (
                "Tip: Click 'cookies.txt (Optional)' above and paste/upload your browser cookies.txt."
                if CLOUD_MODE
                else "Tip: For private/login-gated content, upload cookies.txt or use Firefox in 'Browser Cookies'."
            )
            raise RuntimeError(f"{err}\n\n{hint}")
        raise RuntimeError(err.splitlines()[-1] if err else "Could not fetch media metadata.")

    raw = proc.stdout.strip()
    if not raw:
        raise RuntimeError("No metadata returned for this URL.")

    info = json.loads(raw)
    # Handle single-entry playlist wrappers (common on Instagram carousels)
    if info.get("_type") == "playlist" and info.get("entries"):
        first_entry = next((e for e in info["entries"] if e), None)
        if first_entry:
            info = first_entry

    stream_url, stream_headers = _pick_preview_stream(info)
    preview_token = None
    if stream_url:
        _prune_preview_cache()
        preview_token = uuid.uuid4().hex
        with PREVIEW_LOCK:
            PREVIEW_CACHE[preview_token] = {
                "url": stream_url,
                "headers": stream_headers,
                "created_at": time.time(),
            }

    duration = float(info.get("duration") or 0)
    return {
        "platform": platform,
        "id": info.get("id") or "",
        "title": info.get("title") or info.get("fulltitle") or "Untitled Media",
        "uploader": info.get("uploader") or info.get("channel") or info.get("uploader_id") or "",
        "duration": duration,
        "thumbnail": info.get("thumbnail") or "",
        "qualities": _extract_available_qualities(info),
        "audio_sizes": _estimate_audio_sizes(info),
        "preview_url": f"/api/stream/{preview_token}" if preview_token else None,
        "webpage_url": info.get("webpage_url") or url.strip(),
    }


def _update_job(job_id: str, **fields: Any) -> None:
    with JOBS_LOCK:
        if job_id in JOBS:
            JOBS[job_id].update(fields)


def get_job(job_id: str) -> dict[str, Any] | None:
    """Return a copy of job state."""
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        return dict(job) if job else None


def _build_format_selector(quality: str) -> str:
    if quality == "best":
        return "bestvideo+bestaudio/best"
    return (
        f"bestvideo[height<={quality}][ext=mp4]+bestaudio[ext=m4a]/"
        f"bestvideo[height<={quality}]+bestaudio/"
        f"best[height<={quality}]/best"
    )


def _unique_output_stem(base_stem: str, ext: str) -> Path:
    candidate = DOWNLOADS_DIR / f"{base_stem}.{ext}"
    if not candidate.exists():
        return DOWNLOADS_DIR / base_stem
    counter = 2
    while (DOWNLOADS_DIR / f"{base_stem}_{counter}.{ext}").exists():
        counter += 1
    return DOWNLOADS_DIR / f"{base_stem}_{counter}"


def _exec_ytdlp_download(
    job_id: str,
    cmd: list[str],
    audio_format: str,
    clip_enabled: bool,
) -> tuple[int, str]:
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )

    last_lines: list[str] = []
    assert proc.stdout is not None
    for raw_line in proc.stdout:
        line = raw_line.strip()
        if not line:
            continue
        last_lines.append(line)
        if len(last_lines) > 25:
            last_lines.pop(0)

        match = PROGRESS_RE.search(line)
        if match:
            pct = float(match.group(1))
            mapped = 12.0 + (pct * 0.78)
            _update_job(job_id, progress=round(mapped, 1), stage=f"Downloading... {pct:.1f}%")
        elif "[Merger]" in line or "[VideoRemuxer]" in line:
            _update_job(job_id, status="processing", progress=92.0, stage="Merging Full HD video & audio...")
        elif "[ExtractAudio]" in line:
            _update_job(job_id, status="processing", progress=92.0, stage=f"Converting to {audio_format.upper()} voice...")
        elif "ffmpeg" in line.lower() and clip_enabled:
            _update_job(job_id, status="processing", progress=90.0, stage="Trimming exact clip...")

    rc = proc.wait()
    return rc, "\n".join(last_lines[-6:])


def _run_download_worker(job_id: str, params: dict[str, Any]) -> None:
    url = params["url"]
    mode = params["mode"]
    quality = params["quality"]
    audio_format = params["audio_format"]
    clip_enabled = params["clip_enabled"]
    start_time = params["start_time"]
    end_time = params["end_time"]
    cookies_browser = params["cookies_browser"]
    cookie_token = params.get("cookie_token", "")
    title = params.get("title") or "media"

    try:
        _update_job(job_id, status="downloading", progress=5.0, stage="Preparing download...")

        safe_title = sanitize_filename(title)
        if clip_enabled:
            clip_tag = f"_clip_{format_timestamp_tag(start_time)}-{format_timestamp_tag(end_time)}"
        else:
            clip_tag = ""

        if mode == "audio":
            target_ext = audio_format
            quality_tag = "_voice"
        else:
            target_ext = "mp4"
            quality_tag = "_best" if quality == "best" else f"_{quality}p"

        stem_path = _unique_output_stem(f"{safe_title}{quality_tag}{clip_tag}", target_ext)
        output_template = f"{stem_path}.%(ext)s"

        tail_args = ["--newline"]
        if mode == "audio":
            tail_args.extend([
                "-f", "bestaudio/best",
                "-x",
                "--audio-format", audio_format,
                "--audio-quality", "0",
            ])
        else:
            tail_args.extend([
                "-f", _build_format_selector(quality),
                "-S", "res,vcodec:h264,acodec:m4a",
                "--merge-output-format", "mp4",
            ])

        if clip_enabled:
            tail_args.extend([
                "--download-sections", f"*{start_time:.2f}-{end_time:.2f}",
                "--force-keyframes-at-cuts",
            ])

        tail_args.extend(["-o", output_template, url])

        _update_job(
            job_id,
            stage="Clipping & converting..." if clip_enabled else ("Extracting voice audio..." if mode == "audio" else "Downloading video..."),
            progress=12.0,
        )

        cmd = _base_ytdlp_cmd(cookies_browser, cookie_token=cookie_token) + tail_args
        rc, err_tail = _exec_ytdlp_download(job_id, cmd, audio_format, clip_enabled)

        # Recover automatically if Windows browser (Chrome/Edge) locked its cookie DB
        if rc != 0 and cookies_browser and _is_cookie_db_error(err_tail):
            _update_job(job_id, stage="Browser cookie DB locked; retrying without browser cookies...", progress=12.0)
            no_cookie_cmd = _base_ytdlp_cmd("", cookie_token=cookie_token) + tail_args
            rc, err_tail = _exec_ytdlp_download(job_id, no_cookie_cmd, audio_format, clip_enabled)
            if rc == 0:
                cookies_browser = ""

        if rc != 0 and detect_platform(url) == "youtube":
            lower_err = err_tail.lower()
            if (
                "player response" in lower_err
                or "unable to extract" in lower_err
                or "sign in" in lower_err
                or "403" in lower_err
                or "forbidden" in lower_err
            ):
                _update_job(job_id, stage="Retrying with mobile YouTube client...", progress=12.0)
                fb_cmd = _base_ytdlp_cmd(
                    cookies_browser,
                    cookie_token=cookie_token,
                    extra_args=["--extractor-args", "youtube:player_client=android,tv,web"],
                ) + tail_args
                rc, err_tail = _exec_ytdlp_download(job_id, fb_cmd, audio_format, clip_enabled)

        if rc != 0:
            if _is_cookie_db_error(err_tail):
                raise RuntimeError(
                    "Your browser locked its cookie database while open on Windows. "
                    "Set 'Browser Cookies' to 'None (Public links)' for public videos, or upload cookies.txt for private videos."
                )
            raise RuntimeError(err_tail or f"yt-dlp exited with code {rc}")

        final_file = Path(f"{stem_path}.{target_ext}")
        if not final_file.exists():
            # Search for matching stem in case yt-dlp emitted a different extension
            candidates = sorted(DOWNLOADS_DIR.glob(f"{stem_path.name}.*"), key=lambda p: p.stat().st_mtime, reverse=True)
            if not candidates:
                raise RuntimeError("Download finished, but output file could not be located.")
            final_file = candidates[0]

        size_bytes = final_file.stat().st_size
        _update_job(
            job_id,
            status="completed",
            progress=100.0,
            stage="Ready!",
            filename=final_file.name,
            file_size=size_bytes,
            download_url=f"/api/download/{job_id}",
        )
    except Exception as exc:
        _update_job(
            job_id,
            status="error",
            stage="Failed",
            error=str(exc),
        )


def _validate_download_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalize download/stream parameters."""
    url = (payload.get("url") or "").strip()
    if not detect_platform(url):
        raise ValueError("Please provide a valid YouTube or Instagram URL.")

    mode = payload.get("mode", "video")
    if mode not in {"video", "audio"}:
        raise ValueError("Mode must be 'video' or 'audio'.")

    quality = str(payload.get("quality", "1080"))
    if quality not in SUPPORTED_QUALITIES:
        quality = "1080"

    audio_format = str(payload.get("audio_format", "mp3")).lower()
    if audio_format not in SUPPORTED_AUDIO_FORMATS:
        audio_format = "mp3"

    cookies_browser = str(payload.get("cookies_browser", "")).lower().strip()
    if cookies_browser not in ALLOWED_COOKIES_BROWSERS:
        cookies_browser = ""

    cookie_token = str(payload.get("cookie_token", "")).strip()
    auto_clean = bool(payload.get("auto_clean", CLOUD_MODE))

    clip_enabled = bool(payload.get("clip_enabled", False))
    start_time = float(payload.get("start_time") or 0)
    end_time = float(payload.get("end_time") or 0)

    if clip_enabled:
        if start_time < 0 or end_time <= start_time:
            raise ValueError("Clip end time must be greater than start time.")
        if end_time - start_time < 0.5:
            raise ValueError("Clip duration must be at least 0.5 seconds.")

    return {
        "url": url,
        "mode": mode,
        "quality": quality,
        "audio_format": audio_format,
        "clip_enabled": clip_enabled,
        "start_time": start_time,
        "end_time": end_time,
        "cookies_browser": cookies_browser,
        "cookie_token": cookie_token,
        "auto_clean": auto_clean,
        "title": str(payload.get("title") or "media"),
    }


def start_download_job(payload: dict[str, Any]) -> str:
    """Validate download parameters, register job, and start background worker."""
    params = _validate_download_payload(payload)
    auto_clean = params.pop("auto_clean")

    if CLOUD_MODE:
        cleanup_stale_files()

    job_id = uuid.uuid4().hex
    with JOBS_LOCK:
        JOBS[job_id] = {
            "job_id": job_id,
            "status": "queued",
            "progress": 0.0,
            "stage": "Queued...",
            "filename": None,
            "file_size": None,
            "download_url": None,
            "auto_clean": auto_clean,
            "error": None,
            "created_at": time.time(),
        }

    thread = threading.Thread(target=_run_download_worker, args=(job_id, params), daemon=True)
    thread.start()
    return job_id


def _build_output_filename(params: dict[str, Any]) -> tuple[str, str]:
    safe_title = sanitize_filename(params.get("title") or "media")
    clip_tag = (
        f"_clip_{format_timestamp_tag(params['start_time'])}-{format_timestamp_tag(params['end_time'])}"
        if params["clip_enabled"]
        else ""
    )
    if params["mode"] == "audio":
        ext = params["audio_format"]
        tag = "_voice"
        mime = {"mp3": "audio/mpeg", "m4a": "audio/mp4", "wav": "audio/wav"}.get(ext, "application/octet-stream")
    else:
        ext = "mp4"
        tag = "_best" if params["quality"] == "best" else f"_{params['quality']}p"
        mime = "video/mp4"
    return f"{safe_title}{tag}{clip_tag}.{ext}", mime


def prepare_direct_stream(payload: dict[str, Any]) -> dict[str, str]:
    """Resolve media stream URLs and register a token for immediate browser download streaming."""
    params = _validate_download_payload(payload)
    url = params["url"]
    cookies_browser = params["cookies_browser"]
    cookie_token = params["cookie_token"]

    yt_args = ["-j"]
    if params["mode"] == "audio":
        yt_args.extend(["-f", "bestaudio/best"])
    else:
        yt_args.extend(["-f", _build_format_selector(params["quality"]), "-S", "res,vcodec:h264,acodec:m4a"])
    yt_args.append(url)

    proc = _run_inspect_cmd(_base_ytdlp_cmd(cookies_browser, cookie_token=cookie_token) + yt_args)
    if proc.returncode != 0 and cookies_browser and _is_cookie_db_error(proc.stderr or proc.stdout or ""):
        proc_nc = _run_inspect_cmd(_base_ytdlp_cmd("", cookie_token=cookie_token) + yt_args)
        if proc_nc.returncode == 0:
            proc = proc_nc
            cookies_browser = ""

    if proc.returncode != 0 and detect_platform(url) == "youtube":
        lower_err = (proc.stderr or proc.stdout or "").lower()
        if any(k in lower_err for k in ("player response", "unable to extract", "sign in", "403", "forbidden")):
            fb_cmd = _base_ytdlp_cmd(
                cookies_browser,
                cookie_token=cookie_token,
                extra_args=["--extractor-args", "youtube:player_client=android,tv,web"],
            ) + yt_args
            proc_fb = _run_inspect_cmd(fb_cmd)
            if proc_fb.returncode == 0:
                proc = proc_fb

    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "Failed to prepare download stream.").strip()
        if _is_cookie_db_error(err):
            raise RuntimeError("Browser cookie database is locked. Switch Browser Cookies to 'None (Public links)'.")
        raise RuntimeError(err.splitlines()[-1] if err else "Could not prepare stream.")

    info = json.loads(proc.stdout.strip())
    if info.get("_type") == "playlist" and info.get("entries"):
        first = next((e for e in info["entries"] if e), None)
        if first:
            info = first

    req_formats = info.get("requested_formats") or [info]
    streams = [
        {"url": r["url"], "headers": dict(r.get("http_headers") or {})}
        for r in req_formats
        if r.get("url")
    ]
    if not streams:
        raise RuntimeError("No downloadable stream URL found for this media.")

    if not params.get("title") or params["title"] == "media":
        params["title"] = info.get("title") or "media"

    filename, mime_type = _build_output_filename(params)
    token = uuid.uuid4().hex
    now = time.time()
    with STREAM_JOBS_LOCK:
        expired = [k for k, v in STREAM_JOBS.items() if now - v["created_at"] > STREAM_TTL_SECONDS]
        for k in expired:
            STREAM_JOBS.pop(k, None)
        STREAM_JOBS[token] = {
            "streams": streams,
            "params": params,
            "filename": filename,
            "mime_type": mime_type,
            "created_at": now,
        }

    return {
        "stream_token": token,
        "filename": filename,
        "mime_type": mime_type,
        "download_url": f"/api/direct-download/{token}",
    }


def get_stream_job(token: str) -> dict[str, Any] | None:
    now = time.time()
    with STREAM_JOBS_LOCK:
        entry = STREAM_JOBS.get(token)
        if not entry or now - entry["created_at"] > STREAM_TTL_SECONDS:
            STREAM_JOBS.pop(token, None)
            return None
        return entry


def build_ffmpeg_pipe_command(entry: dict[str, Any]) -> list[str]:
    """Construct an ffmpeg command that live-streams output bytes directly to stdout."""
    params = entry["params"]
    streams = entry["streams"]
    clip_enabled = params["clip_enabled"]
    start_time = params["start_time"]
    end_time = params["end_time"]

    cmd = [FFMPEG_BIN, "-loglevel", "error"]
    for stream in streams:
        headers = stream.get("headers") or {}
        header_lines = "".join(
            f"{k}: {v}\r\n"
            for k, v in headers.items()
            if k.lower() in {"user-agent", "referer", "cookie", "origin"} and v
        )
        if header_lines:
            cmd.extend(["-headers", header_lines])
        if clip_enabled:
            cmd.extend(["-ss", f"{start_time:.2f}"])
        cmd.extend(["-i", stream["url"]])

    if params["mode"] == "audio":
        if clip_enabled:
            cmd.extend(["-t", f"{(end_time - start_time):.2f}"])
        fmt = params["audio_format"]
        if fmt == "mp3":
            cmd.extend(["-vn", "-c:a", "libmp3lame", "-q:a", "0", "-f", "mp3", "pipe:1"])
        elif fmt == "m4a":
            cmd.extend(["-vn", "-c:a", "aac", "-b:a", "192k", "-f", "mp4", "-movflags", "frag_keyframe+empty_moov", "pipe:1"])
        else:
            cmd.extend(["-vn", "-c:a", "pcm_s16le", "-f", "wav", "pipe:1"])
    else:
        if len(streams) >= 2:
            cmd.extend(["-map", "0:v:0", "-map", "1:a:0"])
        if clip_enabled:
            cmd.extend([
                "-t", f"{(end_time - start_time):.2f}",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                "-c:a", "aac", "-b:a", "192k",
            ])
        else:
            cmd.extend(["-c", "copy"])
        cmd.extend(["-f", "mp4", "-movflags", "frag_keyframe+empty_moov", "pipe:1"])

    return cmd


def list_downloaded_files() -> list[dict[str, Any]]:
    """Return recent downloaded files sorted newest first."""
    files = [p for p in DOWNLOADS_DIR.iterdir() if p.is_file() and not p.name.endswith(".part")]
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return [
        {
            "filename": p.name,
            "size": p.stat().st_size,
            "modified": p.stat().st_mtime,
            "ext": p.suffix.lstrip(".").lower(),
        }
        for p in files[:30]
    ]


def resolve_downloaded_file(filename: str) -> Path | None:
    """Safely resolve a file inside DOWNLOADS_DIR without allowing path traversal."""
    if not filename or Path(filename).name != filename:
        return None
    target = (DOWNLOADS_DIR / filename).resolve()
    if target.parent != DOWNLOADS_DIR.resolve() or not target.is_file():
        return None
    return target


def _has_binary(bin_path: str) -> bool:
    return Path(bin_path).is_file() or shutil.which(bin_path) is not None


def get_tunnel_status() -> dict[str, Any]:
    """Return current Anywhere Tunnel status without exposing subprocess handle."""
    with TUNNEL_LOCK:
        proc = TUNNEL_STATE.get("proc")
        if proc is not None and proc.poll() is not None:
            TUNNEL_STATE["proc"] = None
            if TUNNEL_STATE["status"] in {"starting", "running"}:
                TUNNEL_STATE["status"] = "stopped"
                TUNNEL_STATE["url"] = None
        return {
            "installed": _has_binary(SSH_BIN) or _has_binary(CLOUDFLARED_BIN),
            "status": TUNNEL_STATE["status"],
            "url": TUNNEL_STATE["url"],
            "error": TUNNEL_STATE["error"],
        }


def stop_tunnel() -> dict[str, Any]:
    """Stop active Anywhere Tunnel subprocess if running."""
    with TUNNEL_LOCK:
        proc = TUNNEL_STATE.get("proc")
        TUNNEL_STATE["proc"] = None
        TUNNEL_STATE["status"] = "stopped"
        TUNNEL_STATE["url"] = None
        TUNNEL_STATE["error"] = None
    if proc is not None and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
    return get_tunnel_status()


def _launch_tunnel_process(cmd: list[str], url_regex: re.Pattern[str], wait_seconds: float) -> dict[str, Any]:
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )

    with TUNNEL_LOCK:
        TUNNEL_STATE["proc"] = proc
        TUNNEL_STATE["status"] = "starting"
        TUNNEL_STATE["url"] = None
        TUNNEL_STATE["error"] = None

    def _reader() -> None:
        last_err_lines: list[str] = []
        assert proc.stdout is not None
        for raw_line in proc.stdout:
            line = raw_line.strip()
            if not line:
                continue
            last_err_lines.append(line)
            if len(last_err_lines) > 10:
                last_err_lines.pop(0)
            match = url_regex.search(line)
            if match:
                with TUNNEL_LOCK:
                    if TUNNEL_STATE.get("proc") is proc:
                        TUNNEL_STATE["url"] = match.group(0)
                        TUNNEL_STATE["status"] = "running"
                        TUNNEL_STATE["error"] = None
        rc = proc.wait()
        with TUNNEL_LOCK:
            if TUNNEL_STATE.get("proc") is proc:
                TUNNEL_STATE["proc"] = None
                if TUNNEL_STATE["status"] != "stopped":
                    TUNNEL_STATE["status"] = "error" if rc != 0 else "stopped"
                    if rc != 0 and not TUNNEL_STATE["error"]:
                        TUNNEL_STATE["error"] = "\n".join(last_err_lines[-3:]) or "Tunnel exited."

    threading.Thread(target=_reader, daemon=True).start()

    deadline = time.time() + wait_seconds
    while time.time() < deadline:
        st = get_tunnel_status()
        if st["status"] in {"running", "error"}:
            return st
        time.sleep(0.25)
    return get_tunnel_status()


def start_tunnel(port: int = 5050, wait_seconds: float = 12.0) -> dict[str, Any]:
    """Start a free HTTPS tunnel (localhost.run via SSH, or cloudflared fallback) for mobile data access."""
    if CLOUD_MODE:
        raise RuntimeError("Tunnel is only needed on local PC mode.")

    current = get_tunnel_status()
    if current["status"] == "running" and current["url"]:
        return current

    attempts: list[tuple[list[str], re.Pattern[str]]] = []
    if _has_binary(SSH_BIN):
        attempts.append((
            [
                SSH_BIN,
                "-T",
                "-o", "StrictHostKeyChecking=no",
                "-o", "ExitOnForwardFailure=yes",
                "-o", "ServerAliveInterval=30",
                "-R", f"80:127.0.0.1:{port}",
                "nokey@localhost.run",
            ],
            LHR_URL_RE,
        ))
    if _has_binary(CLOUDFLARED_BIN):
        attempts.append((
            [CLOUDFLARED_BIN, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{port}"],
            CF_URL_RE,
        ))

    if not attempts:
        raise RuntimeError("No tunnel client (ssh or cloudflared) found on this PC.")

    last_st: dict[str, Any] = current
    for cmd, pattern in attempts:
        stop_tunnel()
        st = _launch_tunnel_process(cmd, pattern, wait_seconds=wait_seconds)
        if st["status"] == "running" and st["url"]:
            return st
        last_st = st

    return last_st


atexit.register(stop_tunnel)


def get_tailscale_info(port: int = 5050) -> dict[str, Any]:
    """Detect Tailscale installation, login state, and permanent 100.x.x.x / MagicDNS URL."""
    ts_bin = resolve_binary("tailscale")
    if not _has_binary(ts_bin):
        return {
            "installed": False,
            "connected": False,
            "state": "NotInstalled",
            "ip": None,
            "url": None,
            "dns_url": None,
        }

    try:
        proc = subprocess.run(
            [ts_bin, "status", "--json"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return {
                "installed": True,
                "connected": False,
                "state": "Stopped",
                "ip": None,
                "url": None,
                "dns_url": None,
            }

        data = json.loads(proc.stdout)
        backend_state = data.get("BackendState") or "Unknown"
        self_node = data.get("Self") or {}
        ips = self_node.get("TailscaleIPs") or []
        ipv4 = next((ip for ip in ips if "." in ip), None)
        dns_name = (self_node.get("DNSName") or "").rstrip(".")
        connected = backend_state == "Running" and bool(ipv4)
        return {
            "installed": True,
            "connected": connected,
            "state": backend_state,
            "ip": ipv4,
            "url": f"http://{ipv4}:{port}" if ipv4 else None,
            "dns_url": f"http://{dns_name}:{port}" if dns_name else None,
        }
    except Exception:
        return {
            "installed": True,
            "connected": False,
            "state": "Unknown",
            "ip": None,
            "url": None,
            "dns_url": None,
        }
