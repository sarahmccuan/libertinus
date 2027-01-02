"""Derive the Greek mark-attachment anchors from a face's own outlines.

Every number here was originally measured by hand against Serif Regular and then
shared across all fourteen faces. That held for the uprights and fell apart for
Bold Italic -- 105 units of centring error, and a 28% ink overlap between a
breathing and the accent beside it -- because the measurements were only ever
Regular-specific in practice, not in principle. This module takes them per face
at build time instead.

What is derived and what is not:

  * derived -- where the macron sits inside a precomposed vowel, how wide each
    mark is, how the font's own precomposed forms stack a dialytika.
  * not derived -- the clearances. Those are judgement calls and live in the
    tables below. They are distances in font units and carry across weights.

The distinction is the point: a value that can be measured should never be
typed in, because it goes stale silently when its source changes. Constants
here have repeatedly outlived the geometry they were taken from -- most
recently GAP_OVER_BREATHING, still set for a perispomeni the font had already
stopped drawing.

Capitals are placed by hand in sources/features/mark_greek.fea, as is the
ypogegrammeni -- a below-mark needs no clearance from the bar above, so there is
nothing face-specific to derive. Both live there, not here. The room a capital
makes for those marks is worked out here, from the anchors that file sets; see
CAPITAL_ROOM and _capital_room.

Two cautions when adding to this file:

  * mark_greek.fea anchors marks by the .sfd's own attach height, this file by
    ink centre and ink bottom. Same-looking numbers, different meanings; do not
    copy values between them.
  * bounding boxes lie about slanted and diagonal glyphs. An italic stem leans
    out of its own box as it rises, and a diagonal's contact point falls between
    sampled contour points. Measure within a band (_top_centre, _top_within,
    _letter_body) or rasterise (tools/check_overlap.py); every wrong number
    found in this file so far came from a bbox, most recently a dialytika 47
    units off centre on Serif Italic. See _letter_shift.
"""

import io
import math
import re
import unicodedata

from fontTools.feaLib import ast
from fontTools.feaLib.parser import Parser
from fontTools.pens.recordingPen import DecomposingRecordingPen

import greek_cluster
from greek_cluster import GREEK_BLOCKS
from greek_cluster import codepoints as _codepoints
# The capital glyphs build.py draws, named in greek_cluster and re-exported here
# because build.py reads them off this module.
from greek_cluster import ADSCRIPT, ADSCRIPT_SOURCE, CAPITAL_DIALYTIKA

# --- judgement calls -------------------------------------------------------

# Clearance between a macron or breve and the mark above it, roughly two thirds
# of what clearing a letter asks for. A bar is a flat horizontal edge with no
# shape for the eye to tuck a mark into, so the gap that looks right over a
# letter reads as floating over a bar.
GAP_OVER_BAR = {
    "oxia": 36, "varia": 37, "psili": 45, "dasia": 50,
    "perispomeni": 61, "dialytika": 61, "macron": 45,
}

# Space between a breathing and the accent beside it. The grave needs more: it
# leans the other way, so its heavy end is at the top left, exactly where the
# breathing's top right is.
GAP_IN_CLUSTER = {"oxia": 15, "varia": 30}

# Fallback clearance between a perispomeni and the breathing it sits over -- too
# wide to go beside one. Only used where the face has no U+1FCF or U+1FDF to
# measure; see _over_breathing(), which prefers the font's own answer.
GAP_OVER_BREATHING = 13

# The font's own combined breathing-and-perispomeni glyphs. U+1FCF is psili with
# perispomeni and U+1FDF is dasia with perispomeni, each drawn as one mark, and
# each is this face's opinion about how the pair stacks -- which is the question
# GAP_OVER_BREATHING was guessing at.
PERISPOMENI_REFS = {"uni0313": "uni1FCF", "uni0314": "uni1FDF"}

MARKS = {
    "acutecomb": "oxia", "acutecomb.grek": "oxia",
    "gravecomb": "varia", "gravecomb.grek": "varia",
    "uni0313": "psili", "uni0314": "dasia",
    "uni0342": "perispomeni", "uni0342.grek": "perispomeni",
    "uni0308": "dialytika", CAPITAL_DIALYTIKA: "dialytika",
    "uni0304": "macron",
}
BREATHINGS = ("uni0313", "uni0314")
ACCENTS = ("acutecomb", "acutecomb.grek", "gravecomb", "gravecomb.grek")
# Both drawings of the perispomeni, for the same reason as ACCENTS: build.py
# centres one on the other, so every rule has to name both and either may be the
# one that survives ccmp.
PERISPOMENI = ("uni0342", "uni0342.grek")

# Vowels carrying a macron or breve, and the plain letter each is built on.
BARRED = {
    "uni1FB1": "alpha", "uni1FB0": "alpha",
    "uni1FD1": "iota", "uni1FD0": "iota",
    "uni1FE1": "upsilon", "uni1FE0": "upsilon",
}

# Capitals hang their marks off the left of the letter instead of over it, and
# how far depends on the letter's own silhouette rather than on the marks. Those
# placements are hand-set in mark_greek.fea; what lives here is the cluster
# shift, because it shares a lookup with the derived one and first match wins --
# split across two lookups they would both fire and both shift.
#
# These tables decide where a mark ends up relative to its own letter. The space
# in front of the pair is made by CAPITAL_ROOM, which shifts the letter right and
# takes the mark with it. Moving a mark further out here makes _capital_room open
# that much more space by itself.
#
# The iota figures carry 40 units beyond what clearance alone asks for. Iota is
# the narrowest capital, so a mark hung beside it lands nearer the letter than
# the same mark does on Upsilon, and on the dialytika forms it is the dots the
# mark must clear -- they reach further left than the stem. Measured gap before
# the adjustment ran 2 to 48 units on iota against 165 to 416 on upsilon.
CAPITAL_PAIR = {
    "Alpha": -125, "uni1FB9": -125, "uni1FB8": -125,
    "Iota": -212, "uni1FD9": -212, "uni1FD8": -212, "Iotadieresis": -212,
}
CAPITAL_PAIR_VARIA = {"Iota": -212, "uni1FD9": -212, "uni1FD8": -212,
                      "Iotadieresis": -212,
                      "Alpha": -150, "uni1FB9": -150, "uni1FB8": -150}

# A lone psili beside a capital, which needs more room than its bounding box
# suggests: it matches the dasia's box exactly -- same width, same anchor -- but
# its tail hangs down and to the right, into the space the letter is reaching
# back into, so the two clear by very different amounts at the same nominal
# position. The iota values carry the extra 40 described above on top of that.
# Alpha is absent: its arm falls away from the mark rather than toward it.
CAPITAL_PSILI = {
    "Iota": -54, "uni1FD9": -54, "uni1FD8": -54, "Iotadieresis": -54,
}

# A mark standing alone beside a capital -- an accent or a perispomeni with no
# breathing in front of it -- is the one kind that turns up in the middle of a
# word, so it has a letter on both sides and has to look as if it belongs to the
# right one. Both gaps are therefore measured, face by face, and the only thing
# set here is how big they are: closer to its own letter than to anything that
# can come before it, by enough to see.
#
# The first is what the faces do themselves. U+0389, eta with a tonos, leaves 31
# units in Serif Regular and between 21 and 47 in the rest of the serif faces.
#
# These were typed-in distances once, and that is what went wrong with them: one
# figure put a perispomeni 77 units from its iota in Serif Regular and 185 in
# Bold Italic, by which point it was hugging the tau in front instead.
#
# Upsilon's breathings are measured the same way, and no other capital's. Every
# other vowel has its breathings built in, and where a bar keeps one from being
# used the cluster starts a word. Upsilon has no smooth breathing in Unicode, and
# it is the second half of a diphthong as often as not, which is where the
# breathing goes: the word for "not" is omicron, psili, upsilon.
GAP_TO_OWN = 35
GAP_TO_PREVIOUS = 60

# A perispomeni stacked on a breathing, over a capital that also carries a bar --
# the one cluster tall enough to reach the macron. The breathing sits beside the
# letter, deliberately, so the bar keeps the space above to itself; the
# perispomeni then goes above the breathing, which lands it in the bar's own
# band. Neither mark is wrong about where it sits relative to the other, so the
# whole cluster moves left rather than either being nudged.
#
# Deliberately not CAPITAL_PAIR's numbers, though the problem looks the same:
# that table clears an accent sitting BESIDE a breathing, a wider cluster and a
# different measurement. Set so the tightest face clears with 20 of gap, which
# costs the loosest about 15.
CAPITAL_PERISPOMENI = {
    "uni1FB9": -132, "uni1FB8": -117,
    "uni1FD9": -227, "uni1FD8": -211,
}

# The least room each capital makes for the breathings hung on its left: (shift,
# advance) per cluster, where the shift moves the letter right and the advance
# grows to match. Rows are tested in this order, so the clusters come before the
# single marks they start with.
#
# These are the figures that clear the capital's OWN ink, set by eye against the
# letter's shape, and are only the floor: _capital_room widens each one per face
# until the marks also stay inside the space this capital takes up. A mark with
# no breathing is not here, because both sides of it are measured instead.
#
# The iota figures carry the same 40 units described above CAPITAL_PAIR. Alpha
# is absent: its breathings sit above its arm.
CAPITAL_ROOM = {
    ("breathing", "accent"): {"Iota": (280, 276), "Rho": (104, 78)},
    ("breathing", "perispomeni"): {"Iota": (139, 135), "Rho": (104, 78)},
    ("psili",): {"Iota": (139, 135), "Rho": (104, 78)},
    ("dasia",): {"Iota": (125, 121), "Rho": (104, 78)},
    ("macron",): {"Iota": (125, 121), "Upsilon": (160, 160), "Rho": (104, 78)},
}

