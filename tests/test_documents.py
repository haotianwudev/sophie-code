"""Every reader against a small file built in the test, plus view_image with a recording model."""

import json

import pytest
from langchain_core.messages import AIMessage

from sophie_code.tools import documents
from sophie_code.tools.files import make_file_tools

from .conftest import scripted


def tiny_pdf(path, pages):
    """A valid PDF with one line of text per page, written by hand (no PDF library needed)."""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", None, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for text in pages:
        stream = f"BT /F1 18 Tf 72 720 Td ({text}) Tj ET"
        objs.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
        content = len(objs)
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {content} 0 R "
                    f"/Resources << /Font << /F1 3 0 R >> >> >>")
        kids.append(f"{len(objs)} 0 R")
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    out, offsets = "%PDF-1.4\n", []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out.encode()))
        out += f"{i} 0 obj\n{body}\nendobj\n"
    xref = len(out.encode())
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n" + "".join(f"{o:010d} 00000 n \n" for o in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    path.write_bytes(out.encode())


def test_pdf_pages(tmp_path):
    p = tmp_path / "r.pdf"
    tiny_pdf(p, ["Revenue rose 12 percent", "Margins fell", "Outlook stable"])
    full = documents.read(p)
    assert "3 pages" in full and "Revenue rose 12 percent" in full and "Outlook stable" in full
    two = documents.read(p, pages="2")
    assert "Margins fell" in two and "Revenue" not in two


def test_docx_headings_and_tables(tmp_path):
    docx = pytest.importorskip("docx")
    d = docx.Document()
    d.add_heading("Quarterly review", level=1)
    d.add_paragraph("Sales were strong.")
    t = d.add_table(rows=2, cols=2)
    t.cell(0, 0).text, t.cell(0, 1).text, t.cell(1, 0).text, t.cell(1, 1).text = "region", "sales", "EU", "42"
    d.save(tmp_path / "r.docx")
    text = documents.read(tmp_path / "r.docx")
    assert "# Quarterly review" in text and "Sales were strong." in text and "EU | 42" in text


def test_excel_sheets(tmp_path):
    pd = pytest.importorskip("pandas")
    with pd.ExcelWriter(tmp_path / "b.xlsx") as w:
        pd.DataFrame({"a": [1, 2, 3]}).to_excel(w, sheet_name="first", index=False)
        pd.DataFrame({"b": ["x", "y"]}).to_excel(w, sheet_name="second", index=False)
    everything = documents.read(tmp_path / "b.xlsx")
    assert "sheets: first, second" in everything and "3 rows x 1 columns" in everything
    one = documents.read(tmp_path / "b.xlsx", sheet="second")
    assert "sheet 'second'" in one and "sheet 'first'" not in one
    assert "no sheet" in documents.read(tmp_path / "b.xlsx", sheet="nope")


def test_parquet_and_csv_summarise(tmp_path):
    pd = pytest.importorskip("pandas")
    df = pd.DataFrame({"ticker": ["SPX"] * 500, "iv": [0.15 + i / 10000 for i in range(500)]})
    df.to_parquet(tmp_path / "chain.parquet")
    df.to_csv(tmp_path / "chain.csv", index=False)
    text = documents.read(tmp_path / "chain.parquet", rows=5, offset=10)
    assert "500 rows x 2 columns" in text and "iv: float64" in text and "rows 10-14" in text
    assert text.count("SPX") == 5  # only the requested rows, never the whole table
    assert "500 rows" in documents.read(tmp_path / "chain.csv")


def test_pptx_notebook_json(tmp_path):
    pptx = pytest.importorskip("pptx")
    deck = pptx.Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[1])
    slide.shapes.title.text = "Roadmap"
    deck.save(tmp_path / "d.pptx")
    assert "Roadmap" in documents.read(tmp_path / "d.pptx")
    nb = {"cells": [{"cell_type": "code", "source": ["print(1)"], "outputs": [{"text": ["1\n"]}]}]}
    (tmp_path / "n.ipynb").write_text(json.dumps(nb))
    assert "print(1)" in documents.read(tmp_path / "n.ipynb") and "[output]" in documents.read(tmp_path / "n.ipynb")
    (tmp_path / "x.json").write_text('{"a": 1, "b": [1, 2]}')
    assert "JSON dict, 2 items" in documents.read(tmp_path / "x.json")


def test_unknown_and_corrupt_files_do_not_raise(tmp_path):
    (tmp_path / "x.weird").write_text("?")
    assert "no reader" in documents.read(tmp_path / "x.weird")
    (tmp_path / "bad.pdf").write_text("not a pdf")
    assert documents.read(tmp_path / "bad.pdf").startswith("error reading bad.pdf")


def test_view_image_sends_the_picture_to_the_model(tmp_path):
    (tmp_path / "chart.png").write_bytes(b"\x89PNG\r\n\x1a\nfake")
    seen = []

    class Recorder(type(scripted())):
        def _generate(self, messages, *a, **k):
            seen.append(messages)
            return super()._generate(messages, *a, **k)

    llm = Recorder(messages=iter([AIMessage(content="A rising line chart.")]), disable_streaming=True)
    read_document, view_image = make_file_tools(tmp_path, llm)
    assert view_image.invoke({"path": "/chart.png", "question": "What trend?"}) == "A rising line chart."
    blocks = seen[0][0].content
    assert blocks[0] == {"type": "text", "text": "What trend?"}
    assert blocks[1]["image_url"]["url"].startswith("data:image/png;base64,")
    assert "not an image" in view_image.invoke({"path": "/x.txt"}) or "no file" in view_image.invoke({"path": "/x.txt"})
    assert "no file" in read_document.invoke({"path": "/missing.pdf"})


def test_parquet_window_across_row_groups_without_loading_everything(tmp_path):
    pd = pytest.importorskip("pandas")
    pd.DataFrame({"i": range(10_000)}).to_parquet(tmp_path / "rg.parquet", row_group_size=1_000)
    text = documents.read(tmp_path / "rg.parquet", rows=3, offset=4_998)
    assert "10,000 rows" in text and "rows 4998-5000" in text
    assert [ln.split()[1] for ln in text.splitlines()[-3:]] == ["4998", "4999", "5000"]
    assert "no rows in range" in documents.read(tmp_path / "rg.parquet", offset=20_000)
