"""Package the paper for Overleaf (New Project > Upload Project).

    python paper/build_overleaf.py      ->  paper/overleaf.zip
"""
import re
import zipfile
from pathlib import Path

PAPER = Path(__file__).resolve().parent
FIGURES = PAPER.parent / "results" / "figures"
OUT = PAPER / "overleaf.zip"

tex = (PAPER / "main.tex").read_text(encoding="utf-8")
with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
    z.write(PAPER / "main.tex", "main.tex")
    z.write(PAPER / "references.bib", "references.bib")
    for name in re.findall(r"\\includegraphics(?:\[[^]]*\])?\{([^}]+)\}", tex):
        z.write(FIGURES / name, f"figures/{name}")
print(f"wrote {OUT}")
