"""產生主頁的兩張統計圖卡（各有淺色與深色版）。只用標準函式庫與 git。

GH_TOKEN 要能讀取想統計的庫。這個庫的 Actions 記錄是公開的，
所以任何輸出與錯誤訊息都不能帶有庫名。
"""
import base64, collections, datetime as dt, json, os, re, subprocess, sys, tempfile, time
import urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

TOKEN = os.environ["GH_TOKEN"]
OUT = Path(__file__).resolve().parent.parent / "profile"
TZ = dt.timezone(dt.timedelta(hours=8))
SINCE = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=365)
MAX_ADDED = 3000  # 單次新增超過這個行數的檔案多半是生成或匯入的

LANGS = {
    ".go": "Go", ".ts": "TypeScript", ".tsx": "TypeScript", ".js": "JavaScript", ".jsx": "JavaScript",
    ".mjs": "JavaScript", ".py": "Python", ".rs": "Rust", ".astro": "Astro", ".vue": "Vue",
    ".svelte": "Svelte", ".css": "CSS", ".scss": "CSS", ".html": "HTML", ".sql": "SQL", ".sh": "Shell",
    ".proto": "Protobuf", ".c": "C/C++", ".h": "C/C++", ".cpp": "C/C++", ".cu": "CUDA", ".r": "R",
    ".typ": "Typst", ".tex": "TeX", ".lua": "Lua",
}
GENERATED = re.compile(
    r"(^|/)(vendor|node_modules|dist|build|gen|generated|__generated__|third_party|ent|goesi)/"
    r"|(^|/)docs/docs\.go$|\.pb\.go$|_pb\.(ts|js)$|\.connect\.go$|_gen\.go$|\.gen\.|\.min\.|\.sql\.go$|\.d\.ts$"
)
THEMES = {
    "light": dict(ink="#16191d", muted="#59616b", rule="#c6ccd3", bar="#2a3a9c"),
    "dark": dict(ink="#dde1e6", muted="#8d96a0", rule="#2e353c", bar="#a3b0ff"),
}


def api(path, body=None):
    req = urllib.request.Request(
        "https://api.github.com/" + path,
        data=json.dumps(body).encode() if body else None,
        headers={"Authorization": "Bearer " + TOKEN, "Accept": "application/vnd.github+json",
                 "User-Agent": "profile-cards"},
    )
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=40) as r:
                return json.load(r)
        except OSError:
            if attempt == 3:
                raise
            time.sleep(2 ** attempt * 2)


def gql(query, **variables):
    r = api("graphql", {"query": query, "variables": variables})
    if r.get("errors"):
        raise RuntimeError("GraphQL query failed")
    return r["data"]


def search_count(kind, q):
    for _ in range(4):
        r = api(f"search/{kind}?per_page=1&q={urllib.parse.quote(q)}")
        if not r["incomplete_results"]:
            return r["total_count"]
        time.sleep(3)
    raise RuntimeError("search results stayed incomplete")


def list_repos():
    names, cursor = [], None
    while True:
        p = gql("""query($c:String){viewer{repositories(first:100,after:$c,isFork:false,
            affiliations:[OWNER,COLLABORATOR,ORGANIZATION_MEMBER],
            ownerAffiliations:[OWNER,COLLABORATOR,ORGANIZATION_MEMBER])
            {nodes{nameWithOwner} pageInfo{hasNextPage endCursor}}}}""", c=cursor)["viewer"]["repositories"]
        names += [n["nameWithOwner"] for n in p["nodes"]]
        if not p["pageInfo"]["hasNextPage"]:
            return names
        cursor = p["pageInfo"]["endCursor"]


def my_commits(repo, me):
    """預設分支上屬於我的提交：{sha: 作者時間}。"""
    owner, name = repo.split("/")
    found, cursor = {}, None
    while True:
        ref = gql("""query($o:String!,$n:String!,$m:ID!,$c:String,$s:GitTimestamp!){repository(owner:$o,name:$n)
            {defaultBranchRef{target{... on Commit{history(first:100,after:$c,author:{id:$m},since:$s)
            {nodes{oid authoredDate} pageInfo{hasNextPage endCursor}}}}}}}""",
                  o=owner, n=name, m=me, c=cursor, s=SINCE.isoformat())["repository"]["defaultBranchRef"]
        if not ref:
            return found
        h = ref["target"]["history"]
        found.update((n["oid"], n["authoredDate"]) for n in h["nodes"])
        if not h["pageInfo"]["hasNextPage"]:
            return found
        cursor = h["pageInfo"]["endCursor"]


def added_lines(repo, shas, tmp, index):
    """逐一提交累計各語言新增的行數：{sha: Counter}。"""
    path = os.path.join(tmp, str(index))
    auth = base64.b64encode(f"x-access-token:{TOKEN}".encode()).decode()
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_COUNT": "1",
           "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
           "GIT_CONFIG_VALUE_0": "Authorization: Basic " + auth}
    clone = subprocess.run(["git", "clone", "-q", "--bare", "--single-branch",
                            f"https://github.com/{repo}.git", path], env=env, capture_output=True)
    if clone.returncode:
        raise RuntimeError("a repository could not be cloned")
    log = subprocess.run(["git", "-C", path, "log", "--stdin", "--no-walk", "--no-merges", "--no-renames",
                          "--numstat", "--format=@%H"], input="\n".join(shas), capture_output=True,
                         text=True, errors="replace")
    if log.returncode:
        raise RuntimeError("a repository log could not be read")
    out, sha = {}, None
    for line in log.stdout.splitlines():
        if line.startswith("@"):
            sha = line[1:]
            out[sha] = collections.Counter()
            continue
        parts = line.split("\t")
        if len(parts) != 3 or parts[0] == "-":
            continue
        lang = LANGS.get(os.path.splitext(parts[2])[1].lower())
        n = int(parts[0])
        if lang and n <= MAX_ADDED and not GENERATED.search(parts[2]):
            out[sha][lang] += n
    return out