# The bare letter inside each capital that carries something which leaves the
# space beside it alone: a bar, a dialytika or an adscript iota.
LETTER_OF = {
    "uni1FB9": "Alpha", "uni1FB8": "Alpha", "uni1FBC": "Alpha",
    "uni1FD9": "Iota", "uni1FD8": "Iota", "Iotadieresis": "Iota",
    "uni1FE9": "Upsilon", "uni1FE8": "Upsilon", "Upsilondieresis": "Upsilon",
    "uni1FCC": "Eta", "uni1FFC": "uni03A9",
}

# The face's own opinion about how far left a capital's marks may reach. U+1F38
# is the narrowest capital with a breathing drawn beside it, and its designer
# moved the letter over until the breathing sat where it should.
CAPITAL_ROOM_REF = "uni1F38"

# The capitals that can come before one, by codepoint: alpha to omega, less psi.
# Sans Bold ships Psi with Sans Regular's advance, so its ink runs 58 units out
# of its own space, and measuring against it would loosen every accented capital
# in the face to make up for one wrong sidebearing. Only the general case reads
# this: a mark known to follow psi is measured against psi.
CAPITALS_BEFORE = [cp for cp in range(0x0391, 0x03AA) if cp not in (0x03A2, 0x03A8)]

# Precomposed dialytika stacks, to read that convention off the face itself.
DIALYTIKA_REFS = {"oxia": "uni1FD3", "varia": "uni1FD2", "perispomeni": "uni1FD7"}


def contours(font, name):
    """Flattened point lists, one per contour, with components resolved.

    Public because build.py needs the same reading of a composite to find the
    ypogegrammeni inside U+1FB3.
    """
    pen = DecomposingRecordingPen(font)
    font[name].draw(pen)
    out, cur = [], []
    for op, args in pen.value:
        if op == "moveTo":
            if cur:
                out.append(cur)
            cur = [args[0]]
        elif op in ("lineTo", "curveTo", "qCurveTo"):
            cur.extend(args)
        elif op == "closePath" and cur:
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return out


# How far into a letter's own notches the iota is allowed to see.
#
# Without a limit, a letter that opens out above the iota -- upsilon, tau -- has
# no ink at all across most of the band, and the mean would drag the iota into
# the stem. Clamping the depth is what makes the measure "how much white is
# there, up to a point" rather than "how far away is the furthest thing".
ADSCRIPT_DEPTH = 250.0

# Heights sampled across the iota's band. 32 over roughly 340 units is about one
# sample per 10, finer than any spacing decision this feeds.
ADSCRIPT_STEPS = 32


def _flatten(font, name, steps=8):
    """Contours as polylines, with curves sampled rather than left as controls.

    contours() keeps the control points, which is right for a bounding box --
    they can only overstate it -- and wrong for asking where the outline is at a
    given height, because a control point is generally not on the curve.
    """
    pen = DecomposingRecordingPen(font)
    font[name].draw(pen)
    out, cur, start = [], [], None
    for op, args in pen.value:
        if op == "moveTo":
            if len(cur) > 1:
                out.append(cur)
            start = args[0]
            cur = [start]
        elif op == "lineTo":
            cur.append(args[0])
        elif op == "curveTo":
            pts = [cur[-1]] + list(args)
            # feaLib hands cubics through in pairs of controls plus an endpoint;
            # more than one segment arrives as a run, so walk it in threes.
            for i in range(0, len(args), 3):
                seg = [pts[i], args[i], args[i + 1], args[i + 2]] \
                    if i + 2 < len(args) else None
                if seg is None:
                    break
                for k in range(1, steps + 1):
                    t = k / steps
                    u = 1 - t
                    cur.append((
                        u * u * u * seg[0][0] + 3 * u * u * t * seg[1][0]
                        + 3 * u * t * t * seg[2][0] + t * t * t * seg[3][0],
                        u * u * u * seg[0][1] + 3 * u * u * t * seg[1][1]
                        + 3 * u * t * t * seg[2][1] + t * t * t * seg[3][1]))
        elif op == "qCurveTo":
            prev = cur[-1]
            pts = list(args)
            if pts[-1] is None:          # an all-off-curve TrueType contour
                pts = pts[:-1]
            for i in range(len(pts) - 1):
                c = pts[i]
                # Between two consecutive off-curve points the on-curve one
                # is implied at their midpoint; the last one is the only
                # explicit endpoint TrueType writes down.
                nxt = (((c[0] + pts[i + 1][0]) / 2,
                        (c[1] + pts[i + 1][1]) / 2)
                       if i + 2 <= len(pts) - 1 else pts[-1])
                for k in range(1, steps + 1):
                    t = k / steps
                    u = 1 - t
                    cur.append((u * u * prev[0] + 2 * u * t * c[0] + t * t * nxt[0],
                                u * u * prev[1] + 2 * u * t * c[1] + t * t * nxt[1]))
                prev = nxt
        elif op == "closePath":
            if len(cur) > 1:
                out.append(cur)
            cur = []
    if len(cur) > 1:
        out.append(cur)
    return out


def _profile(font, name, y0, y1, steps=ADSCRIPT_STEPS):
    """Rightmost ink at each of `steps` heights across a band. None where none.

    The right edge of a bounding box answers "what is the furthest point
    anywhere", which is the wrong question for an adscript. Upsilon's furthest
    point is the tip of its arm at cap height; the iota sits at the baseline,
    where upsilon is a narrow stem, and spacing to the arm leaves a hole under
    it. Omicron's furthest point is its own middle, right where the iota is, so
    the same measure sets it flush. A profile can tell those two apart.
    """
    edges = []
    for c in _flatten(font, name):
        for i in range(len(c)):
            a, b = c[i], c[(i + 1) % len(c)]
            if a[1] != b[1]:
                edges.append((a, b))
    if not edges:
        return None

    xs = []
    for k in range(steps):
        y = y0 + (y1 - y0) * (k + 0.5) / steps
        best = None
        for a, b in edges:
            lo, hi = (a, b) if a[1] < b[1] else (b, a)
            if lo[1] <= y < hi[1]:
                x = lo[0] + (hi[0] - lo[0]) * (y - lo[1]) / (hi[1] - lo[1])
                if best is None or x > best:
                    best = x
        xs.append(best)
    return xs if any(x is not None for x in xs) else None


def _reach(profile, depth=ADSCRIPT_DEPTH):
    """Mean rightmost ink, each sample floored `depth` behind the furthest.

    How much white the letter leaves beside the iota, taken over the whole band.
    A letter that keeps its width across the band reads the same as it did from
    its bounding box; one that pulls away over part of it reads narrower, by
    however much and for however long it pulls away.
    """
    solid = [x for x in profile if x is not None]
    floor = max(solid) - depth
    return sum(max(x, floor) if x is not None else floor
               for x in profile) / len(profile)


def _peak(profile):
    """The furthest right the letter comes anywhere in the band.

    Where the two shapes come closest, and so what a minimum clearance has to be
    measured against. Rho is why this is needed as well as the mean: its bowl is
    up in the band and its stem is bare below, so averaging alone walks the iota
    into the bowl to pay for all that white under it.
    """
    return max(x for x in profile if x is not None)


def _box(points):
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def _bbox(font, name):
    cs = contours(font, name)
    return _box([p for c in cs for p in c]) if cs else None


def _right_of(font, name, x):
    """The box around whatever this glyph draws to the right of x.

    For pulling one piece out of a composite that was drawn rather than
    assembled: the adscript iota is the only thing a prosgegrammeni capital puts
    beyond the letter, so selecting whole contours by their left edge isolates
    it. Whole contours, because a contour that starts right of x cannot be part
    of the letter -- taking loose points instead would slice the letter's own
    right side off and call it an iota.
    """
    cs = [c for c in contours(font, name) if c and min(p[0] for p in c) >= x]
    return _box([p for c in cs for p in c]) if cs else None


def _above(font, name, floor):
    pts = [p for c in contours(font, name) for p in c if p[1] > floor]
    return _box(pts) if pts else None


def _cx(b):
    return (b[0] + b[2]) / 2


# The marks NFC folds into a capital. A composed glyph whose decomposition ends
# in one of these is one this module has to anchor; anything else is either not
# a capital or not a mark we place. Why that matters is in _composed_capitals.
CAPITAL_FOLDED = frozenset((0x0300, 0x0301, 0x0308, 0x0313,
                            0x0314, 0x0342, 0x0345))

_ANCHOR_RE = re.compile(
    r"pos\s+base\s+(\S+)\s+<anchor\s+(-?\d+)\s+(-?\d+)>\s+mark\s+(@GRK_ABOVE|@GRK_BELOW)")


def _hand_set_anchors(fea):
    """The capital anchors as mark_greek.fea actually wrote them.

    Read rather than copied. These are judgement calls that belong in the
    feature file, but the composed capitals below are those same positions
    shifted, so the generator needs the numbers -- and a second copy of a value
    that already exists somewhere is the failure this whole module was written
    to avoid.
    """
    out = {"above": {}, "below": {}}
    for name, x, y, cls in _ANCHOR_RE.findall(fea or ""):
        out["above" if cls == "@GRK_ABOVE" else "below"][name] = (int(x), int(y))
    return out


def _resolve(font, name, depth=0):
    """Follow component references down to the glyph that owns the outlines.

    The faces are not consistent about this: one builds Alphatonos from 'A',
    another from 'Alpha' which is itself a component of 'A'. Resolving both ends
    to the same root is what lets the two be compared at all.
    """
    if depth > 4 or name not in font:
        return name, 0.0, 0.0
    glyph = font[name]
    if glyph.contours or len(glyph.components) != 1:
        return name, 0.0, 0.0
    c = glyph.components[0]
    root, dx, dy = _resolve(font, c.baseGlyph, depth + 1)
    return root, dx + c.transformation[4], dy + c.transformation[5]


