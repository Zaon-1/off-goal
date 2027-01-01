# -*- coding: utf-8 -*-
"""Генерация OG-обложек 1200×630 через headless Chrome/Chromium (без сторонних библиотек).

Если Chrome не найден, сборка сайта продолжается: страницы используют уже
сгенерированные PNG или общий assets/og/default.png, если он есть.
"""
from __future__ import annotations

import concurrent.futures
import hashlib
import html
import json
import os
import shutil
import struct
import subprocess
import tempfile
import time
from pathlib import Path

OG_VARIANTS = {
    "cover--rpl": "linear-gradient(135deg,#0b2e1f,#0e8f5b 60%,#101014)",
    "cover--epl": "linear-gradient(135deg,#2a0a4a,#5a1c9e 48%,#0e7c7b)",
    "cover--laliga": "linear-gradient(135deg,#0b1b57 0 38%,#6e0e2c 74%,#b81237)",
    "cover--seriea": "radial-gradient(circle at 80% 20%,rgba(36,71,255,.45) 0,transparent 46%),linear-gradient(135deg,#04122d,#0a3a8c 58%,#061a3a)",
    "cover--bundesliga": "linear-gradient(135deg,#6e0508,#c8102e 54%,#1a1a1a)",
    "cover--ucl": "radial-gradient(circle at 72% 28%,#1a3bff 0,transparent 44%),linear-gradient(135deg,#050a2e,#101014)",
    "cover--world": "linear-gradient(135deg,#1c1c22,#3a3a48 60%,#101014)",
    "cover--media": "linear-gradient(135deg,#0b2e1f,#0e8f5b 60%,#101014)",
    "cover--derby": "linear-gradient(100deg,#0b4fe0 0 49.8%,#e01e1e 50.2% 100%)",
    "cover--cska": "radial-gradient(circle at 82% 12%,#3358ff 0,transparent 46%),linear-gradient(135deg,#0a2c8f,#c8102e)",
    "cover--krasnodar": "radial-gradient(circle at 15% 10%,rgba(183,240,0,.28) 0,transparent 38%),linear-gradient(135deg,#052e22,#0c8a4e 58%,#0a2e22)",
    "cover--transfers": "#ffdd00",
    "cover--clasico": "linear-gradient(135deg,#0b1b57 0 38%,#6e0e2c 74%,#b81237)",
    "cover--apl": "linear-gradient(135deg,#2a0a4a,#5a1c9e 48%,#0e7c7b)",
    "cover--inter": "radial-gradient(circle at 80% 20%,rgba(36,71,255,.45) 0,transparent 46%),linear-gradient(135deg,#04122d,#0a3a8c 58%,#061a3a)",
    "cover--bundes": "linear-gradient(135deg,#6e0508,#c8102e 54%,#1a1a1a)",
    "cover--cup": "linear-gradient(135deg,#101014 0 54%,#3a3200 100%)",
    "cover--loko": "linear-gradient(135deg,#6b0f1e,#c8102e 54%,#0b5a2e)",
    "cover--dynamo": "radial-gradient(circle at 80% 10%,rgba(255,255,255,.35) 0,transparent 42%),linear-gradient(135deg,#071a52,#1238a8 64%,#0a1b4d)",
    "cover--free": "linear-gradient(135deg,#0b2e1f,#0e8f5b 60%,#101014)",
    "cover--rumor": "#ffdd00",
    "cover--coaches": "linear-gradient(135deg,#062b2b,#0e7c7b 55%,#101014)",
}
LIGHT_VARIANTS = {"cover--transfers", "cover--rumor"}

