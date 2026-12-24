"""Map.json text in the Map Editor's own layout, so a later editor save of the generated pack differs only where the
data does. Layout only: this module writes no files.
"""
import json

EDITOR_VECTOR_KEYS = {"position", "rotation", "scale", "positionA", "positionB", "rotationA", "rotationB", "offset"}
EDITOR_INLINE_MAX = 4   # the longest all-number array the editor writes on one line


def _editor_number(v):
    """A JSON scalar as the editor writes it: a float as Python's shortest repr, but in the game's single-float style
    from 1E+07 up and below 1E-04 (a capital E and two exponent digits); anything else as json.dumps does."""
    if isinstance(v, float) and v == v and v not in (float("inf"), float("-inf")):
        r = repr(v)
        if abs(v) >= 1e7 or "e" in r:
            import decimal
            m, e = format(decimal.Decimal(r).normalize(), "E").split("E")
            return "%sE%s%02d" % (m, "-" if int(e) < 0 else "+", abs(int(e)))
        return r
    return json.dumps(v, ensure_ascii=False)


def _editor_vector(a):
    return isinstance(a, list) and 0 < len(a) <= EDITOR_INLINE_MAX and \
        all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in a)


def editor_layout(obj):
    """Map.json's text in the Map Editor's own layout, so a scripted save and an editor save differ only where the
    data does: two-space indent; a vector key's (EDITOR_VECTOR_KEYS) short
    all-number array inline after '"key":' with no space; a "points" array of such arrays inline after '"points": '
    with its closing bracket on a line of its own; under "params" everything one item a line; every other array and
    object one item a line; no newline at the end. LF newlines: dumps turns them into CRLF."""
    out = []

    def lay(v, ind, raw):
        pad = "  " * ind
        if isinstance(v, dict):
            if not v:
                out.append("{}")
                return
            out.append("{\n")
            items = list(v.items())
            for i, (k, x) in enumerate(items):
                out.append(pad + "  " + json.dumps(k, ensure_ascii=False))
                if not raw and k in EDITOR_VECTOR_KEYS and _editor_vector(x):
                    out.append(":[" + ",".join(_editor_number(y) for y in x) + "]")
                elif not raw and k == "points" and isinstance(x, list) and x and all(_editor_vector(y) for y in x):
                    out.append(": [" + ",".join("[" + ",".join(_editor_number(z) for z in y) + "]" for y in x)
                               + "\n" + pad + "  ]")
                else:
                    out.append(": ")
                    lay(x, ind + 1, raw or k == "params")
                out.append(",\n" if i < len(items) - 1 else "\n")
            out.append(pad + "}")
        elif isinstance(v, list):
            if not v:
                out.append("[]")
                return
            out.append("[\n")
            for i, x in enumerate(v):
                out.append(pad + "  ")
                lay(x, ind + 1, raw)
                out.append(",\n" if i < len(v) - 1 else "\n")
            out.append(pad + "]")
        else:
            out.append(_editor_number(v))
    lay(obj, 0, False)
    return "".join(out)



def dumps(obj):
    """Map.json's whole text, CRLF line endings as the editor writes them, no newline at the end."""
    return editor_layout(obj).replace("\n", "\r\n")
