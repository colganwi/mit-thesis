"""Convert the PEtracer preprint (Koblan et al., bioRxiv 2025; Science format) into Chapter 1 of the thesis.

Extracts from the PDF (MuPDF structured text; paragraphs rebuilt from line spacing since this PDF's text blocks are
not paragraphs):
  - main text, methods and end matter with headings, lists, italics and hand-transcribed display equations
  - figure images (pdfimages -j; white page margins cropped) and legends
  - parenthetical italic reference numbers "(12, 13)" -> \\citep{...} using bib/petracer_refmap.json
    (run scripts/build_petracer_bib.py first)

Thesis adaptations (same rules as Chapter 2): supplementary figures become regular figures numbered in order of first
callout; Figure S14 (sorting gates) is dropped with its callouts; figures are queued (\\queuefigure, full width) and
set one per page about a page before their first callout, so figures and text interleave.

Usage: python3 -I scripts/extract_petracer_chapter.py [preprint.pdf]
Writes chapters/petracer/text.tex and chapters/petracer/figures/*.jpg. Generated files are overwritten.
"""

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from extract_embryo_chapter import crop_whitespace, urls  # noqa: E402
from pdftext import strip_table_refs, escape, read_paragraphs, route_sections, runs_to_latex, write_routed  # noqa: E402

THESIS = Path(__file__).resolve().parent.parent
DEST = THESIS / "chapters" / "petracer"
PREFIX = "fig:petracer:"
MAIN_PAGES = range(2, 21)
FIGURE_PAGES = range(21, 60)
METHODS_PAGES = range(60, 118)
FIGURES = [str(i) for i in range(1, 8)] + [f"S{i}" for i in range(1, 15)]   # order of embedded images
DROP = {"S14"}
LEAD_WORDS = 300   # figures are queued this much text before their first callout

REFMAP = json.loads((THESIS / "bib" / "petracer_refmap.json").read_text())["main"]

# Phrases that only point to a dropped figure, removed before conversion
SOURCE_FIXES = [
    (r"\s*\(representative sorting gates shown in fig\. S14\)", ""),
    (r"\s*Representative sorting gates (?:are )?shown in fig\. S14\.", ""),
]

# Display equations (the PDF's equation objects do not extract as text); keyed by a fragment of the garbled text
EQUATIONS = [
    ("𝑅 =", r"\[ R = 1 - (1 - F)^{\frac{1}{T}} \]"),
    ("𝑑(𝑖, 𝑗) =", r"\[ d(i, j) = \frac{\sum_{m=1}^{M} \delta\left(C_{im}, C_{jm}\right)}{L} \]"),
    ("𝐻)*+$ =", r"\[ H_{norm} = -\frac{\sum_{i=1}^{S} p(LM_i)\, \log p(LM_i)}{\log(S)} \]"),
    ("∝", r"\[ p(LM_i) \propto \lambda e^{-\lambda i} \]"),
    ("𝑓 = 𝑠(1", r"\[ f = s\left(1 - e^{-rt}\right) \]"),
    ("𝑋 = 𝑊𝐻", r"\[ X = WH \]"),
    ("𝐹𝑀𝐼 =", r"\[ FMI = \sqrt{\frac{TP}{(TP + FP)} \cdot \frac{TP}{(TP + FN)}} \]"),
    # transcribed as printed in the preprint (N^2 and w_{i,i}; Moran's I is usually N/W with w_{i,j})
    ("𝐼 = ×", r"\[ I = \frac{N^2}{\sum_{i,j=1}^{N} w_{i,i}} \times \frac{\sum_{i,j=1}^{N} w_{i,i} x_i x_j}{\sum_{i=1}^{N} x_i^2} \]"),
]
DELTA_CASES = (r"\[ \delta(c_i, c_j) = \begin{cases} 0 & \text{if } c_i \text{ matches } c_j \text{ or either is missing} \\"
               r" 1 & \text{if } c_i \text{ or } c_j \text{ is unedited} \\ 2 & \text{otherwise (both edited and not equal)}"
               r" \end{cases} \]")

SECTIONS = {"Abstract": ("section*", "Abstract"), "Main": ("section", "Introduction"),
            "Discussion": ("section", "Discussion"), "Materials and Methods": ("section", "Methods")}
END_MATTER = ["Acknowledgments", "Funding", "Author contributions", "Competing interests", "Data and materials availability"]