def collect():
    viewer = gql("{viewer{id login}}")["viewer"]
    repos = list_repos()
    with ThreadPoolExecutor(6) as pool:
        per_repo = list(pool.map(lambda r: my_commits(r, viewer["id"]), repos))
        dates, jobs = {}, []
        for repo, commits in zip(repos, per_repo):
            fresh = [s for s in commits if s not in dates]  # 同一筆提交可能出現在多個庫
            dates.update(commits)
            if fresh:
                jobs.append((repo, fresh))
        with tempfile.TemporaryDirectory() as tmp:
            parts = list(pool.map(lambda j: added_lines(j[1][0], j[1][1], tmp, j[0]), enumerate(jobs)))
    langs = collections.Counter()
    for part in parts:
        for c in part.values():
            langs += c
    local = [dt.datetime.fromisoformat(d.replace("Z", "+00:00")).astimezone(TZ) for d in dates.values()]
    hours = collections.Counter(h for _, h in {(t.date(), t.hour) for t in local})
    if not local or not langs:
        raise RuntimeError("no commits found; check the token")
    return dict(commits=search_count("commits", "author:" + viewer["login"]),
                prs=search_count("issues", f"author:{viewer['login']} type:pr"),
                hours=[hours[h] for h in range(24)], langs=langs.most_common())


W, H = 400, 268


def frame(t, alt, number, noun, title, body):
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" aria-label="{alt}">
<style>text{{font-family:system-ui,-apple-system,"Segoe UI","Noto Sans",sans-serif;font-size:12px;fill:{t['muted']}}}.n{{font-size:28px;font-weight:600;fill:{t['ink']}}}.u{{font-size:14px;fill:{t['ink']}}}.k{{fill:{t['ink']};font-size:13px}}.v{{font-variant-numeric:tabular-nums}}</style>
<rect width="{W}" height="3" fill="{t['ink']}"/>
<text x="0" y="40"><tspan class="n">{number:,}</tspan><tspan class="u" dx="7">{noun}</tspan></text>
<text x="0" y="66">{title}</text>
{body}
</svg>
"""


def hours_card(t, d):
    hours, top, base = d["hours"], 98, 240
    peak = max(hours)
    step = W / 24
    body = []
    for h, v in enumerate(hours):
        height = (base - top) * v / peak
        x = h * step + 2
        body.append(f'<rect x="{x:.1f}" y="{base - height:.1f}" width="{step - 4:.1f}" height="{height:.1f}" fill="{t["bar"]}"/>')
    p = hours.index(peak)
    cx = min(max(p * step + step / 2, 24), W - 24)
    body.append(f'<text class="k" x="{cx:.1f}" y="{top - 7}" text-anchor="middle">{peak} days</text>')
    body.append(f'<path d="M0 {base + .5}H{W}" stroke="{t["rule"]}"/>')
    for h in (0, 6, 12, 18, 23):
        body.append(f'<text class="v" x="{h * step + step / 2:.1f}" y="{base + 18}" text-anchor="middle">{h:02d}</text>')
    return frame(t, f"{d['commits']:,} commits. Busiest hour is {p:02d}:00, active on {peak} days in the past year.",
                 d["commits"], "commits", "Days I committed in each hour, past year (UTC+8)", "\n".join(body))


def langs_card(t, d):
    total = sum(v for _, v in d["langs"])
    rows = d["langs"][:6]
    rest = total - sum(v for _, v in rows)
    if rest:
        rows = rows + [("Other", rest)]
    x0, full = 86, W - 86 - 48
    top = max(v for _, v in rows)
    body = []
    for i, (name, v) in enumerate(rows):
        y = 92 + i * 25
        w = max(full * v / top, 1)
        body.append(f'<text class="k" x="0" y="{y + 11}">{name}</text>'
                    f'<rect x="{x0}" y="{y}" width="{w:.1f}" height="14" fill="{t["bar"]}"/>'
                    f'<text class="v" x="{x0 + w + 7:.1f}" y="{y + 11}">{100 * v / total:.1f}%</text>')
    body.append(f'<path d="M{x0 - .5} 86V{92 + len(rows) * 25 - 5}" stroke="{t["rule"]}"/>')
    alt = ", ".join(f"{n} {100 * v / total:.1f}%" for n, v in rows)
    return frame(t, f"{d['prs']:,} pull requests. Lines added by language: {alt}.",
                 d["prs"], "pull requests", "Lines I added by language, past year", "\n".join(body))


if __name__ == "__main__":
    data = collect()
    OUT.mkdir(exist_ok=True)
    for theme, colors in THEMES.items():
        (OUT / f"hours-{theme}.svg").write_text(hours_card(colors, data))
        (OUT / f"langs-{theme}.svg").write_text(langs_card(colors, data))
    print(json.dumps(data))