def _letter_body(font, name, frac=0.2):
    """Optical centre of the letter itself, ignoring anything folded in beside it.

    The letter is the largest contour. A Greek capital's body dwarfs a breathing
    or an accent, and the pieces that are not the body -- a counter, the dots of
    a dieresis -- are smaller still, so "largest" picks out the letter without
    having to know which mark is present.

    Measured across the top of that contour rather than over its whole box, for
    the slant reason in _top_centre.
    """
    cs = contours(font, name)
    if not cs:
        return None
    boxes = [(_box(c), c) for c in cs]
    b, body = max(boxes, key=lambda kv: ((kv[0][2] - kv[0][0])
                                         * (kv[0][3] - kv[0][1])))
    floor = b[3] - (b[3] - b[1]) * frac
    xs = [x for x, y in body if y >= floor]
    return (min(xs) + max(xs)) / 2 if xs else _cx(b)


def _letter_shift(font, composed, bare):
    """How far the letter moved inside the composed glyph, in font units.

    Exact where the face builds the glyph as a composite, which most do. Where it
    is drawn as outlines instead -- 88% of Serif Italic's composed capitals and
    75% of Bold Italic's -- locate the letter in both glyphs and difference them.

    This used to compare the bounding-box edge that the added mark cannot have
    moved, which needed to know which side the mark hung on and, underneath that,
    assumed the composed glyph was the bare one translated. On the slanted faces
    it is redrawn rather than moved, so there is no translation for an edge to
    recover: the dialytika on Serif Italic's U+1F68 came out 47 units right of
    the letter's own centre, which is visible. Measuring the letter itself needs
    neither assumption, and is side-agnostic because a centre has no sides.

    Checked against the 288 composed capitals across the faces that do carry a
    resolvable component -- the ones with an exact answer to compare to -- this
    reproduces the component offset in every single case, where the edge
    comparison was out by up to 102 units.

    Only x is measured: not one of those 288 moves the letter vertically.
    """
    root, bx, by = _resolve(font, bare)
    for c in font[composed].components:
        croot, cdx, cdy = _resolve(font, c.baseGlyph)
        if croot == root:
            return (c.transformation[4] + cdx - bx,
                    c.transformation[5] + cdy - by)

    cc, bc = _letter_body(font, composed), _letter_body(font, bare)
    if cc is None or bc is None:
        return None
    return cc - bc, 0.0


def _composed_names(font):
    """(composed capital, bare capital) for each one NFC produces.

    Shared by the anchor generator and the Greek-drawing substitution so the two
    cannot disagree about which bases exist -- they did once, and the marks on
    every composed capital silently kept their Latin drawing.

    Greek bases only. Every mark in CAPITAL_FOLDED is shared with the Latin and
    Cyrillic blocks, and so is the shape of the problem: Aacute, Adieresis and
    U+0401 all decompose to a capital plus one of them. Without the GREEK_BLOCKS
    filter this picked them up too, and the rules written from it swapped the
    Latin acute for the Greek oxia on a Latin base -- a synthesised glyph with no
    .sfd anchors, so the Latin mark lookup stopped covering it and the mark fell
    to the origin, 27 non-Greek bases affected on Serif Regular. The test is on
    the BARE letter, which is what decides the script; the composed glyph follows
    it.
    """
    cps = _codepoints(font)
    for cp in sorted(cps):
        name = cps[cp]
        d = unicodedata.normalize("NFD", chr(cp))
        if len(d) != 2 or not d[0].isupper():
            continue
        if not any(lo <= ord(d[0]) <= hi for lo, hi in GREEK_BLOCKS):
            continue
        bare = cps.get(ord(d[0]))
        if bare is None or name == bare or ord(d[1]) not in CAPITAL_FOLDED:
            continue
        yield name, bare


def _composed_capitals(font, hand, hung_by, marks, ink, cls):
    """Base anchors for the capitals normalisation has already composed.

    NFC folds a capital and its first mark into one glyph before the second mark
    arrives -- Alpha plus oxia becomes Alphatonos, Iota plus dialytika becomes
    Iotadieresis -- and the hand-set anchors are written for the bare capital, so
    without these the second mark has nothing to attach to. Lowercase never shows
    the problem: it has a precomposed character for the whole stack.

    The set is enumerated from Unicode decomposition data rather than listed, so
    it cannot drift as coverage changes. Placement follows the same rule the bare
    capitals use, shifted by however far the composed glyph moved the letter --
    except for the dialytika, which goes over the letter rather than beside it.
    """
    if not (hand["above"] or hand["below"]):
        return []
    rows = []
    built_in = _capitals(font)
    for name, bare in _composed_names(font):
        shift = _letter_shift(font, name, bare)
        if shift is None:
            continue

        # A dialytika goes over the letter whatever else the capital carries,
        # so it is placed first and independently of the anchors below.
        if "uni0308" in marks:
            lb = _bbox(font, bare)
            if lb:
                # Centred on the letter at the height the dots occupy, not on
                # its bounding box: the two agree on the uprights and differ by
                # 58 units on Serif Italic's Iota. See _top_centre.
                dcx = _top_centre(font, bare) + shift[0]
                # Raised over whatever is actually beneath the dots rather than
                # over the whole composite. The breathing folded in here sits up
                # and to the left, clear of them on the uprights, but the italics
                # lean it right until it is underneath.
                half = (ink["uni0308"][2] - ink["uni0308"][0]) / 2
                over = _top_within(font, name, dcx - half, dcx + half)
                top = max(lb[3] + shift[1], over if over is not None else 0)
                # Both drawings: the capital form is what ccmp substitutes in,
                # the plain one is the fallback if that rule ever misses.
                for dn in ("uni0308", CAPITAL_DIALYTIKA):
                    if dn in marks:
                        rows.append(
                            "    pos base %-16s <anchor %5d %5d> mark %s;"
                            % (name, round(dcx),
                               round(top + _dialytika_gap(font)), cls[dn]))

        # Everything else hangs off the left shoulder, exactly as it does on a
        # capital carrying no folded mark at all -- accents and breathings
        # alike. Emitted whenever the bare capital has an above anchor, without
        # regard to what is already folded in, because a second mark has to land
        # somewhere whichever the first one was.
        #
        # Lowercase disagrees about the accent, and that is not an
        # inconsistency: U+1FD3 tucks it between the dots because a lowercase
        # vowel has nowhere else to put it. A capital does. The dots mark how
        # the vowel is pronounced and sit over it; accents and breathings mark
        # the word and sit beside it.
        above = hand["above"].get(bare)
        if above:
            for n in sorted(marks):
                if MARKS[n] == "dialytika":
                    continue            # placed over the letter, above
                # The hand-set anchor is for a mark held by its attach point in
                # mark_greek.fea, and here it is held by the bottom centre of
                # its ink. Used as it stands it put the mark on U+1FCC 113 units
                # above where the same mark sits on a plain eta. That height is
                # right when a breathing or an accent is what was folded in: it
                # is already beside the letter, and this one has to go over it.
                x, y = _cx(ink[n]), ink[n][1]
                if not built_in[name][1] & LEFT_BUILT_IN:
                    x, y = hung_by.get(MARKS[n], (x, y))
                rows.append("    pos base %-16s <anchor %5d %5d> mark %s;"
                            % (name, round(above[0] + shift[0] - x + _cx(ink[n])),
                               round(above[1] + shift[1] - y + ink[n][1]), cls[n]))

        # The only below-mark is the ypogegrammeni, which this module does not
        # own -- it has no clearance to derive, so mark_greek.fea keeps both its
        # markClass and its anchors. Point at that class rather than inventing a
        # second one for the same glyph.
        below = hand["below"].get(bare)
        if below:
            rows.append("    pos base %-16s <anchor %5d %5d> mark @GRK_BELOW;"
                        % (name, round(below[0] + shift[0]),
                           round(below[1] + shift[1])))
    return rows


def _over_breathing(font, breathing):
    """(lean, gap) for a perispomeni stacked on this breathing, per face.

    Read out of the face's own U+1FCF or U+1FDF, which draw exactly this pair as
    a single mark. Those glyphs are composites of the breathing and U+1FC0, so
    the two halves can be located exactly rather than guessed at from contours.

    The constant this replaces was 13 for every face. Serif Regular's own answer
    is 23 and Sans Bold's is 16 -- not a large error on its own, but it is the
    kind that only moves in one direction as a design is revised, and it had
    already outlived the mark it was measured against: the perispomeni was the
    Latin tildecomb when 13 was chosen.
    """
    ref = PERISPOMENI_REFS.get(breathing)
    if ref is None or ref not in font or breathing not in font:
        return None
    parts = {c.baseGlyph: c.transformation[4:6] for c in font[ref].components}
    per = next((n for n in parts if n in ("uni1FC0", "uni0342", "uni0342.grek")), None)
    br = next((n for n in parts if n != per), None)
    if per is not None and br is not None:
        pb, bb = _bbox(font, per), _bbox(font, br)
        if pb and bb:
            pdx, pdy = parts[per]
            bdx, bdy = parts[br]
            # both halves placed inside the reference glyph
            p = (pb[0] + pdx, pb[1] + pdy, pb[2] + pdx, pb[3] + pdy)
            b = (bb[0] + bdx, bb[1] + bdy, bb[2] + bdx, bb[3] + bdy)
            return _cx(p) - _cx(b), p[1] - b[3]

    # Drawn as outlines rather than assembled -- Serif Italic, Display and Math
    # all do. Split by height instead: the perispomeni is the flat one, barely a
    # third as tall as the breathing, so a simple aspect test separates them
    # where a bounding box comparison would not.
    cs = contours(font, ref)
    if len(cs) < 2:
        return None
    boxes = [_box(c) for c in cs]
    flat = [b for b in boxes if (b[3] - b[1]) < (b[2] - b[0]) * 0.75]
    tall = [b for b in boxes if b not in flat]
    if not flat or not tall:
        return None
    p = _box([(b[0], b[1]) for b in flat] + [(b[2], b[3]) for b in flat])
    b = _box([(b[0], b[1]) for b in tall] + [(b[2], b[3]) for b in tall])
    return _cx(p) - _cx(b), p[1] - b[3]