# Sentences that point to supplementary tables (not included in the thesis), rewritten by hand; parenthetical and
# list references are removed generically (pdftext.remove_table_refs)
TABLE_FIXES = [
    (' See Table S24 for relevant statistics.', ''),
    (' See tables S24, S26, and S27 for relevant statistics.', ''),
    (', with reconstruction accuracies and parameters for each iteration reported tables S1-3.', '.'),
    (' Results from these simulations are reported in Table S4.', ''),
    (' Results from these simulations are reported in Table S8.', ''),
    (' using Table S30 as a design guide.', '.'),
    (' Read counts for each 5nt insertion and array are reported in Table S9.', ''),
    (' All protospacer mismatches are listed in Table S10.', ''),
    (' Estimated edit rates in 4T1 and B16-F10 cells for each protospacer variant are reported in Table S10.', ''),
    (' Full probe sequences can be found in Table S12.', ''),
    (' Full probe sequences can be found in Table S13.', ''),
    (' Full probe sequences could be found in Table S14.', ''),
    (' Full probe library sequences could be found in Table S21.', ''),
    (' Full probe library sequences could be found in Table S25.', ''),
    (' FMI values are reported in Table S17.', ''),
    (', with FMI scores for each iteration reported in tables S19,20 and mean FMI scores reported in the text.', ', with mean FMI scores reported in the text.'),
    (' Statistics including number of cells and intBC detection rate for the 64 clones are listed in Table S20.', ''),
    (' The number of fields of view and the set of tumors captured for each section is listed in Table S22.', ''),
    (' The number of nuclei detected per tumor section is listed in Table S22.', ''),
    (' The total number of assigned transcripts and mean number of transcripts per cell for each tumor section is listed in Table S22.', ''),
    (' Statistics for the 12 reconstructed tumor phylogenies are reported in Table S23.', ''),
    (' Results from this analysis are reported in Table S24.', ''),
    (' Results from this analysis are reported in Table S26.', ''),
]

# ---------------------------------------------------------------- text helpers
def math_italic(text):
    """Mathematical italic Unicode letters (inline variables such as 𝑁) -> $N$."""
    import unicodedata
    def repl(m):
        out = []
        for c in m.group(0):
            name = unicodedata.name(c, "")
            g = re.match(r"MATHEMATICAL ITALIC (CAPITAL|SMALL) (\w+)$", name)
            if g:
                letter = g.group(2)
                out.append(letter if len(letter) == 1 and g.group(1) == "CAPITAL" else
                           letter.lower() if len(letter) == 1 else "\\" + (letter.capitalize() if g.group(1) == "CAPITAL" else letter.lower()) + " ")
            else:
                out.append(c)
        return "$" + "".join(out).strip() + "$"
    return re.sub(r"[\U0001D434-\U0001D7CB]+", repl, text)


def cite(numbers):
    keys = []
    for part in re.split(r"\s*,\s*", numbers.strip(" ,")):
        m = re.fullmatch(r"(\d+)\s*(?:--|–|-)\s*(\d+)", part)
        for n in (range(int(m.group(1)), int(m.group(2)) + 1) if m else [int(part)]):
            key = REFMAP.get(str(n))
            if key is None:
                sys.exit(f"Reference {n} not in bib/petracer_refmap.json")
            if key not in keys:
                keys.append(key)
    return "~\\citep{" + ",".join(keys) + "}"


LOOSE = []


def citations(text):
    """Italic reference numbers in parentheses -> \\citep."""
    # whole parenthetical of reference numbers; the numbers are italic but separators may not be: (*1*--*3*), (*11*, *22*--*32*)
    def group(m):
        nums = re.sub(r"\\textit\{([^{}]*)\}", r"\1", m.group(1))
        return cite(nums) if re.fullmatch(r"[\d,\s\-]+", nums) else m.group(0)
    text = re.sub(r"\s*\(((?:\\textit\{[\d,\s\-]+\}|[\s,\-])+)\)", group, text)
    # citations listed with other text inside parentheses, e.g. "(Methods, 47)"
    def loose(m):
        LOOSE.append(text[max(0, m.start() - 50):m.end() + 10])
        return cite(m.group(1)).lstrip("~")
    text = re.sub(r"\\textit\{(\d+(?:\s*(?:,|--|-)\s*\d+)*)\}", loose, text)
    return text


def no_superscript_cites(lines):
    return runs_to_latex(lines, lambda n: rf"\textsuperscript{{{n}}}", keep_bold=False)


# ---------------------------------------------------------------- figure callouts
WORD = r"(?:Figs?|figs?)\."
ITEM = r"S?\d+(?:[A-Z](?:(?:--|-|,)\s?[A-Z](?![A-Za-z]))*)?"
CALLOUT = re.compile(WORD + r"\s+(" + ITEM + r"(?:(?:\s*,\s*(?:and\s+)?|\s+and\s+)(?=S?\d)" + ITEM + r")*)")


