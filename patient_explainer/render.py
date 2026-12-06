"""Renderers for the patient explanation: plain text and a printable HTML sheet."""

from __future__ import annotations

from html import escape

from .explainer import Explanation, ExplainedVaccine, load_locale
from .estimate import Estimate
from .info_sheet import InfoItem, InfoSheet
from .qr import to_svg

ICONS = {"given": "✔", "action": "→", "doctor": "⚕", "missing": "?", "ok": "✓"}


def _rows(it: ExplainedVaccine, lang: str) -> list[tuple[str, str]]:
    t = load_locale(lang)
    rows = [(t["label_about"], it.about), (t["label_status"], it.status_text)]
    if it.help_text:
        rows.append(("", it.help_text))
    if it.why_text:
        rows.append((t["label_why"], it.why_text))
    if it.next_text:
        rows.append((t["label_next"], it.next_text))
    if it.where_text:
        rows.append((t["label_where"], it.where_text))
    if it.elsewhere_text:
        rows.append((t["label_other_cantons"], it.elsewhere_text))
    if it.cost_text:
        rows.append((t["label_cost"], it.cost_text))
    if it.side_effects_text:
        rows.append((t["label_side_effects"], it.side_effects_text))
    return rows


def to_text(exp: Explanation) -> str:
    out = [*([exp.pharmacy] if exp.pharmacy else []), exp.title.upper(), exp.issued_text, *([exp.patient_text] if exp.patient_text else []), "", exp.intro, "", " · ".join(exp.summary), ""]
    for s in exp.sections:
        out.append(f"{ICONS[s['category']]} {s['heading']}")
        out.append("-" * (len(s["heading"]) + 2))
        for it in s["items"]:
            out.append(f"  {it.name}")
            for label, value in _rows(it, exp.lang):
                out.append(f"    {label + ': ' if label else ''}{value}")
            out.append("")
    if exp.estimate:
        est = exp.estimate
        out += [est.heading, "-" * len(est.heading),
                f"  {est.col_item:<40} {est.col_vaccine:>14} {est.col_fee:>14} {est.col_amount:>14}"]
        for line in est.lines:
            label = line.label + (f" ({line.insurance_text})" if line.insurance_text else "")
            out.append(f"  {label:<40} {line.vaccine_price or '':>14} {line.service_fee or '':>14} {line.amount:>14}")
        out.append(f"  {est.total_label:<70} {est.total:>14}")
        out += [f"  {text}" for text in (est.own_text, est.source_text, est.note) if text]
        out.append("")
    if any(sec["category"] == "given" for sec in exp.sections):
        t = load_locale(exp.lang)
        out += [t["observation_heading"], "-" * len(t["observation_heading"]),
                f"  [ ] {t['observation_ok']}", f"  [ ] {t['observation_reaction']}",
                "      " + "_" * 50, "      " + "_" * 50, ""]
    if exp.pharmacist:
        out += [f"{load_locale(exp.lang)['label_pharmacist']}: {exp.pharmacist}", ""]
    out += [*exp.footer, ""]
    if exp.sources:
        out.append(exp.sources_heading + ":")
        out += [f"  - {s}" for s in exp.sources]
    return "\n".join(out).rstrip() + "\n"