OG_TEMPLATE = """<!DOCTYPE html>
<html lang="ru"><head><meta charset="utf-8"><style>
@font-face{font-family:'OGOswald';src:url('{{FONT_OSWALD_LATIN}}') format('woff2');unicode-range:U+0000-024F,U+2000-206F;}
@font-face{font-family:'OGOswald';src:url('{{FONT_OSWALD_CYR}}') format('woff2');unicode-range:U+0400-04FF;}
@font-face{font-family:'OGInter';src:url('{{FONT_INTER_LATIN}}') format('woff2');unicode-range:U+0000-024F,U+2000-206F;}
@font-face{font-family:'OGInter';src:url('{{FONT_INTER_CYR}}') format('woff2');unicode-range:U+0400-04FF;}
*{box-sizing:border-box}
html,body{margin:0;padding:0;width:1200px;height:630px;overflow:hidden;background:#101014;color:#fff;font-family:'OGInter',Arial,sans-serif}
.card{position:relative;width:1200px;height:630px;padding:46px 56px 44px;display:flex;flex-direction:column;justify-content:space-between;overflow:hidden;background:{{BACKGROUND}}}
.card::before{content:"";position:absolute;inset:0;background:repeating-linear-gradient(-45deg,transparent 0 26px,rgba(255,255,255,.07) 26px 52px);pointer-events:none}
.card::after{content:"";position:absolute;right:-140px;bottom:-210px;width:560px;height:560px;border:4px solid rgba(255,255,255,.2);border-radius:50%;pointer-events:none}
.card.light::before{background:repeating-linear-gradient(-45deg,transparent 0 26px,rgba(16,16,20,.09) 26px 52px)}
.card.light::after{border-color:rgba(16,16,20,.22)}
.top,.mid,.bottom{position:relative;z-index:1}
.top{display:flex;align-items:center;justify-content:space-between;gap:24px}
.brand{display:inline-block;background:#ffdd00;color:#101014;padding:9px 18px 7px;border:3px solid #101014;box-shadow:6px 6px 0 #101014;font-family:'OGOswald',Arial,sans-serif;font-size:34px;font-weight:700;line-height:1;letter-spacing:.02em;text-transform:uppercase}
.kind{font-family:'OGOswald',Arial,sans-serif;font-size:26px;font-weight:600;line-height:1;letter-spacing:.06em;text-transform:uppercase;text-align:right}
.mid{min-width:0;margin-top:4px}
.big{font-family:'OGOswald',Arial,sans-serif;font-weight:700;font-size:{{BIG_SIZE}}px;line-height:.88;letter-spacing:-.01em;text-transform:uppercase;overflow-wrap:anywhere;max-width:1070px}
.sub{display:inline-block;margin-top:18px;padding:9px 16px 7px;background:#101014;color:#ffdd00;font-family:'OGOswald',Arial,sans-serif;font-size:30px;font-weight:600;line-height:1;letter-spacing:.05em;text-transform:uppercase}
.bottom{display:flex;align-items:flex-end;justify-content:space-between;gap:28px}
.headline{max-width:850px;font-size:29px;font-weight:700;line-height:1.22;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;text-shadow:0 2px 0 rgba(0,0,0,.22)}
.meta{max-width:280px;font-family:'OGOswald',Arial,sans-serif;font-size:23px;font-weight:600;line-height:1.15;letter-spacing:.04em;text-transform:uppercase;text-align:right;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.card.light{color:#101014}
.card.light .brand{background:#101014;color:#ffdd00}
.card.light .sub{background:#101014;color:#ffdd00}
.card.light .headline{text-shadow:none}
</style></head><body>
<div class="card {{LIGHT}}">
  <div class="top"><span class="brand">OFF GOAL</span><span class="kind">{{KIND}}</span></div>
  <div class="mid"><div class="big">{{BIG}}</div><span class="sub">{{SUB}}</span></div>
  <div class="bottom"><div class="headline">{{HEADLINE}}</div><div class="meta">{{BOTTOM}}</div></div>
</div>
</body></html>
"""


def _esc(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def big_font_size(text: str) -> int:
    length = len(str(text or ""))
    if length <= 9:
        return 176
    if length <= 14:
        return 138
    if length <= 20:
        return 110
    if length <= 28:
        return 86
    return 66


def find_chrome():
    env_path = (os.environ.get("OFFGOAL_CHROME") or os.environ.get("CHROME_PATH") or "").strip()
    if env_path and Path(env_path).exists():
        return env_path
    candidates = [
        "google-chrome", "google-chrome-stable", "chromium", "chromium-browser",
        "chrome", "msedge", "microsoft-edge",
    ]
    for name in candidates:
        found = shutil.which(name)
        if found:
            return found
    fixed = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/usr/bin/google-chrome",
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
    ]
    for path in fixed:
        if Path(path).exists():
            return path
    return None


def build_og_html(root: Path, spec: dict) -> str:
    variant = str(spec.get("variant") or "cover--rpl")
    background = OG_VARIANTS.get(variant, OG_VARIANTS["cover--rpl"])
    fonts = root / "assets" / "fonts"

    def uri(name: str) -> str:
        return (fonts / name).resolve().as_uri()

    big = str(spec.get("big") or "OFF GOAL")
    replacements = {
        "{{BACKGROUND}}": background,
        "{{FONT_OSWALD_LATIN}}": uri("oswald-latin.woff2"),
        "{{FONT_OSWALD_CYR}}": uri("oswald-cyrillic.woff2"),
        "{{FONT_INTER_LATIN}}": uri("inter-latin.woff2"),
        "{{FONT_INTER_CYR}}": uri("inter-cyrillic.woff2"),
        "{{BIG_SIZE}}": str(big_font_size(big)),
        "{{LIGHT}}": "light" if variant in LIGHT_VARIANTS else "",
        "{{KIND}}": _esc(spec.get("kind") or "Футбол"),
        "{{BIG}}": _esc(big),
        "{{SUB}}": _esc(spec.get("sub") or ""),
        "{{HEADLINE}}": _esc(spec.get("headline") or ""),
        "{{BOTTOM}}": _esc(spec.get("bottom") or "OFF GOAL"),
    }
    result = OG_TEMPLATE
    for key, value in replacements.items():
        result = result.replace(key, value)
    return result


def png_dimensions(path: Path):
    try:
        with open(path, "rb") as handle:
            header = handle.read(24)
        if header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
            return None
        return struct.unpack(">II", header[16:24])
    except OSError:
        return None


