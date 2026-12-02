# Recording Cellular Histories

LaTeX source for my PhD thesis, *Recording Cellular Histories: Quantitative Analysis of Lineage Dynamics in Cancer and Development with PEtracer* (MIT Computational and Systems Biology, February 2027; advisor Jonathan S. Weissman).

## Contents

1. Introduction
2. High-resolution spatial mapping of cell state and lineage dynamics *in vivo* with PEtracer
3. Comprehensive lineage tracing maps the landscape of cell fate decisions in mouse embryogenesis
4. Pycea: a scverse toolkit for single-cell lineage tracing analysis
5. Conclusions

## Building

Requires TeX Live 2023 or newer (`pdflatex` + `bibtex`).

```sh
make        # builds thesis.pdf (PDF/A-1b)
make clean  # removes build files
```

The `extract-*` and `import-pycea` targets regenerate chapters from the source papers, which are not included in this repository.

## Layout

- `thesis.tex` – main file and title page metadata
- `frontmatter/`, `backmatter/` – abstract, acknowledgments, biography, declarations
- `chapters/` – chapter text and figures
- `bib/` – bibliographies and the Vancouver style
- `scripts/` – chapter extraction and bibliography build scripts
- `mitthesis.cls`, `fontsets/` – the [mitthesis](https://ctan.org/pkg/mitthesis) class (v1.24)

## License

The thesis is licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The mitthesis class is under its own MIT license.
