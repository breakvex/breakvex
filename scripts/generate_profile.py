#!/usr/bin/env python3
"""Generate animated English sky-blue pixel profile SVGs for breakvex."""

from __future__ import annotations

import base64
import datetime as dt
import json
import os
import random
import urllib.error
import urllib.request
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
SKY_BG = ASSETS / "hero_sky_bg.jpg"
USERNAME = os.environ.get("PROFILE_USER", "breakvex")
TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()

# Verified live baseline fallback (used only when API is rate-limited/offline)
DEFAULT_DATA = {
    "commits": 7,
    "public_repos": 3,
    "releases": 1,
    "stars": 0,
    "current_streak": 2,
    "longest_streak": 2,
    "uu_release": "v1.4.0-rc9",
    "languages": [("Python", 92.4), ("PowerShell", 4.9), ("C#", 2.4)],
    "weekly_counts": [0] * 33 + [1, 1, 5],
    "updated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d"),
}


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


def svg_coin(ox: int, oy: int, px: int = 2, cls: str = "") -> str:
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
    inner = "".join(
        f'<rect x="{ox+c*px}" y="{oy+r*px}" width="{px}" height="{px}" fill="{pal[ch]}"/>'
        for r, row in enumerate(grid)
        for c, ch in enumerate(row)
        if ch in pal
    )
    if cls:
        return f'<g class="{cls}">{inner}</g>'
    return inner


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


