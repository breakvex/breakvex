#!/usr/bin/env python3
"""Generate English sky-blue pixel profile assets for breakvex."""

from __future__ import annotations

import datetime as dt
import json
import os
import random
import urllib.error
import urllib.request
from pathlib import Path
from xml.sax.saxutils import escape

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
CITYSCAPE = ASSETS / "src_cityscape.jpg"
USERNAME = os.environ.get("PROFILE_USER", "breakvex")
TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()

# Verified baseline fallback (used only when API is rate-limited/offline)
DEFAULT_DATA = {
    "commits": 5,
    "public_repos": 2,
    "releases": 1,
    "stars": 0,
    "current_streak": 2,
    "longest_streak": 2,
    "uu_release": "v1.4.0-rc9",
    "languages": [("Python", 82.0), ("PowerShell", 11.0), ("C#", 7.0)],
    "weekly_counts": [0] * 33 + [1, 1, 3],
    "updated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d"),
}


def find_font(candidates: list[str], size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in candidates:
        if Path(path).is_file():
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


FONT_MONO_BOLD = [
    r"C:\Windows\Fonts\consolab.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf",
]
FONT_MONO = [
    r"C:\Windows\Fonts\consola.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
]
FONT_SANS_BOLD = [
    r"C:\Windows\Fonts\segoeuib.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
]
FONT_SANS = [
    r"C:\Windows\Fonts\segoeui.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
]


def http_json(url: str, method: str = "GET", body: dict | None = None) -> dict | list:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"{USERNAME}-profile-generator",
    }
    if TOKEN:
        headers["Authorization"] = f"Bearer {TOKEN}"
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def compute_streaks(days: list[tuple[str, int]]) -> tuple[int, int]:
    longest = 0
    cur = 0
    for _, count in days:
        if count > 0:
            cur += 1
            longest = max(longest, cur)
        else:
            cur = 0
    # Allow today to be 0 if yesterday had a commit
    active = 0
    started = False
    for i in range(len(days) - 1, -1, -1):
        _, count = days[i]
        if count > 0:
            started = True
            active += 1
        elif not started and i == len(days) - 1:
            continue
        else:
            break
    return active, longest


