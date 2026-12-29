# /// script
# dependencies = ["fonttools"]
# ///
"""產生主頁橫幅（淺色與深色）：地形等高線、琥珀色掃描、轉成外框的名字。

執行：uv run scripts/banner.py <Noto Serif CJK Black 的 .ttc 路徑>
GitHub 上的 SVG 載不到外部字體，所以名字直接存成路徑。橫幅是靜態檔，改了才需要重跑。
"""
import math, sys
from pathlib import Path
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTCollection

W, H, CELL, SEED = 840, 220, 7, 11
NAME, SIZE = "Jambo Chen", 72
LEVELS = [i * .085 for i in range(-5, 10)]
THEMES = {
    "light": dict(ink="#16191d", rule="#c6ccd3", major="#9aa4af", amber="#eda900"),
    "dark": dict(ink="#dde1e6", rule="#2e353c", major="#56616c", amber="#f5b41a"),
}


def grad(ix, iy, seed):
    v = math.sin(ix * 127.1 + iy * 311.7 + seed * 74.7) * 43758.5453
    a = (v - math.floor(v)) * math.tau
    return math.cos(a), math.sin(a)


def perlin(x, y, seed):
    ix, iy = math.floor(x), math.floor(y)
    fx, fy = x - ix, y - iy
    dot = lambda cx, cy: (lambda g: g[0] * (fx - cx) + g[1] * (fy - cy))(grad(ix + cx, iy + cy, seed))
    ease = lambda t: t * t * t * (t * (t * 6 - 15) + 10)
    u, v = ease(fx), ease(fy)
    a = dot(0, 0) + u * (dot(1, 0) - dot(0, 0))
    b = dot(0, 1) + u * (dot(1, 1) - dot(0, 1))
    return a + v * (b - a)


def height(x, y):
    return sum(perlin(x / 210 * 2 ** o, y / 210 * 2 ** o, SEED + o) / 2 ** o for o in range(3))


def contour(field, level):
    """marching squares，再把線段接成折線。"""
    links = {}

    def cut(p, q):
        a, b = field[p], field[q]
        t = (level - a) / (b - a)
        return (round((p[0] + t * (q[0] - p[0])) * CELL, 1), round((p[1] + t * (q[1] - p[1])) * CELL, 1))

    for (i, j) in field:
        c = [(i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1)]
        if any(p not in field for p in c):
            continue
        pts = [cut(c[k], c[(k + 1) % 4]) for k in range(4)
               if (field[c[k]] > level) != (field[c[(k + 1) % 4]] > level)]
        for a, b in zip(pts[::2], pts[1::2]):
            if a != b:
                links.setdefault(a, []).append(b)
                links.setdefault(b, []).append(a)
    out = []
    while links:
        start = next((p for p, n in links.items() if len(n) == 1), next(iter(links)))
        line, p = [start], start
        while links.get(p):
            q = links[p].pop()
            links[q].remove(p)
            for r in (p, q):
                if not links[r]:
                    del links[r]
            line.append(q)
            p = q
        out.append("M" + "L".join(f"{x:g} {y:g}" for x, y in line))
    return "".join(out)


def name_path(ttc):
    font = next(f for f in TTCollection(ttc).fonts if "TC" in f["name"].getDebugName(1))
    glyphs, cmap, k = font.getGlyphSet(), font.getBestCmap(), SIZE / font["head"].unitsPerEm
    pen, x = SVGPathPen(glyphs, lambda v: f"{v:.1f}".rstrip("0").rstrip(".")), 0
    for ch in NAME:
        g = glyphs[cmap[ord(ch)]]
        g.draw(TransformPen(pen, (k * .9, 0, 0, -k, x, 0)))  # 與部落格標題一樣壓窄
        x += g.width * k * .9
    return pen.getCommands()


def main(ttc):
    field = {(i, j): height(i * CELL, j * CELL) for i in range(W // CELL + 2) for j in range(H // CELL + 2)}
    minor = "".join(contour(field, v) for n, v in enumerate(LEVELS) if n % 5)
    major = "".join(contour(field, v) for n, v in enumerate(LEVELS) if n % 5 == 0)
    name = name_path(ttc)
    for theme, t in THEMES.items():
        svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" aria-label="Jambo Chen">
<style>.s{{animation:s 9s linear infinite}}@keyframes s{{from{{transform:translateX(200px)}}to{{transform:translateX(1100px)}}}}@media(prefers-reduced-motion:reduce){{.s{{animation:none;transform:translateX(720px)}}}}</style>
<defs>
<linearGradient id="f"><stop offset=".42" stop-color="#fff" stop-opacity="0"/><stop offset=".72" stop-color="#fff"/></linearGradient>
<linearGradient id="g"><stop offset="0" stop-color="#fff" stop-opacity="0"/><stop offset="1" stop-color="#fff"/></linearGradient>
<mask id="m" maskUnits="userSpaceOnUse" x="0" y="0" width="{W}" height="{H}"><rect width="{W}" height="{H}" fill="url(#f)"/></mask>
<mask id="k" maskUnits="userSpaceOnUse" x="0" y="0" width="{W}" height="{H}"><rect class="s" x="-200" width="200" height="{H}" fill="url(#g)"/></mask>
<path id="a" d="{minor}"/><path id="b" d="{major}"/>
</defs>
<g mask="url(#m)" fill="none">
<use href="#a" stroke="{t['rule']}"/><use href="#b" stroke="{t['major']}" stroke-width="1.6"/>
<g mask="url(#k)" stroke="{t['amber']}"><use href="#a"/><use href="#b" stroke-width="1.6"/></g>
</g>
<path transform="translate(5 134)" fill="{t['ink']}" d="{name}"/>
<rect y="{H - 5}" width="{W}" height="5" fill="{t['ink']}"/>
</svg>
"""
        (Path(__file__).resolve().parent.parent / "profile" / f"banner-{theme}.svg").write_text(svg)


main(sys.argv[1])