def render_hero_svg(data: dict, out_path: Path) -> None:
    W, H = 1080, 288
    LEFT_W = 428

    commits = int(data["commits"])
    repos = int(data["public_repos"])
    releases = int(data["releases"])
    stars = int(data["stars"])
    total_xp = commits + repos * 5 + releases * 10 + stars * 3
    level = 1 + total_xp // 20
    exp_cur = total_xp % 20
    exp_pct = exp_cur / 20.0 * 100.0

    # Embed clean kite-less sky cityscape JPEG directly inside SVG
    bg_b64 = ""
    if SKY_BG.is_file():
        bg_b64 = base64.b64encode(SKY_BG.read_bytes()).decode("ascii")

    # Silky 4px pixel-shatter dissolve (with a few twinkling accent squares!)
    rng = random.Random(42)
    cell = 4
    d_start = LEFT_W - 4
    d_width = 148
    cols = d_width // cell
    rows = H // cell
    navy_shades = ["#0f192d", "#152642", "#1e3a5f", "#2b5d94"]
    accents = ["#38bdf8", "#7dd3fc", "#f6c453"]
    dissolve_rects = []
    for r in range(rows):
        for c in range(cols):
            t = c / max(1, cols - 1)
            if t < 0.16:
                prob = 0.96
            elif t < 0.50:
                prob = 0.90 - (t - 0.16) * 1.65
            elif t < 0.82:
                prob = 0.34 - (t - 0.50) * 0.85
            else:
                prob = 0.05
            if rng.random() < prob:
                col = navy_shades[0]
                cls = ""
                if t > 0.25 and rng.random() < 0.30:
                    col = rng.choice(navy_shades[1:])
                if t > 0.52 and rng.random() < 0.14:
                    col = rng.choice(accents)
                    cls = ' class="twk1"' if (r + c) % 2 == 0 else ' class="twk2"'
                x0 = d_start + c * cell
                y0 = r * cell
                dissolve_rects.append(f'<rect x="{x0}" y="{y0}" width="{cell}" height="{cell}" fill="{col}"{cls}/>')

    # Segmented cyan EXP progress bar
    bar_x0, bar_y0 = 30, 174
    segs = 30
    seg_w, seg_h, seg_gap = 10, 14, 2
    frame_w = segs * (seg_w + seg_gap) - seg_gap + 8
    filled = round(segs * exp_pct / 100.0)
    bar_rects = []
    for i in range(segs):
        sx = bar_x0 + 4 + i * (seg_w + seg_gap)
        sy = bar_y0 + 4
        if i < filled:
            bar_rects.append(
                f'<rect x="{sx}" y="{sy}" width="{seg_w}" height="{seg_h}" fill="#29c7ea"/>'
                f'<rect x="{sx}" y="{sy}" width="{seg_w}" height="3" fill="#a5f3fc"/>'
            )
        else:
            bar_rects.append(f'<rect x="{sx}" y="{sy}" width="{seg_w}" height="{seg_h}" fill="#14263f"/>')

    # Clip width of active sweep to filled segments
    fill_px = max(12, filled * (seg_w + seg_gap))

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" shape-rendering="crispEdges">
  <defs>
    <clipPath id="hero-clip"><rect x="2" y="2" width="{W-4}" height="{H-4}"/></clipPath>
    <clipPath id="exp-clip"><rect x="{bar_x0+4}" y="{bar_y0+4}" width="{fill_px}" height="{seg_h}"/></clipPath>
    <linearGradient id="sweep" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="#ffffff" stop-opacity="0"/>
      <stop offset="50%" stop-color="#e0f2fe" stop-opacity="0.72"/>
      <stop offset="100%" stop-color="#ffffff" stop-opacity="0"/>
    </linearGradient>
    <style>
      @keyframes kiteFloat {{
        0%   {{ transform: translate(0px, 0px) rotate(0deg); }}
        25%  {{ transform: translate(7px, -11px) rotate(3.2deg); }}
        50%  {{ transform: translate(-4px, -6px) rotate(-2.4deg); }}
        75%  {{ transform: translate(5px, -14px) rotate(2.1deg); }}
        100% {{ transform: translate(0px, 0px) rotate(0deg); }}
      }}
      @keyframes tailWave {{
        0%, 100% {{ transform: rotate(0deg) skewY(0deg); }}
        50%      {{ transform: rotate(-6deg) skewY(5deg); }}
      }}
      @keyframes stringSway {{
        0%, 100% {{ transform: translate(0px, 0px) rotate(0deg); }}
        50%      {{ transform: translate(4px, -6px) rotate(1.1deg); }}
      }}
      @keyframes cloudDriftA {{
        0%   {{ transform: translateX(-80px); opacity: 0; }}
        10%  {{ opacity: 0.72; }}
        90%  {{ opacity: 0.72; }}
        100% {{ transform: translateX(760px); opacity: 0; }}
      }}
      @keyframes cloudDriftB {{
        0%   {{ transform: translateX(-110px); opacity: 0; }}
        12%  {{ opacity: 0.48; }}
        88%  {{ opacity: 0.48; }}
        100% {{ transform: translateX(760px); opacity: 0; }}
      }}
      @keyframes birdGlide {{
        0%   {{ transform: translate(0px, 0px); opacity: 0; }}
        12%  {{ opacity: 0.9; }}
        88%  {{ opacity: 0.9; }}
        100% {{ transform: translate(320px, -18px); opacity: 0; }}
      }}
      @keyframes coinBob {{
        0%, 100% {{ transform: translateY(0px); }}
        50%      {{ transform: translateY(-3px); }}
      }}
      @keyframes pulse {{
        0%, 100% {{ opacity: 1; }}
        50%      {{ opacity: 0.32; }}
      }}
      @keyframes twinkle {{
        0%, 100% {{ opacity: 0.15; transform: scale(0.75); }}
        50%      {{ opacity: 1; transform: scale(1.15); }}
      }}
      @keyframes expSweep {{
        0%   {{ transform: translateX(-80px); }}
        100% {{ transform: translateX(380px); }}
      }}
      .kite-grp {{ transform-origin: 888px 104px; animation: kiteFloat 7.2s ease-in-out infinite; }}
      .tail-grp {{ transform-origin: 858px 136px; animation: tailWave 2.4s ease-in-out infinite; }}
      .str-grp  {{ transform-origin: 650px 288px; animation: stringSway 7.2s ease-in-out infinite; }}
      .cloud-a  {{ animation: cloudDriftA 34s linear infinite; }}
      .cloud-b  {{ animation: cloudDriftB 48s linear infinite -18s; }}
      .bird-1   {{ animation: birdGlide 22s linear infinite -4s; }}
      .bird-2   {{ animation: birdGlide 26s linear infinite -15s; }}
      .coin-bob {{ animation: coinBob 2.6s ease-in-out infinite; }}
      .dot-live {{ animation: pulse 2.2s ease-in-out infinite; }}
      .twk1     {{ animation: pulse 3.1s ease-in-out infinite; }}
      .twk2     {{ animation: pulse 4.3s ease-in-out infinite -1.5s; }}
      .spark-1  {{ transform-origin: 822px 60px; animation: twinkle 3.2s ease-in-out infinite; }}
      .spark-2  {{ transform-origin: 966px 146px; animation: twinkle 4.1s ease-in-out infinite -1.7s; }}
      .spark-3  {{ transform-origin: 760px 118px; animation: twinkle 3.7s ease-in-out infinite -0.9s; }}
      .exp-swp  {{ animation: expSweep 3.4s ease-in-out infinite; }}
    </style>
  </defs>

  <g clip-path="url(#hero-clip)">
    <!-- Background Navy + Clean Pixel Sky Cityscape -->
    <rect x="0" y="0" width="{W}" height="{H}" fill="#0f192d"/>
    {f'<image href="data:image/jpeg;base64,{bg_b64}" x="{LEFT_W-40}" y="0" width="692" height="288" preserveAspectRatio="xMidYMid slice"/>' if bg_b64 else ''}

    <!-- Softly Drifting Pixel Clouds -->
    <g class="cloud-a">
      <rect x="420" y="44" width="64" height="10" fill="#f0f9ff"/>
      <rect x="434" y="34" width="36" height="10" fill="#ffffff"/>
      <rect x="444" y="28" width="16" height="6" fill="#ffffff"/>
    </g>
    <g class="cloud-b">
      <rect x="410" y="138" width="84" height="10" fill="#e0f2fe"/>
      <rect x="428" y="126" width="44" height="12" fill="#f0f9ff"/>
      <rect x="442" y="120" width="18" height="6" fill="#ffffff"/>
    </g>

    <!-- Distant Gliding Pixel Birds -->
    <g class="bird-1" fill="#ffffff">
      <rect x="570" y="72" width="4" height="2"/>
      <rect x="574" y="74" width="4" height="2"/>
      <rect x="578" y="72" width="4" height="2"/>
    </g>
    <g class="bird-2" fill="#f0f9ff">
      <rect x="598" y="96" width="3" height="2"/>
      <rect x="601" y="98" width="3" height="2"/>
      <rect x="604" y="96" width="3" height="2"/>
    </g>

    <!-- Twinkling Pixel Sparkles -->
    <g class="spark-1" fill="#ffffff">
      <rect x="820" y="59" width="5" height="2"/>
      <rect x="821.5" y="57.5" width="2" height="5"/>
    </g>
    <g class="spark-2" fill="#fef08a">
      <rect x="964" y="145" width="5" height="2"/>
      <rect x="965.5" y="143.5" width="2" height="5"/>
    </g>
    <g class="spark-3" fill="#e0f2fe">
      <rect x="758" y="117" width="4" height="2"/>
      <rect x="759" y="116" width="2" height="4"/>
    </g>

    <!-- Animated Floating White Diamond Kite + Attached String + Fluttering Ribbon -->
    <g class="kite-grp">
      <line x1="636" y1="322" x2="858" y2="136" stroke="#f0f9ff" stroke-width="1.6" stroke-opacity="0.72" shape-rendering="geometricPrecision"/>
      <!-- Fluttering white-blue ribbon tail -->
      <g class="tail-grp" shape-rendering="geometricPrecision">
        <path d="M858 136 C838 156, 818 148, 798 168 C786 180, 774 176, 766 190" fill="none" stroke="#dbeafe" stroke-width="6.5" stroke-linecap="square" opacity="0.55"/>
        <path d="M858 136 C838 156, 818 148, 798 168 C786 180, 774 176, 766 190" fill="none" stroke="#ffffff" stroke-width="4" stroke-linecap="square"/>
      </g>
      <!-- Kite shadow tint -->
      <polygon points="898,64 928,108 860,138 852,92" fill="#1e3a5f" opacity="0.18"/>
      <!-- Main crisp white diamond kite -->
      <g shape-rendering="geometricPrecision">
        <polygon points="896,60 926,104 858,136 850,90" fill="#f8fbff" stroke="#33557a" stroke-width="2" stroke-linejoin="round"/>
        <!-- Subtle shaded facet + sunlit edge -->
        <polygon points="896,60 858,136 850,90" fill="#dbeafe" opacity="0.55"/>
        <line x1="896" y1="60" x2="926" y2="104" stroke="#fde047" stroke-width="2" opacity="0.85"/>
        <!-- Cross spars -->
        <line x1="896" y1="60" x2="858" y2="136" stroke="#33557a" stroke-width="1.8"/>
        <line x1="850" y1="90" x2="926" y2="104" stroke="#33557a" stroke-width="1.8"/>
        <!-- Center tie knot -->
        <circle cx="881" cy="96" r="2.2" fill="#33557a"/>
      </g>
    </g>

    <!-- Solid Left Navy Cockpit Panel + 4px Shatter Dissolve -->
    <rect x="0" y="0" width="{LEFT_W-2}" height="{H}" fill="#0f192d"/>
    {''.join(dissolve_rects)}

    <!-- Left Content (100% English, Zero Bio) -->
    <text x="30" y="42" fill="#93c5fd" font-family="-apple-system, 'Segoe UI', 'DejaVu Sans', sans-serif" font-size="16" font-weight="700" letter-spacing="0.4">{escape(USERNAME)}</text>

    {svg_coin(30, 72, px=5, cls="coin-bob")}
    <text x="84" y="106" fill="#f8fbff" font-family="ui-monospace, Consolas, 'DejaVu Sans Mono', monospace" font-size="52" font-weight="700">{commits}</text>
    <text x="{98 + len(str(commits))*31}" y="105" fill="#cbd5e1" font-family="-apple-system, 'Segoe UI', 'DejaVu Sans', sans-serif" font-size="16" font-weight="500" letter-spacing="1">COMMITS</text>

    <!-- Gold-framed LVL badge -->
    <rect x="310" y="72" width="94" height="38" fill="#080e1a"/>
    <rect x="310" y="69" width="94" height="38" fill="#302712" stroke="#f6c453" stroke-width="2"/>
    <text x="357" y="94" text-anchor="middle" fill="#fde047" font-family="ui-monospace, Consolas, 'DejaVu Sans Mono', monospace" font-size="16" font-weight="700">LVL {level:02d}</text>

    <!-- Segmented Cyan EXP Bar with Shimmer Sweep -->
    <text x="30" y="160" fill="#9fb8d6" font-family="ui-monospace, Consolas, 'DejaVu Sans Mono', monospace" font-size="13">EXP {exp_cur} / 20</text>
    <text x="400" y="160" text-anchor="end" fill="#9fb8d6" font-family="ui-monospace, Consolas, 'DejaVu Sans Mono', monospace" font-size="13">{exp_pct:.1f}%</text>
    <rect x="{bar_x0}" y="{bar_y0}" width="{frame_w}" height="{seg_h+8}" fill="#0a1220" stroke="#2b4a6f" stroke-width="2"/>
    {''.join(bar_rects)}
    <g clip-path="url(#exp-clip)">
      <rect class="exp-swp" x="{bar_x0}" y="{bar_y0+4}" width="64" height="{seg_h}" fill="url(#sweep)"/>
    </g>

    <!-- Bottom Counters -->
    <line x1="30" y1="226" x2="400" y2="226" stroke="#1e324d" stroke-width="2"/>
    <text x="30" y="254" fill="#9fb8d6" font-family="ui-monospace, Consolas, 'DejaVu Sans Mono', monospace" font-size="12.5">REPOS <tspan fill="#fde047" font-weight="700">{repos}</tspan>   RELEASES <tspan fill="#fde047" font-weight="700">{releases}</tspan>   STARS <tspan fill="#fde047" font-weight="700">{stars}</tspan></text>
    <rect class="dot-live" x="340" y="246" width="6" height="6" fill="#4ade80"/>
    <text x="352" y="254" fill="#7dd3fc" font-family="ui-monospace, Consolas, 'DejaVu Sans Mono', monospace" font-size="12.5" font-weight="700">ONLINE</text>
  </g>

  <!-- Crisp Single Outer Pixel Border -->
  <rect x="1.5" y="1.5" width="{W-3}" height="{H-3}" fill="none" stroke="#2c4e75" stroke-width="3"/>
