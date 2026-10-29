import sys

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

OUT = sys.argv[1]
ss = getSampleStyleSheet()
H1 = ParagraphStyle("H1", parent=ss["Heading1"], fontSize=17, spaceAfter=6, textColor=colors.HexColor("#1f2d3d"))
H2 = ParagraphStyle("H2", parent=ss["Heading2"], fontSize=12.5, spaceBefore=10, spaceAfter=4,
                    textColor=colors.HexColor("#1f4e79"))
B = ParagraphStyle("B", parent=ss["BodyText"], fontSize=9.6, leading=13, alignment=TA_LEFT)
SM = ParagraphStyle("SM", parent=B, fontSize=8.2, leading=10.5, textColor=colors.HexColor("#444444"))
CELL = ParagraphStyle("CELL", parent=B, fontSize=8.6, leading=11)
BOX = ParagraphStyle("BOX", parent=B, backColor=colors.HexColor("#fff4e0"), borderColor=colors.HexColor("#e0a040"),
                     borderWidth=0.8, borderPadding=7, spaceBefore=6, spaceAfter=10)


def p(t, s=B):
    return Paragraph(t, s)


def bullets(items):
    return [p("&bull;&nbsp;" + i) for i in items]


def table(rows, widths, header=True):
    data = [[Paragraph(str(c), CELL) for c in r] for r in rows]
    t = Table(data, colWidths=widths, repeatRows=1 if header else 0)
    st = [("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#b0b8c0")),
          ("VALIGN", (0, 0), (-1, -1), "TOP"),
          ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4)]
    if header:
        st += [("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#dce6f0"))]
    t.setStyle(TableStyle(st))
    return t


def footer(canvas, doc):
    canvas.saveState()
    canvas.setFont("Helvetica", 7.5)
    canvas.setFillColor(colors.HexColor("#666666"))
    canvas.drawString(0.75 * inch, 0.5 * inch,
                      "Planning information, not tax or investment advice. Confirm with a Canadian tax professional.")
    canvas.drawRightString(7.75 * inch, 0.5 * inch, f"Page {doc.page}")
    canvas.restoreState()


s = []
s.append(p("Tax implications of an automated trading agent", H1))
s.append(p("Prepared 2026-10-29 for the invest-agent project. Federal figures are for the 2026 tax year. "
           "Your province is not yet known, so provincial tax is shown only as a variable.", SM))
s.append(p("<b>Bottom line.</b> (1) Run any frequent or automated trading in a <b>non-registered</b> account, not your "
           "TFSA. (2) Plan for the profits to be taxed as <b>business income</b>: 100% taxable, losses deductible. "
           "This is not certain, but it is the realistic case for daily automated trading. (3) At your current income, "
           "small profits likely produce <b>little or no federal tax</b>, because of the basic personal amount. They "
           "must still be reported. (4) A monthly set-aside keeps tax money out of the agent's hands. (5) No number of "
           "trades or holding period guarantees any treatment.", BOX))

s.append(p("1. Your situation as understood", H2))
s.append(table([
    ["Item", "What you told me", "Why it matters"],
    ["Accounts", "TFSA (funded) and an empty non-registered account at Wealthsimple; considering Webull Canada",
     "Account type changes who pays tax on trading profits"],
    ["Capital", "About $2,000 total; about $50 for the agent at first", "Tiny amounts: costs and fees dominate results"],
    ["Income", "About $5,000 from summer jobs in 2026 (mostly contributed to the TFSA); none now; job hoped for summer 2027",
     "Sets your marginal rate; low income means low or zero federal tax"],
    ["Province", "Not stated", "Provincial rates and credits; Quebec has its own return and a lower instalment threshold"],
], [1.1 * inch, 3.0 * inch, 2.9 * inch]))