def _dialytika_offsets(font):
    """How far the face's own precomposed stacks lean and drop an accent.

    Read off U+1FD3, U+1FD2 and U+1FD7 rather than assumed: the accent drops
    INTO the gap between the dots rather than clearing them, which is what keeps
    the stack compact and is impossible to guess from bounding boxes -- the
    stack is barely taller than the dots alone.

    Returns {role: (lean, rise)} in font units, both relative to the dots: lean
    from dot-centre to accent-centre, rise from the dots' top to the accent's
    ink bottom. A negative rise means it really does drop in.
    """
    if "iotadieresis" not in font or "iota" not in font:
        return {}
    floor = _bbox(font, "iota")[3]
    dot = [c for c in contours(font, "iotadieresis") if _box(c)[1] > floor]
    if len(dot) != 2:
        return {}
    dw = _box(dot[0])[2] - _box(dot[0])[0]
    dh = _box(dot[0])[3] - _box(dot[0])[1]

    out = {}
    for role, ref in DIALYTIKA_REFS.items():
        if ref not in font:
            continue
        cs = [c for c in contours(font, ref) if _box(c)[1] > floor]
        # Separate the accent from the dots by shape, not by bounding box.
        acc = [c for c in cs
               if not (abs((_box(c)[2] - _box(c)[0]) - dw) < dw * 0.25
                       and abs((_box(c)[3] - _box(c)[1]) - dh) < dh * 0.25)]
        keep = [c for c in cs if c not in acc]
        if not acc or len(keep) != 2:
            continue
        ab = _box([p for c in acc for p in c])
        db = _box([p for c in keep for p in c])
        out[role] = (_cx(ab) - _cx(db), ab[1] - db[3])
    return out


def _dialytika_gap(font):
    """How high this face sets its own dots above a capital.

    Read off Iotadieresis rather than reused from GAP_OVER_BAR, which answers
    the different question of clearing a macron.
    """
    if "Iotadieresis" in font and "Iota" in font:
        letter = _bbox(font, "Iota")
        # Contours lying ENTIRELY above the letter, not points above a floor set
        # just under its top: the second catches the I's own serif, which puts
        # the dots' bottom level with the letter and reports a gap of nothing.
        if letter:
            dots = [c for c in contours(font, "Iotadieresis")
                    if min(y for _, y in c) > letter[3]]
            if dots:
                return min(y for c in dots for _, y in c) - letter[3]
    return GAP_OVER_BAR["dialytika"]


def _top_centre(font, name, frac=0.2):
    """Ink centre near the top of a glyph, where an above-mark actually sits.

    An upright letter's bounding box is centred on its stem and this returns the
    same answer. A slanted one is not: the stem leans out of the box as it
    rises, so the box centre describes where the letter is on average rather
    than where it is up at cap height. Serif Italic's Iota differs by 58 units
    between the two, which is most of a dot.
    """
    b = _bbox(font, name)
    if not b:
        return None
    floor = b[3] - (b[3] - b[1]) * frac
    xs = [x for c in contours(font, name) for x, y in c if y >= floor]
    return (min(xs) + max(xs)) / 2 if xs else _cx(b)


def _top_within(font, name, x0, x1):
    """Highest ink in this glyph between two x positions.

    A mark only has to clear what is actually underneath it. Using the whole
    glyph's top instead would lift a dialytika over a breathing that sits well
    off to the left and never comes near it.
    """
    ys = [y for c in contours(font, name) for x, y in c if x0 <= x <= x1]
    return max(ys) if ys else None


def _capital_dialytika(font, hand, marks, cls):
    """Put the dialytika above a capital rather than off its left shoulder.

    mark_greek.fea hangs a capital's marks to the upper left, which is right for
    a breathing or an accent and wrong for this one: the dialytika is more than
    twice as wide, so the same anchor drives its right dot into the letter.

    The height is read off the face's own Iotadieresis rather than reused from
    GAP_OVER_BAR, because that constant describes clearing a macron and this is
    the different question of how high the font likes its own dots to sit. The
    gap is then applied over whatever the base's ink tops out at, which is the
    bar on U+1FD9 and the cap height on a bare Iota, so one measurement serves
    both without knowing which it is looking at.
    """
    if "uni0308" not in marks:
        return []
    gap = _dialytika_gap(font)

    bycp = _codepoints(font)
    cps = {}
    for cp, n in bycp.items():
        cps.setdefault(n, cp)

    rows = []
    for name in sorted(hand["above"]):
        cp = cps.get(name)
        if cp is None or not chr(cp).isupper():
            continue
        b = _bbox(font, name)
        if not b:
            continue

        # Centre on the bar, not on the glyph, wherever there is one. The
        # dialytika sits directly on top of a macron or breve, so the bar is
        # what it has to look centred against -- and the two centres are not the
        # same. An italic letter leans out from under its own bar, dragging the
        # glyph's bounding box with it, so centring on the box walks the dots
        # off the end of the bar in exactly the faces where it shows most.
        over = None
        d = unicodedata.normalize("NFD", chr(cp))
        if len(d) == 2 and ord(d[1]) in (0x0304, 0x0306):
            plain = bycp.get(ord(d[0]))
            pb = _bbox(font, plain) if plain else None
            if pb:
                bar = [c for c in contours(font, name)
                       if min(y for _, y in c) > pb[3]]
                if bar:
                    over = _box([p for c in bar for p in c])
        # Centre on the bar where there is one -- it is a horizontal edge, so its
        # own centre is the right target. Otherwise use the letter's ink near the
        # top rather than its box, for the slant reason in _top_centre.
        if over:
            cx, top = _cx(over), over[3]
        else:
            cx, top = _top_centre(font, name), b[3]
        for dn in ("uni0308", CAPITAL_DIALYTIKA):
            if dn in marks:
                rows.append("    pos base %-16s <anchor %5d %5d> mark %s;"
                            % (name, round(cx), round(top + gap), cls[dn]))
    return rows


