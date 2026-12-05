"""The AI summary as one HTML page, which every computer opens in its browser (a Markdown file
needs a program many people do not have).

The AI writes the summary in Markdown (summary_prompt.md); to_html() turns the parts it uses into
HTML: headings, bullet and numbered lists (also nested), tables, paragraphs, **bold**, *italic*,
`code` and links. No package is needed. Everything else is shown as plain text, escaped.
"""
import html
import os
import re

STYLE = """
:root { --text: #1d1d1f; --muted: #6b6b6b; --back: #ffffff; --line: #e3e3e3; --head: #f5f6f8; }
@media (prefers-color-scheme: dark) {
  :root { --text: #e8e8e8; --muted: #9a9a9a; --back: #18191b; --line: #33353a; --head: #222428; }
}
body { margin: 0; background: var(--back); color: var(--text);
       font: 17px/1.55 "Segoe UI", system-ui, -apple-system, sans-serif; }
main { max-width: 920px; margin: 0 auto; padding: 32px 20px 64px; }
h1 { font-size: 26px; margin: 0 0 18px; }
h2 { font-size: 21px; margin: 30px 0 10px; padding-bottom: 4px; border-bottom: 1px solid var(--line); }
h3, h4 { font-size: 18px; margin: 22px 0 8px; }
p { margin: 0 0 12px; }
ul, ol { margin: 0 0 12px; padding-left: 26px; }
li { margin: 3px 0; }
table { border-collapse: collapse; width: 100%; margin: 6px 0 16px; font-size: 15px; }
th, td { border: 1px solid var(--line); padding: 6px 9px; text-align: left; vertical-align: top; }
th { background: var(--head); }
code { font-size: 14px; }
a { color: inherit; }
.note { color: var(--muted); font-size: 14px; margin-bottom: 22px; }
"""

LIST_ITEM = re.compile(r"^(\s*)([-*+]|\d+[.)])\s+(.*)$")
HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
TABLE_RULE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")


def inline(text: str) -> str:
    """Escapes the text and turns **bold**, *italic*, _italic_, `code` and [links](url) into HTML."""
    codes = []

    def keep_code(match):
        codes.append(html.escape(match.group(1)))
        return f"\x00{len(codes) - 1}\x00"

    text = re.sub(r"`([^`]+)`", keep_code, text)
    text = html.escape(text, quote=False)
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"__(.+?)__", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<em>\1</em>", text)
    text = re.sub(r"(?<!\w)_(?!\s)(.+?)(?<!\s)_(?!\w)", r"<em>\1</em>", text)
    text = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)",
                  lambda m: f'<a href="{html.escape(m.group(2))}">{m.group(1)}</a>', text)
    return re.sub(r"\x00(\d+)\x00", lambda m: f"<code>{codes[int(m.group(1))]}</code>", text)


def cells(row: str) -> list[str]:
    row = row.strip()
    if row.startswith("|"):
        row = row[1:]
    if row.endswith("|"):
        row = row[:-1]
    return [cell.strip() for cell in row.split("|")]


def to_html(markdown: str) -> str:
    """The body of the page (no <html> around it)."""
    markdown = re.sub(r"<!--.*?-->", "", markdown, flags=re.S)
    lines = markdown.splitlines()
    out = []
    paragraph = []
    lists = []  # open lists: (indent, "ul" or "ol")

    def close_paragraph():
        if paragraph:
            out.append("<p>" + inline(" ".join(paragraph)) + "</p>")
            paragraph.clear()

    def close_lists(to_indent=-1):
        while lists and lists[-1][0] > to_indent:
            out.append(f"</li></{lists.pop()[1]}>")

    number = 0
    while number < len(lines):
        line = lines[number]
        stripped = line.strip()
        if not stripped:
            close_paragraph()
            number += 1
            continue
        heading = HEADING.match(stripped)
        if heading:
            close_paragraph()
            close_lists()
            level = len(heading.group(1))
            out.append(f"<h{level}>{inline(heading.group(2))}</h{level}>")
            number += 1
            continue
        if stripped.startswith("|") and number + 1 < len(lines) and TABLE_RULE.match(lines[number + 1]):
            close_paragraph()
            close_lists()
            head = cells(stripped)
            rows = []
            number += 2
            while number < len(lines) and lines[number].strip().startswith("|"):
                rows.append(cells(lines[number]))
                number += 1
            out.append("<table><thead><tr>" + "".join(f"<th>{inline(c)}</th>" for c in head)
                       + "</tr></thead><tbody>")
            for row in rows:
                out.append("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in row) + "</tr>")
            out.append("</tbody></table>")
            continue
        item = LIST_ITEM.match(line)
        if item:
            close_paragraph()
            indent = len(item.group(1).replace("\t", "    "))
            kind = "ol" if item.group(2)[0].isdigit() else "ul"
            if lists and indent > lists[-1][0]:
                out.append(f"<{kind}><li>")
                lists.append((indent, kind))
            else:
                close_lists(indent)
                if lists and lists[-1][0] == indent and lists[-1][1] == kind:
                    out.append("</li><li>")
                else:
                    if lists and lists[-1][0] == indent:  # another kind of list at this depth
                        out.append(f"</li></{lists.pop()[1]}>")
                    out.append(f"<{kind}><li>")
                    lists.append((indent, kind))
            out.append(inline(item.group(3)))
            number += 1
            continue
        if lists and line[:1].isspace():  # the continuation of a list item
            out.append(" " + inline(stripped))
            number += 1
            continue
        close_lists()
        paragraph.append(stripped)
        number += 1
    close_paragraph()
    close_lists()
    return "\n".join(out)


def page(markdown: str, title: str, note: str = "", *, language: str | None = None) -> str:
    """A whole HTML page; note is a small grey line under the title (who made the summary)."""
    language = language or ("ru" if re.search(r"[а-яё]", markdown, re.I) else "en")
    body = to_html(markdown)
    note_html = f'<div class="note">{html.escape(note)}</div>\n' if note else ""
    # The summary's own "# title" comes first; the note goes right after it.
    if body.startswith("<h1>") and note_html:
        end = body.index("</h1>") + len("</h1>")
        body = body[:end] + "\n" + note_html + body[end:]
    else:
        body = note_html + body
    return (f'<!doctype html>\n<html lang="{html.escape(language, quote=True)}">\n<head>\n<meta charset="utf-8">\n'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">\n'
            f"<title>{html.escape(title)}</title>\n<style>{STYLE}</style>\n</head>\n<body><main>\n"
            f"{body}\n</main></body>\n</html>\n")


def write(markdown: str, path: str, title: str, note: str = "", *, language: str | None = None) -> str:
    """Writes the page to path (complete or not at all) and returns path."""
    with open(path + ".partial", "w", encoding="utf-8") as out:
        out.write(page(markdown, title, note, language=language))
    os.replace(path + ".partial", path)
    return path
