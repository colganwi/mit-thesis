"""Shared helpers: read styled text from a (Word-generated) PDF with MuPDF and convert runs to LaTeX."""

import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

BODY_SIZE = 10.08
SKIP_FONTS = ("Helvetica",)  # bioRxiv page header

UNICODE = {
    "±": r"$\pm$", "²": r"\textsuperscript{2}", "³": r"\textsuperscript{3}", "₂": r"\textsubscript{2}", "⁺": r"\textsuperscript{+}", "⁻": r"\textsuperscript{--}",
    "Δ": r"$\Delta$", "≥": r"$\geq$", "≤": r"$\leq$", "σ": r"$\sigma$", "μ": r"$\mu$", "µ": r"$\mu$", "′": r"$'$",
    "™": r"\texttrademark{}", "®": r"\textregistered{}", "’": "'", "‘": "`", "“": "``", "”": "''",
    "–": "--", "—": "---", "×": r"$\times$", "∼": r"$\sim$", "~": r"$\sim$", "−": "--", "→": r"$\rightarrow$",
    "α": r"$\alpha$", "β": r"$\beta$", "γ": r"$\gamma$", "λ": r"$\lambda$", "π": r"$\pi$", "τ": r"$\tau$", "ε": r"$\epsilon$",
    "°": r"$^\circ$", "º": r"$^\circ$", " ": " ", "≈": r"$\approx$", "∈": r"$\in$", "<": r"$<$", ">": r"$>$", "…": r"\ldots{}",
    "ﬁ": "fi", "ʹ": "'", "‑": "-", "∆": r"$\Delta$", "ﬂ": "fl", "•": r"\textbullet{}", "●": r"\textbullet{}", "": r"\textbullet{}", "​": "",
}
SPECIAL = {"%": r"\%", "&": r"\&", "#": r"\#", "_": r"\_", "$": r"\$", "{": r"\{", "}": r"\}", "^": r"\^{}", "\\": r"\textbackslash{}"}


def escape(text):
    return "".join(UNICODE.get(c, SPECIAL.get(c, c)) for c in text)


@dataclass
class Run:
    text: str
    style: str = ""      # "", "b", "i", "bi"
    pos: str = ""        # "", "sup", "sub"
    size: float = BODY_SIZE


@dataclass
class Line:
    runs: list
    x0: float
    y: float
    x1: float = 0.0
    page: int = 0

    @property
    def text(self):
        return "".join(r.text for r in self.runs)


@dataclass
class Block:
    page: int
    lines: list = field(default_factory=list)

    @property
    def text(self):
        return " ".join(l.text.strip() for l in self.lines)

    def style(self):
        """Dominant style of the body-size text in the block."""
        counts = {}
        for l in self.lines:
            for r in l.runs:
                if r.pos == "" and r.text.strip():
                    counts[r.style] = counts.get(r.style, 0) + len(r.text.strip())
        return max(counts, key=counts.get) if counts else ""


def read_blocks(pdf, pages):
    """Return text blocks (MuPDF's paragraph-like units) with styled runs, in reading order."""
    blocks = []
    with tempfile.TemporaryDirectory() as tmp:
        for page in pages:
            out = Path(tmp) / f"{page}.xml"
            subprocess.run(["mutool", "draw", "-q", "-F", "stext", "-o", str(out), str(pdf), str(page)],
                           check=True, stderr=subprocess.DEVNULL)
            for b in ET.parse(out).getroot().iter("block"):
                block = Block(page)
                for line in b.iter("line"):
                    fonts = [f for f in line.iter("font") if not f.get("name").startswith(SKIP_FONTS)]
                    chars = [c for f in fonts for c in f.iter("char")]
                    text = "".join(c.get("c") for c in chars)
                    if not text.strip() or text.strip().isdigit():
                        continue  # empty, header-only or page-number line
                    sizes = [float(f.get("size")) for f in fonts if "".join(c.get("c") for c in f.iter("char")).strip()]
                    main = max(sizes, key=sizes.count)
                    base = [f for f in fonts if abs(float(f.get("size")) - main) < 0.5]
                    baseline = float(base[0].find("char").get("y"))
                    runs = []
                    for f in fonts:
                        cs = f.findall("char")
                        t = "".join(c.get("c") for c in cs)
                        name, size = f.get("name"), float(f.get("size"))
                        style = ("b" if "Bold" in name else "") + ("i" if "Italic" in name else "")
                        pos = ""
                        if size < main - 1.5 and t.strip():
                            y = sum(float(c.get("y")) for c in cs) / len(cs)
                            pos = "sup" if y < baseline - 0.5 else "sub"
                        runs.append(Run(t, style, pos, size))
                    x0 = float(chars[0].get("x"))
                    x1 = max(float(c.get("quad").split()[2]) for c in chars if c.get("quad"))
                    block.lines.append(Line(runs, x0, baseline, x1, page))
                if block.lines:
                    blocks.append(block)
    return blocks


