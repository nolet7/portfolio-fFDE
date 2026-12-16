"""Regenerate the synthetic FY2023 annual report used by the demo.

Only needed if you change the report text: ``pip install reportlab`` then
``python demo/make_fy2023_report.py``. The generated PDF is checked in.
"""

from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

OUT = Path(__file__).with_name("fy2023") / "northstar-fy2023-annual-report.pdf"

PAGES = [
    (
        "Northstar Inc.",
        [
            "FY2023 Annual Report",
            "Fiscal year ended 31 December 2023",
            "",
            "SYNTHETIC DEMO DOCUMENT - not a real company.",
        ],
    ),
    (
        "Management discussion and analysis",
        [
            "Management attributed FY2023 revenue growth to new public sector framework contracts",
            "and higher seat counts among existing commercial customers.",
            "",
            "Management attributed FY2023 operating margin to the completion of the data centre",
            "consolidation programme, partly offset by investment in the sales team.",
        ],
    ),
    (
        "Consolidated income statement",
        [
            "FY2023 consolidated revenue was USD 100 million.",
            "FY2023 operating income was USD 10 million.",
            "FY2023 net income was USD 7.2 million.",
        ],
    ),
    (
        "Note 4 - Segment information",
        [
            "Commercial segment revenue was USD 68 million in FY2023.",
            "Public sector segment revenue was USD 32 million in FY2023.",
        ],
    ),
]


def main() -> None:
    pdf = canvas.Canvas(str(OUT), pagesize=A4, invariant=1)  # invariant=1 gives byte-identical output
    pdf.setTitle("Northstar FY2023 Annual Report (synthetic)")
    width, height = A4
    for index, (heading, lines) in enumerate(PAGES):
        pdf.setFont("Helvetica-Bold", 18)
        pdf.drawString(72, height - 96, heading)
        pdf.setFont("Helvetica", 11)
        for row, line in enumerate(lines):
            pdf.drawString(72, height - 140 - row * 18, line)
        if index:
            pdf.setFont("Helvetica", 9)
            pdf.drawCentredString(width / 2, 40, str(index))  # printed page label; cover is unnumbered
        pdf.showPage()
    pdf.save()
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