# "Red Clinical" v2 patient sheet (Design/red-clinical-design.md §6.11): black on white,
# independent of the page theme. Red only for the small square before the title.
# Categories differ by icon, heading and the weight of the left edge, never by colour,
# so the sheet still reads on a black-and-white printer.
_CSS = """
*{box-sizing:border-box;border-radius:0}
body{font-family:"Helvetica Neue",Arial,Helvetica,sans-serif;color:#111;margin:0;padding:24px;
     background:#F7F7F7;font-size:14px;line-height:1.45}
.sheet{width:210mm;min-height:297mm;max-width:100%;margin:0 auto 24px;background:#fff;
       padding:16mm 18mm 14mm;border:1px solid #E5E5E5;box-shadow:0 1px 4px rgba(0,0,0,.06)}
.head{display:flex;justify-content:space-between;align-items:baseline;gap:12px;
      border-bottom:1px solid #111;padding-bottom:10px;margin-bottom:14px}
h1{font-size:1.75em;font-weight:700;margin:0;line-height:1.2;letter-spacing:-.01em;
   display:flex;align-items:baseline;gap:9px}
h1:before{content:"";flex:none;width:.55em;height:.55em;background:#C8102E;
          -webkit-print-color-adjust:exact;print-color-adjust:exact}
.issued{color:#666;font-size:.85em;margin:0;white-space:nowrap}
.pharmacy{margin:0 0 6px;font-weight:700;font-size:.95em}
.patient{margin:0 0 10px;font-weight:700}
.intro{margin:0 0 12px;color:#333}
.summary{display:flex;margin:0 0 6px;padding:0;list-style:none;border-top:1px solid #E5E5E5;
         border-bottom:1px solid #E5E5E5}
.summary li{flex:1;padding:7px 10px;border-left:1px solid #E5E5E5;font-size:.8em;color:#555;
            line-height:1.25}
.summary li:first-child{border-left:0;padding-left:0}
.summary b{display:block;font-size:1.9em;color:#111;line-height:1.1;margin-bottom:1px}
section{margin-top:16px}
h2{display:flex;align-items:center;gap:8px;font-size:1.02em;font-weight:700;margin:0 0 4px;
   padding-bottom:5px;border-bottom:1px solid #111}
h2 .icon{flex:none;display:inline-flex;align-items:center;justify-content:center;width:18px;
         height:18px;background:#111;color:#fff}
h2 .icon svg{width:12px;height:12px}
h2 .count{margin-left:auto;font-weight:400;font-size:.85em;color:#666}
.shared{margin:8px 0 2px;padding:6px 10px;background:#FAFAFA;border:1px solid #EEEEEE;
        -webkit-print-color-adjust:exact;print-color-adjust:exact}
.vx{padding:7px 0 7px 11px;border-left:3px solid #111;margin:8px 0 0}
.cat-missing .vx{border-left:3px dotted #999}
.cat-ok .vx{border-left:1px solid #CFCFCF;padding-left:13px}
.vx h3{margin:0;font-size:1em;font-weight:700}
.vx .about{margin:1px 0 3px;font-size:.88em;color:#666}
.vx.has-qr{display:grid;grid-template-columns:1fr 24mm;column-gap:12px;align-items:start}
.vx.has-qr>.qr{grid-column:2;grid-row:1/span 3;margin:0;text-align:center;font-size:.7em;
             line-height:1.25;color:#555}
.qr svg{display:block;width:24mm;height:24mm;margin:0 auto 2px}
dl{display:grid;grid-template-columns:max-content 1fr;gap:2px 10px;margin:0}
dt{font-size:.88em;color:#666;padding-top:.08em}dd{margin:0}
dt:empty{display:none}dt:empty+dd{grid-column:1/-1;color:#555}
.estimate{margin-top:20px}
.estimate table{width:100%;border-collapse:collapse;margin-top:2px}
.estimate th{font-size:.82em;font-weight:400;color:#666;text-align:left;padding:4px 0;
            border-bottom:1px solid #E5E5E5}
.estimate td{padding:5px 0;border-bottom:1px solid #EEEEEE;vertical-align:top}
.estimate .amt{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums;padding-left:12px}
.estimate td small{display:block;font-size:.82em;color:#666}
.estimate tfoot td{font-weight:700;border-top:1px solid #111;border-bottom:0;padding-top:6px}
.estimate .note{margin:6px 0 0;font-weight:700}
.estimate .source{margin:2px 0 0;font-size:.85em;color:#555}
.observe{margin-top:20px;padding:8px 10px;border:1px solid #111}
.observe h2{border-bottom:0;padding-bottom:0;margin-bottom:6px}
.observe .opt{display:flex;align-items:center;gap:8px;margin:5px 0}
.observe .box{flex:none;width:13px;height:13px;border:1.5px solid #111}
.observe .comment{height:9mm;border-bottom:1px solid #999;margin-left:21px}
.sign{display:grid;grid-template-columns:1fr 1fr;gap:12mm;margin-top:24px}
.sign .stamp{border:1px solid #CFCFCF;height:28mm;padding:5px 7px;font-size:.78em;color:#888}
.sign .line{border-bottom:1px solid #111;height:28mm;margin-bottom:4px}
.sign div{font-size:.78em;color:#888}
.sign .pharmacist{margin:0 0 1px;font-size:1.28em;color:#111}
footer{margin-top:18px;padding-top:8px;border-top:1px solid #E5E5E5;font-size:.74em;color:#666;
       line-height:1.4}
footer p{margin:0}.sources{margin-top:7px}.sources strong{color:#444}
.sources ul{margin:2px 0 0;padding-left:0;list-style:none}
.sources li{padding-left:10px;text-indent:-10px}.sources li:before{content:"\\2013\\00a0\\00a0"}
.facts ul{margin:4px 0 0;padding-left:18px}.facts li{margin:2px 0}
.facts p{margin:4px 0 0}
.ack{margin-top:20px;padding:8px 10px;border:1px solid #111}
.ack h2{border-bottom:0;padding-bottom:0;margin-bottom:6px}
.ack .opt{display:flex;align-items:center;gap:8px;margin:5px 0 0}
.ack .box{flex:none;width:13px;height:13px;border:1.5px solid #111}
.ack .lines{display:grid;grid-template-columns:1fr 1fr;gap:12mm;margin-top:10mm}
.ack .lines div{border-top:1px solid #111;padding-top:3px;font-size:.78em;color:#888}
@page{size:A4 portrait;margin:15mm 18mm 14mm}
@media print{body{background:#fff;padding:0;font-size:10pt;line-height:1.4}
  .sheet{width:auto;min-height:0;padding:0;margin:0;border:0;box-shadow:none}
  .sheet+.sheet{break-before:page}
  .vx,.sign,.shared,.estimate,.observe,.facts,.ack{break-inside:avoid}h2{break-after:avoid}.shared{break-after:avoid}}
"""