def _adscript(font, cls):
    """Place the adscript iota beside every capital that can take one.

    Returns (markclass, anchors, room): the mark class for the glyph, one base
    anchor per capital, and the advance each capital has to grow by to leave the
    iota somewhere to sit.

    Three capitals -- Alpha, Eta and Omega -- have a precomposed prosgegrammeni
    form, and those are not guesses to be improved on but the face's own answer
    to exactly this question. U+1FBC is drawn as `A` plus `uni1FBE` at x 605 in
    an advance 208 units wider than a bare Alpha, so a base anchor at 605 and an
    advance of +208 reproduce it to the unit. Read rather than measured, because
    a component offset is exact where a bounding box is an inference.

    Every other capital is extrapolated from those, by the ink gap they imply
    between the letter and the iota. That gap is the only judgement in here, and
    it is taken as the mean of the three the face already decided -- so a face
    that sets its adscript tight gets tight ones throughout.

    Measured against the letter's profile over the band the iota occupies
    rather than against its bounding box, for the reason in _profile. The cost
    of the box is worth stating: on Serif Regular it left upsilon and omicron 48
    and 196 units clear of their letters -- the same rule, four times the
    space.

    Two numbers come out of the calibration, because the two sides are not the
    same question. The iota's own side is optical, and reads the profile. Its
    far side faces whatever word comes next, which is a flat-to-flat fit like
    any other sidebearing, so the advance keeps using the plain box measure.

    The vertical is read the same way, and has to be. Four faces -- Serif
    Italic, Bold Italic, Semibold and Semibold Italic -- draw U+1FBE at the
    SUBSCRIPT height, ink from -254 to 88, and lift it back onto the baseline
    inside their own composites (Semibold by 249, Semibold Italic by 252). The
    other seven draw it sitting on the baseline already and lift it by nothing.
    Copying the glyph at its own origin and anchoring at y=0 is therefore right
    on seven faces and drops the iota a quarter of an em on four, so the lift
    the face applies is read out of the composite alongside the offset.

    The composed capitals -- a macron folded in, an accent folded in -- take the
    bare letter's figure shifted by however far the composite moved the letter,
    which is the same correction _composed_capitals applies to its anchors.
    """
    if ADSCRIPT not in font or ADSCRIPT_SOURCE not in font:
        return None, [], []
    src = _bbox(font, ADSCRIPT_SOURCE)
    if not src:
        return None, [], []

    cps = _codepoints(font)
    bycp = {}
    for cp, n in cps.items():
        bycp.setdefault(n, cp)

    # What the face already decided, read out of its own composites.
    #
    # Capitals only. U+1FB3 and its two siblings decompose to a letter plus the
    # same U+0345, but their iota is drawn UNDER the letter, which is the whole
    # distinction prosgegrammeni and ypogegrammeni name -- so their offsets are
    # not a second opinion about where an adscript goes, they are an answer to
    # a different question. Averaged in, the three of them at roughly -166 drag
    # the mean below zero and every extrapolated capital gets its iota inside
    # the letterform.
    known, gaps, optical, tight, lifts = {}, [], [], [], []
    for cp in sorted(cps):
        name = cps[cp]
        if not (chr(cp).isupper() or unicodedata.category(chr(cp)) == "Lt"):
            continue
        d = unicodedata.normalize("NFD", chr(cp))
        if len(d) != 2 or ord(d[1]) != 0x0345:
            continue
        bare = cps.get(ord(d[0]))
        if bare is None or bare not in font:
            continue
        # Where the composite puts the iota, across and up. Read off the
        # component where the face builds the glyph that way, which most do and
        # which is exact.
        at = up = None
        for c in font[name].components:
            root, dx, dy = _resolve(font, c.baseGlyph)
            if root == _resolve(font, ADSCRIPT_SOURCE)[0]:
                at = c.transformation[4] + dx
                up = c.transformation[5] + dy
                break
        if at is None:
            # Drawn rather than assembled -- 88% of Serif Italic's composed
            # capitals are, and every one of its prosgegrammeni forms. The iota
            # is the rightmost ink in the glyph, so differencing the two right
            # edges recovers the offset. A bounding box would normally be the
            # wrong tool on a slanted face, but both edges here belong to the
            # same shape, so the slant is on both sides and cancels.
            cb = _bbox(font, name)
            if not cb:
                continue
            at = cb[2] - src[2]
            # The same reading for the lift, which a pair of right edges cannot
            # give: the composite's own bottom is the letter's, not the iota's.
            # Having just placed the iota horizontally, though, we know where it
            # starts, so the contours beyond that point are the iota and nothing
            # else. Both bottoms are the same shape, so whatever the control
            # points overstate cancels in the difference.
            piece = _right_of(font, name, at + src[0] - 1)
            if piece:
                up = piece[1] - src[1]
        known[bare] = (at, up, font[name].width - font[bare].width)
        b = _bbox(font, bare)
        if b:
            gaps.append(at + src[0] - b[2])
        # The same clearance read against the profile rather than the box, over
        # the band this face's own composite puts the iota in: once as the white
        # over the whole band, once as the closest the two shapes come.
        band = 0.0 if up is None else up
        prof = _profile(font, bare, src[1] + band, src[3] + band)
        if prof is not None:
            optical.append(at + src[0] - _reach(prof))
            tight.append(at + src[0] - _peak(prof))
        if up is not None:
            lifts.append(up)
    if not known:
        return None, [], []
    gap = sum(gaps) / len(gaps)
    look = sum(optical) / len(optical) if optical else gap
    close = sum(tight) / len(tight) if tight else gap
    # Zero where the face never lifts its own, which is the seven that draw
    # U+1FBE on the baseline -- so they keep the anchor they had.
    lift = sum(lifts) / len(lifts) if lifts else 0.0

    def figure(bare):
        """(anchor x, anchor y, advance delta) for a bare capital."""
        if bare in known:
            at, up, delta = known[bare]
            return at, lift if up is None else up, delta
        b = _bbox(font, bare)
        if not b:
            return None
        # Placed by the white over the band, but never closer than the face's
        # own composites come at their tightest -- whichever of the two wants
        # the iota further out wins. Equalising the white alone is right for the
        # letters that recede and keep receding, and too tight for the ones that
        # recede and come back.
        prof = _profile(font, bare, src[1] + lift, src[3] + lift)
        if prof is None:
            at = b[2] + gap - src[0]
        else:
            at = max(_reach(prof) + look, _peak(prof) + close) - src[0]
        # The advance has to clear the iota's ink and leave the same gap on the
        # far side that the letter got on this one, so the next word does not
        # crowd it. The plain gap, not the optical one: the far side is a flat
        # fit against the next word, and has no profile to read.
        return (at, lift, at + src[2] + gap - font[bare].width)

    anchors, room = [], []

    def emit(name, at, up, delta):
        anchors.append("    pos base %-16s <anchor %5d %5d> mark %s;"
                       % (name, round(at), round(up), cls))
        room.append((name, round(delta)))

    caps = set()
    for cp, name in cps.items():
        if (any(lo <= cp <= hi for lo, hi in GREEK_BLOCKS)
                and (chr(cp).isupper() or unicodedata.category(chr(cp)) == "Lt")):
            caps.add(name)

    for name in sorted(caps):
        cp = bycp.get(name)
        if cp is None:
            continue
        d = unicodedata.normalize("NFD", chr(cp))
        # A capital that already carries an iota needs no second one.
        if 0x0345 in [ord(c) for c in d[1:]]:
            continue
        bare = cps.get(ord(d[0])) if len(d) > 1 else name
        if bare is None:
            continue
        f = figure(bare)
        if f is None:
            continue
        at, up, delta = f
        if name != bare:
            shift = _letter_shift(font, name, bare)
            if shift is None:
                continue
            at += shift[0]
            up += shift[1]
        emit(name, at, up, delta)

    return ("markClass %-16s <anchor %5d %5d> %s;" % (ADSCRIPT, 0, 0, cls),
            anchors, room)


def _pair_shifts(font, marks, ink, fea):
    """Every context in which a mark has to move sideways from its own anchor.

    Returns (backtrack, mark, dx, lookahead) tuples in the order they must be
    tested: within a contextual lookup the first matching rule wins, so the
    longer clusters are written before the rules that would also match a prefix
    of them.

    These used to be contextual GPOS -- `pos br' <dx 0 0 0> acc` -- which is the
    direct way to say it and does not work: luaotfload's node renderer, the
    default for LuaLaTeX, silently drops a chained contextual GPOS adjustment
    when the target is a mark. It applies the same construct on a base glyph
    (grkgen_caps_room still relies on that), and it applies
    chained contextual GSUB on marks, so what is left is to say it as a
    substitution: swap the mark for a variant drawn dx to the left and let plain
    mark-to-base put it there. See the note above generate() for the numbers.
    """
    out = []

    def rule(back, mark, dx, ahead):
        if round(dx):
            out.append((tuple(back), mark, int(round(dx)), tuple(ahead)))

    own = _beside_own(font, fea)
    for cap in sorted(own):
        for glyphs, dx in sorted(own[cap].items()):
            if len(glyphs) == 2:
                rule([cap], glyphs[0], dx, [glyphs[1]])
    for cap, dx in sorted(CAPITAL_PAIR.items()):
        if cap not in font:
            continue
        for br in BREATHINGS:
            if br not in marks:
                continue
            for acc in ACCENTS:
                if acc not in marks:
                    continue
                v = CAPITAL_PAIR_VARIA[cap] if MARKS[acc] == "varia" else dx
                rule([cap], br, v, [acc])
    # Same idea for a perispomeni stacked on a breathing, which is the only
    # cluster tall enough to reach a capital's bar. Written before the single
    # breathing rules below for the same first-match-wins reason.
    for cap, dx in sorted(CAPITAL_PERISPOMENI.items()):
        if cap not in font:
            continue
        for br in BREATHINGS:
            if br not in marks:
                continue
            for per in PERISPOMENI:
                if per in marks:
                    rule([cap], br, dx, [per])

    # A lone mark after a dialytika. Three glyphs, so it has to be written
    # separately from the two-glyph rule further down. The dots are part of what
    # it has to stand clear of, and the face's own composed letter has them.
    for cap in sorted(own):
        dotted = {"Iota": "Iotadieresis",
                  "Upsilon": "Upsilondieresis"}.get(LETTER_OF.get(cap, cap))
        for dial in ("uni0308", CAPITAL_DIALYTIKA):
            if dial in marks and dotted:
                for (n, *more), dx in sorted(own[cap].items()):
                    if n not in BREATHINGS:
                        rule([cap, dial], n,
                             min(dx, own.get(dotted, {}).get((n,), dx)), [])

    for br in BREATHINGS:
        if br not in marks:
            continue
        bw = ink[br][2] - ink[br][0]
        for acc in ACCENTS:
            if acc not in marks:
                continue
            aw = ink[acc][2] - ink[acc][0]
            gap = GAP_IN_CLUSTER[MARKS[acc]]
            shift = (bw + gap + aw) / 2 - bw / 2
            rule([], br, -round(shift), [acc])
    # Single breathing on a capital. These come after the cluster rules: within
    # a contextual lookup the first matching rule wins, so the pairs are already
    # claimed by the time we get here.
    for cap, dx in sorted(CAPITAL_PSILI.items()):
        if cap in font and "uni0313" in marks:
            rule([cap], "uni0313", dx, [])
    for cap in sorted(own):
        for glyphs, dx in sorted(own[cap].items()):
            if len(glyphs) == 1:
                rule([cap], glyphs[0], dx, [])
    return out


_MARK_ANCHOR_RE = re.compile(
    r"markClass\s+(\S+)\s+<anchor\s+(-?\d+)\s+(-?\d+)>\s+@GRK_ABOVE;")


def _hand_set_marks(fea):
    """{role: (x, y)} for the marks mark_greek.fea anchors itself.

    Those anchors are not the marks' ink centres, so where a mark lands on a
    hand-set capital cannot be worked out from the outlines alone.
    """
    roles = {c: r for r, c in SHIFT_CLASSES.items()}
    roles.update({"@GRK_OXIA": "oxia", "@GRK_VARIA": "varia",
                  "@GRK_PERISP": "perispomeni", "uni0304": "macron"})
    return {roles[n]: (int(x), int(y))
            for n, x, y in _MARK_ANCHOR_RE.findall(fea or "") if n in roles}


def _dense(font, name, step=8):
    """The glyph's outline as closely spaced points, for measuring distances."""
    return _dense_contours(_flatten(font, name), step)


def _dense_contours(contours, step=8):
    out = []
    for c in contours:
        for a, b in zip(c, c[1:] + c[:1]):
            n = max(1, int(math.hypot(b[0] - a[0], b[1] - a[1]) / step))
            out += [(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n)
                    for i in range(n)]
    return out


def _edge(points, side):
    """Only the outermost points on one side: -1 for the left, 1 for the right.

    Nothing behind them can be the nearest thing to a neighbour on that side, and
    there are a tenth as many of them.
    """
    best = {}
    for x, y in points:
        k = round(y / 5)
        if k not in best or (x - best[k][0]) * side > 0:
            best[k] = (x, y)
    return list(best.values())


