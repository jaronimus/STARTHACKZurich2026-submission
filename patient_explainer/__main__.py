"""CLI: python -m patient_explainer RESULT.json [--lang de fr] [--format text|html|json] [--info-sheet] [-o FILE]"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date

from .explainer import LANGS, explain
from .info_sheet import info_sheet
from .render import info_to_html, info_to_text, to_html, to_text


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="patient_explainer", description=__doc__)
    p.add_argument("input", help="rule-engine result JSON file, or - for stdin")
    p.add_argument("--lang", nargs="+", default=["de"], choices=LANGS)
    p.add_argument("--format", choices=("text", "html", "json"), default="text")
    p.add_argument("--today", type=date.fromisoformat, help="override reference date (YYYY-MM-DD)")
    p.add_argument("--info-sheet", action="store_true",
                   help="information sheet on vaccinations possible here but not given today")
    p.add_argument("-o", "--output", help="write to file instead of stdout")
    a = p.parse_args(argv)

    raw = sys.stdin.read() if a.input == "-" else open(a.input, encoding="utf-8").read()
    payload = json.loads(raw)
    if a.info_sheet:
        sheets = [info_sheet(payload, lang, a.today) for lang in a.lang]
        if sheets[0] is None:
            print("There is no vaccination that is possible here and was not given today. No information sheet.", file=sys.stderr)
            return 1
        exps = sheets
        render_html, render_text = info_to_html, info_to_text
    else:
        exps = [explain(payload, lang, a.today) for lang in a.lang]
        render_html, render_text = to_html, to_text

    for w in exps[0].warnings:
        print(f"warning: {w}", file=sys.stderr)

    if a.format == "html":
        out = render_html(*exps)
    elif a.format == "json":
        out = json.dumps([x.to_dict() for x in exps], ensure_ascii=False, indent=2) + "\n"
    else:
        out = "\n\n".join(render_text(x) for x in exps)

    if a.output:
        with open(a.output, "w", encoding="utf-8") as f:
            f.write(out)
    else:
        sys.stdout.write(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
