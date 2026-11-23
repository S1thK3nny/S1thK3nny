"""Generate assets/stats.svg from public GitHub data."""

import datetime
import html
import json
import os
import urllib.request
from pathlib import Path

USER = os.environ.get("GITHUB_REPOSITORY_OWNER") or "S1thK3nny"
OUT = Path(__file__).resolve().parent.parent / "assets" / "stats.svg"

INCLUDE_FORKS = {"BF2GameExt"}
EXCLUDE_REPOS = set()
EXCLUDE_LANGS = {"HLSL", "Batchfile", "CSS", "Dockerfile", "ShaderLab", "HTML"}
MIN_SHARE = 0.15
MAX_LANGS = 8

FALLBACK_COLOR = "#8b949e"

QUERY = """
query($login: String!, $cursor: String) {
  user(login: $login) {
    createdAt
    repositories(first: 100, after: $cursor, ownerAffiliations: OWNER, privacy: PUBLIC) {
      pageInfo { hasNextPage endCursor }
      nodes {
        name
        isFork
        stargazerCount
        languages(first: 100) { edges { size node { name color } } }
      }
    }
  }
}
"""


def request(url, body=None):
    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        raise SystemExit("GITHUB_TOKEN is not set; GitHub's GraphQL API needs a token.")
    req = urllib.request.Request(url, data=body and json.dumps(body).encode(), headers={
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "User-Agent": "profile-stats-script",
    })
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def graphql(variables):
    data = request("https://api.github.com/graphql", {"query": QUERY, "variables": variables})
    if data.get("errors"):
        raise SystemExit(f"GraphQL error: {data['errors']}")
    return data["data"]["user"]


def collect():
    repos, cursor = [], None
    while True:
        user = graphql({"login": USER, "cursor": cursor})
        page = user["repositories"]
        repos += page["nodes"]
        if not page["pageInfo"]["hasNextPage"]:
            break
        cursor = page["pageInfo"]["endCursor"]
    repos = [r for r in repos
             if r["name"] not in EXCLUDE_REPOS
             and (not r["isFork"] or r["name"] in INCLUDE_FORKS)]

    lang_repos, colors = {}, {}
    for r in repos:
        langs = [e for e in r["languages"]["edges"] if e["node"]["name"] not in EXCLUDE_LANGS]
        total = sum(e["size"] for e in langs)
        for e in langs:
            name = e["node"]["name"]
            colors[name] = e["node"]["color"]
            if total and e["size"] / total >= MIN_SHARE:
                lang_repos[name] = lang_repos.get(name, 0) + 1

    commits = request(f"https://api.github.com/search/commits?q=author:{USER}&per_page=1")["total_count"]
    created = datetime.datetime.fromisoformat(user["createdAt"].replace("Z", "+00:00"))
    years = (datetime.datetime.now(datetime.timezone.utc) - created).days // 365

    langs = sorted(lang_repos.items(), key=lambda kv: (-kv[1], kv[0]))[:MAX_LANGS]
    return {
        "commits": commits,
        "repos": len(repos),
        "stars": sum(r["stargazerCount"] for r in repos),
        "years": years,
        "langs": langs,
        "colors": {name: colors.get(name) or FALLBACK_COLOR for name, _ in langs},
    }


def lighten(hex_color, amount):
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    mix = lambda c: round(c + (255 - c) * amount)
    return f"#{mix(r):02x}{mix(g):02x}{mix(b):02x}"


def luminance(hex_color):
    def chan(c):
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * chan(r) + 0.7152 * chan(g) + 0.0722 * chan(b)


def render(s):
    width, pad = 480, 20
    tiles = [("Commits", s["commits"]), ("Repos", s["repos"]),
             ("Stars", s["stars"]), ("Years on GitHub", s["years"])]
    langs = s["langs"]
    cols = 4
    legend_rows = (len(langs) + cols - 1) // cols
    height = 150 + legend_rows * 22

    css = [".t{fill:#1f2328}.m{fill:#59636e}.b{stroke:#d1d9e0}"]
    dark = [".t{fill:#e6edf3}.m{fill:#9198a1}.b{stroke:#3d444d}"]
    for i, (lang, _) in enumerate(langs):
        color = s["colors"][lang]
        css.append(f".l{i}{{fill:{color}}}")
        if luminance(color) < 0.05:  # too dark to see on GitHub's dark theme
            dark.append(f".l{i}{{fill:{lighten(color, 0.45)}}}")

    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" font-family="-apple-system,BlinkMacSystemFont,'
        f"'Segoe UI','Noto Sans',Helvetica,Arial,sans-serif\">",
        f"<title>GitHub stats for {html.escape(USER)}</title>",
        f"<style>{''.join(css)}@media (prefers-color-scheme:dark){{{''.join(dark)}}}</style>",
        f'<rect class="b" x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="8" fill="none"/>',
    ]

    tile_w = (width - 2 * pad) / len(tiles)
    for i, (label, value) in enumerate(tiles):
        x = pad + i * tile_w
        out.append(f'<text class="t" x="{x:.1f}" y="52" font-size="26" font-weight="600">{value:,}</text>')
        out.append(f'<text class="m" x="{x:.1f}" y="72" font-size="12">{label}</text>')

    out.append(f'<text class="m" x="{pad}" y="108" font-size="12">Languages, by number of repos</text>')
    total = sum(n for _, n in langs) or 1
    bar_w, x = width - 2 * pad, float(pad)
    out.append(f'<clipPath id="r"><rect x="{pad}" y="118" width="{bar_w}" height="8" rx="4"/></clipPath><g clip-path="url(#r)">')
    for i, (_, n) in enumerate(langs):
        w = bar_w * n / total
        out.append(f'<rect class="l{i}" x="{x:.2f}" y="118" width="{w + 0.5:.2f}" height="8"/>')
        x += w
    out.append("</g>")

    col_w = (width - 2 * pad) / cols
    for i, (lang, n) in enumerate(langs):
        cx = pad + (i % cols) * col_w
        cy = 150 + (i // cols) * 22
        out.append(f'<circle class="l{i}" cx="{cx + 5:.1f}" cy="{cy - 4}" r="5"/>')
        out.append(f'<text class="t" x="{cx + 16:.1f}" y="{cy}" font-size="12">{html.escape(lang)} '
                   f'<tspan class="m">{n}</tspan></text>')

    out.append("</svg>")
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    stats = collect()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(render(stats), encoding="utf-8", newline="\n")
    print(json.dumps(stats))
