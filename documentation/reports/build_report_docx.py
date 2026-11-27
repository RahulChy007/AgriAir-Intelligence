"""Render the project report Markdown as a clean editable Word document."""

from __future__ import annotations

import re
from pathlib import Path

from docx import Document
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor


SOURCE = Path(__file__).with_name("AgriAir_Technical_Report.md")
OUTPUT = Path(__file__).with_name("AgriAir_Technical_Report.docx")


def shade(cell, color: str) -> None:
    properties = cell._tc.get_or_add_tcPr()
    fill = OxmlElement("w:shd")
    fill.set(qn("w:fill"), color)
    properties.append(fill)


def set_repeat_table_header(row) -> None:
    properties = row._tr.get_or_add_trPr()
    repeat = OxmlElement("w:tblHeader")
    repeat.set(qn("w:val"), "true")
    properties.append(repeat)


def prevent_row_split(row) -> None:
    properties = row._tr.get_or_add_trPr()
    properties.append(OxmlElement("w:cantSplit"))


def add_page_number(paragraph) -> None:
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = paragraph.add_run()
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    instruction = OxmlElement("w:instrText")
    instruction.set(qn("xml:space"), "preserve")
    instruction.text = " PAGE "
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    run._r.append(begin)
    run._r.append(instruction)
    run._r.append(end)


def add_inline(paragraph, text: str) -> None:
    text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\1", text).replace("`", "")
    pattern = re.compile(r"(\*\*[^*]+\*\*|\*[^*]+\*)")
    for part in pattern.split(text):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**"):
            paragraph.add_run(part[2:-2]).bold = True
        elif part.startswith("*") and part.endswith("*"):
            paragraph.add_run(part[1:-1]).italic = True
        else:
            paragraph.add_run(part)


def main() -> None:
    lines = SOURCE.read_text(encoding="utf-8").splitlines()
    doc = Document()
    section = doc.sections[0]
    section.top_margin = Inches(0.72)
    section.bottom_margin = Inches(0.72)
    section.left_margin = Inches(0.82)
    section.right_margin = Inches(0.82)

    styles = doc.styles
    normal = styles["Normal"]
    normal.font.name = "Aptos"
    normal.font.size = Pt(10.5)
    normal.font.color.rgb = RGBColor(35, 46, 39)
    normal.paragraph_format.space_after = Pt(5)
    normal.paragraph_format.line_spacing = 1.08
    for name, size in (("Title", 25), ("Heading 1", 16), ("Heading 2", 12.5), ("Heading 3", 11)):
        style = styles[name]
        style.font.name = "Aptos Display" if name != "Heading 3" else "Aptos"
        style.font.size = Pt(size)
        style.font.bold = True
        style.font.color.rgb = RGBColor(0, 0, 0)
        style.paragraph_format.space_before = Pt(14 if name != "Title" else 0)
        style.paragraph_format.space_after = Pt(7)
    title_properties = styles["Title"]._element.get_or_add_pPr()
    title_border = title_properties.find(qn("w:pBdr"))
    if title_border is not None:
        title_properties.remove(title_border)

    footer = section.footer.paragraphs[0]
    footer.add_run("AgriAir  •  Technical Project Report  •  ")
    add_page_number(footer)
    footer.runs[0].font.size = Pt(8)
    footer.runs[0].font.color.rgb = RGBColor(105, 119, 108)

    index = 0
    title_seen = False
    while index < len(lines):
        line = lines[index].strip()
        if not line:
            index += 1
            continue
        if line.startswith("| "):
            table_lines = []
            while index < len(lines) and lines[index].strip().startswith("|"):
                table_lines.append(lines[index].strip())
                index += 1
            rows = [[cell.strip() for cell in row.strip("|").split("|")] for row in table_lines]
            rows = [row for row in rows if not all(re.fullmatch(r":?-{2,}:?", cell.replace(" ", "")) for cell in row)]
            if rows:
                table = doc.add_table(rows=1, cols=len(rows[0]))
                table.style = "Table Grid"
                table.autofit = True
                for col, value in enumerate(rows[0]):
                    cell = table.rows[0].cells[col]
                    cell.text = value
                    shade(cell, "244B37")
                    cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
                    for run in cell.paragraphs[0].runs:
                        run.font.bold = True
                        run.font.color.rgb = RGBColor(255, 255, 255)
                        run.font.size = Pt(9)
                set_repeat_table_header(table.rows[0])
                prevent_row_split(table.rows[0])
                for row in rows[1:]:
                    cells = table.add_row().cells
                    prevent_row_split(table.rows[-1])
                    for col, value in enumerate(row[:len(cells)]):
                        cells[col].text = value
                        cells[col].vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
                        for run in cells[col].paragraphs[0].runs:
                            run.font.size = Pt(8.5)
                doc.add_paragraph().paragraph_format.space_after = Pt(2)
            continue
        if line.startswith("# "):
            text = line[2:]
            if not title_seen:
                paragraph = doc.add_paragraph(style="Title")
                add_inline(paragraph, text)
                title_seen = True
                paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
            else:
                doc.add_heading(text, level=1)
        elif line.startswith("## "):
            heading = line[3:]
            if heading.startswith("Deep Learning Based"):
                p = doc.add_paragraph()
                add_inline(p, heading)
                p.paragraph_format.space_after = Pt(22)
                p.runs[0].font.size = Pt(15)
                p.runs[0].font.color.rgb = RGBColor(0, 0, 0)
            else:
                if heading == "7. Results":
                    doc.add_page_break()
                doc.add_heading(heading, level=1)
        elif line.startswith("### "):
            doc.add_heading(line[4:], level=2)
        elif re.match(r"\d+\. ", line):
            p = doc.add_paragraph()
            add_inline(p, line)
        elif line.startswith("- "):
            p = doc.add_paragraph(style="List Bullet")
            add_inline(p, line[2:])
        else:
            p = doc.add_paragraph()
            add_inline(p, line.replace("  ", " "))
        index += 1

    doc.core_properties.title = "AgriAir Technical Project Report"
    doc.core_properties.subject = "Deep learning based PM2.5 and PM10 forecasting research prototype"
    doc.core_properties.keywords = "AgriAir, air quality, forecasting, Bihar, GRU, PM2.5, PM10"
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    doc.save(OUTPUT)
    print(OUTPUT)


if __name__ == "__main__":
    main()
