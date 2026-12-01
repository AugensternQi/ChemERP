"""Server-side PDF of printable documents (reportlab, built-in Chinese CID font STSong-Light — no font files)."""
import io

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

FONT = "STSong-Light"
pdfmetrics.registerFont(UnicodeCIDFont(FONT))
S = ParagraphStyle("cn", fontName=FONT, fontSize=9, leading=12)
SMALL = ParagraphStyle("cns", parent=S, fontSize=8, leading=10, textColor=colors.HexColor("#555555"))
TITLE = ParagraphStyle("t", parent=S, fontSize=18, leading=24, alignment=TA_CENTER)
CO = ParagraphStyle("co", parent=S, fontSize=12, leading=16, alignment=TA_CENTER)


def _p(text, style=S):
    from xml.sax.saxutils import escape
    return Paragraph(escape(str(text or "")), style)


def render(doc: dict) -> bytes:
    buf = io.BytesIO()
    wide = len(doc["columns"]) > 9
    size = landscape(A4) if wide else A4
    pdf = SimpleDocTemplate(buf, pagesize=size, leftMargin=12 * mm, rightMargin=12 * mm, topMargin=10 * mm,
                            bottomMargin=12 * mm, title=f'{doc["title"]} {doc["doc_no"]}', author=doc["company"]["name"])
    width = size[0] - 24 * mm
    c = doc["company"]
    story = [_p(c["name"], CO), _p(doc["title"], TITLE)]
    sub = "  ".join(x for x in [c.get("address"), c.get("phone") and f"电话 {c['phone']}", c.get("tax_no") and f"税号 {c['tax_no']}"] if x)
    if sub:
        story.append(_p(sub, ParagraphStyle("sub", parent=SMALL, alignment=TA_CENTER)))
    story.append(Spacer(1, 4 * mm))
    party = doc["party"]
    head = [[_p(f'{doc["party_label"]}：{party.get("name") or ""}'), _p(f'单号：{doc["doc_no"]}')],
            [_p(f'联系人：{party.get("contact") or ""}  {party.get("phone") or ""}'), _p("")],
            [_p(f'地址：{party.get("address") or ""}'), _p("")]]
    meta = [m for m in doc["meta"] if m[1]]
    for i, (k, v) in enumerate(meta):
        r, col = divmod(i, 1)
        if r + 1 < len(head):
            head[r + 1][1] = _p(f"{k}：{v}")
        else:
            head.append([_p(""), _p(f"{k}：{v}")])
    ht = Table(head, colWidths=[width * 0.58, width * 0.42])
    ht.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
                            ("TOPPADDING", (0, 0), (-1, -1), 1)]))
    story += [ht, Spacer(1, 3 * mm)]
    cols = doc["columns"]
    weights = {"name": 3.2, "no": 0.5, "unit": 0.6, "cas": 1.2, "batch": 1.3, "remark": 1.4, "ordered": 1.5}
    w = [weights.get(col["key"], 1.0) for col in cols]
    tw = sum(w)
    data = [[_p(col["label"]) for col in cols]]
    for r in doc["rows"]:
        data.append([_p(r.get(col["key"], "")) for col in cols])
    t = Table(data, colWidths=[width * x / tw for x in w], repeatRows=1)
    style = [("GRID", (0, 0), (-1, -1), 0.5, colors.black), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eeeeee")),
             ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]
    t.setStyle(TableStyle(style))
    story.append(t)
    if doc["totals"]:
        story += [Spacer(1, 2 * mm), _p("    ".join(f"{k}：{v}" for k, v in doc["totals"]))]
    for n in doc["notes"]:
        story.append(_p(f"注：{n}", SMALL))
    story.append(Spacer(1, 10 * mm))
    sig = Table([[_p(f"{s}：____________") for s in doc["signatures"]]], colWidths=[width / len(doc["signatures"])] * len(doc["signatures"]))
    story.append(sig)
    pdf.build(story)
    return buf.getvalue()