def _apart(left, right, gap):
    """How far to move `right` so no part of it is within `gap` of `left`.

    Real distance in every direction, not the horizontal one: a mark's nearest
    point to a letter is as often diagonal, over a serif or down to an arm.
    None if the two are at such different heights that no distance is needed.
    Takes edges rather than outlines; see _edge.
    """
    worst = None
    for rx, ry in right:
        for lx, ly in left:
            dy = ry - ly
            if -gap < dy < gap:
                need = lx - rx + math.sqrt(gap * gap - dy * dy)
                if worst is None or need > worst:
                    worst = need
    return worst


def _moved(points, x, y):
    return [(a + x, b + y) for a, b in points]


def _cluster(font, glyphs, ink):
    """The outline of a mark and whatever is attached to it, as the mkmk rules in
    generate() put them together, in the first mark's own coordinates."""
    out = _dense(font, glyphs[0])
    if len(glyphs) > 1:
        b, a = ink[glyphs[0]], ink[glyphs[1]]
        if glyphs[1] in PERISPOMENI:
            lean, gap = _over_breathing(font, glyphs[0]) or (0, GAP_OVER_BREATHING)
            x, y = _cx(b) + lean, b[3] + gap
        else:
            x = (_cx(b) + (b[2] - b[0]) / 2 + GAP_IN_CLUSTER[MARKS[glyphs[1]]]
                 + (a[2] - a[0]) / 2)
            y = (b[1] + b[3]) / 2 - (a[3] - a[1]) / 2
        out += _moved(_dense(font, glyphs[1]), x - _cx(a), y - a[1])
    return out


# What can hang off the left of a capital, by role. Longest first, which is the
# order the rules have to be tested in.
ALONE = (("oxia",), ("varia",), ("perispomeni",))
BREATHED = tuple((b, a) for b in ("psili", "dasia")
                 for a in ("oxia", "varia", "perispomeni")) \
    + (("psili",), ("dasia",))


def _drawn(marks):
    """{role: glyph} for the drawing each mark is wearing by the time GPOS runs.

    The Greek one where the face has it: ccmp swaps it in on every capital that
    has anchors.
    """
    return {marks[n]: n for n in sorted(marks, key=len)}


def _left_hung(font, fea, marks):
    """{capital: {mark glyph: (x, y)}}: how far each mark is moved by its anchors.
    """
    hand = _hand_set_anchors(fea)
    anchors = _hand_set_marks(fea)
    cps = _codepoints(font)
    names = {n: cp for cp, n in cps.items()}
    out = {}
    for name, (x, y) in hand["above"].items():
        if name in names and chr(names[name]).isupper():
            out[name] = {n: (x - anchors[role][0], y - anchors[role][1])
                         for n, role in marks.items() if role in anchors}
    for name, bare in _composed_names(font):
        # Only what can still be followed by another mark. A capital with a
        # breathing or an accent folded in was composed as far as it goes.
        folded = ord(unicodedata.normalize("NFD", chr(names[name]))[1])
        if folded not in (0x0308, 0x0345) or bare not in hand["above"]:
            continue
        shift = _letter_shift(font, name, bare)
        if shift is not None:
            out[name] = {n: (x + shift[0], y + shift[1])
                         for n, (x, y) in out[bare].items()}
    return out


def _beside_own(font, fea):
    """{capital: {cluster of glyphs: dx}}: the move that sets each one beside it.

    Rounded to fives, away from the letter, because every distinct figure is
    another glyph in the font.
    """
    marks, ink = _mark_ink(font)
    drawn = _drawn(marks)
    shapes = {}
    for roles in BREATHED + ALONE:
        if all(role in drawn for role in roles):
            glyphs = tuple(drawn[role] for role in roles)
            shapes[glyphs] = _edge(_cluster(font, glyphs, ink), 1), roles in ALONE
    out = {}
    for base, placed in _left_hung(font, fea, marks).items():
        letter = _edge(_dense(font, base), -1)
        for glyphs, (points, alone) in shapes.items():
            if glyphs[0] not in placed or not (
                    alone or LETTER_OF.get(base, base) == "Upsilon"):
                continue
            need = _apart(_moved(points, *placed[glyphs[0]]), letter, GAP_TO_OWN)
            if need is not None:
                out.setdefault(base, {})[glyphs] = -5 * math.ceil(need / 5)
    return out


def _capital_kerning(font):
    """{(left, right): units} between the capitals, as the .sfd kerns them.

    The marks are not part of a kerning pair and do not stop one applying, so a
    capital is pulled back under the letter before it by the same amount whether
    or not there is a mark standing in between. That has to be given back.
    """
    wanted = set(_capitals(font))
    out = {}

    def walk(statements, seen):
        for s in statements:
            if isinstance(s, ast.LookupBlock):
                walk(s.statements, {})
            elif isinstance(s, ast.PairPosStatement) and s.valuerecord1:
                value = s.valuerecord1.xAdvance or 0
                left = wanted.intersection(s.glyphs1.glyphSet())
                right = wanted.intersection(s.glyphs2.glyphSet())
                for a in left:
                    for b in right:
                        # The first pair to match is the one that is used.
                        if (a, b) not in seen:
                            seen[a, b] = value
                            out[a, b] = out.get((a, b), 0) + value
            elif isinstance(s, ast.FeatureBlock):
                walk(s.statements, seen)

    tree = Parser(io.StringIO(font.features.text), glyphNames=font.keys()).parse()
    walk(tree.statements, {})
    return out


def _capitals(font):
    """{glyph: (bare letter, the marks Unicode says are built into it)}."""
    cps = _codepoints(font)
    out = {}
    for cp, name in cps.items():
        d = unicodedata.normalize("NFD", chr(cp))
        if (any(lo <= cp <= hi for lo, hi in GREEK_BLOCKS)
                and 0x0391 <= ord(d[0]) <= 0x03A9 and ord(d[0]) in cps):
            out[name] = cps[ord(d[0])], frozenset(map(ord, d[1:]))
    return out


# Marks that stand to the left of a capital when they are built into it.
LEFT_BUILT_IN = frozenset((0x0300, 0x0301, 0x0313, 0x0314, 0x0342))


def _built_in_marks(font, name):
    """The marks drawn into a capital, without the capital.

    The letter is the biggest contour, as in _letter_body. Whatever is inside it
    is a counter, and an adscript iota is down beside its foot.
    """
    cs = [(_box(c), c) for c in _flatten(font, name)]
    box, body = max(cs, key=lambda bc: (bc[0][2] - bc[0][0]) * (bc[0][3] - bc[0][1]))
    out = []
    for b, c in cs:
        x, y = _cx(b), (b[1] + b[3]) / 2
        inside = False
        for (x0, y0), (x1, y1) in zip(body, body[1:] + body[:1]):
            if (y0 <= y) != (y1 <= y) and x < x0 + (y - y0) * (x1 - x0) / (y1 - y0):
                inside = not inside
        if c is not body and not inside and y > (box[1] + box[3]) / 2 \
                and x < _cx(box):
            out.append(c)
    return _dense_contours(out)


def _pair_table(table):
    """Class kerning for {(left, right): units}, zeros left out.

    Glyphs that kern alike share a class, on both sides, which is what keeps a
    table of every capital against every capital small.
    """
    def classes(side):
        alike = {}
        for name in sorted({pair[side] for pair in table}):
            line = tuple(sorted((pair[1 - side], v) for pair, v in table.items()
                                if pair[side] == name and v))
            if line:
                alike.setdefault(line, []).append(name)
        return alike

    left, right = classes(0), classes(1)
    return ["    pos [%s] [%s] %d;" % (" ".join(a), " ".join(b), table[a[0], b[0]])
            for a in left.values() for b in right.values()
            if table.get((a[0], b[0]))]