# Line icons in a black square (no emoji, no cross: design §8)
_SVG = {
    "ok": '<path d="M3 8.5l3 3 7-7"/>',
    "given": '<path d="M3 8.5l3 3 7-7"/>',
    "action": '<path d="M2.5 8h11M9 3.5 13.5 8 9 12.5"/>',
    "doctor": '<path d="M4 12 12 4M5.5 4H12v6.5"/>',
    "missing": '<path d="M5.5 6a2.5 2.5 0 1 1 3.6 2.2c-.7.4-1.1.9-1.1 1.6v.7"/>'
               '<path d="M8 13v.1"/>',
}


def _icon(category: str) -> str:
    return ('<span class="icon" aria-hidden="true"><svg viewBox="0 0 16 16" fill="none" '
            'stroke="currentColor" stroke-width="2" stroke-linecap="square">'
            f'{_SVG[category]}</svg></span>')


def _stat(text: str) -> str:
    # "Ärztin/Arzt nötig: 3" -> big number, label under it. Other texts stay as they are
    label, sep, number = text.rpartition(":")
    if sep and number.strip().isdigit():
        return f"<b>{escape(number.strip())}</b>{escape(label.strip())}"
    return escape(text)


def _dl(rows: list[tuple[str, str]]) -> str:
    return "".join(f"<dt>{escape(label)}</dt><dd>{escape(value)}</dd>" for label, value in rows)


def _estimate_html(est: Estimate) -> str:
    e = escape
    rows = "".join(
        f'<tr><td>{e(line.label)}'
        + (f"<small>{e(line.insurance_text)}</small>" if line.insurance_text else "")
        + f'</td><td class="amt">{e(line.vaccine_price or "")}</td>'
        f'<td class="amt">{e(line.service_fee or "")}</td><td class="amt">{e(line.amount)}</td></tr>'
        for line in est.lines)
    notes = "".join(f'<p class="source">{e(text)}</p>' for text in (est.own_text, est.source_text) if text)
    return (f'<section class="estimate"><h2>{e(est.heading)}</h2><table>'
            f'<thead><tr><th>{e(est.col_item)}</th><th class="amt">{e(est.col_vaccine)}</th>'
            f'<th class="amt">{e(est.col_fee)}</th><th class="amt">{e(est.col_amount)}</th></tr></thead>'
            f'<tbody>{rows}</tbody>'
            f'<tfoot><tr><td colspan="3">{e(est.total_label)}</td><td class="amt">{e(est.total)}</td></tr></tfoot>'
            f'</table><p class="note">{e(est.note)}</p>{notes}</section>')


def _observation_html(t: dict) -> str:
    """Box the pharmacist ticks by hand after the 15-minute wait: tolerated well,
    or a reaction with room for a handwritten comment."""
    e = escape
    return (f'<section class="observe"><h2>{e(t["observation_heading"])}</h2>'
            f'<div class="opt"><span class="box"></span>{e(t["observation_ok"])}</div>'
            f'<div class="opt"><span class="box"></span>{e(t["observation_reaction"])}</div>'
            '<div class="comment"></div><div class="comment"></div></section>')


def _qr_html(url: str, caption: str) -> str:
    """QR code to the vaccine's Infovac page, with the caption and the address under it."""
    return f'<figure class="qr">{to_svg(url, caption)}<figcaption>{escape(caption)}</figcaption></figure>'