def rewrite_callouts(text, cited):
    def repl(m):
        items = re.split(r"\s*,\s*(?:and\s+)?(?=S?\d)|\s+and\s+(?=S?\d)", m.group(1))
        kept = []
        for item in items:
            fid = re.match(r"S?\d+", item).group(0)
            if fid in DROP:
                continue
            cited.append(fid)
            panels = item[len(fid):].replace(" ", "")
            kept.append(f"\\ref{{{PREFIX}{fid}}}{panels}")
        if not kept:
            sys.exit(f"Callout only to dropped figures: {m.group(0)}")
        word = "Figures" if len(kept) > 1 else "Figure"
        listed = kept[0] if len(kept) == 1 else (" and~".join(kept) if len(kept) == 2 else ", ".join(kept[:-1]) + ", and~" + kept[-1])
        return f"{word}~{listed}"
    return CALLOUT.sub(repl, text)


# ---------------------------------------------------------------- structure
def is_heading(line, region, nlines):
    t = line.text.strip()
    styles = {r.style for r in line.runs if r.text.strip()}
    if styles == {"b"} and not t.endswith(":"):
        return "bold"
    if (region == "methods" and styles <= {"", "i"} and len(t) < 100 and not re.search(r"[.;,]$|[:=●•]", t)
            and line.x0 < 80 and line.x1 < 480 and not re.fullmatch(r"[ACGTN\-\[\]0-9 to]+", t)
            and not re.match(r"\d+\)", t) and not re.search(r"[\U0001D400-\U0001D7FF∑]", t)):
        return "methods"
    return None


def labelled_lines(lines):
    """Split a paragraph of 'Label: SEQUENCE' entries (bold labels) into entries; None if it is not one."""
    seq_label = re.compile(r"[^:]{2,90}:\s*(?:5['’]-?)?[ACGTN\[]{4}")
    starts = [i for i, l in enumerate(lines)
              if (l.runs and l.runs[0].style == "b" and ":" in l.text) or seq_label.match(l.text.strip())]
    if len(starts) < 2 and not (starts == [0] and len(lines) <= 3 and re.search(r"[ACGT]{12,}", "".join(l.text for l in lines))):
        return None
    entries, cur = [], []
    for i, l in enumerate(lines):
        if i in starts and cur:
            entries.append(cur)
            cur = []
        cur.append(l)
    entries.append(cur)
    return entries


def convert(pdf, pages, region, stop):
    items, section = [], None
    results_started = False
    segments = []
    for b in read_paragraphs(pdf, pages):
        if stop and re.match(stop, b.text.strip()):
            break
        # split display equations (centered lines) out of the surrounding paragraph
        cur, cur_eq = [], None
        for l in b.lines:
            is_eq = l.x0 > 180 and len(l.text.strip()) < 60
            if cur and is_eq != cur_eq:
                segments.append((cur_eq, cur))
                cur = []
            cur.append(l)
            cur_eq = is_eq
        if cur:
            segments.append((cur_eq, cur))
    for is_eq, lines in segments:
        text = " ".join(l.text.strip() for l in lines)
        if is_eq:
            eq = next((tex for frag, tex in EQUATIONS if frag in text), None)
            if eq is None:
                sys.exit(f"Unrecognized display equation: {text!r}")
            items.append(("para", eq))
            continue
        if text.startswith("δ(ci, cj) = 0") or text.startswith("δ(c"):
            items.append(("para", DELTA_CASES))
            continue
        if re.match(r"(1 if ci or cj is unedited|2 otherwise)", text):
            continue
        # headings on the first line(s)
        while lines:
            kind = is_heading(lines[0], region, len(lines))
            if not kind:
                break
            title = lines[0].text.strip()
            styled = runs_to_latex([lines[0]], lambda n: n, keep_bold=False)  # keeps italics (e.g., In silico)
            if title in SECTIONS:
                cmd, name = SECTIONS[title]
                section = name
                items.append(("heading", cmd, escape(name)))
            elif kind == "bold" and region == "main":
                if section == "Introduction" and not results_started:
                    items.append(("heading", "section", "Results"))
                    results_started = True
                items.append(("heading", "subsection", styled))
            else:
                # Methods subheadings: bold, unnumbered, not in the table of contents (as in Chapter 2)
                items.append(("heading", "subsubsection" if region == "methods" else "subsection", styled))
            lines = lines[1:]
        if not lines:
            continue
        first = lines[0].runs[0] if lines[0].runs else None
        label = re.match(r"\s*(" + "|".join(END_MATTER) + r"):", lines[0].text)
        if label and first is not None and first.style == "b":
            items.append(("heading", "subsection*", escape(label.group(1))))
            body = no_superscript_cites(lines)
            items.append(("para", re.sub(r"^\s*" + re.escape(label.group(1)) + r":\s*", "", body)))
            continue
        if re.match(r"[●•\uf0b7]", lines[0].text.strip()):
            entries, cur = [], []
            for l in lines:
                if re.match(r"[●•\uf0b7]", l.text.strip()) and cur:
                    entries.append(cur)
                    cur = []
                cur.append(l)
            entries.append(cur)
            body = [re.sub(r"^\\textbullet\{\}\s*", "", no_superscript_cites(e)) for e in entries]
            if items and items[-1][0] == "list":
                items[-1][2].extend(body)
            else:
                items.append(("list", "itemize", body))
            continue
        entries = labelled_lines(lines)
        if entries:
            rows = []
            for e in entries:
                row = no_superscript_cites(e)
                # sequences wrapped across lines: no space inside a sequence
                row = re.sub(r"(?<=[ACGTN\]-]) (?=[ACGTN\[-])", "", row)
                rows.append(row)
            items.append(("para", "{\\raggedright\\noindent " + " \\\\\n".join(rows) + "\\par}"))
            continue
        items.append(("para", no_superscript_cites(lines)))
    return items