def _capital_room(font, hung, pairs, marks, ink):
    """Room in front of each capital for the marks on its left.

    A left-hung mark does not fit beside a Greek capital. The face's own
    precomposed forms do not squeeze it in, they move the letter out of its way:
    the Iota in U+1F38 sits at x 103..374 where a plain one sits at 13..284, in
    an advance 86 units wider. GPOS can do the same thing. Shift the capital
    right and widen its advance by as much, and the space opens in front of it.
    The marks travel with the letter, so how far they stand from it is settled
    separately, in _pair_shifts.

    How much depends on the letter in front, so this is kerning by another name.
    Tau needs the whole width of a perispomeni kept clear of its arm, while alpha
    slopes away from it and can have the mark tucked in over its shoulder; one
    figure for both left a hole after every alpha. Each pair is opened just far
    enough to leave GAP_TO_PREVIOUS, and never closer than the two letters would
    stand with no mark between them.

    The capitals with a mark built in need the same thing and get it here too.
    Their own sidebearing was drawn for the start of a word and lets the accent
    of U+0389 touch a tau.

    Where the letter in front is not a capital, there is nothing to measure. A
    breathing is brought back to where this face's own U+1F38 starts, and a mark
    alone far enough to clear any capital.

    Said in two steps, because saying it in one takes a rule for every pair under
    every cluster and overflows the lookup. The general room is given to the
    capital itself, whatever is in front. Then one rule per cluster hands the pair
    of letters to a small kerning table, which corrects that for the letter in
    front by changing its advance.

    Returns (general rules, [(table name, rules)], rules that choose a table,
    kerning for the built-in capitals). Rules are in the order they have to be
    tested, longest cluster first, because the first match wins.
    """
    ref = _bbox(font, CAPITAL_ROOM_REF) if CAPITAL_ROOM_REF in font else None
    cps = _codepoints(font)
    drawn = _drawn(marks)
    kerning = _capital_kerning(font)

    # {outline to measure: the capitals it stands for}. A breathing or an accent
    # is on the far side of its letter from here, so those share the bare one.
    # A bar or a dialytika is overhead, where the next letter's mark can meet it.
    before = {}
    for name, (bare, folded) in sorted(_capitals(font).items()):
        if 0x0345 not in folded:
            own = name if folded and not folded & LEFT_BUILT_IN else bare
            before.setdefault(own, []).append(name)
    edges = {n: _edge(_moved(_dense(font, n), -font[n].width, 0), 1) for n in before}
    general = [cps[cp] for cp in CAPITALS_BEFORE if cp in cps]

    def moved(back, mark, ahead):
        """The sideways shift the pair substitution gives this mark here."""
        for b, m, dx, a in pairs:
            if m == mark and b in ((), back) and a in ((), ahead):
                return dx
        return 0

    known = {}

    def starts(key, points):
        """{capital: where these points have to be put to stay clear of it}."""
        if key not in known:
            known[key] = {n: _apart(edge, points, GAP_TO_PREVIOUS)
                          for n, edge in edges.items()}
        return known[key]

    rows, tables, chosen = [], [], []

    def room(base, need, x):
        """{capital in front: room `base` needs after it, to the nearest ten}.

        `x` is where the mark is without any.
        """
        out = {}
        for outline, names in before.items():
            for name in names:
                short = 0
                if need[outline] is not None:
                    short = need[outline] - x - kerning.get((name, base), 0)
                out[name] = max(0, 10 * math.ceil(short / 10))
        return out

    def spelled(role):
        return SHIFT_CLASSES.get(role, drawn[role])

    dots = [n for n in ("uni0308", CAPITAL_DIALYTIKA) if n in marks]
    shapes = {}
    for roles in BREATHED + ALONE:
        if all(role in drawn for role in roles):
            shapes[roles] = _edge(_cluster(font, [drawn[role] for role in roles],
                                           ink), -1)

    # A mark after a dialytika is in the same place as one without: the dots sit
    # over the letter and take none of the space beside it.
    contexts = ((dots, ALONE),) if dots else ()
    for context, clusters in contexts + (((), BREATHED + ALONE),):
        for roles in clusters:
            if roles not in shapes:
                continue
            first = drawn[roles[0]]
            ahead = " " + " ".join((["[%s]" % " ".join(context)] if context else [])
                                   + [spelled(role) for role in roles])
            kind = tuple("breathing" if role in ("psili", "dasia") and len(roles) > 1
                         else "accent" if role in ("oxia", "varia") else role
                         for role in roles)
            table = {}
            for base in sorted(hung):
                if first not in hung[base]:
                    continue
                x, y = hung[base][first]
                x += moved((base,) + tuple(context[-1:]), first,
                           tuple(drawn[role] for role in roles[1:]))
                need = starts((roles, y), _moved(shapes[roles], 0, y))
                shift, advance = CAPITAL_ROOM.get(kind, {}).get(
                    LETTER_OF.get(base, base), (0, 0))
                if roles in ALONE:
                    most = [need[n] for n in general if need[n] is not None]
                    other = max(0, round(max(most) - x)) if most else 0
                else:
                    edge = x + min(a for a, _ in shapes[roles])
                    other = max(shift, round(ref[0] - edge)) if ref else shift
                # Written even when it adds nothing, if a shorter row further
                # down would otherwise match the same cluster and add its own.
                if other or len(roles) > 1:
                    rows.append("    pos %s' <%d 0 %d 0>%s;"
                                % (base, other, other + advance - shift, ahead))
                for name, needed in room(base, need, x).items():
                    table[name, base] = needed - other
            name = "grkgen_room_" + "_".join((["dialytika"] if context else [])
                                             + list(roles))
            tables.append((name, _pair_table(table)))
            chosen.append("    pos [%s]' lookup %s [%s]'%s;" % (
                " ".join(sorted({a for a, _ in table})), name,
                " ".join(sorted({b for _, b in table})), ahead))

    # A macron typed as a mark of its own, which takes a letter's bar overhead.
    for base in sorted(hung):
        shift, advance = CAPITAL_ROOM[("macron",)].get(LETTER_OF.get(base, base),
                                                       (0, 0))
        if shift and "uni0304" in marks:
            rows.append("    pos %s' <%d 0 %d 0> uni0304;" % (base, shift, advance))

    built_in = {}
    for name, (bare, folded) in sorted(_capitals(font).items()):
        if folded & LEFT_BUILT_IN:
            points = _edge(_built_in_marks(font, name), -1)
            if points:
                for front, needed in room(name, starts(name, points), 0).items():
                    built_in[front, name] = needed
    return rows, tables, chosen, _pair_table(built_in)


def _mark_ink(font):
    """The mark glyphs this face has, and their bounding boxes, or (None, None).

    Same test generate() makes, so the two agree about which faces get Greek
    treatment at all.
    """
    if "alpha" not in font:
        return None, None
    marks = {n: r for n, r in MARKS.items() if n in font}
    if not marks or any(_bbox(font, n) is None for n in marks):
        return None, None
    return marks, {n: _bbox(font, n) for n in marks}


def has_marks(font):
    """Whether this face has Greek marks to place, and so shifted copies too."""
    return bool(_mark_ink(font)[0])


def pair_variants(font, fea):
    """{mark: {dx: variant name}} -- every shifted copy this face needs.

    Wanted before the feature file is preprocessed, because the classes that
    match a breathing as *context* have to name the variants too, and a glyph
    class cannot be extended after it is defined. See shift_classes().
    """
    marks, ink = _mark_ink(font)
    if not marks:
        return {}
    shifts = {}
    for _, mark, dx, _ in _pair_shifts(font, marks, ink, fea):
        shifts.setdefault(mark, {}).setdefault(dx, variant_name(mark, dx))
    return shifts


# The role each shifted class covers, and the class name mark_greek.fea knows it
# by. Named per role rather than per glyph because that is how the hand-written
# rules already think -- an oxia is an oxia whichever drawing survived ccmp.
SHIFT_CLASSES = {
    "oxia": "@GRK_SH_OXIA", "varia": "@GRK_SH_VARIA",
    "perispomeni": "@GRK_SH_PERISP",
    "psili": "@GRK_SH_PSILI", "dasia": "@GRK_SH_DASIA",
}


def shift_classes(font, shifts):
    """Glyph classes naming each mark together with its shifted copies.

    Written ahead of mark_greek.fea rather than after it, which is the whole
    reason this is a separate function: that file matches a breathing and an
    accent as context when it makes room beside a capital, and after the
    substitution the glyph sitting there is a variant. A class that did not name
    it would quietly stop matching, the capital would keep its narrow advance,
    and the marks would pile onto the letter.

    Each class carries the originals as well, so it is a drop-in replacement for
    the plain list it stands in for.
    """
    marks, _ = _mark_ink(font)
    if not marks:
        return ""
    L = ["# " + "-" * 70,
         "# Marks and their shifted copies, from tools/greek_anchors.py.",
         "# " + "-" * 70]
    for role in sorted(set(SHIFT_CLASSES)):
        members = []
        for n in sorted(marks):
            if MARKS[n] != role:
                continue
            members.append(n)
            members += [shifts[n][d] for d in sorted(shifts.get(n, {}))]
        if members:
            L.append("%s = [%s];" % (SHIFT_CLASSES[role], " ".join(members)))
    return "\n".join(L) + "\n\n"


def variant_name(mark, dx):
    """The glyph name for `mark` drawn `dx` units to one side.

    Named here rather than in build.py for the same reason CAPITAL_DIALYTIKA is:
    the rules that name the glyph and the code that draws it have to agree, so
    the string is written once. p is to the left and n to the right.
    """
    return "%s.%s" % (mark, _side(dx))


def _side(dx):
    return "%s%d" % ("n" if dx > 0 else "p", abs(dx))