def _sheet_html(exp: Explanation) -> str:
    e = escape
    t = load_locale(exp.lang)
    # The summary has one entry per section, in the same order
    stats = "".join(f'<li class="cat-{e(sec["category"])}">{_stat(text)}</li>'
                    for sec, text in zip(exp.sections, exp.summary))
    h = [f'<article class="sheet" lang="{e(exp.lang)}">',
         f'<p class="pharmacy">{e(exp.pharmacy)}</p>' if exp.pharmacy else "",
         f'<div class="head"><h1>{e(exp.title)}</h1><p class="issued">{e(exp.issued_text)}</p></div>',
         f'<p class="patient">{e(exp.patient_text)}</p>' if exp.patient_text else "",
         f'<p class="intro">{e(exp.intro)}</p>',
         f'<ul class="summary">{stats}</ul>']
    for s in exp.sections:
        items = s["items"]
        rows = {id(it): _rows(it, exp.lang)[1:] for it in items}   # [0] is 'about'
        # A line every vaccine of the section shares is printed once, under the heading
        shared = [row for row in rows[id(items[0])]
                  if len(items) > 1 and all(row in rows[id(it)] for it in items)]
        h.append(f'<section class="cat-{e(s["category"])}">')
        h.append(f'<h2>{_icon(s["category"])}<span>{e(s["heading"])}</span>'
                 f'<span class="count">{len(items)}</span></h2>')
        if shared:
            h.append(f'<dl class="shared">{_dl(shared)}</dl>')
        for it in items:
            own = [row for row in rows[id(it)] if row not in shared]
            qr = " has-qr" if it.info_url else ""
            h.append(f'<div class="vx{qr}" data-vaccine="{e(it.vaccine)}" data-status="{e(it.status)}">')
            if it.info_url:
                h.append(_qr_html(it.info_url, t["qr_why"]))
            h.append(f'<h3>{e(it.name)}</h3><p class="about">{e(it.about)}</p>')
            if own:
                h.append(f"<dl>{_dl(own)}</dl>")
            h.append("</div>")
        h.append("</section>")
    if exp.estimate:
        h.append(_estimate_html(exp.estimate))
    if any(sec["category"] == "given" for sec in exp.sections):
        h.append(_observation_html(t))
    who = (f'<p class="pharmacist"><strong>{e(exp.pharmacist)}</strong>, {e(t["label_pharmacist"])}</p>'
           if exp.pharmacist else "")
    h.append(f'<div class="sign"><div class="stamp">{e(t["label_stamp"])}</div>'
             f'<div><div class="line"></div>{who}{e(t["label_signature"])}</div></div>')
    h.append("<footer>" + "".join(f"<p>{e(f)}</p>" for f in exp.footer))
    if exp.sources:
        h.append(f'<div class="sources"><strong>{e(exp.sources_heading)}</strong><ul>'
                 + "".join(f"<li>{e(s)}</li>" for s in exp.sources) + "</ul></div>")
    h.append("</footer></article>")
    return "\n".join(h)


def to_html(*explanations: Explanation) -> str:
    """One self-contained HTML page. Pass several explanations (e.g. DE and FR)
    to print a bilingual handout, one page per language."""
    if not explanations:
        raise ValueError("nothing to render")
    first = explanations[0]
    body = "\n".join(_sheet_html(x) for x in explanations)
    return (f'<!DOCTYPE html>\n<html lang="{escape(first.lang)}"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>{escape(first.title)}</title><style>{_CSS}</style></head>"
            f"<body>\n{body}\n</body></html>\n")


# ------------------------------------------------------------------ information sheet


def _info_rows(it: InfoItem, lang: str) -> list[tuple[str, str]]:
    t = load_locale(lang)
    rows = [(t["label_about"], it.about), (t["info_label_risk"], it.risk_text)]
    if it.why_text:
        rows.append((t["label_why"], it.why_text))
    rows.append((t["label_side_effects"], it.side_effects_text))
    for label, value in ((t["label_next"], it.next_text), (t["label_where"], it.where_text),
                         (t["label_cost"], it.cost_text)):
        if value:
            rows.append((label, value))
    rows.append((t["info_label_more"], it.more_info_url))
    return rows