</svg>
"""
    out_path.write_text(svg, encoding="utf-8")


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
    extra_anim_svg: str = "",
) -> None:
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="528" height="176" viewBox="0 0 528 176" shape-rendering="crispEdges">
  <defs>
    <style>
      @keyframes blink {{ 0%, 100% {{ opacity: 1; }} 50% {{ opacity: 0.3; }} }}
      @keyframes bob {{ 0%, 100% {{ transform: translateY(0px); }} 50% {{ transform: translateY(-2px); }} }}
      .qdot {{ animation: blink 2.4s ease-in-out infinite; }}
      .qcoin {{ animation: bob 2.8s ease-in-out infinite; }}
    </style>
  </defs>
  <rect x="0" y="0" width="528" height="176" fill="#0e182a"/>
  <rect x="1.5" y="1.5" width="525" height="173" fill="none" stroke="#2a4566" stroke-width="3"/>
  <line x1="20" y1="44" x2="508" y2="44" stroke="#1d314c" stroke-width="2"/>
  <rect x="20" y="16" width="3" height="14" fill="#38bdf8"/>
  <text x="30" y="28" fill="#7dd3fc" font-family="ui-monospace, Consolas, 'DejaVu Sans Mono', monospace" font-size="12" font-weight="700" letter-spacing="0.8">{escape(tag)}</text>
  {svg_coin(386, 15, px=2, cls="qcoin")}
  <text x="408" y="28" fill="#fde047" font-family="ui-monospace, Consolas, 'DejaVu Sans Mono', monospace" font-size="12" font-weight="700">{escape(badge)}</text>
  {svg_sprite(sprite_grid, sprite_pal, 24, 68, px=4)}
  {extra_anim_svg}
  <text x="86" y="84" fill="#f8fbff" font-family="-apple-system, 'Segoe UI', 'DejaVu Sans', sans-serif" font-size="18" font-weight="700">{escape(title)}</text>
  <text x="86" y="108" fill="#9cb2cc" font-family="-apple-system, 'Segoe UI', 'DejaVu Sans', sans-serif" font-size="12.5">{escape(desc)}</text>
  <rect class="qdot" x="22" y="142" width="6" height="6" fill="{status_color}"/>
  <text x="35" y="149" fill="{status_color}" font-family="ui-monospace, Consolas, 'DejaVu Sans Mono', monospace" font-size="11.5" font-weight="700">{escape(status_text)}</text>
  <rect x="402" y="131" width="106" height="28" fill="#1d4ed8" stroke="#60a5fa" stroke-width="1.5"/>
  <text x="455" y="149" text-anchor="middle" fill="#ffffff" font-family="ui-monospace, Consolas, 'DejaVu Sans Mono', monospace" font-size="11.5" font-weight="700">OPEN REPO ›</text>
</svg>
"""
    out_path.write_text(svg, encoding="utf-8")


