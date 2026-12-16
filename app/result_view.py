"""Render saved meeting results in the application's Tk text viewer."""
import os
import re
import tkinter as tk
from html.parser import HTMLParser

import screenshots
import summary_html


def insert_result(text, content: str, path: str, kind: str, *, open_image=None) -> None:
    if kind == "win.summary_file":
        markup = summary_html.to_html(content) if path.lower().endswith(".md") else content
        ResultHTML(text, fragment=path.lower().endswith(".md")).feed(markup)
    elif kind == "win.text_with_shots":
        insert_screenshots(text, content, os.path.dirname(path), open_image)
    else:
        text.insert("end", content)


def bind_timestamps(text, play, colour: str) -> bool:
    position = "1.0"
    count = tk.IntVar(master=text)
    pattern = r"\[[0-9]{2,}:[0-9]{2}:[0-9]{2}\]"
    found = False
    while hit := text.search(pattern, position, stopindex="end", regexp=True, count=count):
        position = text.index(f"{hit} + {count.get()} chars")
        hours, minutes, seconds = map(int, text.get(hit, position)[1:-1].split(":"))
        offset = hours * 3600 + minutes * 60 + seconds
        tag = f"play_at_{offset}"
        text.tag_configure(tag, foreground=colour, underline=True)
        text.tag_add(tag, hit, position)
        text.tag_bind(tag, "<Enter>", lambda _event: text.configure(cursor="hand2"))
        text.tag_bind(tag, "<Leave>", lambda _event: text.configure(cursor=""))
        text.tag_bind(tag, "<Button-1>", lambda _event, time=offset: play(time))
        found = True
    return found


def insert_screenshots(text, content: str, folder: str, open_image) -> None:
    text.screenshot_images = []
    for block in content.strip().split("\n\n"):
        picture = re.fullmatch(r"!\[([^\]]*)\]\(screenshots/([^/\\]+)\)", block)
        if picture:
            caption, name = picture.groups()
            text.insert("end", f"📷 {caption}\n", "result_emphasis")
            if screenshots.NAME.fullmatch(name):
                try:
                    path = os.path.join(folder, screenshots.FOLDER, name)
                    image = tk.PhotoImage(master=text, file=path)
                    scale = max((image.width() + 599) // 600, (image.height() + 419) // 420)
                    if scale > 1:
                        image = image.subsample(scale)
                    text.screenshot_images.append(image)
                    index = text.index("end-1c")
                    text.image_create(index, image=image)
                    if open_image is not None:
                        tag = f"open_screenshot_{len(text.screenshot_images)}"
                        text.tag_add(tag, index, f"{index} + 1 indices")
                        text.tag_bind(tag, "<Enter>", lambda _event: text.configure(cursor="hand2"))
                        text.tag_bind(tag, "<Leave>", lambda _event: text.configure(cursor=""))
                        text.tag_bind(tag, "<Button-1>", lambda _event, file=path: open_image(file))
                    text.insert("end", "\n")
                except tk.TclError:
                    pass  # The timestamp still identifies a missing screenshot.
        else:
            heading = re.match(r"^\*\*(\[\d\d:\d\d:\d\d\][^\n]*?)\*\*\s*(.*)$", block, re.S)
            if heading:
                speaker, block = heading.groups()
                text.insert("end", speaker + " ", "result_emphasis")
            elif block.startswith("_") and block.endswith("_"):
                block = block[1:-1]
            ResultHTML(text, fragment=True).feed(screenshots.inline_html(block))
            text.insert("end", "\n\n")


class ResultHTML(HTMLParser):
    HEADINGS = ("h1", "h2", "h3", "h4", "h5", "h6")

    def __init__(self, text, *, fragment: bool):
        super().__init__()
        self.text = text
        self.in_body = fragment
        self.tags = []
        self.lists = []
        self.cells = 0

    def handle_starttag(self, tag, attrs):
        if tag == "body":
            self.in_body = True
        if not self.in_body:
            return
        if tag in self.HEADINGS or tag in ("strong", "em", "th", "script", "style"):
            self.tags.append(tag)
        if tag in ("ul", "ol"):
            self.lists.append(0 if tag == "ol" else None)
        if tag == "li":
            if self.lists and self.lists[-1] is not None:
                self.lists[-1] += 1
                bullet = f"{self.lists[-1]}."
            else:
                bullet = "•"
            self.text.insert("end", "  " * max(0, len(self.lists) - 1) + bullet + " ")
        if tag == "tr":
            self.cells = 0
        if tag in ("td", "th"):
            if self.cells:
                self.text.insert("end", "   |   ")
            self.cells += 1
        if tag == "br":
            self.text.insert("end", "\n")

    def handle_endtag(self, tag):
        if tag in self.tags:
            self.tags.remove(tag)
        if tag == "body":
            self.in_body = False
        if not self.in_body:
            return
        if tag in ("ul", "ol") and self.lists:
            self.lists.pop()
        if tag in ("li", "tr", "div"):
            self.text.insert("end", "\n")
        if tag in self.HEADINGS or tag in ("p", "table"):
            self.text.insert("end", "\n\n")

    def handle_data(self, data):
        if not self.in_body or "script" in self.tags or "style" in self.tags:
            return
        if "\n" in data and not data.strip():
            return  # Newlines separating HTML elements are not part of the text.
        styles = []
        if any(tag in self.HEADINGS for tag in self.tags):
            styles.append("result_heading")
        if "strong" in self.tags or "th" in self.tags:
            styles.append("result_emphasis")
        if "em" in self.tags:
            styles.append("result_italic")
        self.text.insert("end", data, tuple(styles))