def is_citation(prev):
    """A superscript number is a citation if it follows a word, number or bracket (but not R^2)."""
    return bool(re.search(r"[A-Za-z0-9)\].,%]$", prev)) and not re.search(r"(^|\s)R$", prev)


def runs_to_latex(lines, cite, keep_bold=True):
    """Convert lines of runs to LaTeX. cite(numbers_str) returns LaTeX for a superscript citation."""
    out, prev = [], ""
    for li, line in enumerate(lines):
        for r in line.runs:
            if not r.text:
                continue
            if r.pos == "sup" and re.fullmatch(r"[\d,–\- ]+", r.text.strip()) and is_citation(prev):
                out.append(cite(r.text.strip()))
            elif r.pos:
                out.append(rf"\text{'superscript' if r.pos == 'sup' else 'subscript'}{{{escape(r.text)}}}")
            else:
                body = escape(r.text)
                style = r.style if keep_bold else r.style.replace("b", "")
                if style and body.strip():
                    lead, core, trail = re.match(r"(\s*)(.*?)(\s*)$", body, re.S).groups()
                    if "i" in style:
                        core = r"\textit{" + core + "}"
                    if "b" in style:
                        core = r"\textbf{" + core + "}"
                    body = lead + core + trail
                out.append(body)
            prev = r.text
        if li < len(lines) - 1:
            # Word does not auto-hyphenate: a hyphen at a line end is a real hyphen, so join without a space
            if not "".join(out).rstrip().endswith(("-", "--", "/")):
                out.append(" ")
    latex = "".join(out)
    latex = re.sub(r"\}(\s*)\\textbf\{", r"\1", latex)   # merge adjacent bold runs
    latex = re.sub(r"\}(\s*)\\textit\{", r"\1", latex)   # merge adjacent italic runs
    latex = re.sub(r"[ \t]+", " ", latex).strip()
    return latex


def read_table(pdf, page):
    """Rebuild a ruled table on one page: returns rows of cell strings (left to right), using the drawn rules."""
    with tempfile.TemporaryDirectory() as tmp:
        trace, stext = Path(tmp) / "t.xml", Path(tmp) / "s.xml"
        subprocess.run(["mutool", "draw", "-q", "-F", "trace", "-o", str(trace), str(pdf), str(page)], check=True, stderr=subprocess.DEVNULL)
        subprocess.run(["mutool", "draw", "-q", "-F", "stext", "-o", str(stext), str(pdf), str(page)], check=True, stderr=subprocess.DEVNULL)
        hrects, vs = [], set()
        for path in ET.parse(trace).getroot().iter("fill_path"):
            pts = [(float(p.get("x")), float(p.get("y"))) for p in path if p.tag in ("moveto", "lineto")]
            if len(pts) < 4:
                continue
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            if max(xs) - min(xs) > 50 and max(ys) - min(ys) < 1.5:
                hrects.append((min(xs), round(792 - max(ys), 1)))  # flip to page coordinates (letter size)
            elif max(ys) - min(ys) > 5 and max(xs) - min(xs) < 1.5:
                vs.add(round(min(xs), 0))
        vs = sorted(vs)
        # row rules start at a column rule; hyperlink underlines start at the text
        hs = sorted({y for x, y in hrects if any(abs(x - v) < 2 for v in vs)})
        if len(hs) < 2 or len(vs) < 2:
            return []
        cells = {}
        for line in ET.parse(stext).getroot().iter("line"):
            fonts = [f for f in line.iter("font") if not f.get("name").startswith(SKIP_FONTS)]
            chars = [c for f in fonts for c in f.iter("char")]
            if not chars:
                continue
            y = float(chars[0].get("y"))
            row = next((i for i in range(len(hs) - 1) if hs[i] < y < hs[i + 1]), None)
            if row is None:
                continue
            # split the line into columns by character x position
            for c in chars:
                x = float(c.get("x"))
                col = next((j for j in range(len(vs) - 1) if vs[j] <= x < vs[j + 1]), None)
                if col is None:  # text overflowing the outer rules belongs to the first/last column
                    col = 0 if x < vs[0] else len(vs) - 2
                key = (row, col)
                cells.setdefault(key, []).append((y, float(c.get("x")), c.get("c")))
        rows = []
        for r in range(len(hs) - 1):
            row = []
            for col in range(len(vs) - 1):
                chars = sorted(cells.get((r, col), []))
                text, prev = "", None
                for y, x, ch in chars:
                    if prev is not None and abs(y - prev) > 1:
                        text += "" if text.endswith(("-", "/", "_")) else " "
                    text += ch
                    prev = y
                row.append(" ".join(text.split()))
            if any(row):
                rows.append(row)
        return rows


