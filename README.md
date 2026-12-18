---
title: Personal Media Studio
emoji: 🎬
colorFrom: red
colorTo: pink
sdk: docker
app_port: 7860
pinned: false
---

# Personal Media Studio

100% free YouTube & Instagram downloader, voice extractor (`MP3`, `M4A`, `WAV`), and visual portion clipper (up to `1080p Full HD` / `4K`).

## Option A: Run Locally on Windows PC (+ Phone on Same Wi-Fi)
1. Double-click `start_app.bat` (or run `python app.py` inside this folder).
2. Open `http://127.0.0.1:5050` on your PC, or click **Use on Phone** to open on your mobile browser over Wi-Fi.

## Option B: Deploy Free in the Cloud (No PC Needed, 0 MB App Storage on Phone)
Deploy this folder to **Hugging Face Spaces** (free Docker tier):
1. Create a free account at https://huggingface.co and click **New Space**.
2. Choose **Space SDK: Docker** (Blank template) and **Private** (recommended for personal use).
3. Upload all files in `d:\BUSINESS WEBSITES\media-studio` (except `downloads/` and `.cookies_tmp/`) into your Space.
4. Once built (~2 minutes), open your Space URL on your phone browser and tap **Add to Home Screen**.
5. **Auto-Clean:** Cloud Mode automatically deletes temporary server files 30 seconds after your download starts, so server storage stays clean.
6. **If YouTube/Instagram blocks the cloud IP:** Click **cookies.txt (Optional)** in the app and upload/paste your exported Netscape `cookies.txt`.
