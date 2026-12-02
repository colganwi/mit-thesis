# Build the thesis PDF: make | make import-pycea | make clean
TEX = pdflatex -interaction=nonstopmode -halt-on-error -file-line-error
SRC = thesis.tex mitthesis.cls Makefile $(wildcard frontmatter/*.tex backmatter/*.tex chapters/*.tex chapters/*/*.tex chapters/*/figures/* bib/*.bib)

thesis.pdf: $(SRC)
	rm -f thesis.bbl  # a stale .bbl can break the first pass
	$(TEX) thesis >/dev/null || (grep -A5 '^!\|:[0-9]*:' thesis.log | head -40; exit 1)
	-bibtex thesis >/dev/null  # non-fatal: vancouver.bst errors on @webpage entries (same in the paper)
	$(TEX) thesis >/dev/null
	$(TEX) thesis >/dev/null || (grep -A5 '^!\|:[0-9]*:' thesis.log | head -40; exit 1)
	@for i in 1 2 3; do grep -q 'Rerun to get\|may have changed' thesis.log || break; $(TEX) thesis >/dev/null; done  # figure queue can need extra passes
	@grep -E 'Warning.*(undefined|multiply)' thesis.log || true

# Re-import the Pycea chapter from ../pycea-paper after editing the paper
import-pycea:
	python3 -I scripts/import_pycea.py

# Re-extract Chapter 1 (text, figures, legends, references) from the PEtracer preprint PDF
PETRACER_PDF = context/chapter1/Koblan_et_al_2025.pdf  # bioRxiv preprint (doi:10.1101/2025.06.15.659774)
extract-petracer:
	python3 -I scripts/build_petracer_bib.py $(PETRACER_PDF)
	python3 -I scripts/extract_petracer_chapter.py $(PETRACER_PDF)

# Re-extract Chapter 2 (text, figures, legends, references) from the embryo preprint PDF
EMBRYO_PDF = context/chapter2/Colgan_Koblan_2026_biorxiv.pdf  # bioRxiv preprint (doi:10.64898/2026.05.07.722278)
extract-embryo:
	python3 -I scripts/build_embryo_bib.py $(EMBRYO_PDF)
	python3 -I scripts/extract_embryo_chapter.py $(EMBRYO_PDF)

clean:
	rm -f *.aux */*.aux */*/*.aux *.bbl *.blg *.log *.out *.toc *.lof *.lot *.xmpdata *.xmpi

.PHONY: import-pycea extract-petracer extract-embryo clean
