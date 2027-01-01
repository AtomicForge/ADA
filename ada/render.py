"""Safe Markdown subset for model answers.

parse() turns text into (text, tag) pieces. A tag only means "draw this piece in a style"
(bold, italic, code, code block, h1-h3); the text itself is never changed except for the
removed markers. Links, images and HTML are not interpreted: they stay plain text.
"""
import re

MAX_PARSE_LINE = 4096
_INLINE = re.compile(
    r"\*\*(?!\s)(?P<bold>.+?)(?<!\s)\*\*"                     # **bold**
    r"|`(?P<code>[^`\n]+)`"                                   # `code`
    r"|(?<![\w*])\*(?!\s)(?P<italic>[^*\n]*?[^*\s])\*(?![\w*])"  # *italic*
)
_HEADING = re.compile(r"(#{1,6})[ \t]+([^ \t].*)")
_BULLET = re.compile(r"^([ \t]*)[-*+][ \t]+(.*)$")


def _inline(line, partial=False):
    pieces, pos = [], 0
    for m in _INLINE.finditer(line):
        if m.start() > pos:
            pieces.append((line[pos:m.start()], None))
        pieces.append((m.group(m.lastgroup), m.lastgroup))
        pos = m.end()
    tail = line[pos:]
    if partial and tail:
        prefix = line[:pos]
        # An unmatched code opener owns the rest of the current line. Keep its
        # delimiter hidden while showing the growing content as code.
        ticks = [i for i, char in enumerate(tail) if char == "`"]
        if len(ticks) % 2:
            opener = ticks[0]
            if opener:
                pieces.append((tail[:opener], None))
            content = tail[opener + 1:]
            if content:
                pieces.append((content, "code"))
            return pieces

        # An unmatched ** opener formats its content. A final single * is
        # withheld because it may become the first half of a closing **.
        opener = tail.rfind("**")
        if opener >= 0:
            before = tail[opener - 1] if opener else (prefix[-1] if prefix else "")
            content = tail[opener + 2:]
            if before != "*" and (not content or not content[0].isspace()):
                if opener:
                    pieces.append((tail[:opener], None))
                if content.endswith("*"):
                    content = content[:-1]
                if content:
                    pieces.append((content, "bold"))
                return pieces

        # Single-star openers share the same word/list/math boundaries as the
        # closed inline parser. Do not mistake the multiplication operator in
        # "2 * 3" for an opener.
        star = tail.find("*")
        if star >= 0 and "**" not in tail:
            before = tail[star - 1] if star else (prefix[-1] if prefix else "")
            content = tail[star + 1:]
            if ((not before or before not in "*_") and not before.isalnum()
                    and (not content or not content[0].isspace())
                    and not (before.isdigit() and content[:1].isdigit())):
                if star:
                    pieces.append((tail[:star], None))
                if content:
                    pieces.append((content, "italic"))
                return pieces

        # A lone trailing star is still an incomplete marker, even when it
        # cannot be the beginning of a valid italic span (for example "word*").
        if tail.endswith("*") and not tail.endswith("**"):
            tail = tail[:-1]
    if tail:
        pieces.append((tail, None))
    return pieces

def _heading(line):
    # The old `$` expression accepted a final newline; preserve that for callers
    # that pass a whole line rather than a line from split("\n").
    candidate = line[:-1] if line.endswith("\n") else line
    m = _HEADING.fullmatch(candidate)
    if not m:
        return None
    title = m[2].rstrip(" \t").rstrip("#").rstrip(" \t")
    return min(len(m[1]), 3), title or "#"


def parse_line(line, in_code=False, partial=False):
    """Format one line; return (pieces, next_in_code). Used to update only a live line."""
    if line.strip().startswith("```"):
        if partial:
            return [], in_code
        return [], not in_code
    if in_code:
        return [(line, "codeblock")] if line else [], in_code
    if len(line) > MAX_PARSE_LINE:
        return [(line, None)] if line else [], in_code
    if heading := _heading(line):
        return [(heading[1], "h%d" % heading[0])], in_code
    if m := _BULLET.match(line):
        return [(m.group(1) + "• ", None), *_inline(m.group(2), partial)], in_code
    return _inline(line, partial), in_code


def parse(text):
    """Return [(text, tag or None), ...]. Joining the texts gives the answer without markers."""
    if not text:
        return []
    out, in_code = [], False
    lines = text.split("\n")
    for i, line in enumerate(lines):
        fence = line.strip().startswith("```")
        out.extend(parse_line(line, in_code)[0])
        if fence:
            in_code = not in_code
        elif i < len(lines) - 1:
            out.append(("\n", None))
    return out