s.append(p("2. Which account: TFSA vs non-registered", H2))
s.append(table([
    ["", "TFSA", "Non-registered"],
    ["If CRA views the trading as a business", "The TFSA trust is taxed on the business income (ITA s.146.2(6)), at "
     "trust rates. <b>You are personally jointly liable</b> (s.146.2(6.1)). The tax-free benefit is lost for that income.",
     "Net profit is business income on your own return at your marginal rate."],
    ["Applies even to ordinary stocks?", "Yes. Ahamed (2023 TCC 17), upheld 2024 FCA 108: trading qualified "
     "investments can still be a business.", "n/a"],
    ["Losses", "Losses permanently shrink your contribution room; no deduction", "Business losses can offset other "
     "income; unused losses carry over (confirm years with your accountant)"],
    ["Contribution limits", "Yes; withdrawals restore room only on the next 1 January", "None"],
    ["Verdict for an automated, frequent trader", "<b>Avoid</b>: it is the worst combination of risk and liability",
     "<b>Use this</b>, with clean records"],
], [1.6 * inch, 2.75 * inch, 2.65 * inch]))

s.append(p("3. How CRA decides: business income vs capital gains", H2))
s.append(p("It is a question of fact (CRA Folio S3-F10-C1 &para;1.87, current). The factors come from archived bulletin "
           "IT-479R &para;11, still cited by the folio. Daily automated trading matches several of them, so plan for "
           "business treatment. No single factor decides, and no threshold exists."))
s.append(table([
    ["Factor (IT-479R, archived)", "Daily automated agent"],
    ["Frequency of transactions / quick turnover", "High: points to business"],
    ["Short holding periods", "Yes (intraday or days): points to business"],
    ["Knowledge of markets; time spent studying", "A purpose-built system: points to business"],
    ["Financed on margin or debt", "No (cash account, no borrowing): avoid this factor"],
    ["Speculative, non-dividend securities", "Depends on the universe chosen"],
    ["Intention when buying", "Short-term profit: points to business"],
], [3.2 * inch, 3.8 * inch]))

s.append(p("4. What the tax looks like: worked examples", H2))
s.append(p("Federal tax only, 2026 brackets (14% to $58,523; 20.5% to $117,045; ...), basic personal amount $16,452. "
           "Computed with the project's <i>tax_reserve</i> module, which ignores other credits, so it errs high. "
           "Provincial tax comes on top and depends on your province. "
           "Set-aside = the larger of the estimated tax and a 25% buffer (the tool's default; you can change it)."))
s.append(table([
    ["Scenario (2026)", "Taxable trading income", "Federal tax", "25% set-aside"],
    ["A. $50 agent earns $120 in the year; other income $5,000 (business)", "$120", "$0.00", "$30.00"],
    ["B. Agent earns $500; other income $5,000 (business)", "$500", "$0.00", "$125.00"],
    ["C. Agent earns $2,000; other income $40,000 (business)", "$2,000", "$280.00", "$500.00"],
    ["C. same, if treated as capital gains (50% inclusion)", "$1,000", "$140.00", "$250.00"],
    ["D. Agent earns $10,000; other income $60,000 (business)", "$10,000", "$2,050.00", "$2,500.00"],
    ["D. same, if treated as capital gains", "$5,000", "$1,025.00", "$1,250.00"],
], [3.5 * inch, 1.3 * inch, 1.0 * inch, 1.2 * inch]))
s.append(p("Reading this: in your current situation (scenarios A and B), federal tax is likely $0. Your total income "
           "stays under the basic personal amount, but you still <b>must report</b> the activity. Once you have a "
           "full-time job (2027), each dollar of trading profit is taxed at your marginal rate (federal 14% or "
           "20.5% plus provincial). As business income that is twice the tax of the same profit as a capital gain.",
           B))

s.append(p("5. Reporting and records", H2))
s += bullets([
    "Report trading results on your T1 return every year, even when no tax is owed. As business income this is "
    "normally on form T2125. Your broker issues T5008 slips (proceeds) and T5/T3 slips (dividends and distributions).",
    "Convert every USD trade to CAD at the rate for that day (keep the source), including fees.",
    "Keep complete records (orders, fills, deposits, FX rates, the agent's decision logs). CRA generally requires "
    "records to be kept for six years. invest-agent's audit log and activity reports are built for this.",
    "On capital account: ACB is averaged across all your non-registered accounts (s.47) and the superficial-loss "
    "rule (s.54) applies to repurchases within 30 days, including in your TFSA. Keep the agent's tickers different "
    "from your TFSA holdings (ASML, MU, CLS, VFV) to avoid entanglement.",
    "If treated as a business, possible deductions (data, software, fees) and whether self-employed CPP "
    "contributions apply to trading income are <b>questions for your accountant</b>; neither is confirmed here.",
])