def read_paragraphs(pdf, pages, gap_factor=1.5, right_margin=None, start_pattern=None):
    """Group lines into paragraphs by vertical spacing (for PDFs whose text blocks are not paragraphs).

    A new paragraph starts when the gap to the previous line exceeds gap_factor x the typical line spacing, or at a
    page break when the previous page's last line is short (did not run to the right margin), after a skipped page,
    or at a line matching start_pattern (regex on the line text)."""
    lines = [l for b in read_blocks(pdf, pages) for l in b.lines]
    lines.sort(key=lambda l: (l.page, round(l.y, 1), l.x0))
    gaps = sorted(b.y - a.y for a, b in zip(lines, lines[1:]) if a.page == b.page and b.y > a.y + 1)
    spacing = gaps[len(gaps) // 4] if gaps else 14   # lower quartile = within-paragraph spacing
    if right_margin is None:
        ends = sorted(l.x1 for l in lines)
        right_margin = ends[int(len(ends) * 0.9)] if ends else 540
    paras, prev = [], None
    for l in lines:
        if prev is not None and l.page == prev.page and abs(l.y - prev.y) < 1:
            paras[-1].lines[-1].runs += [Run(" ")] + l.runs   # same baseline (e.g., text after a tab)
            paras[-1].lines[-1].x1 = l.x1
            prev = l
            continue
        new = (prev is None
               or (l.page == prev.page and l.y - prev.y > gap_factor * spacing)
               or (l.page != prev.page and prev.x1 < right_margin - 40)
               or l.page > prev.page + 1
               or (start_pattern is not None and re.match(start_pattern, l.text.strip())))
        if new:
            paras.append(Block(l.page, [l]))
        else:
            paras[-1].lines.append(l)
        prev = l
    return paras


def route_sections(chunks, routes, drop=()):
    """Split rendered LaTeX chunks at headings. Sections whose title is in `routes` ({title: name}) are returned
    separately ({name: [chunks]}, heading removed); titles in `drop` are removed; everything else is kept in place."""
    kept, routed, target = [], {}, None
    for c in chunks:
        m = re.match(r"\\(?:sub)*section\*?\{(.*)\}$", c.strip())
        if m:
            title = m.group(1)
            if title in routes:
                target = routes[title]
                routed.setdefault(target, [])
                continue
            target = "__drop__" if title in drop else None
            if target:
                continue
        if target == "__drop__":
            continue
        (routed[target] if target else kept).append(c)
    return kept, routed


def write_routed(dest, routed, source):
    """Write routed declaration text to dest/<name>.tex (no blank first line, so it can be \\input in a paragraph)."""
    for name in ("funding", "interests", "ai"):
        f = dest / f"{name}.tex"
        if name in routed:
            f.write_text(f"% GENERATED by {source} -- do not edit by hand\n" + "\n\n".join(routed[name]).strip() + "\n", encoding="utf-8")
        elif f.exists():
            f.unlink()


TABLE_REF = r"\\textbf\{[Tt]ables? S\d+[^}]*\}|[Tt]ables? S\d+(?:\s*(?:,\s*(?:and\s+)?|--|-|–)\s*S?\d+)*"


def remove_table_refs(text, fixes=()):
    """Remove references to supplementary tables (not included in the thesis).

    `fixes` are (old, new) literal replacements for sentences that need rewriting, applied first; then parenthetical
    and list forms are removed generically. Returns the text; any remaining reference is left for the caller to check."""
    for old, new in fixes:
        text = text.replace(old, new)
    t = TABLE_REF
    # "(Table S6)", "(see Table S7)", "(listed in Table S28)"
    text = re.sub(r"\s*\((?:see |listed in )?(?:" + t + r")\)", "", text)
    # "...; Table S1)" or "; per embryo statistics in Table S1)"
    text = re.sub(r";\s*(?:see |[a-z ]+ in )?(?:" + t + r")(?=\))", "", text)

    # "(A, B, and Table S17)" -> "(A and B)"; "(A and Table S1)" -> "(A)"; "(A, Table S9)" -> "(A)"
    def drop_last(m):
        head, conj = m.group(1), m.group(2)
        if conj.strip().startswith(",") and "and" in conj:
            i = head.rfind(", ")
            if i > head.rfind("("):
                head = head[:i] + " and " + head[i + 2:]
        return head + ")"
    text = re.sub(r"(\((?:[^()]|\([^()]*\))*?)(,\s*and\s+|\s+and\s+|,\s*)(?:" + t + r")\)", drop_last, text)
    return text


def strip_table_refs(text, fixes, source):
    """remove_table_refs on a whole generated file; every fix must apply and no reference may remain."""
    unused = [old for old, _ in fixes if old not in text]
    if unused:
        sys.exit(f"{source}: table-reference fixes not found (source text changed?): {unused}")
    text = remove_table_refs(text, fixes)
    left = re.findall(r".{60}(?:" + TABLE_REF + r").{20}", text)
    if left:
        sys.exit(f"{source}: unhandled supplementary table references:\n" + "\n".join(left))
    return text
