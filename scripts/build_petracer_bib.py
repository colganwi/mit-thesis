"""Build bib/petracer.bib from the reference list of the PEtracer preprint (Science style, no DOIs).

Each reference is matched to a DOI with a Crossref bibliographic search (accepted only if the returned title closely
matches the reference text and the year agrees), then BibTeX is fetched by DOI. Lookups are cached in
bib/.crossref_cache.json and bib/.doi_cache.json. Unmatched references are kept as plain-text entries.

Writes bib/petracer.bib and bib/petracer_refmap.json ({"main": {number: key}}).
Usage: python3 -I scripts/build_petracer_bib.py [preprint.pdf]
"""

import json
import re
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_embryo_bib import (BIB, DROP_FIELDS, PREPRINT_SERVERS, ascii_names, existing_keys, fetch, latexify,  # noqa: E402
                              make_key, parse_bibtex)
from pdftext import read_blocks  # noqa: E402

THESIS = Path(__file__).resolve().parent.parent
REF_PAGES = range(118, 131)
CROSSREF_CACHE = BIB / ".crossref_cache.json"

# Preprints in the manuscript's reference list that have since appeared in a journal: fetch the published version
# instead, but keep the key the chapters already cite. {preprint DOI: (published DOI, key)}
PUBLISHED = {"10.1101/2024.10.21.619529": ("10.1038/s41588-026-02739-z", "jones2024spatiotemporal")}

# References that Crossref cannot match (old journals, books, proceedings, software). Fields are transcribed
# from the preprint's reference list; the two TRACERx DOIs were checked on Crossref (2026-12-02).
MANUAL = {
    "frankell2023x": ("article", {"author": "Frankell, A. M. and Dietzen, M. and Al Bakir, M. and Lim, E. L. and Karasaki, T. and Ward, S. and others",
        "title": "{The evolution of lung cancer and impact of subclonal selection in TRACERx}", "journal": "Nature",
        "volume": "616", "pages": "525--533", "year": "2023", "doi": "10.1038/s41586-023-05783-5"}),
    "bakir2023x": ("article", {"author": "Al Bakir, M. and Huebner, A. and Mart{\\'i}nez-Ruiz, C. and Grigoriadis, K. and Watkins, T. B. K. and Pich, O. and others",
        "title": "{The evolution of non-small cell lung cancer metastases in TRACERx}", "journal": "Nature",
        "volume": "616", "pages": "534--542", "year": "2023", "doi": "10.1038/s41586-023-05729-x"}),
    "sokalx": ("book", {"author": "Sokal, R. R. and Michener, C. D.",
        "title": "{A Statistical Method for Evaluating Systematic Relationships}", "publisher": "University of Kansas", "year": "1958"}),
    "aslakson1992x": ("article", {"author": "Aslakson, C. J. and Miller, F. R.",
        "title": "{Selective events in the metastatic process defined by analysis of the sequential dissemination of subpopulations of a mouse mammary tumor}",
        "journal": "Cancer Res", "volume": "52", "pages": "1399--1405", "year": "1992"}),
    "dexter1978x": ("article", {"author": "Dexter, D. L. and Kowalski, H. M. and Blazar, B. A. and Fligiel, Z. and Vogel, R. and Heppner, G. H.",
        "title": "{Heterogeneity of tumor cells from a single mouse mammary tumor}", "journal": "Cancer Res",
        "volume": "38", "pages": "3174--3181", "year": "1978"}),
    "fidler1975x": ("article", {"author": "Fidler, I. J.",
        "title": "{Biological behavior of malignant melanoma cells correlated to their survival in vivo}", "journal": "Cancer Res",
        "volume": "35", "pages": "218--224", "year": "1975"}),
    "prillo2023x": ("misc", {"author": "Prillo, S. and Ravoor, A. and Yosef, N. and Song, Y. S.",
        "title": "{ConvexML: Scalable and accurate inference of single-cell chronograms from CRISPR/Cas9 lineage tracing data}",
        "howpublished": "bioRxiv", "year": "2023", "doi": "10.1101/2023.12.03.569785"}),
    "esterx": ("inproceedings", {"author": "Ester, M. and Kriegel, H.-P. and Sander, J. and Xu, X.",
        "title": "{A density-based algorithm for discovering clusters in large spatial databases with noise}",
        "booktitle": "Proceedings of the Second International Conference on Knowledge Discovery and Data Mining (KDD'96)",
        "publisher": "AAAI Press", "address": "Portland, Oregon", "pages": "226--231", "year": "1996"}),
    "emanuel2020x": ("misc", {"author": "Emanuel, G. and {seichhorn} and Babcock, H. and {leonardosepulveda} and {timblosser}",
        "title": "{ZhuangLab/MERlin: MERlin v0.1.6}", "howpublished": "Zenodo", "year": "2020", "doi": "10.5281/zenodo.3758540"}),
}