s.append(p("6. Instalments", H2))
s.append(p("CRA may require quarterly instalments (due March 15, June 15, September 15, December 15) if your net tax "
           "owing is more than <b>$3,000</b> ($1,800 in Quebec) in the current year and in either of the two previous "
           "years. Trading profit has no tax withheld at source, so it adds directly to net tax owing. At your "
           "current scale this is unlikely. The set-aside agent warns you when its estimate crosses the threshold."))

s.append(p("7. Monthly money flows into the trading account", H2))
s += bullets([
    "Fund the non-registered trading account from your <b>bank chequing account</b> with a fixed monthly transfer. "
    "Deposits are not income, not deductible, and have no limit.",
    "<b>Do not</b> fund it by withdrawing from the TFSA and planning to re-contribute in the same year: withdrawn "
    "room only comes back on 1 January, so re-depositing early can cause over-contribution penalties.",
    "Never use borrowed money or margin. It magnifies losses and is itself a CRA business factor.",
    "Decide the maximum you are willing to lose in advance. Do not top up the account to win back losses.",
    "Record every deposit as an external cash flow so performance figures are not inflated by your own money.",
])

s.append(KeepTogether([p("8. The tax set-aside agent (built)", H2), p(
    "<i>invest-agent tax-reserve</i> runs monthly. It totals the year's realized net profit from your activity export, "
    "estimates federal tax (2026 parameters) plus provincial tax at a rate you supply, applies your floor buffer, "
    "and <b>earmarks</b> that cash so the trading strategy cannot spend it. The reserve only ratchets up during the "
    "year; releasing it requires a written note (e.g. after you file). Every change is in the audit log. It never "
    "moves money: you transfer the amount to a separate savings account yourself if you want it physically "
    "separate."), p("Example: <font face='Courier'>invest-agent tax-reserve --config my.toml --activity trades.csv "
    "--account webull-cash --year 2026 --month 2026-11 --province ON --provincial-rate 0.0505 --other-income 5000 "
    "--record</font>", SM)]))

s.append(p("9. Questions to take to a tax professional", H2))
s += bullets([
    "Given my facts, will automated daily trading be business income? What changes the answer?",
    "Do self-employed CPP contributions apply to my trading income? Which expenses are deductible?",
    "How long can a non-capital (business) loss be carried back or forward, and should I claim it now?",
    "Which FX rate source should I use? Settlement or trade date for each transaction?",
    "Any provincial specifics for my province (and Quebec rules if applicable)?",
    "Is anything in my TFSA history a concern under s.146.2(6)?",
])

s.append(p("Sources (checked 2026-10-23 to 2026-10-29)", H2))
s.append(p("Income Tax Act ss.39(4), 47(1), 54, 146.2(6)-(6.1), 146.6(3)-(4) (Justice Laws, current to 2026-09-30). "
           "CRA Folio S3-F10-C1 &para;1.86-1.89 (current). CRA IT-479R (ARCHIVED; factors only). Ahamed v. The King "
           "2023 TCC 17; Canadian Western Trust Co. v. The King 2024 FCA 108 (via secondary summaries). 2026 federal "
           "brackets and BPA: Wealthsimple and TaxTips summaries of CRA indexation (verify on canada.ca). CRA "
           "'Required tax instalments for individuals' (canada.ca). Self-employed CPP rate: secondary sources only, "
           "applicability to trading income unconfirmed.", SM))

doc = SimpleDocTemplate(OUT, pagesize=letter, leftMargin=0.75 * inch, rightMargin=0.75 * inch,
                        topMargin=0.7 * inch, bottomMargin=0.75 * inch,
                        title="Tax implications of an automated trading agent", author="invest-agent")
doc.build(s, onFirstPage=footer, onLaterPages=footer)
print("wrote", OUT)