def render(items):
    out = []
    for item in items:
        if item[0] == "heading":
            out.append(f"\\{item[1]}{{{math_italic(item[2])}}}")
        elif item[0] == "list":
            out.append(f"\\begin{{{item[1]}}}\n" + "\n".join(f"  \\item {e}" for e in item[2]) + f"\n\\end{{{item[1]}}}")
        else:
            out.append(item[1])
    return out


# ---------------------------------------------------------------- legends
def read_legends(pdf):
    legends, cur = {}, None
    for b in read_paragraphs(pdf, FIGURE_PAGES, start_pattern=r"Fig\. S?\d+\. "):
        latex = runs_to_latex(b.lines, lambda n: rf"\textsuperscript{{{n}}}")
        m = re.match(r"\\textbf\{Fig\. (S?\d+)\.\s*(.*?)\}\s*(.*)$", latex, re.S)
        if m:
            cur = m.group(1)
            legends[cur] = [m.group(2).strip(), m.group(3).strip()]
            continue
        if cur is None:
            continue
        if not legends[cur][1] and not legends[cur][0].endswith("."):
            m2 = re.match(r"\\textbf\{([^{}]*)\}\s*(.*)$", latex, re.S)
            if m2:
                legends[cur][0] += " " + m2.group(1).strip()
                legends[cur][1] = m2.group(2).strip()
                continue
        legends[cur][1] = (legends[cur][1] + " " + latex).strip()
    return legends


def figure_block(fid, title, body):
    for pattern, new in SOURCE_FIXES:
        body = re.sub(pattern, new, body)
    body = urls(citations(math_italic(body)))
    body = rewrite_callouts(body, [])
    body = re.sub(r"\btable S(\d)", r"Table S\1", body)
    return (f"\\queuefigure{{chapters/petracer/figures/figure{fid}.jpg}}{{{title}}}{{{title}}}\n"
            f"  {{{body}}}\n  {{{PREFIX}{fid}}}")