def info_to_text(sheet: InfoSheet) -> str:
    t = load_locale(sheet.lang)
    out = [*([sheet.pharmacy] if sheet.pharmacy else []), sheet.title.upper(), sheet.issued_text,
           *([sheet.patient_text] if sheet.patient_text else []), "", sheet.intro, "", sheet.summary, ""]
    for it in sheet.items:
        out += [it.name, "-" * len(it.name)]
        out += [f"  {label}: {value}" for label, value in _info_rows(it, sheet.lang)]
        out.append("")
    out += [sheet.before_heading + ":", *[f"  - {x}" for x in sheet.before], ""]
    for heading, lines in ((sheet.after_heading, sheet.after), (sheet.decide_heading, sheet.decide)):
        out += [heading, "-" * len(heading), *[f"  - {x}" for x in lines], ""]
    out += [sheet.ack_heading, "-" * len(sheet.ack_heading), f"  [ ] {sheet.ack_text}", "",
            f"  {t['info_label_date']}: {'_' * 24}   {t['info_label_patient_signature']}: {'_' * 24}", ""]
    if sheet.pharmacist:
        out += [f"{t['label_pharmacist']}: {sheet.pharmacist}", ""]
    out += [*sheet.footer, ""]
    if sheet.sources:
        out.append(sheet.sources_heading + ":")
        out += [f"  - {s}" for s in sheet.sources]
    return "\n".join(out).rstrip() + "\n"


def _info_sheet_html(sheet: InfoSheet) -> str:
    e = escape
    t = load_locale(sheet.lang)
    h = [f'<article class="sheet info-sheet" lang="{e(sheet.lang)}">',
         f'<p class="pharmacy">{e(sheet.pharmacy)}</p>' if sheet.pharmacy else "",
         f'<div class="head"><h1>{e(sheet.title)}</h1><p class="issued">{e(sheet.issued_text)}</p></div>',
         f'<p class="patient">{e(sheet.patient_text)}</p>' if sheet.patient_text else "",
         f'<p class="intro">{e(sheet.intro)}</p>',
         f'<ul class="summary"><li class="cat-action">{_stat(sheet.summary)}</li></ul>',
         f'<section class="cat-action"><h2>{_icon("action")}<span>{e(t["section_action"])}</span>'
         f'<span class="count">{len(sheet.items)}</span></h2>']
    for it in sheet.items:
        h.append(f'<div class="vx has-qr" data-vaccine="{e(it.vaccine)}">'
                 f'{_qr_html(it.more_info_url, t["qr_why"])}<h3>{e(it.name)}</h3>'
                 f'<dl>{_dl(_info_rows(it, sheet.lang))}</dl></div>')
    h.append("</section>")
    h.append(f'<section class="facts"><h2>{e(sheet.before_heading)}</h2><ul>'
             + "".join(f"<li>{e(x)}</li>" for x in sheet.before) + "</ul></section>")
    for heading, lines in ((sheet.after_heading, sheet.after), (sheet.decide_heading, sheet.decide)):
        h.append(f'<section class="facts"><h2>{e(heading)}</h2>'
                 + "".join(f"<p>{e(x)}</p>" for x in lines) + "</section>")
    h.append(f'<section class="ack"><h2>{e(sheet.ack_heading)}</h2>'
             f'<div class="opt"><span class="box"></span>{e(sheet.ack_text)}</div>'
             f'<div class="lines"><div>{e(t["info_label_date"])}</div>'
             f'<div>{e(t["info_label_patient_signature"])}</div></div></section>')
    who = (f'<p class="pharmacist"><strong>{e(sheet.pharmacist)}</strong>, {e(t["label_pharmacist"])}</p>'
           if sheet.pharmacist else "")
    h.append(f'<div class="sign"><div class="stamp">{e(t["label_stamp"])}</div>'
             f'<div><div class="line"></div>{who}{e(t["label_signature"])}</div></div>')
    h.append("<footer>" + "".join(f"<p>{e(f)}</p>" for f in sheet.footer))
    if sheet.sources:
        h.append(f'<div class="sources"><strong>{e(sheet.sources_heading)}</strong><ul>'
                 + "".join(f"<li>{e(s)}</li>" for s in sheet.sources) + "</ul></div>")
    h.append("</footer></article>")
    return "\n".join(h)


def info_to_html(*sheets: InfoSheet) -> str:
    """One self-contained HTML page with the information sheet, one page per language."""
    if not sheets:
        raise ValueError("nothing to render")
    body = "\n".join(_info_sheet_html(x) for x in sheets)
    return (f'<!DOCTYPE html>\n<html lang="{escape(sheets[0].lang)}"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>{escape(sheets[0].title)}</title><style>{_CSS}</style></head>"
            f"<body>\n{body}\n</body></html>\n")