def fetch_github_data() -> dict:
    data = dict(DEFAULT_DATA)
    try:
        repos = http_json(f"https://api.github.com/users/{USERNAME}/repos?per_page=100")
        if isinstance(repos, list):
            own = [r for r in repos if not r.get("fork")]
            # Count content repos excluding the profile README repo itself? Keep all public non-fork repos to match GitHub UI.
            data["public_repos"] = len(own)
            data["stars"] = sum(int(r.get("stargazers_count", 0)) for r in own)

            lang_bytes: dict[str, int] = {}
            release_total = 0
            for repo in own:
                rname = repo.get("name", "")
                if not rname or rname.lower() == USERNAME.lower():
                    continue
                try:
                    langs = http_json(f"https://api.github.com/repos/{USERNAME}/{rname}/languages")
                    if isinstance(langs, dict):
                        for k, v in langs.items():
                            lang_bytes[k] = lang_bytes.get(k, 0) + int(v)
                except (urllib.error.URLError, TimeoutError, ValueError):
                    pass
                try:
                    rels = http_json(f"https://api.github.com/repos/{USERNAME}/{rname}/releases?per_page=20")
                    if isinstance(rels, list):
                        release_total += len([x for x in rels if not x.get("draft")])
                        if rname == "uu-custom-screensaver" and rels:
                            tag = rels[0].get("tag_name")
                            if tag:
                                data["uu_release"] = tag
                except (urllib.error.URLError, TimeoutError, ValueError):
                    pass

            if release_total > 0:
                data["releases"] = release_total
            total_b = sum(lang_bytes.values())
            if total_b > 0:
                sorted_langs = sorted(lang_bytes.items(), key=lambda kv: kv[1], reverse=True)[:3]
                data["languages"] = [(k, round(v * 100.0 / total_b, 1)) for k, v in sorted_langs]
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        print(f"[warn] REST fetch fallback: {exc}")

    # Full 365-day contribution calendar via GraphQL when GITHUB_TOKEN is available
    if TOKEN:
        query = """
        query($login: String!) {
          user(login: $login) {
            contributionsCollection {
              contributionCalendar {
                totalContributions
                weeks {
                  contributionDays {
                    date
                    contributionCount
                  }
                }
              }
            }
          }
        }
        """
        try:
            gql = http_json(
                "https://api.github.com/graphql",
                method="POST",
                body={"query": query, "variables": {"login": USERNAME}},
            )
            cal = (
                gql.get("data", {})
                .get("user", {})
                .get("contributionsCollection", {})
                .get("contributionCalendar")
            )
            if cal:
                data["commits"] = int(cal.get("totalContributions", data["commits"]))
                weeks = cal.get("weeks", [])
                days: list[tuple[str, int]] = []
                weekly: list[int] = []
                for wk in weeks:
                    wsum = 0
                    for d in wk.get("contributionDays", []):
                        cnt = int(d.get("contributionCount", 0))
                        days.append((d.get("date", ""), cnt))
                        wsum += cnt
                    weekly.append(wsum)
                if days:
                    cur, longest = compute_streaks(days)
                    data["current_streak"] = cur
                    data["longest_streak"] = longest
                if weekly:
                    data["weekly_counts"] = weekly[-36:] if len(weekly) >= 36 else [0] * (36 - len(weekly)) + weekly
        except (urllib.error.URLError, TimeoutError, ValueError, KeyError) as exc:
            print(f"[warn] GraphQL fetch fallback: {exc}")

    data["updated_at"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    return data


def draw_pixel_coin(draw: ImageDraw.ImageDraw, ox: int, oy: int, px: int = 5) -> None:
    grid = [
        "..YYYY..",
        ".YGGGYY.",
        "YGOGGOOY",
        "YGGOGOOY",
        "YGGOGOOY",
        "YGOGGOOY",
        ".YOOODY.",
        "..DDDD..",
    ]
    pal = {
        "Y": (253, 224, 71, 255),
        "G": (245, 158, 11, 255),
        "O": (251, 191, 36, 255),
        "D": (180, 83, 9, 255),
    }
    for r, row in enumerate(grid):
        for c, ch in enumerate(row):
            if ch in pal:
                x0, y0 = ox + c * px, oy + r * px
                draw.rectangle((x0, y0, x0 + px - 1, y0 + px - 1), fill=pal[ch])


def render_hero_png(data: dict, out_path: Path) -> None:
    W, H = 1080, 288
    LEFT_W = 432
    NAVY = (15, 25, 45, 255)
    canvas = Image.new("RGBA", (W, H), NAVY)

    # Paste kite cityscape on right half (from LEFT_W - 20 to W)
    if CITYSCAPE.is_file():
        art = Image.open(CITYSCAPE).convert("RGBA")
        target_w = W - (LEFT_W - 40)
        target_h = H
        # Crop focusing on the white diamond kite & misty blue-white rooftops (right-center)
        src_ratio = art.width / art.height
        tgt_ratio = target_w / target_h
        if src_ratio > tgt_ratio:
            new_w = int(art.height * tgt_ratio)
            x0 = int((art.width - new_w) * 0.85)
            art = art.crop((x0, 0, x0 + new_w, art.height))
        else:
            new_h = int(art.width / tgt_ratio)
            y0 = int((art.height - new_h) * 0.44)
            art = art.crop((0, y0, art.width, y0 + new_h))
        art = art.resize((target_w, target_h), Image.Resampling.NEAREST)
        canvas.paste(art, (LEFT_W - 40, 0))

    draw = ImageDraw.Draw(canvas)
    # Solid left navy panel
    draw.rectangle((0, 0, LEFT_W - 2, H), fill=NAVY)

    # Silky 4px pixel-shatter dissolve transition from navy into sky cityscape
    rng = random.Random(42)
    cell = 4
    d_start = LEFT_W - 4
    d_width = 148
    cols = d_width // cell
    rows = H // cell
    navy_shades = [(15, 25, 45, 255), (21, 38, 66, 255), (30, 58, 95, 255), (43, 93, 148, 255)]
    accents = [(56, 189, 248, 255), (125, 211, 252, 255), (246, 196, 83, 255)]
    for r in range(rows):
        for c in range(cols):
            t = c / max(1, cols - 1)
            if t < 0.14:
                prob = 0.96
            elif t < 0.50:
                prob = 0.90 - (t - 0.14) * 1.65
            elif t < 0.82:
                prob = 0.34 - (t - 0.50) * 0.85
            else:
                prob = 0.05
            if rng.random() < prob:
                col = navy_shades[0]
                if t > 0.25 and rng.random() < 0.30:
                    col = rng.choice(navy_shades[1:])
                if t > 0.52 and rng.random() < 0.14:
                    col = rng.choice(accents)
                x0 = d_start + c * cell
                y0 = r * cell
                draw.rectangle((x0, y0, x0 + cell - 1, y0 + cell - 1), fill=col)

    # Compute transparent Level & XP from real data
    commits = int(data["commits"])
    repos = int(data["public_repos"])
    releases = int(data["releases"])
    stars = int(data["stars"])
    total_xp = commits + repos * 5 + releases * 10 + stars * 3
    level = 1 + total_xp // 20
    exp_cur = total_xp % 20
    exp_pct = exp_cur / 20.0 * 100.0

    f_kicker = find_font(FONT_SANS_BOLD, 17)
    f_big = find_font(FONT_MONO_BOLD, 56)
    f_unit = find_font(FONT_SANS, 18)
    f_badge = find_font(FONT_MONO_BOLD, 17)
    f_lbl = find_font(FONT_MONO, 14)
    f_foot = find_font(FONT_MONO, 13)
    f_foot_b = find_font(FONT_MONO_BOLD, 13)

    # Left content
    pad_x = 30
    draw.text((pad_x, 26), USERNAME, font=f_kicker, fill=(147, 197, 253, 255))

    # Coin + Commit Big Number
    draw_pixel_coin(draw, pad_x, 70, px=5)
    num_str = str(commits)
    draw.text((pad_x + 54, 58), num_str, font=f_big, fill=(248, 251, 255, 255))
    nb = draw.textbbox((pad_x + 54, 58), num_str, font=f_big)
    draw.text((nb[2] + 10, 88), "COMMITS", font=f_unit, fill=(203, 213, 225, 255))

    # Gold-framed LVL badge
    bx0, by0, bx1, by1 = 310, 68, 404, 108
    draw.rectangle((bx0, by0 + 2, bx1, by1 + 2), fill=(8, 14, 26, 255))
    draw.rectangle((bx0, by0, bx1, by1), fill=(48, 39, 18, 255), outline=(246, 196, 83, 255), width=2)
    lvl_text = f"LVL {level:02d}"
    lb = draw.textbbox((0, 0), lvl_text, font=f_badge)
    lw, lh = lb[2] - lb[0], lb[3] - lb[1]
    draw.text((bx0 + (bx1 - bx0 - lw) // 2, by0 + (by1 - by0 - lh) // 2 - 2), lvl_text, font=f_badge, fill=(253, 224, 71, 255))

    # Segmented Cyan Pixel EXP Progress Bar
    draw.text((pad_x, 148), f"EXP {exp_cur} / 20", font=f_lbl, fill=(159, 184, 214, 255))
    pct_str = f"{exp_pct:.1f}%"
    pb = draw.textbbox((0, 0), pct_str, font=f_lbl)
    draw.text((404 - (pb[2] - pb[0]), 148), pct_str, font=f_lbl, fill=(159, 184, 214, 255))

    bar_x0, bar_y0 = pad_x, 174
    segs = 30
    seg_w, seg_h, seg_gap = 10, 14, 2
    frame_w = segs * (seg_w + seg_gap) - seg_gap + 8
    draw.rectangle((bar_x0, bar_y0, bar_x0 + frame_w, bar_y0 + seg_h + 8), fill=(10, 18, 32, 255), outline=(43, 74, 111, 255), width=2)
    filled = round(segs * exp_pct / 100.0)
    for i in range(segs):
        sx = bar_x0 + 4 + i * (seg_w + seg_gap)
        sy = bar_y0 + 4
        if i < filled:
            draw.rectangle((sx, sy, sx + seg_w - 1, sy + seg_h - 1), fill=(41, 199, 234, 255))
            draw.rectangle((sx, sy, sx + seg_w - 1, sy + 2), fill=(165, 243, 252, 255))
        else:
            draw.rectangle((sx, sy, sx + seg_w - 1, sy + seg_h - 1), fill=(20, 38, 63, 255))

    # Divider + Bottom real counters (zero Bio!)
    draw.line((pad_x, 224, 404, 224), fill=(30, 50, 77, 255), width=2)
    fy = 242
    x = pad_x
    for lbl, val in [("REPOS ", str(repos)), ("RELEASES ", str(releases)), ("STARS ", str(stars))]:
        draw.text((x, fy), lbl, font=f_foot, fill=(159, 184, 214, 255))
        tb = draw.textbbox((x, fy), lbl, font=f_foot)
        x = tb[2]
        draw.text((x, fy), val, font=f_foot_b, fill=(253, 224, 71, 255))
        vb = draw.textbbox((x, fy), val, font=f_foot_b)
        x = vb[2] + 18

    # Green ONLINE dot on bottom right of panel
    on_text = "ONLINE"
    ob = draw.textbbox((0, 0), on_text, font=f_foot_b)
    ox = 404 - (ob[2] - ob[0])
    draw.rectangle((ox - 12, fy + 4, ox - 6, fy + 10), fill=(74, 222, 128, 255))
    draw.text((ox, fy), on_text, font=f_foot_b, fill=(125, 211, 252, 255))

    # Outer crisp 3px pixel frame
    draw.rectangle((0, 0, W - 1, H - 1), outline=(44, 78, 117, 255), width=3)
    canvas.convert("RGB").save(out_path, format="PNG", optimize=True)


def svg_coin(ox: int, oy: int, px: int = 2) -> str:
    grid = [
        "..YYYY..",
        ".YGGGYY.",
        "YGOGGOOY",
        "YGGOGOOY",
        "YGGOGOOY",
        "YGOGGOOY",
        ".YOOODY.",
        "..DDDD..",
    ]
    pal = {"Y": "#fde047", "G": "#f59e0b", "O": "#fbbf24", "D": "#b45309"}
    return "".join(
        f'<rect x="{ox+c*px}" y="{oy+r*px}" width="{px}" height="{px}" fill="{pal[ch]}"/>'
        for r, row in enumerate(grid)
        for c, ch in enumerate(row)
        if ch in pal
    )


def svg_sprite(grid: list[str], pal: dict[str, str], ox: int, oy: int, px: int = 4) -> str:
    return "".join(
        f'<rect x="{ox+c*px}" y="{oy+r*px}" width="{px}" height="{px}" fill="{pal[ch]}"/>'
        for r, row in enumerate(grid)
        for c, ch in enumerate(row)
        if ch in pal
    )


MONITOR = [
    ".BBBBBBBBB.",
    "BSSSSSSSSSB",
    "BSCCCCCCCSB",
    "BSCCWWCCCSB",
    "BSCCCCCCCSB",
    "BSSSSSSSSSB",
    ".BBBBBBBBB.",
    "....BBB....",
    "..BBBBBBB..",
]
SCROLL = [
    ".YYYYYYYY.",
    "YWWWWWWWWY",
    "YWBBWWWWWY",
    "YWWWWWWWWY",
    "YWBBBBBBWY",
    "YWWWWWWWWY",
    "YWBBBBBWWY",
    "YWWWWWWWWY",
    ".YYYYYYYY.",
]


def render_quest_svg(
    out_path: Path,
    tag: str,
    badge: str,
    title: str,
    desc: str,
    status_text: str,
    status_color: str,
    sprite_grid: list[str],
    sprite_pal: dict[str, str],
) -> None:
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="520" height="176" viewBox="0 0 520 176" shape-rendering="crispEdges">
  <rect x="0" y="0" width="520" height="176" fill="#0e182a"/>
  <rect x="1.5" y="1.5" width="517" height="173" fill="none" stroke="#2a4566" stroke-width="3"/>
  <line x1="20" y1="44" x2="500" y2="44" stroke="#1d314c" stroke-width="2"/>
  <rect x="20" y="16" width="3" height="14" fill="#38bdf8"/>
  <text x="30" y="28" fill="#7dd3fc" font-family="ui-monospace, Consolas, 'DejaVu Sans Mono', monospace" font-size="12" font-weight="700" letter-spacing="0.8">{escape(tag)}</text>
  {svg_coin(378, 15, px=2)}
  <text x="400" y="28" fill="#fde047" font-family="ui-monospace, Consolas, 'DejaVu Sans Mono', monospace" font-size="12" font-weight="700">{escape(badge)}</text>
  {svg_sprite(sprite_grid, sprite_pal, 24, 68, px=4)}
  <text x="86" y="84" fill="#f8fbff" font-family="-apple-system, 'Segoe UI', 'DejaVu Sans', sans-serif" font-size="18" font-weight="700">{escape(title)}</text>
  <text x="86" y="108" fill="#9cb2cc" font-family="-apple-system, 'Segoe UI', 'DejaVu Sans', sans-serif" font-size="12.5">{escape(desc)}</text>
  <rect x="22" y="142" width="6" height="6" fill="{status_color}"/>
  <text x="35" y="149" fill="{status_color}" font-family="ui-monospace, Consolas, 'DejaVu Sans Mono', monospace" font-size="11.5" font-weight="700">{escape(status_text)}</text>
  <rect x="394" y="131" width="106" height="28" fill="#1d4ed8" stroke="#60a5fa" stroke-width="1.5"/>
  <text x="447" y="149" text-anchor="middle" fill="#ffffff" font-family="ui-monospace, Consolas, 'DejaVu Sans Mono', monospace" font-size="11.5" font-weight="700">OPEN REPO ›</text>
</svg>
"""
    out_path.write_text(svg, encoding="utf-8")


def render_stats_svg(data: dict, out_path: Path) -> None:
    langs = data["languages"][:3]
    colors = ["#38bdf8", "#60a5fa", "#f6c453"]
    lang_rows = []
    for idx, (name, pct) in enumerate(langs):
        y = 58 + idx * 38
        col = colors[idx % len(colors)]
        segs = 27
        filled = max(1, round(segs * pct / 100.0)) if pct > 0 else 0
        bars = []
        for s in range(segs):
            bx = 592 + s * 16.5
            fill = col if s < filled else "#182a45"
            hi = f'<rect x="{bx:.1f}" y="{y+8}" width="13.5" height="2" fill="#e0f2fe" opacity="0.45"/>' if s < filled else ""
            bars.append(f'<rect x="{bx:.1f}" y="{y+8}" width="13.5" height="10" fill="{fill}"/>{hi}')
        lang_rows.append(
            f'<text x="592" y="{y}" fill="#cbd5e1" font-family="ui-monospace, Consolas, \'DejaVu Sans Mono\', monospace" font-size="12" font-weight="700">{escape(name)}</text>'
            f'<text x="1034" y="{y}" text-anchor="end" fill="#f8fbff" font-family="ui-monospace, Consolas, \'DejaVu Sans Mono\', monospace" font-size="12" font-weight="700">{pct:.1f}%</text>'
            + "".join(bars)
        )

    kpis = [
        ("REPOS", f"{data['public_repos']:02d}", "#7ec8f7"),
        ("COMMITS", f"{data['commits']:02d}", "#f8fbff"),
        ("RELEASES", f"{data['releases']:02d}", "#fde047"),
        ("STREAK", f"{data['current_streak']:02d}d", "#4ade80"),
    ]
    kpi_svg = []
    for idx, (lbl, val, col) in enumerate(kpis):
        x = 24 + idx * 132
        kpi_svg.append(
            f'<rect x="{x}" y="54" width="120" height="86" fill="#0b1526" stroke="#223b5c" stroke-width="1.5"/>'
            f'<rect x="{x}" y="54" width="4" height="86" fill="{col}"/>'
            f'<text x="{x+16}" y="80" fill="#8da6c2" font-family="ui-monospace, Consolas, \'DejaVu Sans Mono\', monospace" font-size="11" font-weight="700">{lbl}</text>'
            f'<text x="{x+16}" y="122" fill="{col}" font-family="ui-monospace, Consolas, \'DejaVu Sans Mono\', monospace" font-size="30" font-weight="700">{val}</text>'
        )

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="1060" height="172" viewBox="0 0 1060 172" shape-rendering="crispEdges">
  <rect x="0" y="0" width="1060" height="172" fill="#0e182a"/>
  <rect x="1.5" y="1.5" width="1057" height="169" fill="none" stroke="#2a4566" stroke-width="3"/>
  <rect x="24" y="18" width="3" height="14" fill="#f6c453"/>
  <text x="34" y="30" fill="#fde047" font-family="ui-monospace, Consolas, 'DejaVu Sans Mono', monospace" font-size="12" font-weight="700" letter-spacing="0.8">GITHUB TELEMETRY</text>
  <line x1="566" y1="22" x2="566" y2="150" stroke="#1d314c" stroke-width="2"/>
  <rect x="592" y="18" width="3" height="14" fill="#38bdf8"/>
  <text x="602" y="30" fill="#7dd3fc" font-family="ui-monospace, Consolas, 'DejaVu Sans Mono', monospace" font-size="12" font-weight="700" letter-spacing="0.8">LANGUAGES</text>
  <text x="1034" y="30" text-anchor="end" fill="#647f9e" font-family="ui-monospace, Consolas, 'DejaVu Sans Mono', monospace" font-size="11">UPDATED {escape(data['updated_at'])}</text>
  {''.join(kpi_svg)}
  {''.join(lang_rows)}
</svg>
"""
    out_path.write_text(svg, encoding="utf-8")


def render_skyline_svg(data: dict, out_path: Path) -> None:
    counts = list(data["weekly_counts"][-36:])
    if len(counts) < 36:
        counts = [0] * (36 - len(counts)) + counts
    max_c = max(max(counts), 4)
    bars = []
    bw, gap = 22, 6
    base_y = 138
    max_h = 84
    ox = 28
    # Faint sky-blue distant silhouettes
    for i in range(36):
        hx = ox + i * (bw + gap)
        bg_h = 18 + ((i * 19 + 11) % 34)
        bars.append(f'<rect x="{hx}" y="{base_y - bg_h}" width="{bw}" height="{bg_h}" fill="#14233b"/>')

    for i, cnt in enumerate(counts):
        x = ox + i * (bw + gap)
        if cnt <= 0:
            h = 8
            col = "#1f3554"
            cap = "#2d4c75"
        else:
            h = max(16, round(cnt / max_c * max_h))
            ratio = cnt / max_c
            col = "#93c5fd" if ratio >= 0.7 else ("#5ea8e8" if ratio >= 0.35 else "#3574b0")
            cap = "#e0f2fe"
        y = base_y - h
        bars.append(f'<rect x="{x}" y="{y}" width="{bw}" height="{h}" fill="{col}"/>')
        bars.append(f'<rect x="{x}" y="{y}" width="{bw}" height="3" fill="{cap}"/>')
        if cnt > 0:
            for wy in range(y + 8, base_y - 4, 9):
                wcol = "#fde047" if ((i + wy) % 3 == 0) else "#e0f2fe"
                bars.append(f'<rect x="{x+5}" y="{wy}" width="4" height="4" fill="{wcol}"/>')
                if bw >= 20 and ((i * 3 + wy) % 2 == 0):
                    bars.append(f'<rect x="{x+13}" y="{wy}" width="4" height="4" fill="#e0f2fe" opacity="0.8"/>')

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="1060" height="164" viewBox="0 0 1060 164" shape-rendering="crispEdges">
  <rect x="0" y="0" width="1060" height="164" fill="#0e182a"/>
  <rect x="1.5" y="1.5" width="1057" height="161" fill="none" stroke="#2a4566" stroke-width="3"/>
  <rect x="24" y="18" width="3" height="14" fill="#38bdf8"/>
  <text x="34" y="30" fill="#7dd3fc" font-family="ui-monospace, Consolas, 'DejaVu Sans Mono', monospace" font-size="12" font-weight="700" letter-spacing="0.8">ACTIVITY SKYLINE · LAST 36 WEEKS</text>
  <text x="1034" y="30" text-anchor="end" fill="#647f9e" font-family="ui-monospace, Consolas, 'DejaVu Sans Mono', monospace" font-size="11">PEAK {max(counts)} / WEEK · TOTAL {data['commits']}</text>
  {''.join(bars)}
  <rect x="24" y="138" width="1012" height="3" fill="#2c4e75"/>
</svg>
"""
    out_path.write_text(svg, encoding="utf-8")


def main() -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)
    data = fetch_github_data()
    print("Profile data:", json.dumps(data))
    render_hero_png(data, ASSETS / "hero.png")
    render_quest_svg(
        ASSETS / "quest-uu.svg",
        tag="DESKTOP TOOL",
        badge=data["uu_release"],
        title="uu-custom-screensaver",
        desc="UU Remote privacy screen with Band 2 overlay.",
        status_text="RELEASED",
        status_color="#4ade80",
        sprite_grid=MONITOR,
        sprite_pal={"B": "#385a82", "S": "#0c1729", "C": "#38bdf8", "W": "#e0f2fe"},
    )
    render_quest_svg(
        ASSETS / "quest-paper.svg",
        tag="AGENT SKILL",
        badge="25 CHECKS",
        title="paper-submission-review",
        desc="6-dimension academic paper review & PDF tool.",
        status_text="ACTIVE",
        status_color="#7dd3fc",
        sprite_grid=SCROLL,
        sprite_pal={"Y": "#f6c453", "W": "#f1f5f9", "B": "#2563eb"},
    )
    render_stats_svg(data, ASSETS / "stats.svg")
    render_skyline_svg(data, ASSETS / "skyline.svg")


if __name__ == "__main__":
    main()
