"""Genera documentos Word con el estilo de Presente a partir de Markdown (pandoc + python-docx).

Uso:  python scripts/generar_manual.py                       (manual de usuario)
      python scripts/generar_manual.py docs/GUIA_PRUEBAS.md docs/Guia_Pruebas_Presente.docx
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "docs" / "MANUAL.md"
OUT = ROOT / "docs" / "Manual_Presente.docx"
NAVY, RED, GRAY = "1F3864", "9B1C1C", "F2F2F2"


def shade(el, fill: str) -> None:
    pr = el.get_or_add_tcPr() if el.tag.endswith("}tc") else el.get_or_add_pPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    pr.append(shd)


def borders(table) -> None:
    tbl_pr = table._tbl.tblPr
    b = OxmlElement("w:tblBorders")
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        e = OxmlElement(f"w:{side}")
        e.set(qn("w:val"), "single")
        e.set(qn("w:sz"), "4")
        e.set(qn("w:color"), "BFBFBF")
        b.append(e)
    tbl_pr.append(b)


def main() -> None:
    global SRC, OUT
    if len(sys.argv) == 3:
        SRC, OUT = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    pandoc = shutil.which("pandoc")
    if pandoc is None:
        sys.exit("Instala pandoc (winget install JohnMacFarlane.Pandoc) y vuelve a intentar.")
    # Argumentos fijos del propio proyecto: no hay entrada externa.
    subprocess.run([pandoc, str(SRC), "-o", str(OUT), "--toc", "--toc-depth=2",  # noqa: S603
                    "-M", "toc-title=Contenido"], check=True)
    doc = Document(str(OUT))
    by_id = {s.style_id: s for s in doc.styles}

    def style(*ids):
        return next((by_id[i] for i in ids if i in by_id), None)

    for sid in ("Normal", "BodyText", "FirstParagraph", "Compact"):
        st = style(sid)
        if st is not None:
            st.font.name, st.font.size = "Calibri", Pt(11)
    for sid, size, color in (("Title", 26, NAVY), ("Subtitle", 14, RED), ("Heading1", 16, NAVY),
                             ("Heading2", 13, RED)):
        st = style(sid)
        if st is not None:
            st.font.name, st.font.size, st.font.bold = "Calibri", Pt(size), True
            st.font.color.rgb = RGBColor.from_string(color)
    code = style("SourceCode")
    if code is not None:
        code.font.name, code.font.size = "Consolas", Pt(9.5)
    for p in doc.paragraphs:
        if p.style is not None and p.style.style_id == "SourceCode":
            shade(p._p, GRAY)
    for t in doc.tables:
        t.alignment = WD_TABLE_ALIGNMENT.CENTER
        borders(t)
        for i, row in enumerate(t.rows):
            for cell in row.cells:
                if i == 0:
                    shade(cell._tc, NAVY)
                for par in cell.paragraphs:
                    for run in par.runs:
                        run.font.size = Pt(9.5)
                        if i == 0:
                            run.font.bold = True
                            run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
            if i > 0 and i % 2 == 0:
                for cell in row.cells:
                    shade(cell._tc, GRAY)
    doc.save(str(OUT))
    print(f"Generado: {OUT}")


if __name__ == "__main__":
    sys.exit(main())