def render_stats_svg(data: dict, out_path: Path) -> None:
    """Clean, airy borderless telemetry row (no heavy inner boxes or thick left stripes)."""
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
            fill = col if s < filled else "#16263d"
            hi = f'<rect x="{bx:.1f}" y="{y+8}" width="13.5" height="2" fill="#e0f2fe" opacity="0.45"/>' if s < filled else ""
            bars.append(f'<rect x="{bx:.1f}" y="{y+8}" width="13.5" height="10" fill="{fill}"/>{hi}')
        lang_rows.append(
            f'<text x="592" y="{y}" fill="#cbd5e1" font-family="ui-monospace, Consolas, \'DejaVu Sans Mono\', monospace" font-size="12" font-weight="700">{escape(name)}</text>'
            f'<text x="1034" y="{y}" text-anchor="end" fill="#f8fbff" font-family="ui-monospace, Consolas, \'DejaVu Sans Mono\', monospace" font-size="12" font-weight="700">{pct:.1f}%</text>'
            + "".join(bars)
        )

    # Top language bar animated shimmer width
    py_pct = langs[0][1] if langs else 0
    py_fill_w = max(20, round(27 * py_pct / 100.0) * 16.5)

    kpis = [
        ("REPOS", f"{data['public_repos']:02d}", "#7ec8f7", ""),
        ("COMMITS", f"{data['commits']:02d}", "#f8fbff", ""),
        ("RELEASES", f"{data['releases']:02d}", "#fde047", ""),
        ("STREAK", f"{data['current_streak']:02d}d", "#4ade80", " class='sdot'"),
    ]
    kpi_svg = []
    col_w = 134
    for idx, (lbl, val, col, dcls) in enumerate(kpis):
        x = 30 + idx * col_w
        if idx > 0:
            kpi_svg.append(f'<line x1="{x - 16}" y1="68" x2="{x - 16}" y2="134" stroke="#1b2f48" stroke-width="1"/>')
        kpi_svg.append(
            f'<rect{dcls} x="{x}" y="72" width="5" height="5" fill="{col}"/>'
            f'<text x="{x+11}" y="79" fill="#7c98b6" font-family="ui-monospace, Consolas, \'DejaVu Sans Mono\', monospace" font-size="11" font-weight="700" letter-spacing="0.6">{lbl}</text>'
            f'<text x="{x}" y="124" fill="{col}" font-family="ui-monospace, Consolas, \'DejaVu Sans Mono\', monospace" font-size="36" font-weight="700">{val}</text>'
        )

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="1060" height="172" viewBox="0 0 1060 172" shape-rendering="crispEdges">
  <defs>
    <clipPath id="lang-clip"><rect x="592" y="66" width="{py_fill_w:.1f}" height="10"/></clipPath>
    <linearGradient id="lang-swp" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="#ffffff" stop-opacity="0"/>
      <stop offset="50%" stop-color="#e0f2fe" stop-opacity="0.58"/>
      <stop offset="100%" stop-color="#ffffff" stop-opacity="0"/>
    </linearGradient>
    <style>
      @keyframes blink {{ 0%, 100% {{ opacity: 1; }} 50% {{ opacity: 0.28; }} }}
      @keyframes sweep {{ 0% {{ transform: translateX(-80px); }} 100% {{ transform: translateX(480px); }} }}
      .sdot {{ animation: blink 2.1s ease-in-out infinite; }}
      .lswp {{ animation: sweep 3.8s ease-in-out infinite; }}
    </style>
  </defs>
  <rect x="0" y="0" width="1060" height="172" fill="#0e182a"/>
  <rect x="1.5" y="1.5" width="1057" height="169" fill="none" stroke="#2a4566" stroke-width="3"/>
  <rect x="28" y="18" width="3" height="14" fill="#f6c453"/>
  <text x="38" y="30" fill="#fde047" font-family="ui-monospace, Consolas, 'DejaVu Sans Mono', monospace" font-size="12" font-weight="700" letter-spacing="0.8">OVERVIEW</text>
  <line x1="560" y1="22" x2="560" y2="150" stroke="#1d314c" stroke-width="1.5"/>
  <rect x="592" y="18" width="3" height="14" fill="#38bdf8"/>
  <text x="602" y="30" fill="#7dd3fc" font-family="ui-monospace, Consolas, 'DejaVu Sans Mono', monospace" font-size="12" font-weight="700" letter-spacing="0.8">LANGUAGES</text>
  <text x="1034" y="30" text-anchor="end" fill="#647f9e" font-family="ui-monospace, Consolas, 'DejaVu Sans Mono', monospace" font-size="11">UPDATED {escape(data['updated_at'])}</text>
  {''.join(kpi_svg)}
  {''.join(lang_rows)}
  <g clip-path="url(#lang-clip)">
    <rect class="lswp" x="592" y="66" width="80" height="10" fill="url(#lang-swp)"/>
  </g>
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
                wcls = f' class="w{(i + wy) % 3}"'
                bars.append(f'<rect{wcls} x="{x+5}" y="{wy}" width="4" height="4" fill="{wcol}"/>')
                if (i * 3 + wy) % 2 == 0:
                    bars.append(f'<rect class="w{(i + wy + 1) % 3}" x="{x+13}" y="{wy}" width="4" height="4" fill="#e0f2fe"/>')

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="1060" height="164" viewBox="0 0 1060 164" shape-rendering="crispEdges">
  <defs>
    <clipPath id="sky-clip"><rect x="2" y="2" width="1056" height="160"/></clipPath>
    <style>
      @keyframes win0 {{ 0%, 100% {{ opacity: 1; }} 50% {{ opacity: 0.25; }} }}
      @keyframes win1 {{ 0%, 100% {{ opacity: 0.9; }} 40% {{ opacity: 0.2; }} 80% {{ opacity: 1; }} }}
      @keyframes win2 {{ 0%, 100% {{ opacity: 0.4; }} 50% {{ opacity: 1; }} }}
      @keyframes drift {{ 0% {{ transform: translateX(-120px); }} 100% {{ transform: translateX(1160px); }} }}
      .w0 {{ animation: win0 3.2s ease-in-out infinite; }}
      .w1 {{ animation: win1 4.4s ease-in-out infinite -1.1s; }}
      .w2 {{ animation: win2 3.8s ease-in-out infinite -2.0s; }}
      .scloud {{ animation: drift 46s linear infinite -10s; }}
      .scloud2 {{ animation: drift 62s linear infinite -36s; }}
    </style>
  </defs>
  <rect x="0" y="0" width="1060" height="164" fill="#0e182a"/>
  <g clip-path="url(#sky-clip)">
    <!-- Softly Drifting Background Pixel Clouds -->
    <g class="scloud" opacity="0.16" fill="#93c5fd">
      <rect x="0" y="54" width="66" height="8"/><rect x="14" y="46" width="38" height="8"/>
    </g>
    <g class="scloud2" opacity="0.12" fill="#e0f2fe">
      <rect x="0" y="72" width="52" height="6"/><rect x="12" y="66" width="28" height="6"/>
    </g>
    <rect x="24" y="18" width="3" height="14" fill="#38bdf8"/>
    <text x="34" y="30" fill="#7dd3fc" font-family="ui-monospace, Consolas, 'DejaVu Sans Mono', monospace" font-size="12" font-weight="700" letter-spacing="0.8">ACTIVITY SKYLINE · LAST 36 WEEKS</text>
    <text x="1034" y="30" text-anchor="end" fill="#647f9e" font-family="ui-monospace, Consolas, 'DejaVu Sans Mono', monospace" font-size="11">PEAK {max(counts)} / WEEK · TOTAL {data['commits']}</text>
    {''.join(bars)}
    <rect x="24" y="138" width="1012" height="3" fill="#2c4e75"/>
  </g>
  <rect x="1.5" y="1.5" width="1057" height="161" fill="none" stroke="#2a4566" stroke-width="3"/>
</svg>
"""
    out_path.write_text(svg, encoding="utf-8")


def main() -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)
    data = fetch_github_data()
    print("Profile data:", json.dumps(data))
    render_hero_svg(data, ASSETS / "hero.svg")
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
        extra_anim_svg='<rect class="qdot" x="40" y="80" width="8" height="4" fill="#ffffff" opacity="0.85"/>',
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
        extra_anim_svg='<rect class="qdot" x="32" y="84" width="24" height="4" fill="#38bdf8" opacity="0.45"/>',
    )
    render_stats_svg(data, ASSETS / "stats.svg")
    render_skyline_svg(data, ASSETS / "skyline.svg")


if __name__ == "__main__":
    main()