def render_one(chrome: str, root: Path, spec: dict, out_path: Path, timeout: int = 90):
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_dir = Path(tempfile.mkdtemp(prefix="offgoal-og-"))
    try:
        html_path = tmp_dir / "cover.html"
        html_path.write_text(build_og_html(root, spec), encoding="utf-8", newline="\n")
        profile = tmp_dir / "profile"
        try:
            if out_path.exists():
                out_path.unlink()
        except OSError:
            pass
        args = [
            chrome,
            "--headless=new",
            "--disable-gpu",
            "--hide-scrollbars",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-extensions",
            "--disable-background-networking",
            "--disable-dev-shm-usage",
            "--no-sandbox",
            "--allow-file-access-from-files",
            "--force-device-scale-factor=1",
            "--window-size=1200,630",
            "--virtual-time-budget=2200",
            "--user-data-dir=" + str(profile.resolve()),
            "--screenshot=" + str(out_path.resolve()),
            html_path.resolve().as_uri(),
        ]
        creationflags = 0
        if os.name == "nt":
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.Popen(
            args,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creationflags,
        )
        deadline = time.monotonic() + timeout
        last_size = -1
        stable_since = None
        timed_out = False
        try:
            # Chrome на Windows иногда зависает после записи скриншота, поэтому
            # ждём готовый PNG со стабильным размером и сами завершаем процесс.
            while proc.poll() is None:
                if time.monotonic() > deadline:
                    timed_out = True
                    break
                if out_path.exists() and png_dimensions(out_path) == (1200, 630):
                    try:
                        size = out_path.stat().st_size
                    except OSError:
                        size = -1
                    if size > 0 and size == last_size:
                        if stable_since is not None and time.monotonic() - stable_since >= 0.25:
                            break
                    else:
                        last_size = size
                        stable_since = time.monotonic()
                else:
                    last_size = -1
                    stable_since = None
                time.sleep(0.15)
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    try:
                        proc.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        pass
        dims = png_dimensions(out_path) if out_path.exists() else None
        if dims is None:
            return False, "таймаут Chrome" if timed_out else "PNG не создан"
        if dims != (1200, 630):
            return False, "неожиданный размер %sx%s" % dims
        return True, None
    except Exception as exc:  # noqa: BLE001
        return False, "%s: %s" % (type(exc).__name__, exc)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def spec_signature(spec: dict) -> str:
    raw = json.dumps(spec, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def ensure_og_images(root: Path, cache_path: Path, specs, *, force: bool = False,
                     enabled: bool = True, log=print):
    """Создаёт/обновляет OG PNG. Возвращает (cache_changed, stats)."""
    cache = {}
    try:
        data = json.loads(cache_path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("entries"), dict):
            cache = {str(k): str(v) for k, v in data["entries"].items()}
    except (OSError, ValueError):
        cache = {}

    chrome = find_chrome() if enabled else None
    queue = []
    missing_without_chrome = []
    for entry in specs:
        rel = entry["rel_path"]
        sig = spec_signature(entry["spec"])
        target = root / rel
        if target.exists() and cache.get(rel) == sig:
            continue
        if chrome:
            queue.append((entry, sig, target))
        elif not target.exists():
            missing_without_chrome.append(rel)
        elif cache.get(rel) != sig:
            missing_without_chrome.append(rel)

    stats = {"rendered": 0, "failed": 0, "skipped": 0, "chrome": bool(chrome)}
    errors = []
    if queue:
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            futures = {
                pool.submit(render_one, chrome, root, entry["spec"], target): (entry, sig)
                for entry, sig, target in queue
            }
            for future in concurrent.futures.as_completed(futures):
                entry, sig = futures[future]
                ok, error = future.result()
                if ok:
                    cache[entry["rel_path"]] = sig
                    # Если исходник изменился, но рендер не удался — не затираем старую подпись.
                    stats["rendered"] += 1
                else:
                    stats["failed"] += 1
                    errors.append("%s: %s" % (entry["rel_path"], error))
                    log("  ! OG %s — %s" % (entry["rel_path"], error))
    stats["skipped"] = max(0, len(specs) - len(queue) - len(missing_without_chrome))
    if missing_without_chrome:
        if not enabled:
            log("OG: рендер отключён (--no-og); нет файлов: %d" % len(missing_without_chrome))
        elif not chrome:
            log("OG: Chrome/Chromium не найден — новые обложки не созданы (%d)" % len(missing_without_chrome))
        else:
            log("OG: не удалось обновить файлы: %s" % ", ".join(missing_without_chrome[:5]))
    # Оставляем подписи только для реально существующих файлов.
    for rel in list(cache.keys()):
        if not (root / rel).exists():
            cache.pop(rel, None)
    new_payload = {"version": 1, "entries": dict(sorted(cache.items()))}
    old_payload = None
    try:
        old_payload = json.loads(cache_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        old_payload = None
    changed = old_payload != new_payload
    if changed:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(
            json.dumps(new_payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
    return changed, stats
