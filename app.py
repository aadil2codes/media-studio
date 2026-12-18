"""Local Flask web server for Free YouTube & Instagram Media Studio."""

from __future__ import annotations

import os
import socket
import subprocess
from urllib.parse import quote

import requests
from flask import Flask, Response, jsonify, render_template, request, send_file, stream_with_context

from media_engine import (
    CLOUD_MODE,
    DOWNLOADS_DIR,
    build_ffmpeg_pipe_command,
    delete_cookies_file,
    get_job,
    get_preview_entry,
    get_stream_job,
    get_tailscale_info,
    get_tunnel_status,
    inspect_media,
    list_downloaded_files,
    prepare_direct_stream,
    resolve_cookies_file,
    resolve_downloaded_file,
    save_cookies_txt,
    schedule_file_cleanup,
    start_download_job,
    start_tunnel,
    stop_tunnel,
)

app = Flask(__name__)
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0


@app.after_request
def add_no_cache_headers(response):
    if response.mimetype in {"text/html", "application/javascript", "text/javascript", "text/css"}:
        response.headers["Cache-Control"] = "no-store, must-revalidate"
    return response


@app.get("/")
def index():
    return render_template("index.html")


@app.post("/api/inspect")
def api_inspect():
    data = request.get_json(silent=True) or {}
    url = (data.get("url") or "").strip()
    cookies_browser = (data.get("cookies_browser") or "").strip().lower()
    cookie_token = (data.get("cookie_token") or "").strip()

    if not url:
        return jsonify({"error": "Please paste a YouTube or Instagram link."}), 400

    try:
        metadata = inspect_media(url, cookies_browser=cookies_browser, cookie_token=cookie_token)
        return jsonify(metadata)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except subprocess.TimeoutExpired:
        return jsonify({"error": "Timed out while reading link info. Please try again."}), 504
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@app.get("/api/stream/<token>")
def api_stream(token: str):
    """Stream preview video with Range support so the browser clipper can scrub smoothly."""
    entry = get_preview_entry(token)
    if not entry:
        return jsonify({"error": "Preview session expired. Please click Fetch again."}), 404

    upstream_headers = {
        k: v
        for k, v in (entry.get("headers") or {}).items()
        if k.lower() in {"user-agent", "referer", "origin", "accept", "accept-language"}
    }
    range_header = request.headers.get("Range")
    if range_header:
        upstream_headers["Range"] = range_header

    try:
        upstream = requests.get(
            entry["url"],
            headers=upstream_headers,
            stream=True,
            timeout=20,
        )
    except requests.RequestException as exc:
        return jsonify({"error": f"Stream error: {exc}"}), 502

    if upstream.status_code >= 400:
        upstream.close()
        return jsonify({"error": "Preview stream unavailable."}), upstream.status_code

    def generate():
        try:
            for chunk in upstream.iter_content(chunk_size=65536):
                if chunk:
                    yield chunk
        finally:
            upstream.close()

    resp_headers: dict[str, str] = {}
    for h in ("Content-Type", "Content-Length", "Content-Range", "Accept-Ranges"):
        val = upstream.headers.get(h)
        if val:
            resp_headers[h] = val
    resp_headers.setdefault("Accept-Ranges", "bytes")
    resp_headers.setdefault("Content-Type", "video/mp4")

    return Response(
        stream_with_context(generate()),
        status=upstream.status_code,
        headers=resp_headers,
    )


@app.post("/api/prepare-stream")
def api_prepare_stream():
    data = request.get_json(silent=True) or {}
    try:
        info = prepare_direct_stream(data)
        return jsonify(info)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except subprocess.TimeoutExpired:
        return jsonify({"error": "Timed out preparing download stream."}), 504
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@app.get("/api/direct-download/<token>")
def api_direct_download(token: str):
    """Stream muxed/clipped/converted media live so Chrome shows real MB download progress."""
    entry = get_stream_job(token)
    if not entry:
        return jsonify({"error": "Download link expired. Please click Download again."}), 404

    cmd = build_ffmpeg_pipe_command(entry)
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )

    def generate():
        try:
            assert proc.stdout is not None
            while True:
                chunk = proc.stdout.read(65536)
                if not chunk:
                    break
                yield chunk
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()

    filename = entry["filename"]
    headers = {
        "Content-Type": entry["mime_type"],
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}",
        "Cache-Control": "no-store",
    }
    return Response(stream_with_context(generate()), headers=headers)


