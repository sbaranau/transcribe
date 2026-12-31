"""Release check: the app's own dialogs open over the main window (live_gui.place_over)."""
import sys
import tkinter as tk

import live_gui
import theme

root = tk.Tk()
live_gui.FONT = "TkDefaultFont"
theme.apply(root, live_gui.FONT)
failed = []


def check(name: str, ask) -> None:
    def look() -> None:
        window = next(w for w in root.winfo_children() if isinstance(w, tk.Toplevel))
        window.update()
        dx = window.winfo_rootx() + window.winfo_width() / 2 - root.winfo_rootx() - root.winfo_width() / 2
        dy = window.winfo_rooty() - root.winfo_rooty()
        inside = abs(dx) <= 20 and -40 <= dy <= root.winfo_height()
        print(f"{name}: {window.winfo_width()}x{window.winfo_height()} off centre by {dx:.0f}, {dy} below the top: "
              f"{'ok' if inside else 'WRONG'}", flush=True)
        if not inside:
            failed.append(name)
        window.event_generate("<Escape>")
        root.after(300, lambda: window.winfo_exists() and window.destroy())

    root.after(400, look)
    ask()


for position in ("+60+60", "+230+140"):
    root.geometry("730x420" + position)
    root.update()
    check("remove " + position, lambda: live_gui.ask_recent_removal(root, "Meeting.mp4"))
    check("yes/no " + position, lambda: live_gui.ask_yes_no(root, "Title", "Delete these files?"))
root.iconify()
root.update()
check("yes/no, minimized", lambda: live_gui.ask_yes_no(root, "Title", "Delete these files?"))
root.destroy()
sys.exit(1 if failed else 0)