# ---------------------------------------------------------------- assembly
def main(pdf):
    (DEST / "figures").mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(["pdfimages", "-j", "-f", str(FIGURE_PAGES[0]), "-l", str(FIGURE_PAGES[-1]), pdf, f"{tmp}/img"], check=True)
        images = [p for p in sorted(Path(tmp).glob("img-*.jpg")) if p.stat().st_size > 200_000]
        if len(images) != len(FIGURES):
            sys.exit(f"Expected {len(FIGURES)} figure images, found {len(images)}")
        image_data = {fid: img.read_bytes() for img, fid in zip(images, FIGURES) if fid not in DROP}
    legends = read_legends(pdf)
    if set(legends) != set(FIGURES):
        sys.exit(f"Legend mismatch: missing {set(FIGURES) - set(legends)}, extra {set(legends) - set(FIGURES)}")

    body = render(convert(pdf, MAIN_PAGES, "main", stop=r"Fig\. 1\."))
    body += render(convert(pdf, METHODS_PAGES, "methods", stop=r"References$"))
    # end matter (acknowledgments, ...) goes into a Declarations section
    first_end = next(i for i, c in enumerate(body) if c.startswith("\\subsection*{Acknowledgments}"))
    # funding and competing interests go to the thesis-level Declarations (backmatter/declarations.tex)
    declarations, routed = route_sections(body[first_end:], routes={"Funding": "funding", "Competing interests": "interests"})
    write_routed(DEST, routed, "scripts/extract_petracer_chapter.py")
    body = body[:first_end] + ["\\section{Declarations}"] + declarations

    chunks, first = [], {}
    for idx, chunk in enumerate(body):
        for pattern, new in SOURCE_FIXES:
            chunk = re.sub(pattern, new, chunk)
        cited = []
        chunk = urls(rewrite_callouts(citations(math_italic(chunk)), cited))
        chunk = re.sub(r"\btable S(\d)", r"Table S\1", chunk)
        chunk = re.sub(r"(?<![{\w])[ACGTN]{20,}(?![\w}])", r"\\seqsplit{\g<0>}", chunk)  # long sequences may break
        chunks.append(chunk)
        for fid in cited:
            first.setdefault(fid, (idx, len(first)))
    leftover = [c for c in chunks if re.search(r"\b[Ff]igs?\.\s*S?\d", c)]
    if leftover:
        sys.exit("Unconverted figure callouts:\n" + "\n".join(re.findall(r".{40}[Ff]igs?\.\s*S?\d.{20}", "\n".join(leftover))))
    stray = re.findall(r".{30}\\textit\{[\d,\s-]+\}.{10}", "\n".join(chunks))
    if stray:
        print("Warning: possible unconverted citations:", stray[:5])
    missing = [f for f in FIGURES if f not in DROP and f not in first]
    if missing:
        sys.exit(f"Figures never cited in the text: {missing}")
    order = sorted(first, key=lambda f: first[f])

    # queue each figure LEAD_WORDS of text before its first callout (in callout order); the queue in thesis.tex then
    # sets one figure at the top of each page, so figures land within about a page of their first callout
    words = [len(re.sub(r"\\[a-zA-Z]+\*?|[{}~]", " ", c).split()) for c in chunks]
    floor = next(i for i, c in enumerate(chunks) if c.startswith("\\section{Introduction}"))
    methods = next(i for i, c in enumerate(chunks) if c.startswith("\\section{Methods}"))
    queue_at, prev = {}, floor
    for fid in order:
        i = first[fid][0]
        j, lead = i, 0
        while j - 1 >= prev and lead + words[j - 1] <= LEAD_WORDS:
            j -= 1
            lead += words[j]
        queue_at[fid] = prev = max(j, prev)
    out = []
    for idx, chunk in enumerate(chunks):
        if idx == methods:
            out.append("\\flushfigures")
        for fid in order:
            if queue_at[fid] == idx:
                out.append(figure_block(fid, *legends[fid]))
        out.append(chunk)

    number = {fid: str(i + 1) for i, fid in enumerate(order)}
    out = [re.sub(r"(fig:petracer:|figures/figure)(S?\d+)(?=[}.])", lambda m: m.group(1) + number[m.group(2)], c) for c in out]
    for old in (DEST / "figures").glob("figure*.jpg"):
        old.unlink()
    for fid, data in image_data.items():
        (DEST / "figures" / f"figure{number[fid]}.jpg").write_bytes(crop_whitespace(data))

    header = ("% GENERATED by scripts/extract_petracer_chapter.py from the bioRxiv preprint -- do not edit by hand.\n"
              "% Figures are numbered in order of first callout. Paper figure -> thesis figure number within the chapter:\n% "
              + ", ".join(f"{fid}->{i + 1}" for i, fid in enumerate(order)) + f"\n% Dropped: {', '.join(sorted(DROP))}\n\n")
    text = header + "\n\n".join(out) + "\n"
    text = strip_table_refs(text, TABLE_FIXES, "scripts/extract_petracer_chapter.py")
    odd = sorted({c for c in text if ord(c) > 255})
    if odd:
        print("Warning: unmapped characters:", odd)
    (DEST / "text.tex").write_text(text, encoding="utf-8")
    for ctx in LOOSE:
        print("Citation inside other parenthetical text:", ctx.replace("\n", " "))
    print("Figure order:", " ".join(f"{fid}->{i + 1}" for i, fid in enumerate(order)))
    print(f"Wrote {DEST / 'text.tex'} ({len(text.split())} words)")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else str(THESIS / "context" / "chapter1" / "Koblan_et_al_2025.pdf"))