def generate(font, fea=""):
    """Return the .fea text for this face, or "" if it has no Greek to anchor.

    Returning nothing is right for Keyboard and Initials, which have no Greek at
    all. It would be the wrong answer for a face missing a single mark -- that
    face would silently lose every Greek anchor -- so say so rather than guess.
    """
    if "alpha" not in font:
        return ""
    marks = {n: r for n, r in MARKS.items() if n in font}
    if not marks:
        return ""
    missing = [n for n in marks if _bbox(font, n) is None]
    if missing:
        print("  greek_anchors: no anchors emitted, empty glyphs: %s"
              % " ".join(sorted(missing)))
        return ""
    ink = {n: _bbox(font, n) for n in marks}

    # Parsed once and passed down, rather than by each consumer separately. It
    # is a regex over another file's formatting, so it can stop matching without
    # anything else changing -- and the failure is silent, every capital anchor
    # simply absent from the output. Say so rather than emit a quietly smaller
    # feature file.
    hand = _hand_set_anchors(fea)
    if fea and not (hand["above"] or hand["below"]):
        print("  greek_anchors: no hand-set capital anchors matched in "
              "mark_greek.fea, so capitals will be left unanchored -- check "
              "_ANCHOR_RE still matches how that file writes 'pos base'")

    cls = {n: "@MCG_%s" % n.replace(".", "_") for n in marks}
    L = ["", "# " + "-" * 70,
         "# Greek mark anchors, derived from this face by tools/greek_anchors.py.",
         "# Rebuild rather than edit; the clearances live in that file.",
         "# " + "-" * 70, ""]

    # The bases a mark can be anchored to, which is what decides where it takes
    # its Greek drawing rather than its Latin one. Assembled from the three
    # places anchors come from -- the barred vowels above, the hand-set capitals
    # in mark_greek.fea, and the composed capitals this module derives -- plus
    # lowercase upsilon, whose anchor is the .sfd's own and is the reason it is
    # the one Greek letter this file never had to place.
    anchored = (set(BARRED) | set(hand["above"]) | {"upsilon"}
                | {n for n, _ in _composed_names(font)})
    anchored = {n for n in sorted(anchored) if n in font}

    # The adscript iota. Its own mark class, because it is the one mark here
    # that goes beside the letter rather than over or under it, and because the
    # capitals are the only bases that may ever receive it.
    ad_class, ad_anchors, ad_room = _adscript(font, "@GRK_ADSCRIPT")

    # Emitted first, ahead of the mark feature rather than beside the
    # substitutions it mostly serves: the room a capital makes for its adscript
    # iota is GPOS, and it matches the marks between the two with a class this
    # block declares. A class cannot be used before it is defined.
    cluster_prelude, cluster_body = greek_cluster.generate(
        font, anchored, [n for n, _ in ad_room])
    L += cluster_prelude

    # Worked out before the anchors because the variants join their original's
    # mark class. build.py has already drawn them -- it needs the same list
    # earlier still, to write the context classes ahead of mark_greek.fea.
    pair_rules = _pair_shifts(font, marks, ink, fea)
    shifts = {}
    for _, mark, dx, _ in pair_rules:
        shifts.setdefault(mark, {}).setdefault(dx, variant_name(mark, dx))

    # One class per mark, anchored at its ink centre and ink bottom, so a base
    # anchor below reads as "put the bottom centre of the mark here". One class
    # per mark rather than one shared class is what lets each base/mark pair
    # keep its own clearance.
    #
    # A shifted variant joins its original's class and takes the original's
    # anchor, not its own ink centre: the drawing has already moved, so reading
    # the anchor off it a second time would move it twice. Sharing the class is
    # also what keeps every base rule below written once instead of once per
    # variant.
    for n in sorted(marks):
        b = ink[n]
        names = [n] + [shifts[n][d] for d in sorted(shifts.get(n, {}))]
        target = names[0] if len(names) == 1 else "[%s]" % " ".join(names)
        L.append("markClass %-16s <anchor %5d %5d> %s;"
                 % (target, round(_cx(b)), round(b[1]), cls[n]))

    if ad_class:
        L.append(ad_class)

    def base_rule(base, mark, x, bottom):
        return ("    pos base %-10s <anchor %5d %5d> mark %s;"
                % (base, round(x), round(bottom), cls[mark]))

    L_mark = len(L)
    L += ["", "feature mark {", "  lookup grkgen_above {"]
    for base, letter in BARRED.items():
        if base not in font or letter not in font:
            continue
        bar = _above(font, base, _bbox(font, letter)[3] + 5)
        if not bar:
            continue
        for n, role in sorted(marks.items()):
            L.append(base_rule(base, n, _cx(bar), bar[3] + GAP_OVER_BAR[role]))
    L.append("  } grkgen_above;")

    # The one above-mark that does not hang off a capital's left shoulder.
    caps_dial = _capital_dialytika(font, hand, marks, cls)
    if caps_dial:
        L += ["", "  lookup grkgen_capdial {"] + caps_dial + ["  } grkgen_capdial;"]

    # Capitals that normalisation composed before the second mark arrived.
    composed = _composed_capitals(font, hand, _hand_set_marks(fea), marks, ink, cls)
    if composed:
        L += ["", "  lookup grkgen_composed {"] + composed + ["  } grkgen_composed;"]

    # The room a capital makes for the marks on its left.
    room, tables, chosen, built_in = _capital_room(
        font, _left_hung(font, fea, marks), pair_rules, marks, ink)
    if room:
        L += ["", "  lookup grkgen_caps_room {"] + room + ["  } grkgen_caps_room;"]
    # The adscript iota, and the room the capital has to make for it.
    #
    # The room is a contextual adjustment on the BASE, which is the construct
    # grkgen_caps_room already relies on and the one luaotfload honours; the same
    # thing said on a mark is silently dropped. See _pair_shifts.
    #
    # Written per depth because the marks between the letter and the iota vary,
    # and longest first: within a lookup the first matching rule wins, and a
    # rule with fewer marks in it would otherwise claim a longer cluster and
    # widen the advance by the same amount twice over.
    if ad_anchors:
        L += ["", "  lookup grkgen_adscript_base {"] + ad_anchors + ["  } grkgen_adscript_base;"]
        # Every drawing a mark can be wearing by the time GPOS runs, which is
        # not the plain list the substitutions were written against: the Greek
        # shapes and the shifted copies have both been swapped in by then, and a
        # class naming only the originals stops matching exactly where the
        # cluster is deepest. The same trap @GRK_SH_* exists to avoid; see
        # shift_classes.
        seen = set(marks) | {"uni0306", "breve.cap"}
        for by_dx in shifts.values():
            seen |= set(by_dx.values())
        L.append("@GRK_ADMARK = [%s];"
                 % " ".join(sorted(n for n in seen if n in font)))
        rules = []
        for depth in reversed(range(greek_cluster.MAX_TWEEN + 1)):
            ahead = " ".join(["@GRK_ADMARK"] * depth + [ADSCRIPT])
            for name, delta in ad_room:
                rules.append("    pos %s' <0 0 %d 0> %s;" % (name, delta, ahead))
        L += ["", "  lookup grkgen_adscript_room {"] + rules \
             + ["  } grkgen_adscript_room;"]

    # The rules that centre a breathing-and-accent cluster are no longer GPOS;
    # they are emitted as substitutions further down. See _pair_shifts.
    if chosen:
        L += ["", "  lookup grkgen_caps_pairs {"] + chosen + ["  } grkgen_caps_pairs;"]
    L.append("} mark;")

    # The tables those rules choose between, which have to be declared first, and
    # the kerning for the capitals with a mark built in. That one is kerning in
    # every sense, so it goes where turning kerning off will find it.
    declared = []
    for name, rules in tables:
        declared += ["", "lookup %s {" % name] + rules + ["} %s;" % name]
    L[L_mark:L_mark] = declared
    if built_in:
        L += ["", "feature kern {", "  lookup grkgen_built_in_room {",
              "    lookupflag IgnoreMarks;"] + built_in \
             + ["  } grkgen_built_in_room;", "} kern;"]

    # --- mark to mark ------------------------------------------------------
    L += ["", "feature mkmk {", "  lookup grkgen_mkmk {"]

    def mark_rule(base, mark, x, y):
        """The mark-to-mark rule for `base`, plus one per shifted variant of it.

        A variant is the same drawing moved dx sideways, and it keeps its
        original's mark-to-base anchor, so its own origin lands where the
        original's would and everything measured in its glyph space has moved
        with the ink. The anchor an accent attaches to is measured in exactly
        that space, so it moves by the same dx -- otherwise the breathing slides
        out from under the accent instead of carrying it along.
        """
        rules = [("    pos mark %-10s <anchor %5d %5d> mark %s;"
                  % (base, round(x), round(y), cls[mark]))]
        for d in sorted(shifts.get(base, {})):
            rules.append("    pos mark %-10s <anchor %5d %5d> mark %s;"
                         % (shifts[base][d], round(x) + d, round(y), cls[mark]))
        return rules

    for br in BREATHINGS:
        if br not in marks:
            continue
        b = ink[br]
        for acc in ACCENTS:
            if acc not in marks:
                continue
            a = ink[acc]
            step = (b[2] - b[0]) / 2 + GAP_IN_CLUSTER[MARKS[acc]] + (a[2] - a[0]) / 2
            # centres level: the two shapes differ in height, and aligning an
            # edge instead shows the whole difference at one end.
            mid = (b[1] + b[3]) / 2
            L.extend(mark_rule(br, acc, _cx(b) + step, mid - (a[3] - a[1]) / 2))
        over = _over_breathing(font, br)
        lean, gap = over if over else (0, GAP_OVER_BREATHING)
        for per in PERISPOMENI:
            if per in marks:
                L.extend(mark_rule(br, per, _cx(b) + lean, b[3] + gap))

    # An accent over a macron: centred on the bar.
    if "uni0304" in marks:
        m = ink["uni0304"]
        for acc in ACCENTS:
            if acc in marks:
                L.extend(mark_rule("uni0304", acc, _cx(m),
                                   m[3] + GAP_OVER_BAR[MARKS[acc]]))

    # An accent over a dialytika, read off the face's own precomposed stacks:
    # the accent leans aside and drops into the gap between the dots rather than
    # clearing them, which is what keeps the stack compact.
    if "uni0308" in marks:
        d = ink["uni0308"]
        for role, (lean, rise) in sorted(_dialytika_offsets(font).items()):
            for n in [n for n in marks if MARKS[n] == role]:
                L.extend(mark_rule("uni0308", n, _cx(d) + lean, d[3] + rise))
    L += ["  } grkgen_mkmk;", "} mkmk;"]

    # Substitutions. These are GSUB and run before any of the positioning
    # above, whatever order they appear in the file; the order that does matter
    # is among themselves, and it is set by where each block is written below.
    #
    # One lookup per distinct shift rather than one per mark: several marks move
    # by the same amount in different contexts, and a single-substitution lookup
    # can carry all of them because each names its own destination.
    for dx in sorted({d for _, _, d, _ in pair_rules}):
        body = ["    sub %-16s by %s;" % (m, shifts[m][dx])
                for m in sorted(shifts) if dx in shifts[m]]
        name = "grkgen_shift_%s" % _side(dx)
        L += ["", "lookup %s {" % name] + body + ["} %s;" % name]

    def pair_sub(back, mark, dx, ahead):
        ctx = " ".join(list(back) + ["%s'" % mark, "lookup grkgen_shift_%s" % _side(dx)]
                       + list(ahead))
        return "    sub %s;" % ctx

    pairs = [pair_sub(*r) for r in pair_rules]

    if cluster_body or pairs:
        L += ["", "feature ccmp {"] + cluster_body
        # Last, and after the drawing swaps in the cluster block on purpose.
        # Which variant a mark takes depends on the width of the accent beside
        # it, and the two drawings of an accent are different widths, so a rule
        # that matched before the swap would pick the shift measured for the
        # other one.
        if pairs:
            L += ["  lookup grkgen_pair {"] + pairs + ["  } grkgen_pair;"]
        L.append("} ccmp;")
    return "\n".join(L) + "\n"
