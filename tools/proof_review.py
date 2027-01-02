"""Every Greek letter with its marks, and every pair, as a page to click through.

    python tools/proof_review.py -f "build/*.otf" -o build/proof/greek-review.html
    python tools/proof_review.py -f "build/*.otf" --before "old/*.otf" -o ...

Two views, because there are two questions. Single letters is about layout: where
the marks sit against their own letter and each other, and whether that is the
same with a macron as without. Letter pairs is about spacing: how much room the
whole group gets beside the letter in front. Layout comes first, since the
spacing is measured from it.

There are too many combinations to print or to read in one go, so the page shows
one face at a time, or one letter in every face. Clicking anything that looks
wrong adds it to a list that can be copied out.

The fonts are cut down to the Greek and written into the page, so it is one file
that works anywhere. The browser does the shaping, which makes this a check on
the font as it will be used and not on tools/proof.py's idea of it.
"""

import argparse
import base64
import glob
import io
import json
import os
import re
import unicodedata

from fontTools import subset
from fontTools.ttLib import TTFont

FIRST = "ΑΒΓΔΕΖΗΘΙΚΛΜΝΞΟΠΡΣΤΥΦΧΨΩ"
# What can carry a mark. The barred forms follow the plain one, so that a mark
# which moves when a bar is added shows as a step between neighbours.
LETTERS = ["Α", "Ᾱ", "Ᾰ", "ᾼ", "Ε", "Η", "ῌ", "Ι", "Ῑ", "Ῐ", "Ϊ",
           "Ο", "Υ", "Ῡ", "Ῠ", "Ϋ", "Ω", "ῼ", "Ρ"]
# The same for the second of a pair, where the breve and the adscript add nothing.
SECOND = [c for c in LETTERS if c not in "ᾼῌῼᾸῘῨ"]
SHORT, DOTTED = "ΕΟ", "ΪΫ"
MARKS = [
    ("No mark", ""), ("Acute", "\u0301"), ("Grave", "\u0300"),
    ("Circumflex", "\u0342"), ("Smooth", "\u0313"), ("Rough", "\u0314"),
    ("Smooth + acute", "\u0313\u0301"), ("Smooth + grave", "\u0313\u0300"),
    ("Smooth + circumflex", "\u0313\u0342"), ("Rough + acute", "\u0314\u0301"),
    ("Rough + grave", "\u0314\u0300"), ("Rough + circumflex", "\u0314\u0342"),
]


def takes(letter, marks):
    """Whether Greek ever puts these marks on this letter."""
    breathed = "\u0313" in marks or "\u0314" in marks
    if letter == "Ρ":
        return marks in ("", "\u0313", "\u0314")
    if letter in SHORT and "\u0342" in marks:
        return False
    return not (letter in DOTTED and breathed)


ORDER = ["Serif-Regular", "Serif-Italic", "Serif-Semibold", "Serif-SemiboldItalic",
         "Serif-Bold", "Serif-BoldItalic", "SerifDisplay-Regular",
         "Sans-Regular", "Sans-Italic", "Sans-Bold", "Math-Regular"]

PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Greek letter review</title>
<meta name="viewport" content="width=device-width">
<style>
@@FACES@@
:root { --ink:#1b1b1b; --paper:#fff; --quiet:#6b6b6b; --line:#dedede; --flag:#b3261e; --on:#1f4e79; }
* { box-sizing:border-box }
body { margin:0; color:var(--ink); background:var(--paper); font:15px/1.4 system-ui,sans-serif }
header { position:sticky; top:0; z-index:2; background:var(--paper); border-bottom:1px solid var(--line); padding:12px 20px }
.row { display:flex; flex-wrap:wrap; gap:8px 16px; align-items:center }
.row + .row { margin-top:10px }
.row[hidden] { display:none }
.group { display:inline-flex }
.group button { border-radius:0; margin-left:-1px }
.group button:first-child { border-radius:4px 0 0 4px; margin-left:0 }
.group button:last-child { border-radius:0 4px 4px 0 }
select,button,textarea { font:inherit; color:inherit }
select { padding:5px 8px; border:1px solid #aaa; border-radius:4px; background:#fff }
button { padding:5px 10px; border:1px solid #bbb; border-radius:4px; background:#fff; cursor:pointer }
button:hover { border-color:var(--on) }
button[aria-pressed=true] { background:var(--on); border-color:var(--on); color:#fff }
:focus-visible { outline:3px solid #7fb0dc; outline-offset:1px }
main { padding:16px 20px 60px; overflow-x:auto }
table { border-collapse:collapse }
th { white-space:nowrap; font-weight:500; color:var(--quiet); padding:4px 8px; text-align:center }
td { border:1px solid var(--line); padding:0 }
td button { display:block; width:100%; border:0; border-radius:0; background:none; text-align:center;
  padding:.3em .45em .1em; line-height:1.25; white-space:nowrap; font-size:var(--size); font-kerning:normal }
td button:hover { background:#f1f5f9 }
td button[aria-pressed=true] { background:#fdeceb; color:inherit; box-shadow:inset 0 0 0 2px var(--flag) }
td .was { display:block; color:#a33; }
body:not(.compare) .was { display:none }
footer { padding:0 20px 40px; max-width:900px }
textarea { width:100%; height:110px; padding:8px; border:1px solid #aaa; border-radius:4px }
.hint { color:var(--quiet); margin:0 }
label { display:inline-flex; gap:6px; align-items:center }
</style></head><body>
<header>
 <div class="row">
  <span class="group" id="views"><button data-v="single">Single letters</button><button data-v="pairs">Letter pairs</button></span>
  <span class="group" id="cases"><button data-v="upper">Capitals</button><button data-v="lower">Lowercase</button></span>
  <label>Font <select id="face"></select></label>
  <label>Size <input id="size" type="range" min="24" max="96" value="44"></label>
  <label id="cmp"><input id="compare" type="checkbox"> Show the old version above, in red</label>
  <button id="jump"></button></div>
 <div class="row" id="picks"></div>
</header>
<main><table id="grid"></table></main>
<footer><h2>Marked</h2><p class="hint">Click anything above to mark it. Click again to unmark it.</p>
<textarea id="list" readonly aria-label="Marked letters and pairs"></textarea>
<div class="row"><button id="copy">Copy list</button><button id="clear">Clear list</button></div></footer>
<script>
const D = @@DATA@@;
const $ = id => document.getElementById(id);
const ALL = "*";
let view = "single", kase = "upper", face = D.faces[0], mark = 3, letter = 0, flags = new Set();
try { flags = new Set(JSON.parse(localStorage.getItem("greek-pairs") || "[]")) } catch (e) {}
function save() {
  try { localStorage.setItem("greek-pairs", JSON.stringify([...flags])) } catch (e) {}
  $("list").value = [...flags].join("\\n");
  $("jump").textContent = "Marked: " + flags.size;
}
function add(row, tag, text) { const e = document.createElement(tag); e.textContent = text; row.append(e) }
function cell(row, f, name, text) {
  const td = row.insertCell(); if (!text) return;
  const b = document.createElement("button"), k = [f, name, text].join(" | ");
  b.style.fontFamily = '"now ' + f + '"';
  if (D.before) { const s = document.createElement("span"); s.className = "was"; s.textContent = text;
    s.style.fontFamily = '"was ' + f + '"'; b.append(s) }
  b.append(text);
  b.setAttribute("aria-label", text + ", " + name + ", " + f.replace("-", " "));
  b.setAttribute("aria-pressed", flags.has(k));
  b.onclick = () => { flags.has(k) ? flags.delete(k) : flags.add(k); b.setAttribute("aria-pressed", flags.has(k)); save() };
  td.append(b);
}
function picks(names, now, pick) {
  $("picks").textContent = "";
  names.forEach((n, i) => { const b = document.createElement("button"); b.textContent = n;
    b.setAttribute("aria-pressed", i == now); b.onclick = () => { pick(i); draw() }; $("picks").append(b) });
}
function draw() {
  const S = D[kase], grid = $("grid"), every = face == ALL;
  for (const [id, now] of [["views", view], ["cases", kase]])
    for (const b of $(id).children) b.setAttribute("aria-pressed", b.dataset.v == now);
  $("face").options[0].hidden = $("face").options[0].disabled = view == "pairs";
  $("picks").hidden = view == "single" && !every;
  grid.textContent = "";
  const head = grid.insertRow(); add(head, "th", "");
  if (view == "single") {
    for (const m of D.marks) add(head, "th", m);
    if (every) {
      picks(S.letters, letter, i => letter = i);
      for (const f of D.faces) { const tr = grid.insertRow(); add(tr, "th", f.replace("-", " "));
        D.marks.forEach((m, i) => cell(tr, f, m, S.single[letter][i])) }
    } else S.letters.forEach((c, j) => { const tr = grid.insertRow(); add(tr, "th", c);
      D.marks.forEach((m, i) => cell(tr, face, m, S.single[j][i])) });
  } else {
    picks(D.marks, mark, i => mark = i);
    for (const c of S.second[mark]) add(head, "th", c);
    for (const a of S.first) { const tr = grid.insertRow(); add(tr, "th", a);
      for (const c of S.second[mark]) cell(tr, face, D.marks[mark], a + c) }
  }
}
function look(v) { view = v; if (v == "pairs" && face == ALL) $("face").value = face = D.faces[0] }
$("face").add(new Option("All fonts, one letter", ALL));
for (const f of D.faces) $("face").add(new Option(f.replace("-", " "), f));
$("face").value = face;
for (const b of $("views").children) b.onclick = () => { look(b.dataset.v); draw() };
for (const b of $("cases").children) b.onclick = () => { kase = b.dataset.v; draw() };
$("face").onchange = e => { face = e.target.value; draw() };
$("size").oninput = e => document.body.style.setProperty("--size", e.target.value + "px");
$("compare").onchange = e => document.body.classList.toggle("compare", e.target.checked);
if (!D.before) $("cmp").remove();
$("jump").onclick = () => $("list").scrollIntoView({ block: "center" });
$("copy").onclick = async () => { $("list").select(); try { await navigator.clipboard.writeText($("list").value) } catch (e) { document.execCommand("copy") } $("copy").textContent = "Copied"; setTimeout(() => $("copy").textContent = "Copy list", 1500) };
$("clear").onclick = () => { flags.clear(); save(); draw() };
document.body.style.setProperty("--size", "44px");
const q = new URLSearchParams(location.hash.slice(1));
if (q.get("face") == ALL || D.faces.includes(q.get("face"))) $("face").value = face = q.get("face");
if (q.has("mark")) mark = Math.min(+q.get("mark") || 0, D.marks.length - 1);
if (q.get("case") == "lower") kase = "lower";
if (q.get("view") == "pairs") look("pairs");
if (q.has("compare") && D.before) { $("compare").checked = true; document.body.classList.add("compare") }
save(); draw();
</script></body></html>
"""


def faces(pattern):
    """{face name: path} for the fonts that have Greek."""
    out = {}
    for path in glob.glob(pattern):
        name = re.sub(r"^Libertinus|\.otf$", "", os.path.basename(path))
        with TTFont(path) as font:
            if 0x0391 in font.getBestCmap() and 0x0342 in font.getBestCmap():
                out[name] = path
    rank = {n: i for i, n in enumerate(ORDER)}
    return dict(sorted(out.items(), key=lambda kv: (rank.get(kv[0], 99), kv[0])))


def face_rule(family, path):
    """An @font-face holding just the Greek."""
    options = subset.Options(layout_features=["*"], notdef_outline=True)
    font = subset.load_font(path, options)
    cutter = subset.Subsetter(options)
    cutter.populate(unicodes=[0x20, 0x0300, 0x0301, 0x0304, 0x0306, 0x0308, 0x0313,
                              0x0314, 0x0342, 0x0345]
                    + [cp for cp in list(range(0x0370, 0x0400))
                       + list(range(0x1F00, 0x2000)) ])
    cutter.subset(font)
    data = io.BytesIO()
    font.save(data)
    return ('@font-face { font-family:"%s"; src:url(data:font/otf;base64,%s) }'
            % (family, base64.b64encode(data.getvalue()).decode()))


def sheet(case):
    """Every letter and pair to show, in one case. None where Greek has none."""
    def spell(letter, marks):
        if not takes(letter, marks):
            return None
        return unicodedata.normalize("NFC", case(letter) + marks)

    return {"first": [case(c) for c in FIRST],
            "letters": [case(c) for c in LETTERS],
            "single": [[spell(c, m) for _, m in MARKS] for c in LETTERS],
            "second": [[spell(c, m) for c in SECOND if takes(c, m)]
                       for _, m in MARKS]}


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("-f", "--fonts", default="build/*.otf")
    ap.add_argument("--before", help="older builds of the same faces, to compare")
    ap.add_argument("-o", "--output", default="build/proof/greek-review.html")
    args = ap.parse_args()

    now = faces(args.fonts)
    if not now:
        raise SystemExit("no fonts with Greek match %s" % args.fonts)
    old = faces(args.before) if args.before else {}
    missing = [n for n in now if old and n not in old]
    if missing:
        raise SystemExit("--before has no %s" % ", ".join(missing))

    rules = [face_rule("now " + n, p) for n, p in now.items()]
    rules += [face_rule("was " + n, old[n]) for n in now if old]
    data = {"faces": list(now), "before": bool(old),
            "marks": [name for name, _ in MARKS],
            "upper": sheet(str), "lower": sheet(str.lower)}
    page = (PAGE.replace("@@FACES@@", "\n".join(rules))
            .replace("@@DATA@@", json.dumps(data, ensure_ascii=False)))
    os.makedirs(os.path.dirname(args.output) or ".", exist_ok=True)
    with open(args.output, "w", encoding="utf-8", newline="\n") as f:
        f.write(page)
    print("%s: %d faces, each with %d letters and %d pairs" % (
        args.output, len(now),
        2 * sum(t is not None for row in data["upper"]["single"] for t in row),
        2 * len(FIRST) * sum(map(len, data["upper"]["second"]))))


if __name__ == "__main__":
    main()