@app.post("/api/jobs")
def api_start_job():
    data = request.get_json(silent=True) or {}
    try:
        job_id = start_download_job(data)
        return jsonify({"job_id": job_id})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@app.get("/api/jobs/<job_id>")
def api_job_status(job_id: str):
    job = get_job(job_id)
    if not job:
        return jsonify({"error": "Job not found."}), 404
    return jsonify(job)


@app.get("/api/download/<job_id>")
def api_download_job(job_id: str):
    job = get_job(job_id)
    if not job or job.get("status") != "completed" or not job.get("filename"):
        return jsonify({"error": "File is not ready yet."}), 404

    file_path = resolve_downloaded_file(job["filename"])
    if not file_path:
        return jsonify({"error": "Downloaded file not found on disk."}), 404

    resp = send_file(file_path, as_attachment=True, download_name=file_path.name)
    if job.get("auto_clean"):
        schedule_file_cleanup(file_path.name, delay_seconds=30)
    return resp


@app.get("/api/history")
def api_history():
    items = list_downloaded_files()
    for item in items:
        item["download_url"] = f"/api/history/{quote(item['filename'])}"
    return jsonify({"items": items, "folder": str(DOWNLOADS_DIR)})


@app.get("/api/history/<path:filename>")
def api_history_download(filename: str):
    file_path = resolve_downloaded_file(filename)
    if not file_path:
        return jsonify({"error": "File not found."}), 404
    return send_file(file_path, as_attachment=True, download_name=file_path.name)


@app.delete("/api/history/<path:filename>")
def api_history_delete(filename: str):
    file_path = resolve_downloaded_file(filename)
    if not file_path:
        return jsonify({"error": "File not found."}), 404
    file_path.unlink()
    return jsonify({"ok": True})


@app.post("/api/cookies")
def api_save_cookies():
    data = request.get_json(silent=True) or {}
    content = data.get("content") or ""
    cookie_token = (data.get("cookie_token") or "").strip()
    try:
        token = save_cookies_txt(content, cookie_token=cookie_token)
        return jsonify({"cookie_token": token, "saved": True})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@app.get("/api/cookies/<cookie_token>")
def api_check_cookies(cookie_token: str):
    return jsonify({"saved": resolve_cookies_file(cookie_token) is not None})


@app.delete("/api/cookies/<cookie_token>")
def api_delete_cookies(cookie_token: str):
    deleted = delete_cookies_file(cookie_token)
    return jsonify({"ok": deleted})


@app.post("/api/open-downloads")
def api_open_downloads():
    if CLOUD_MODE or not hasattr(os, "startfile"):
        return jsonify({"error": "Folder shortcut is only available on local Windows PC."}), 400
    try:
        os.startfile(str(DOWNLOADS_DIR))
        return jsonify({"ok": True, "folder": str(DOWNLOADS_DIR)})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


def get_lan_ip() -> str:
    """Detect the PC's primary LAN IPv4 address for mobile phone access."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        return sock.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        sock.close()


@app.get("/api/tunnel/status")
def api_tunnel_status():
    return jsonify(get_tunnel_status())


@app.post("/api/tunnel/start")
def api_tunnel_start():
    port = int(os.environ.get("PORT", "5050"))
    try:
        return jsonify(start_tunnel(port=port))
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


@app.post("/api/tunnel/stop")
def api_tunnel_stop():
    return jsonify(stop_tunnel())


@app.get("/api/network-info")
def api_network_info():
    port = int(os.environ.get("PORT", "5050"))
    lan_ip = get_lan_ip()
    is_local_client = (not CLOUD_MODE) and (request.remote_addr in {"127.0.0.1", "::1"})
    return jsonify({
        "lan_ip": lan_ip,
        "port": port,
        "mobile_url": f"http://{lan_ip}:{port}",
        "local_url": f"http://127.0.0.1:{port}",
        "is_local_client": is_local_client,
        "cloud_mode": CLOUD_MODE,
        "tunnel": get_tunnel_status(),
        "tailscale": get_tailscale_info(port=port),
    })


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5050"))
    lan_ip = get_lan_ip()
    print(f"Personal Media Studio (PC):     http://127.0.0.1:{port}")
    print(f"Personal Media Studio (Mobile): http://{lan_ip}:{port}")
    app.run(host="0.0.0.0", port=port, debug=False, threaded=True)