def parse_references(pdf):
    lines = [l for b in read_blocks(pdf, REF_PAGES) for l in b.lines]
    refs, cur, on = {}, None, False
    for l in lines:
        t = l.text.strip()
        if t == "References":
            on = True
            continue
        if not on:
            continue
        m = re.match(r"(\d+)\.\s*(.*)", t)
        if m and l.x0 < 90:
            cur = int(m.group(1))
            refs[cur] = m.group(2)
        elif cur:
            sep = "" if not refs[cur] or refs[cur].endswith(("-", "/")) else " "
            refs[cur] += sep + t
    return refs


def words(text):
    return set(re.findall(r"[a-z0-9]{3,}", text.lower()))


def crossref_match(text, cache):
    if text not in cache:
        url = "https://api.crossref.org/works?rows=3&select=DOI,title,issued&query.bibliographic=" + urllib.parse.quote(text)
        for attempt in range(3):
            r = subprocess.run(["curl", "-sL", "-m", "30", url], capture_output=True, text=True)
            try:
                cache[text] = json.loads(r.stdout)["message"]["items"]
                break
            except (json.JSONDecodeError, KeyError):
                time.sleep(3)
        else:
            cache[text] = []
        CROSSREF_CACHE.write_text(json.dumps(cache, indent=1, ensure_ascii=False))
        time.sleep(0.3)
    year = re.findall(r"\((\d{4})\)", text)
    ref_words = words(text)
    for item in cache[text]:
        title = " ".join(item.get("title") or [])
        tw = words(title)
        if not tw:
            continue
        overlap = len(tw & ref_words) / len(tw)
        issued = (item.get("issued", {}).get("date-parts") or [[None]])[0][0]
        if overlap >= 0.85 and (not year or issued is None or abs(int(year[-1]) - int(issued)) <= 1):
            return item["DOI"]
    return None


def main(pdf):
    cache = json.loads(CROSSREF_CACHE.read_text()) if CROSSREF_CACHE.exists() else {}
    doi_cache = json.loads((BIB / ".doi_cache.json").read_text()) if (BIB / ".doi_cache.json").exists() else {}
    refs = parse_references(pdf)
    missing = sorted(set(range(1, max(refs) + 1)) - set(refs))
    print(f"Parsed {len(refs)} references (1-{max(refs)}); missing numbers: {missing}")
    reuse, used = existing_keys("petracer.bib")
    by_doi, entries, refmap, unmatched = {}, [], {"main": {}}, []
    for num, text in sorted(refs.items()):
        doi = crossref_match(text, cache)
        doi, forced_key = PUBLISHED.get(doi, (doi, None))
        if doi and doi.lower() in by_doi:
            refmap["main"][num] = by_doi[doi.lower()]
            continue
        if doi and doi.lower() in reuse:
            refmap["main"][num] = by_doi[doi.lower()] = reuse[doi.lower()]
            continue
        raw = fetch(doi, doi_cache) if doi else None
        if raw:
            etype, fields = parse_bibtex(raw)
            fields = {k: latexify(v) for k, v in fields.items() if k not in DROP_FIELDS}
            fields["doi"] = latexify(fields.pop("DOI", doi))
            if "author" in fields:
                fields["author"] = ascii_names(fields["author"])
            if "title" in fields:
                fields["title"] = "{" + fields["title"] + "}"
            if etype in ("inbook", "incollection"):
                etype = "incollection"
                if "journal" in fields:
                    fields["booktitle"] = fields.pop("journal")
            if etype not in ("article", "book", "inproceedings", "incollection", "misc"):
                etype = "misc"
            if etype == "article" and "journal" not in fields:
                etype = "misc"
            if etype == "misc" and "journal" not in fields and "booktitle" not in fields:
                fields["howpublished"] = next((v for k, v in PREPRINT_SERVERS.items() if doi.startswith(k)), "Preprint")
        else:
            unmatched.append((num, text[:100]))
            etype, fields = "misc", {"note": latexify(text)}
            m = re.search(r"\((\d{4})\)", text)
            if m:
                fields["year"] = m.group(1)
            fields["author"] = latexify(text.split(",")[0])
            fields["title"] = "x"
        key = forced_key or make_key(fields, used)
        used.add(key)
        if key in MANUAL:
            etype, fields = MANUAL[key][0], dict(MANUAL[key][1])
        if fields.get("title") == "x":
            del fields["title"]
            del fields["author"]
        if doi:
            by_doi[doi.lower()] = key
        refmap["main"][num] = key
        body = ",\n".join(f"  {k}={{{v}}}" for k, v in fields.items())
        entries.append(f"@{etype}{{{key},\n{body}\n}}\n")
    (BIB / "petracer.bib").write_text("% GENERATED by scripts/build_petracer_bib.py -- do not edit by hand\n\n" + "\n".join(entries), encoding="utf-8")
    (BIB / "petracer_refmap.json").write_text(json.dumps(refmap, indent=1))
    print(f"Wrote {len(entries)} entries to bib/petracer.bib ({len(refmap['main'])} references mapped, {len(unmatched)} unmatched)")
    for u in unmatched:
        print("  unmatched:", u)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else str(THESIS / "context" / "chapter1" / "Koblan_et_al_2025.pdf"))
