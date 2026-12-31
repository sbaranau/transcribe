"""The application window, in the interface language (ui_text.py).

0. Home: two equal ways in, "Meeting now" and "Existing recording", and the last results.
   "Existing recording" (also the Transcribe a recording shortcut) goes straight to step 3 for
   the chosen files. Changing the interface language rebuilds the window, keeping the model.
1. Before (Meeting now, with Back): meeting language, translation, microphone and output
   devices, folder; the model loads in the background from the start.
2. During: recording light and timer, sound levels of the microphone and the computer, the text
   with timestamps (auto-scrolling unless you scrolled up), the unfinished phrase as a grey draft;
   with a translation chosen, the translation in a second column (translator.LiveTranslator);
   Stop, screenshot (screenshots.py; a mark in the text after the paragraph it belongs to), open
   folder, copy text, text size.
3. After: the full processing as check boxes (transcribe again, speakers, check, summary, which
   AI, delete the sound), its progress, and buttons to open the results. The processing runs as
   a child process, so it can be stopped; its settings are locked meanwhile.

All work runs in background threads; they talk to the window only through a queue that the
window reads every 100 ms.
"""
import ctypes
import gc
import glob
import json
import os
import queue
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import webbrowser
from tkinter import filedialog, font as tkfont, messagebox, ttk

import ai_engines
import ai_install
import live
import mentions
import paths
import playback
import result_view
import screen_video
import screenshots
import theme
import transcribe as tool
import translator
import ui_text
import updates
from theme import C
from ui_text import t

# Stored in ui.local.ini for "do not record the microphone", whatever the interface language.
NO_MICROPHONE = "<none>"
DEFAULT_MICROPHONE = "<default>"  # the system's microphone at the start: a headset once it is put on
OLD_NO_MICROPHONE = "Не записывать микрофон"  # what versions before 2026-11-13 stored
# The language and microphone chosen last time are offered again (local, not in git).
UI_SETTINGS = paths.config("ui.local.ini")
PARAGRAPH_PAUSE = 2.0
PARAGRAPH_LONGEST = 30.0
GREY, RED, GREEN = "#6b6b6b", "#c62828", "#2e7d32"
TOOL_DIR = os.path.dirname(os.path.abspath(__file__))
ICONS = os.path.join(TOOL_DIR, "icons")
# Segoe UI on Windows; macOS chooses an installed system font in run().
FONT = "Segoe UI"
# Label colours for the voices of the other side (blue is kept for you).
VOICE_COLOURS = ["#2e7d32", "#c2185b", "#ef6c00", "#6a1b9a", "#00838f", "#8d6e63"]
# Offered in the file dialog of "Transcribe a recording" (anything ffmpeg reads also works).
FILE_EXTENSIONS = (".mp4", ".mkv", ".mov", ".avi", ".webm", ".wmv", ".mp3", ".wav", ".m4a",
                   ".aac", ".flac", ".ogg", ".opus", ".wma", ".txt")


class App:
    def __init__(self, root: tk.Tk, args, loaded=None):
        """loaded: (model, hotwords, engine) kept from the window this one replaces."""
        self.root, self.args = root, args
        # False closes the application; True starts a fresh recording screen and reloads the
        # model; (model, hotwords, engine) rebuilds the window while keeping an already loaded model.
        self.restart = False
        self.processing = None  # the child process of the full processing while it runs
        self.result_playback = playback.Playback()
        self.live_translator = None
        self.translation_prepare_id = 0
        self.translation_loading = False
        self.translation_loading_pair = None
        self.translation_text = None
        self.following = {}  # text widget -> whether new text keeps its end in view (follow_text)
        self.default_microphone = None  # the system's microphone when the list was read
        self.microphone_picked = False  # a microphone was chosen here, not the system's
        self.translation_column = None
        self.pending_shots = []  # (seconds, path) whose mark waits for the end of its paragraph
        self.shot_count = 0
        self.shot_savers = []
        self.videos = []  # screen_video.ScreenRecorder for each piece of screen video, in order
        self.cancelled = False
        self.events = queue.Queue()
        self.model = self.hotwords = self.session = None
        self.probe = None  # sound levels on the setup screen (live.LevelProbe)
        self.folded = []  # options hidden while the processing runs and while its results show
        self.levels = (0.0, 0.0)
        self.paragraph_start = self.last_end = self.last_label = None
        self.drafts = {}  # label -> unfinished phrase
        self.found_ai = {}
        self.ai_setup = None  # the window that connects an AI (AiSetupDialog), while open
        # Recordings made elsewhere, chosen to be transcribed (None: the live recording flow).
        self.files = None
        self.history_item = None
        self.history_source_valid = True
        self.model_loading = False
        self.model_engine = None  # what the model was loaded for (live.engine_for)
        self.model_error = False
        self.model_stage = ("loading", 0, 0)
        self.pending_update = None
        self.text_size = 11
        self.base_folder = os.path.join(live.documents_folder(), "Transcripts")
        if args.out_dir:
            self.base_folder = args.out_dir

        root.title(t("win.title"))
        set_icon(root)
        root.geometry(f"730x{min(560, root.winfo_screenheight() - 90)}")
        root.minsize(640, 400)
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        # Windows asks the window to end (an installer updating the app, logging off): Tk turns
        # WM_QUERYENDSESSION into this protocol. Ended without questions; a recording is saved.
        root.protocol("WM_SAVE_YOURSELF", self.end_session)
        if sys.platform == "darwin":
            root.createcommand("::tk::mac::Quit", self.on_close)  # Cmd+Q and Quit in the Dock
        # Fonts and styles are set by theme.apply (in run) for every new window.

        self.build_header()
        self.screen = None  # "home", "live" (its settings), then the recording and results
        # Back to the home screen, in the page row; shown on the meeting settings only.
        self.back_bar = ttk.Button(self.page_row, text=t("win.back"), command=self.show_home)
        # During a meeting: how often you were mentioned; a click shows the next mention.
        self.mention_counter = tk.Label(self.page_row, font=(FONT, 10, "bold"), background=C.warn_bg,
                                        foreground=C.warn_text, padx=10, pady=3, cursor="hand2")
        self.mention_counter.bind("<Button-1>", lambda _event: self.jump_to_mention())
        self.mention = mentions.Matcher("")
        self.mention_list = []
        self.home_frame = self.build_home()
        if sys.platform in ("darwin", "win32"):
            self.enable_file_drop()
        self.setup_frame = self.build_setup()
        self.meters_frame = self.build_meters()
        self.text_frame = self.build_text()
        self.controls_frame = self.build_controls()
        self.after_frame = None

        # Which screen a rebuilt window of this process opens (new recording, language change).
        start_screen = getattr(args, "start_screen", "home")
        args.start_screen = "home"
        if loaded:
            # Set at once: the screen shown below would otherwise start loading a second copy.
            self.model, self.hotwords, self.model_engine = loaded
            self.events.put(("model", (self.model, self.hotwords, "")))
        elif args.files:
            # Started to transcribe recordings (shortcut, Send to): the processing loads its own
            # model, so none is loaded here. Only once: a later window of this process opens
            # the home screen.
            args.files, inputs, args.inputs = False, list(args.inputs), []
            self.show_home()
            root.after(150, lambda: self.open_files(inputs or self.ask_files()))
        if not args.files and self.screen is None:
            self.show_live_setup() if start_screen == "live" else self.show_home()
        if os.environ.get("TRANSCRIBE_CHECK_UPDATES") == "1":
            threading.Thread(target=self.check_update, args=(False,), daemon=True).start()
        root.after(100, self.poll)

    def check_update(self, manual: bool) -> None:
        version = updates.latest_release()
        self.events.put(("update", (version, manual)))

    def manual_update(self) -> None:
        self.more_menu.entryconfigure(0, state="disabled", label=t("win.update_checking"))
        threading.Thread(target=self.check_update, args=(True,), daemon=True).start()

    def show_help(self) -> None:
        webbrowser.open("https://github.com/sbaranau/transcribe/blob/main/%D0%98%D0%9D%D0%A1%D0%A2%D0%A0%D0%A3%D0%9A%D0%A6%D0%98%D0%AF.md")

    def show_about(self) -> None:
        messagebox.showinfo(t("win.about"), t(
            "win.about_text", version=updates.current_version(), folder=paths.DATA_DIR)
            + "\n\n" + theme.COPYRIGHT + "\nhttps://github.com/sbaranau/transcribe")

    def show_update_result(self, version: str | None, manual: bool) -> None:
        if manual:
            self.more_menu.entryconfigure(0, state="normal", label=t("win.update"))
        if version and updates.is_newer(version):
            if sys.platform == "darwin":
                self.update_macos(version)
            elif ask_yes_no(self.root, t("win.update_title"), t("win.update_text", version=version)):
                webbrowser.open(updates.RELEASES_URL)
        elif manual and version:
            messagebox.showinfo(t("win.update_title"), t(
                "win.update_current", version=updates.current_version()))
        elif manual:
            messagebox.showerror(t("win.update_title"), t("win.update_failed"))

    def update_macos(self, version: str) -> None:
        """macOS cannot replace an app that is open, so the new DMG is downloaded and this app
        quits; nothing is lost, since a recording defers this offer until it is stopped. A
        processing that still runs is finished first."""
        if not ask_yes_no(self.root, t("win.update_title"), t("win.update_text_macos", version=version)):
            return
        webbrowser.open(updates.macos_download_url(version))
        if self.processing and self.processing.poll() is None:
            messagebox.showinfo(t("win.update_title"), t("win.update_quit_later"))
            return
        self.on_close()

    # --- layout -----------------------------------------------------------------------------------

    def build_header(self) -> None:
        """A coloured app bar with the title, the interface language, the "⋯" menu and, while
        recording, the timer; the state of the work in its own line below it."""
        band = self.header_band = tk.Frame(self.root, background=C.header_bg, padx=8, pady=5)
        band.pack(fill="x")
        title_box = tk.Frame(band, background=C.header_bg)
        title_box.pack(side="left")
        self.header_title = tk.Label(title_box, text=t("win.title"), font=(FONT, 14, "bold"),
                                     background=C.header_bg, foreground=C.header_text)
        self.header_title.pack(anchor="w")
        self.header_subtitle = tk.Label(title_box, text=t("win.subtitle"), font=(FONT, 9),
                                        background=C.header_bg, foreground=C.header_muted)
        self.header_subtitle.pack(anchor="w", pady=(1, 0))
        # Top right, before the recording only: a change rebuilds the window around the loaded
        # model, so it is usable once the model is there.
        self.interface_box = tk.Frame(band, background=C.header_bg)
        self.interface_box.pack(side="right")
        self.interface = ttk.Combobox(self.interface_box, state="readonly", width=10,
                                      values=list(ui_text.LANGUAGES.values()))
        self.interface.current(list(ui_text.LANGUAGES).index(ui_text.language()))
        self.interface.bind("<<ComboboxSelected>>", self.change_interface)
        self.interface.pack(side="left")
        # Updates, help and about: rarely needed, so one menu instead of three buttons.
        more_icon = theme.glyph("more") or "⋯"
        self.more = tk.Label(band, text=more_icon, font=(theme.ICON_FONT or FONT, 16), width=2,
                             background=C.header_bg, foreground=C.header_text, cursor="hand2", takefocus=True)
        self.more_menu = tk.Menu(self.more, tearoff=False)
        self.more_menu.add_command(label=t("win.update"), command=self.manual_update)
        self.more_menu.add_command(label=t("win.help"), command=self.show_help)
        self.more_menu.add_command(label=t("win.about"), command=self.show_about)
        def open_menu(_event=None):
            self.more_menu.tk_popup(self.more.winfo_rootx(), self.more.winfo_rooty() + self.more.winfo_height())
        for sequence in ("<Button-1>", "<Return>", "<space>"):
            self.more.bind(sequence, open_menu)
        self.more.bind("<Enter>", lambda _event: self.more.configure(background=C.header_hover))
        self.more.bind("<Leave>", lambda _event: self.more.configure(background=C.header_bg))
        self.more.pack(side="right", padx=(8, 0), before=self.interface_box)
        self.timer = tk.Label(band, text="", font=(FONT, 15, "bold"), background=C.header_bg,
                              foreground=C.header_text)
        self.timer.pack(side="right", padx=(0, 8))
        # The state of the work (ready, recording, done...), below the bar in the window's colours.
        self.page_row = ttk.Frame(self.root, padding=(8, 4, 8, 1))
        self.page_row.pack(fill="x")
        self.status = StatusPill(self.page_row)
        self.status.configure(text=t("win.loading"), foreground=GREY)
        self.status.pack(side="right")

    def build_setup(self) -> ttk.Frame:
        setup = ttk.Frame(self.root)
        start_actions = ttk.Frame(setup)
        start_actions.pack(fill="x", pady=(0, 5))
        frame = ttk.LabelFrame(setup, padding=(5, 2, 5, 3))
        frame.pack(fill="x")
        frame.configure(labelwidget=heading(frame, "settings", t("win.before")))
        frame.columnconfigure(0, minsize=165)
        frame.columnconfigure(1, weight=1)
        self.advanced_visible = False
        self.advanced_widgets = []

        remembered = self.load_ui_settings()
        self.live_transcription = tk.BooleanVar(value=remembered.get("live_transcription", "1") == "1")
        if not self.args.out_dir and remembered.get("folder"):
            self.base_folder = os.path.abspath(os.path.expanduser(remembered["folder"]))
        self.languages = [(None, t("meeting.auto"))] + ui_text.meeting_languages()
        ttk.Label(frame, text=t("win.language"), style="Setup.TLabel").grid(row=0, column=0, sticky="w", pady=1)
        self.language = ttk.Combobox(frame, font=(FONT, 8), state="readonly", values=[name for _, name in self.languages], width=40)
        wanted = self.args.language or remembered.get("language") or None
        default = next((i for i, (code, _) in enumerate(self.languages) if code == wanted), 0)
        self.language.current(default)
        self.language.bind("<<ComboboxSelected>>", self.on_language_chosen)
        self.language.grid(row=0, column=1, sticky="w", pady=1)

        # Translation while it happens: none, or into one of the interface languages.
        self.targets = [(None, t("win.translate_none"))] + ui_text.meeting_languages()[:3]
        ttk.Label(frame, text=t("win.translate_to"), style="Setup.TLabel").grid(row=1, column=0, sticky="nw", pady=(2, 1))
        line = ttk.Frame(frame)
        line.grid(row=1, column=1, sticky="w", pady=1)
        self.translate_to = ttk.Combobox(line, font=(FONT, 8), state="readonly", values=[name for _, name in self.targets], width=40)
        wanted = remembered.get("translate") or None
        self.translate_to.current(next((i for i, (code, _) in enumerate(self.targets) if code == wanted), 0))
        self.translate_to.bind("<<ComboboxSelected>>", self.prepare_translation)
        self.translate_to.pack(anchor="w")
        self.translation_note = ttk.Label(line, text=t("win.translate_note"), style="Setup.Note.TLabel", wraplength=520)
        self.translation_note.pack(anchor="w", pady=(2, 0))
        self.translation_progress = ttk.Progressbar(
            line, mode="determinate" if sys.platform == "darwin" else "indeterminate", length=300)

        microphones, default_microphone, speakers = live.list_devices()
        self.has_computer_audio = bool(speakers)
        self.microphones = {m.name: m for m in microphones}
        self.default_microphone = default_microphone
        ttk.Label(frame, text=t("win.microphone"), style="Setup.TLabel").grid(row=2, column=0, sticky="w", pady=1)
        microphone_line = ttk.Frame(frame)
        microphone_line.grid(row=2, column=1, sticky="w", pady=1)
        # The list is read again each time it opens: a headset put on after the start is in it.
        self.microphone = ttk.Combobox(microphone_line, font=(FONT, 8), state="readonly", width=48,
                                       postcommand=self.refresh_microphones)
        self.microphone.bind("<<ComboboxSelected>>", self.on_microphone_chosen)
        self.microphone_values()
        # Levels before the start, so a silent microphone is noticed before the meeting.
        self.setup_meters = {}
        # The system's microphone unless one was picked here: until 1.42 the window remembered
        # whichever was shown, so a microphone shown by default stayed even after a headset
        # was put on (the call program then used the headset, this window the laptop).
        last_microphone = remembered.get("microphone")
        self.microphone_picked = remembered.get("microphone_picked") == "1"
        if last_microphone in (NO_MICROPHONE, OLD_NO_MICROPHONE):
            self.microphone.set(t("win.no_microphone"))
        elif self.microphone_picked and last_microphone in self.microphones:
            self.microphone.set(last_microphone)
        elif default_microphone:
            self.microphone.current(0)
        else:
            self.microphone.set(t("win.no_microphone"))
        self.microphone.pack(anchor="w")
        meter_line = ttk.Frame(microphone_line)
        meter_line.pack(anchor="w", pady=(2, 0))
        self.setup_meters["microphone"] = self.setup_meter(meter_line)
        self.setup_meters["microphone"][0].pack(side="left")
        self.setup_meters["microphone"][2].pack(side="left", padx=(6, 0))

        self.speakers = []
        self.speaker_buttons = []
        if speakers:
            ttk.Label(frame, text=t("win.computer"), style="Setup.TLabel").grid(row=3, column=0, sticky="nw", pady=1)
            box = ttk.Frame(frame)
            box.grid(row=3, column=1, sticky="w", pady=1)
            for speaker in speakers:
                var = tk.BooleanVar(value=True)
                button = ttk.Checkbutton(box, style="Setup.TCheckbutton", text=speaker.name, variable=var, command=self.start_probe)
                button.pack(anchor="w")
                self.speaker_buttons.append(button)
                self.speakers.append((speaker, var))
            meter_line = ttk.Frame(box)
            meter_line.pack(anchor="w", pady=(1, 0))
            self.setup_meters["computer"] = self.setup_meter(meter_line)
            self.setup_meters["computer"][0].pack(side="left")
            self.setup_meters["computer"][2].pack(side="left", padx=(6, 0))
            ttk.Label(box, text=t("win.all_devices"),
                      style="Setup.Note.TLabel", wraplength=520).pack(anchor="w")

        # Being addressed: the names to listen for, highlighted in the text and announced.
        ttk.Label(frame, text=t("win.mention_label"), style="Setup.TLabel").grid(row=4, column=0, sticky="nw", pady=(3, 1))
        box = ttk.Frame(frame)
        box.grid(row=4, column=1, sticky="w", pady=(3, 1))
        self.mention_on = tk.BooleanVar(value=remembered.get("mention") == "1")
        options = ttk.Frame(box)
        options.pack(anchor="w")
        self.mention_toggle = ttk.Checkbutton(options, style="Setup.TCheckbutton", text=t("win.mention_on"), variable=self.mention_on,
                                              command=self.refresh_mention)
        self.mention_toggle.pack(side="left")
        self.mention_sound = tk.BooleanVar(value=remembered.get("mention_sound", "1") == "1")
        self.mention_sound_box = ttk.Checkbutton(options, style="Setup.TCheckbutton", text=t("win.mention_sound"), variable=self.mention_sound)
        self.mention_sound_box.pack(side="left", padx=(16, 0))
        self.mention_names = ttk.Entry(box, font=(FONT, 8), width=40)
        self.mention_names.insert(0, remembered.get("mention_names", ""))
        self.mention_names.pack(anchor="w", pady=(2, 0))
        self.mention_note = ttk.Label(box, text=t("win.mention_note"), style="Setup.Note.TLabel", wraplength=560)
        self.mention_note.pack(anchor="w", pady=(2, 0))
        # People next to you are heard through your microphone, labelled as you: off by default,
        # since then your own words count too (introducing yourself, for example).
        self.mention_mic = tk.BooleanVar(value=remembered.get("mention_mic") == "1")
        self.mention_mic_box = ttk.Checkbutton(box, style="Setup.TCheckbutton", text=t("win.mention_mic"), variable=self.mention_mic)
        self.mention_mic_box.pack(anchor="w", pady=(2, 0))
        self.refresh_mention()

        # Screenshots with a button during the recording: of which screen.
        self.screens = []
        if screenshots.SUPPORTED:
            try:
                found = screenshots.monitors()
            except Exception:
                found = []
            self.screens = [(t("win.screen_n", n=n, w=r[2] - r[0], h=r[3] - r[1]), r)
                            for n, r in enumerate(found, start=1)]
            if len(found) > 1:
                self.screens.append((t("win.screen_all"), screenshots.all_screens(found)))
        if self.screens:
            screen_label = ttk.Label(frame, text=t("win.shots_of"), style="Setup.TLabel")
            screen_label.grid(row=15, column=0, sticky="nw", pady=(2, 1))
            line = ttk.Frame(frame)
            line.grid(row=15, column=1, sticky="w", pady=1)
            self.screen_choice = ttk.Combobox(line, font=(FONT, 8), state="readonly", width=34,
                                              values=[name for name, _ in self.screens])
            wanted = remembered.get("screen", "")
            self.screen_choice.current(int(wanted) if wanted.isdigit() and int(wanted) < len(self.screens) else 0)
            self.screen_choice.pack(anchor="w")
            ttk.Label(line, text=t("win.shots_note"), style="Setup.Note.TLabel", wraplength=520).pack(anchor="w", pady=(2, 0))
            self.advanced_widgets.extend((screen_label, line))
        folder_label = ttk.Label(frame, text=t("win.folder"), style="Setup.TLabel")
        folder_label.grid(row=16, column=0, sticky="w", pady=1)
        folder_line = ttk.Frame(frame)
        folder_line.grid(row=16, column=1, sticky="ew", pady=1)
        self.folder_var = tk.StringVar(value=self.base_folder)
        self.folder_entry = ttk.Entry(folder_line, font=(FONT, 8), textvariable=self.folder_var, width=43)
        self.folder_entry.pack(side="left", fill="x", expand=True)
        ttk.Button(folder_line, style="Setup.TButton", text=t("win.choose_folder"), command=self.choose_base_folder).pack(
            side="left", padx=(6, 0))
        ttk.Label(folder_line, text=t("win.date_time"), style="Setup.Note.TLabel").pack(side="left", padx=(6, 0))
        self.advanced_widgets.extend((folder_label, folder_line))

        self.advanced_button = ttk.Button(
            frame, style="Setup.TButton", text="▸  " + t("win.advanced"), command=self.toggle_advanced)
        self.advanced_button.grid(row=14, column=0, columnspan=2, sticky="w", pady=(2, 1))
        for widget in self.advanced_widgets:
            widget.grid_remove()

        notice = tk.Frame(frame, background=C.warn_bg, highlightthickness=1, highlightbackground=C.warn_border,
                          padx=5, pady=2)
        notice.grid(row=8, column=0, columnspan=2, sticky="ew", pady=(3, 1))
        if theme.ICON_FONT:
            tk.Label(notice, text="\ue7ba", font=(theme.ICON_FONT, 11), background=C.warn_bg,
                     foreground=C.warn_text).pack(side="left", padx=(0, 8))
        tk.Label(notice, text=t("win.tell_people"), background=C.warn_bg, foreground=C.warn_text,
                 font=(FONT, 8), anchor="w").pack(side="left", fill="x")
        self.model_progress = ttk.Progressbar(frame, mode="indeterminate", length=200)
        self.video_on = tk.BooleanVar(value=remembered.get("video") == "1")
        video_supported = screen_video.supported()
        self.start_button = ttk.Button(start_actions, style="Home.Accent.TButton",
                                       command=self.start, state="disabled")
        self.start_button.pack(side="left")

        def refresh_start_label() -> None:
            key = "win.start_video" if video_supported and self.video_on.get() else "win.start"
            self.start_button.configure(text=t(key))

        refresh_start_label()
        if video_supported:
            video_option = ttk.Checkbutton(setup, text=t("win.video"), variable=self.video_on,
                                           style="Setup.TCheckbutton", command=refresh_start_label)
            video_option.pack(before=frame, anchor="w", pady=(0, 2))
        ttk.Checkbutton(setup, style="Setup.TCheckbutton", text=t("win.live_transcription"),
                        variable=self.live_transcription, command=self.refresh_recording_mode).pack(
            before=frame, anchor="w", pady=(0, 2))
        self.model_note = ttk.Label(frame, style="Setup.TLabel", wraplength=660)
        self.record_now_button = ttk.Button(start_actions, text=t("win.record_now"), style="Home.TButton",
                                            command=self.start_without_transcription)
        self.retry_model_button = ttk.Button(frame, style="Setup.TButton", text=t("win.retry_model"), command=self.start_model_loading)
        self.live_setup_options = frame.grid_slaves(row=1) + frame.grid_slaves(row=4)
        return setup

    # --- home screen ------------------------------------------------------------------------------

    def build_home(self) -> ttk.Frame:
        frame = ttk.Frame(self.root, padding=(6, 4, 6, 4))
        cards = ttk.Frame(frame)
        cards.pack(fill="x")
        cards.columnconfigure((0, 1), weight=1, uniform="card")
        self.home_images = []
        specs = [("live", "home.live_title", "home.live_text", "home.live_button",
                  "Home.Accent.TButton", self.show_live_setup),
                 ("transcribe", "home.file_title", "home.file_text", "home.file_button",
                  "Home.Accent.TButton", lambda: self.open_files(self.ask_files()))]
        for column, (icon, title, text, button, button_style, command) in enumerate(specs):
            card = tk.Frame(cards, background=C.surface, highlightbackground=C.border,
                            highlightthickness=1, padx=8, pady=7)
            card.grid(row=0, column=column, sticky="nsew", padx=(0, 6) if column == 0 else (6, 0))
            title_row = tk.Frame(card, background=C.surface)
            title_row.pack(fill="x")
            try:
                image = tk.PhotoImage(file=os.path.join(ICONS, icon + ".png")).subsample(6)
                self.home_images.append(image)
                tile = tk.Frame(title_row, background=C.card_icon_bg, padx=4, pady=4)
                tile.pack(side="left", padx=(0, 7))
                tk.Label(tile, image=image, background=C.card_icon_bg).pack()
            except tk.TclError:
                pass  # no picture is no reason not to start
            tk.Label(title_row, text=t(title), font=(FONT, 11, "bold"), background=C.surface,
                     foreground=C.text).pack(side="left")
            # Three lines in both cards, so their buttons stay level in every language.
            description = tk.Label(card, text=t(text), font=(FONT, 9), background=C.surface,
                                   foreground=GREY, wraplength=280, justify="left", height=3, anchor="nw")
            description.pack(fill="x", pady=(4, 5))
            if icon == "transcribe":
                self.file_card_description = description
            ttk.Button(card, text=t(button), style=button_style, command=command).pack(fill="x")
        ttk.Label(frame, text=f"Live Transcription {updates.current_version()}  ·  {theme.COPYRIGHT}",
                  style="Note.TLabel").pack(side="bottom", anchor="w", pady=(7, 0))
        self.recent_frame = ttk.LabelFrame(frame, padding=(5, 3))
        self.recent_frame.configure(labelwidget=heading(self.recent_frame, "history", t("home.recent"), size=9))
        return frame

    def enable_file_drop(self) -> None:
        try:
            if sys.platform == "win32":
                import windows_drop

                windows_drop.register(self.root, self.accept_dropped_paths)
            else:
                from tkinterdnd2 import DND_FILES, TkinterDnD

                TkinterDnD.require(self.root)
                self.home_frame.drop_target_register(DND_FILES)
                self.home_frame.dnd_bind("<<Drop>>", self.drop_files)
        except (ImportError, OSError, RuntimeError, tk.TclError) as error:
            print(f"File drop unavailable: {error}", flush=True)
            return
        self.file_card_description.configure(text=t("home.file_drop_text"))

    def drop_files(self, event) -> str:
        if self.screen != "home" or self.processing:
            return "refuse_drop"
        try:
            files = self.root.tk.splitlist(event.data)
        except tk.TclError:
            return "refuse_drop"
        if not files:
            return "refuse_drop"

        self.root.after_idle(self.accept_dropped_paths, files)
        return "copy"

    def accept_dropped_paths(self, paths) -> None:
        if self.screen == "home" and not self.processing:
            self.open_dropped_files(paths)

    def open_dropped_files(self, paths) -> None:
        if not any(os.path.isdir(path) for path in paths):
            self.open_files(paths)
            return
        title = t("queue.title")
        candidates = []
        for path in paths:
            if not os.path.isdir(path):
                candidates.append(path)
                continue
            try:
                names = sorted(os.listdir(path), key=str.casefold)
            except OSError as error:
                messagebox.showwarning(title, str(error), parent=self.root)
                continue
            candidates.extend(os.path.join(path, name) for name in names
                              if name.lower().endswith(FILE_EXTENSIONS))
        files = [path for path in dict.fromkeys(map(os.path.abspath, candidates))
                 if can_process_file(path)]
        if not files:
            messagebox.showinfo(title, t("queue.empty"), parent=self.root)
            return

        self.open_files(files)

    def refresh_recent(self) -> None:
        label = self.recent_frame.cget("labelwidget")
        for child in self.recent_frame.winfo_children():
            if str(child) != str(label):
                child.destroy()
        items = load_recent()
        if not items:
            self.recent_frame.pack_forget()
            return
        self.recent_frame.pack(fill="x", pady=(7, 0))
        for item in items:
            row = tk.Frame(self.recent_frame, background=C.bg, padx=4, pady=1, cursor="hand2")
            row.pack(fill="x")
            row.columnconfigure(1, weight=1)
            symbol = theme.glyph("page" if item.get("kind") != "live" else "transcript")
            parts = []
            if symbol:
                parts.append(tk.Label(row, text=symbol, font=(theme.ICON_FONT, 11), background=C.bg,
                                      foreground=C.muted))
                parts[-1].grid(row=0, column=0, padx=(0, 6))
            name = tk.Label(row, text=item["name"], font=(FONT, 9), foreground=C.link,
                            background=C.bg, takefocus=True, width=1, anchor="w")
            name.grid(row=0, column=1, sticky="ew")
            ttk.Button(row, text=theme.glyph("trash") or "🗑", width=3, style="HistoryTrash.Toolbutton",
                       command=lambda entry=item: self.remove_recent(entry)).grid(row=0, column=3, padx=(4, 0))
            kind = t("home.kind_live") if item.get("kind") == "live" else t("home.kind_file")
            details = tk.Label(row, text=f"{kind} · {item.get('date', '')}", font=(FONT, 9),
                               foreground=C.muted, background=C.bg)
            details.grid(row=0, column=2, padx=(5, 0))
            widgets = [row, name, details] + parts

            def hover(_event, widgets=widgets, name=name, on=True):
                for widget in widgets:
                    widget.configure(background=C.neutral_bg if on else C.bg)
                name.configure(font=(FONT, 9, "underline") if on else (FONT, 9))
            for widget in widgets:
                widget.bind("<Button-1>", lambda _event, entry=item: self.open_recent(entry))
                widget.bind("<Enter>", hover)
                widget.bind("<Leave>", lambda event, h=hover: h(event, on=False))
            for sequence in ("<Return>", "<space>"):
                name.bind(sequence, lambda _event, entry=item: self.open_recent(entry))

    def open_recent(self, item: dict) -> None:
        if not recent_available(item):
            self.refresh_recent()
            return
        source = recent_source(item)
        if item["kind"] == "live" and not os.path.isfile(source):
            transcript = os.path.join(item["folder"], "meeting.live.txt")
            if os.path.isfile(transcript):
                source = transcript
        self.open_files([source], history=item)

    def remove_recent(self, item: dict) -> None:
        choice = ask_recent_removal(self.root, item["name"])
        if choice is None:
            return
        try:
            if choice == "files":
                files = recent_files(item)
                source = recent_source(item)
                if files and not ask_yes_no(self.root, t("home.delete_files"),
                                            t("home.delete_confirm", count=len(files), source=source,
                                              folder=item["folder"])):
                    return
                for path in files:
                    try:
                        os.unlink(path)
                    except FileNotFoundError:
                        continue
            save_recent([entry for entry in load_recent() if recent_key(entry) != recent_key(item)])
        except OSError as error:
            messagebox.showerror(t("win.error"), str(error), parent=self.root)
        self.refresh_recent()

    def show_home(self) -> None:
        self.screen = "home"
        self.model_progress.stop()
        self.model_progress.grid_remove()
        self.stop_probe()
        for widget in (self.back_bar, self.setup_frame, self.text_frame):
            widget.pack_forget()
        self.status.configure(text="")
        self.page_row.pack_forget()
        self.refresh_recent()
        self.home_frame.pack(fill="both", expand=True)

    def show_live_setup(self) -> None:
        self.screen = "live"
        self.home_frame.pack_forget()
        self.page_row.pack(fill="x", after=self.header_band)
        self.back_bar.pack(side="left")
        self.setup_frame.pack(fill="x", padx=8, pady=(0, 4))
        self.refresh_recording_mode()
        self.start_probe()

    def fit_height(self, *, compact: bool = False) -> None:
        """Fit visible content, including the width of the compact recording window."""
        if self.root.state() != "normal":
            return
        self.root.update_idletasks()
        wanted = max(self.root.minsize()[1], min(self.root.winfo_reqheight() + 10,
                                                self.root.winfo_screenheight() - 90))
        if compact or wanted > self.root.winfo_height():
            top = max(0, min(self.root.winfo_y(), self.root.winfo_screenheight() - wanted - 60))
            width = self.root.winfo_width()
            if compact and self.screen == "recording":
                width = max(self.root.minsize()[0], min(self.root.winfo_reqwidth() + 8,
                                                        self.root.winfo_screenwidth() - 24))
            self.root.geometry(f"{width}x{wanted}+{self.root.winfo_x()}+{top}")

    # --- recordings made elsewhere ----------------------------------------------------------------

    def ask_files(self) -> list[str]:
        patterns = " ".join("*" + extension for extension in FILE_EXTENSIONS)
        chosen = filedialog.askopenfilenames(
            parent=self.root, title=t("win.pick_title"),
            filetypes=[(t("win.media_files"), patterns), (t("win.all_files"), "*")])
        return [os.path.abspath(path) for path in chosen or ()]

    def open_files(self, files: list[str], *, history: dict | None = None) -> None:
        """Shows the processing panel for recordings (or .txt transcripts) made elsewhere."""
        if self.processing:
            return
        if history is None:
            valid, rejected = [], []
            for path in dict.fromkeys(map(os.path.abspath, files)):
                (valid if can_process_file(path) else rejected).append(path)
            if rejected:
                names = [os.path.basename(path) for path in rejected[:10]]
                if len(rejected) > len(names):
                    names.append(f"… (+{len(rejected) - len(names)})")
                messagebox.showwarning(t("win.invalid_files_title"),
                                       t("win.invalid_files", files="\n".join(names)), parent=self.root)
            files = valid
        if not files:
            return  # dialog cancelled: the screen behind it (home) stays
        self.history_item = history
        self.history_source_valid = history is None or can_process_file(files[0])
        self.files = files
        self.folder = history["folder"] if history and os.path.isdir(history["folder"]) else os.path.dirname(files[0])
        # The processing runs in its own process with its own model; two copies would not fit
        # on many graphics cards.
        live.release_model(self.model)
        self.model = self.hotwords = None
        gc.collect()
        if self.after_frame is not None:  # "Other files…": the panel is built again for them
            self.after_frame.destroy()
            self.after_footer.destroy()
            self.log_frame.destroy()
            self.after_frame = None
            self.folded.clear()
        self.show_after()
        if history is not None:
            groups = self.result_files()
            if any(results for _, results in groups):
                self.status.configure(text="✓  " + t("win.done"), foreground=GREEN)
                self.show_done(False, groups, saved=True)

    def file_base(self, path: str) -> str:
        """Output path without extension, as transcribe.py writes it: a transcript's results lie
        next to it, a recording's in a folder named after it."""
        if self.history_item is not None:
            return recent_base(self.history_item)
        if path.lower().endswith(".txt"):
            return transcript_base(path)
        return tool.output_base(path, None)

    # --- sound levels before the start -----------------------------------------------------------

    @staticmethod
    def setup_meter(parent) -> tuple:
        """(canvas, bar, note, [time sound was last heard]); the caller places canvas and note."""
        canvas = tk.Canvas(parent, height=6, width=300, highlightthickness=0, background=C.track)
        bar = canvas.create_rectangle(0, 0, 0, 6, fill=GREEN, width=0)
        note = ttk.Label(parent, text="", style="Note.TLabel")
        return canvas, bar, note, [time.time()]

    def default_microphone_label(self) -> str:
        name = self.default_microphone.name if self.default_microphone else "—"
        return t("win.mic_default", name=name)

    def microphone_values(self) -> None:
        values = [t("win.no_microphone")] if not self.default_microphone else [self.default_microphone_label()]
        self.microphone.configure(values=values + list(self.microphones) + [t("win.no_microphone")])

    def refresh_microphones(self) -> None:
        """Reads the devices again (the list is opening); the choice stays."""
        was_default = self.microphone.current() == 0 and self.default_microphone is not None
        chosen = self.microphone.get()
        try:
            microphones, self.default_microphone, _ = live.list_devices()
        except Exception as error:
            print(f"Devices not read again: {error}", flush=True)
            return
        self.microphones = {m.name: m for m in microphones}
        self.microphone_values()
        if was_default and self.default_microphone:
            self.microphone.current(0)
        elif chosen in self.microphones or chosen == t("win.no_microphone"):
            self.microphone.set(chosen)
        else:  # the device is gone
            self.microphone.current(0)

    def on_microphone_chosen(self, _event=None) -> None:
        self.microphone_picked = not (self.microphone.current() == 0 and self.default_microphone is not None)
        self.start_probe()

    def chosen_microphone(self):
        """The device to record: for the system's microphone the one it is right now."""
        chosen = self.microphone.get()
        if self.microphone.current() == 0 and self.default_microphone is not None:
            try:
                return live.list_devices()[1]
            except Exception:
                return self.default_microphone
        return self.microphones.get(chosen)

    def start_probe(self) -> None:
        """Listens to the chosen microphone and outputs while the setup screen is shown."""
        self.stop_probe()
        if self.screen != "live":
            return
        microphone = self.chosen_microphone()
        speakers = [speaker for speaker, var in self.speakers if var.get()]
        for canvas, bar, note, heard in self.setup_meters.values():
            canvas.coords(bar, 0, 0, 0, 6)
            note.configure(text="")
            heard[0] = time.time()
        try:
            self.probe = live.LevelProbe(microphone, speakers)
        except Exception as error:  # only a help: the recording reports device problems itself
            print(f"Sound levels not shown: {error}", flush=True)

    def stop_probe(self) -> None:
        probe, self.probe = self.probe, None
        if probe:
            probe.stop()

    def draw_setup_meters(self) -> None:
        microphone, computer = self.probe.levels()
        shown = {"microphone": (microphone, self.probe.microphone is not None),
                 "computer": (computer, bool(self.probe.computer))}
        for key, (canvas, bar, note, heard) in self.setup_meters.items():
            level, listening = shown[key]
            if draw_level(canvas, bar, level) > -45:
                heard[0] = time.time()
                note.configure(text="")
            elif not listening:
                note.configure(text="")
            elif key == "microphone" and time.time() - heard[0] > 4:
                note.configure(text=t("win.probe_mic_silent"), foreground=RED)
            elif key == "computer":
                note.configure(text=t("win.probe_computer"), foreground=GREY)

    def start_model_loading(self) -> None:
        self.model_error = False
        self.model_loading = True
        self.model_stage = ("loading", 0, 0)
        language = self.languages[self.language.current()][0]
        self.model_engine = live.engine_for(self.args, language)
        threading.Thread(target=self.load_model, args=(language,), daemon=True).start()
        self.refresh_start_button()

    def on_language_chosen(self, _event=None) -> None:
        self.match_model_to_language()
        self.prepare_translation()

    def match_model_to_language(self) -> None:
        """Loads another model when the chosen language needs one; a load under way ends first."""
        if self.model_loading or not self.live_transcription.get():
            return
        if live.engine_for(self.args, self.languages[self.language.current()][0]) == self.model_engine:
            return
        live.release_model(self.model)
        self.model = self.hotwords = None
        self.start_model_loading()

    def start_without_transcription(self) -> None:
        self.live_transcription.set(False)
        self.refresh_recording_mode()
        self.start()

    def refresh_recording_mode(self) -> None:
        enabled = self.live_transcription.get()
        if enabled and self.model is None and not self.model_loading:
            self.start_model_loading()
        self.match_model_to_language()  # it may have been changed while the live text was off
        self.mention_toggle.configure(state="normal" if enabled else "disabled")
        self.refresh_mention()
        if not self.translation_loading:
            self.set_translation_busy(False)
        self.prepare_translation()
        for widget in self.live_setup_options:
            widget.grid() if enabled else widget.grid_remove()
        self.fit_height(compact=not enabled)

    def toggle_advanced(self) -> None:
        self.advanced_visible = not self.advanced_visible
        for widget in self.advanced_widgets:
            widget.grid() if self.advanced_visible else widget.grid_remove()
        self.advanced_button.configure(
            text=("▾  " if self.advanced_visible else "▸  ") + t("win.advanced"))
        self.fit_height(compact=not self.advanced_visible)

    def choose_base_folder(self) -> None:
        chosen = filedialog.askdirectory(
            parent=self.root, initialdir=self.folder_var.get() or self.base_folder,
            title=t("win.choose_folder"))
        if chosen:
            self.folder_var.set(chosen)

    def prepare_translation(self, _event=None) -> None:
        """Download the selected language pair before recording, once, in the background."""
        source = self.languages[self.language.current()][0]
        target = self.targets[self.translate_to.current()][0]
        pair = (source, target)
        if self.live_transcription.get() and self.translation_loading and pair == self.translation_loading_pair:
            return
        self.translation_prepare_id += 1
        request_id = self.translation_prepare_id
        self.translation_loading = False
        self.translation_loading_pair = None
        if not self.live_transcription.get():
            self.set_translation_busy(False)
            self.translation_note.configure(text=t("win.record_only"), foreground=GREY)
            self.refresh_start_button()
            return
        if not target:
            self.translation_note.configure(text=t("win.translate_note"), foreground=GREY)
            self.refresh_start_button()
            return
        if not translator.translatable(source):
            self.translation_note.configure(text=t("win.translate_unsupported"), foreground=RED)
            self.refresh_start_button()
            return
        if source not in translator.SOURCES:
            self.translation_note.configure(text=t("win.translate_choose_source"), foreground=GREY)
            self.refresh_start_button()
            return
        directions = translator.route(source, target)
        if not directions or all(translator.is_downloaded(direction) for direction in directions):
            self.translation_note.configure(text=t("win.translate_ready"), foreground=GREEN)
            self.refresh_start_button()
            return
        self.translation_loading = True
        self.translation_loading_pair = pair
        self.translation_expected_mb = 440 * len(directions)
        self.translation_progress.configure(maximum=self.translation_expected_mb, value=0)
        self.translation_note.configure(text=t("win.translate_loading"), foreground=GREY)
        self.set_translation_busy(True)
        self.refresh_start_button()

        def download() -> None:
            try:
                completed = 0
                for direction in directions:
                    if not translator.is_downloaded(direction):
                        translator.download(
                            direction, report=lambda message: print(message, flush=True),
                            progress=lambda size, base=completed: self.events.put(
                                ("translation_progress", (request_id, base + size))))
                    completed += sum(os.path.getsize(os.path.join(translator.folder_of(direction), name))
                                     for name in translator.FILES)
                self.events.put(("translation_prepared", (request_id, None)))
            except Exception as error:
                import traceback
                traceback.print_exc()
                self.events.put(("translation_prepared", (request_id, str(error))))

        threading.Thread(target=download, daemon=True).start()

    def set_translation_busy(self, busy: bool) -> None:
        """Lock setup controls and show activity while a translation model is downloaded."""
        state = "disabled" if busy else "readonly"
        for widget in (self.language, self.translate_to, self.microphone):
            widget.configure(state=state)
        if not self.live_transcription.get():
            self.translate_to.configure(state="disabled")
        for widget in self.speaker_buttons:
            widget.configure(state="disabled" if busy else "normal")
        if self.screens:
            self.screen_choice.configure(state=state)
        if busy:
            self.translation_progress.pack(anchor="w", fill="x", pady=(5, 2))
            if sys.platform != "darwin":
                self.translation_progress.start(12)
        else:
            self.translation_progress.stop()
            self.translation_progress.pack_forget()

    def refresh_start_button(self) -> None:
        if self.screen != "live":
            return
        live_enabled = self.live_transcription.get()
        waiting = live_enabled and self.model_loading
        ready = not live_enabled or (self.model is not None and not self.translation_loading)
        self.start_button.configure(state="normal" if ready else "disabled")
        stage, done, total = self.model_stage
        self.model_note.grid_remove()
        self.record_now_button.pack_forget()
        self.retry_model_button.grid_remove()
        if not waiting:
            self.model_progress.stop()
            self.model_progress.grid_remove()
        if waiting:
            self.record_now_button.pack(side="left", padx=(12, 0))
            if stage == "download" and total:
                self.model_progress.stop()
                self.model_progress.configure(mode="determinate", maximum=total, value=min(done, total))
                note = t("win.model_download_progress", done=done // 1_000_000, total=total // 1_000_000)
            else:
                if not self.model_progress.grid_info() or str(self.model_progress.cget("mode")) != "indeterminate":
                    self.model_progress.configure(mode="indeterminate", maximum=100, value=0)
                    self.model_progress.start(12)
                note = t("win.model_download") if stage == "download" else t("win.loading")
            self.model_progress.grid(row=12, column=0, columnspan=2, sticky="w", pady=(6, 0))
            self.model_note.configure(text=note, foreground=C.text)
            self.model_note.grid(row=11, column=0, columnspan=2, sticky="w", pady=(6, 0))
        elif live_enabled and self.model_error:
            self.model_note.configure(text=t("win.model_wait_failed"), foreground=RED)
            self.model_note.grid(row=11, column=0, columnspan=2, sticky="w", pady=(6, 0))
            self.retry_model_button.grid(row=12, column=0, sticky="w", pady=(6, 0))
            self.record_now_button.pack(side="left", padx=(12, 0))
        key = "win.ready" if ready else "win.model_failed" if self.model_error else (
            "win.loading" if waiting else "win.translate_loading")
        self.status.configure(text=t(key), foreground=GREEN if ready else RED if self.model_error else GREY)

    @staticmethod
    def load_ui_settings(section: str = "live") -> dict:
        """[live]: the choices before a meeting; [after]: the processing chosen last time."""
        import configparser
        settings = configparser.ConfigParser()
        settings.read(UI_SETTINGS, encoding="utf-8")
        return dict(settings[section]) if settings.has_section(section) else {}

    @staticmethod
    def save_ui_settings(values: dict, section: str = "live") -> None:
        import configparser
        settings = configparser.ConfigParser()
        settings.read(UI_SETTINGS, encoding="utf-8")  # keeps the other sections
        settings[section] = {key: value for key, value in values.items() if value is not None}
        try:
            with open(UI_SETTINGS, "w", encoding="utf-8") as out:
                settings.write(out)
        except OSError:
            pass  # only a convenience

    def chosen_settings(self) -> dict:
        microphone = self.microphone.get()
        if self.microphone.current() == 0 and self.default_microphone is not None:
            remembered_microphone = DEFAULT_MICROPHONE
        elif microphone in self.microphones:
            remembered_microphone = microphone
        else:
            remembered_microphone = NO_MICROPHONE
        return {"language": self.languages[self.language.current()][0] or "",
                "microphone": remembered_microphone,
                "microphone_picked": "1" if self.microphone_picked else "0",
                "translate": self.targets[self.translate_to.current()][0] or "",
                "folder": self.folder_var.get().strip(),
                "screen": str(self.screen_choice.current()) if self.screens else "",
                "video": "1" if self.video_on.get() else "0",
                "live_transcription": "1" if self.live_transcription.get() else "0",
                "mention": "1" if self.mention_on.get() else "0",
                "mention_names": self.mention_names.get().strip(),
                "mention_sound": "1" if self.mention_sound.get() else "0",
                "mention_mic": "1" if self.mention_mic.get() else "0"}

    def refresh_mention(self) -> None:
        """The name field and the sound option only while the mention check is on."""
        state = "normal" if self.live_transcription.get() and self.mention_on.get() else "disabled"
        self.mention_names.configure(state=state)
        self.mention_sound_box.configure(state=state)
        self.mention_mic_box.configure(state=state)

    def chosen_processing(self) -> dict:
        """The processing options, offered again next time (the same for meetings and files)."""
        flag = lambda var: "1" if var.get() else "0"
        return {"split": flag(self.split), "count": self.count.get().strip() or "0", "check": flag(self.check),
                "translate": flag(self.translate),
                "target": self.after_targets[self.after_target.current()][0],
                "check_translation": flag(self.check_translation), "summary": flag(self.summary),
                "summary_language": "translation" if self.summary_language.current() == 1 else "original"}

    def change_interface(self, _event=None) -> None:
        code = list(ui_text.LANGUAGES)[self.interface.current()]
        if code == ui_text.language():
            return
        ui_text.set_language(code)
        ui_text.save_language(code)
        self.save_ui_settings(self.chosen_settings())  # the new window offers the same choices
        self.stop_probe()
        import shortcuts
        threading.Thread(target=shortcuts.rename_existing, daemon=True).start()
        # The rebuilt window opens the same screen and keeps a model already loaded.
        self.args.start_screen = "live" if self.screen == "live" else "home"
        self.restart = (self.model, self.hotwords, self.model_engine) if self.model is not None else True
        self.root.destroy()

    def new_recording(self) -> None:
        """After a meeting: a clean recording screen; after a recording made elsewhere: the home
        screen. Without ending the application process."""
        if self.processing:
            return
        self.args.start_screen = "home" if self.files is not None else "live"
        self.restart = True
        self.root.destroy()

    def build_meters(self) -> ttk.Frame:
        frame = ttk.Frame(self.root)
        self.meters = {}
        meters = [("microphone", t("win.meter_mic"))]
        if self.has_computer_audio:
            meters.append(("computer", t("win.meter_computer")))
        for row, (key, title) in enumerate(meters):
            ttk.Label(frame, text=title, width=16, style="Note.TLabel").grid(row=row, column=0, sticky="w")
            canvas = tk.Canvas(frame, height=8, width=220, highlightthickness=0, background=C.track)
            canvas.grid(row=row, column=1, sticky="w", pady=1)
            bar = canvas.create_rectangle(0, 0, 0, 8, fill=GREEN, width=0)
            note = ttk.Label(frame, text="", style="Note.TLabel")
            note.grid(row=row, column=2, sticky="w", padx=5)
            self.meters[key] = (canvas, bar, note, [time.time()])
        self.mic_warning = tk.Label(
            frame, background=C.warn_bg, foreground=C.warn_text, font=(FONT, 9), justify="left",
            anchor="w", padx=6, pady=3, wraplength=480,
            text=t("win.mic_warning"))
        self.recording_note = ttk.Label(frame, style="Note.TLabel", wraplength=480, justify="left")
        return frame

    def build_text(self) -> ttk.Frame:
        frame = ttk.Frame(self.root)
        # "You were mentioned at 12:34 — Show": over the text for 15 seconds after a mention.
        self.mention_banner = tk.Frame(frame, background=C.warn_bg, highlightthickness=1,
                                       highlightbackground=C.warn_border, padx=10, pady=6)
        if theme.ICON_FONT:
            tk.Label(self.mention_banner, text=theme.glyph("bell"), font=(theme.ICON_FONT, 12),
                     background=C.warn_bg, foreground=C.warn_text).pack(side="left", padx=(0, 8))
        self.mention_banner_text = tk.Label(self.mention_banner, font=(FONT, 10, "bold"), background=C.warn_bg,
                                            foreground=C.warn_text, anchor="w", justify="left", wraplength=640)
        self.mention_banner_text.pack(side="left", fill="x", expand=True)
        jump = tk.Label(self.mention_banner, text=t("win.mention_show"), font=(FONT, 10, "underline"),
                        background=C.warn_bg, foreground=C.link, cursor="hand2")
        jump.bind("<Button-1>", lambda _event: self.jump_to_mention(self.mention_banner_jump))
        jump.pack(side="right")
        self.mention_banner_jump = None
        self.mention_banner_timer = None
        self.panes = ttk.PanedWindow(frame, orient="horizontal")
        self.panes.pack(fill="both", expand=True)
        left, self.text = self.text_column(self.panes, t("win.transcript_head"))
        self.follow_text(self.text, on_change=lambda following: following and self.to_end.place_forget())
        self.panes.add(left, weight=1)
        self.apply_text_size()
        self.text.insert("end", t("win.text_hint"), ("hint",))
        self.text.configure(state="disabled")
        self.to_end = ttk.Button(left, text=t("win.to_end"), command=self.scroll_to_end)
        self.draft_bar = tk.Label(
            frame, background=C.draft_bg, foreground=C.muted, font=(FONT, 11, "italic"),
            anchor="w", justify="left", padx=8, pady=5, wraplength=660)
        # Shown immediately after Stop. Final Whisper chunks and a queued translation can take
        # tens of seconds, so a small status in the title bar is too easy to miss.
        self.stopping_overlay = tk.Frame(
            self.root, background=C.warn_bg, highlightbackground=C.warn_border,
            highlightthickness=1, padx=28, pady=22)
        tk.Label(
            self.stopping_overlay, text=t("win.stopping"), background=C.warn_bg,
            foreground=C.warn_text, font=(FONT, 14, "bold")).pack(pady=(0, 12))
        self.stop_stage_recorded = tk.Label(
            self.stopping_overlay, text="✓  " + t("win.stage_recorded"), background=C.warn_bg,
            foreground=GREEN, font=(FONT, 9), anchor="w")
        self.stop_stage_recorded.pack(fill="x", pady=2)
        self.stop_stage_phrases = tk.Label(
            self.stopping_overlay, text="●  " + t("win.stage_phrases"), background=C.warn_bg,
            foreground=C.warn_text, font=(FONT, 11, "bold"), anchor="w")
        self.stop_stage_phrases.pack(fill="x", pady=2)
        self.stop_stage_translation = tk.Label(
            self.stopping_overlay, text="○  " + t("win.stage_translation"), background=C.warn_bg,
            foreground=GREY, font=(FONT, 9), anchor="w")
        self.stop_stage_translation.pack(fill="x", pady=2)
        self.stop_stage_video = tk.Label(
            self.stopping_overlay, text="○  " + t("win.stage_video"), background=C.warn_bg,
            foreground=GREY, font=(FONT, 9), anchor="w")
        self.stop_stage_video.pack(fill="x", pady=2)
        self.stopping_progress = ttk.Progressbar(
            self.stopping_overlay, mode="indeterminate", length=320)
        self.stopping_progress.pack(fill="x", pady=(12, 8))
        tk.Label(
            self.stopping_overlay, text=t("win.stopping_safe"), background=C.warn_bg,
            foreground=C.warn_text, font=(FONT, 9)).pack()
        return frame

    @staticmethod
    def text_column(parent, title: str | None = None, icon: str = "transcript") -> tuple[ttk.Frame, tk.Text]:
        column = ttk.Frame(parent)
        if title:
            heading(column, icon, title).pack(anchor="w", padx=4, pady=(0, 6))
        # Tk on macOS inherits the system text colour even though this widget has an explicit
        # light background. In Dark Mode that produces white text on an almost white field.
        text = tk.Text(column, wrap="word", font=(FONT, 11), padx=6, pady=4, relief="flat",
                       background=C.field, foreground=C.text, insertbackground=C.text,
                       selectbackground=C.selection, selectforeground=C.text, spacing3=3, width=52, height=8,
                       highlightthickness=1, highlightbackground=C.border, highlightcolor=C.border)
        # Scrolling by the person (not by new text) is told to the window as <<UserScroll>>.
        def scroll_command(*args) -> None:
            text.yview(*args)
            text.event_generate("<<UserScroll>>")

        scroll = ttk.Scrollbar(column, command=scroll_command)
        text.configure(yscrollcommand=scroll.set)
        for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>", "<TouchpadScroll>", "<Prior>",
                         "<Next>", "<Up>", "<Down>", "<Home>", "<End>", "<B1-Motion>"):
            try:
                text.bind(sequence, lambda _event: text.event_generate("<<UserScroll>>"), add="+")
            except tk.TclError:  # <TouchpadScroll> exists from Tk 8.7 on
                pass
        scroll.pack(side="right", fill="y")
        text.pack(side="left", fill="both", expand=True)
        return column, text

    def follow_text(self, widget: tk.Text, on_change=None) -> None:
        """New text keeps the end of `widget` in view until the person scrolls up, and again once
        they scroll back to the end. Where the view is right now is not enough to tell: a line
        appearing under the text (the draft, a banner) makes the area lower and hides the end
        without anyone scrolling."""
        self.following[str(widget)] = True

        def scrolled(_event=None):
            # After Tk has moved the view.
            def check():
                self.following[str(widget)] = widget.yview()[1] >= 0.999
                if on_change:
                    on_change(self.following[str(widget)])
            widget.after_idle(check)

        widget.bind("<<UserScroll>>", scrolled, add="+")

    def following_end(self, widget: tk.Text | None) -> bool:
        return widget is not None and self.following.get(str(widget), True)

    def add_translation_column(self, name: str) -> None:
        right, self.translation_text = self.text_column(self.panes, t("win.translation_head", language=name), "translation")
        self.follow_text(self.translation_text)
        self.translation_column = right
        self.translation_text.configure(background=C.field_alt, state="disabled")
        self.panes.add(right, weight=1)
        self.translation_view_button.configure(text=t("win.hide_translation"))
        self.translation_view_button.pack(side="right", padx=(0, 12))
        self.apply_text_size()

    def toggle_translation_column(self) -> None:
        if self.translation_column is None:
            return
        visible = str(self.translation_column) in self.panes.panes()
        if visible:
            self.panes.forget(self.translation_column)
            self.translation_view_button.configure(text=t("win.show_translation"))
        else:
            self.panes.add(self.translation_column, weight=1)
            self.translation_view_button.configure(text=t("win.hide_translation"))

    def build_controls(self) -> ttk.Frame:
        frame = ttk.Frame(self.root)
        self.stop_button = ttk.Button(frame, text=t("win.stop"), style="RecordingStop.TButton", command=self.stop)
        self.stop_button.pack(side="left")
        if self.screens or sys.platform == "darwin":
            self.shot_button = ttk.Button(frame, text=t("win.shot"), style="Recording.TButton", command=self.take_screenshot)
            self.shot_button.pack(side="left", padx=(4, 0))
            self.shot_note = ttk.Label(frame, text="", style="Note.TLabel")
            self.shot_note.pack(side="left", padx=(3, 0))
        if screen_video.supported():
            self.video_button = ttk.Button(frame, text=t("win.video_start"), style="Recording.TButton", command=self.toggle_video)
            self.video_button.pack(side="left", padx=(4, 0))
        self.video_note = ttk.Label(frame, text="", style="Note.TLabel")
        self.video_note.pack(side="left", padx=(3, 0))
        ttk.Button(frame, text=t("win.open_folder"), style="Recording.TButton",
                   command=self.open_folder).pack(side="left", padx=(4, 0))
        self.text_controls = ttk.Frame(frame)
        ttk.Button(self.text_controls, text=t("win.copy"), command=self.copy_text).pack(side="left", padx=(6, 0))
        ttk.Button(self.text_controls, text="A+", width=3, style="Toolbutton",
                   command=lambda: self.change_size(1)).pack(side="right")
        ttk.Button(self.text_controls, text="A−", width=3, style="Toolbutton",
                   command=lambda: self.change_size(-1)).pack(side="right", padx=(0, 4))
        self.translation_view_button = ttk.Button(frame, command=self.toggle_translation_column)
        self.transcript_view_button = ttk.Button(self.page_row, text=t("win.show_live_text"), style="Recording.TButton",
                                                 command=self.toggle_recording_transcript)
        return frame

    def toggle_recording_transcript(self) -> None:
        if self.stop_button.instate(["disabled"]):
            return
        if self.text_frame.winfo_manager():
            self.text_frame.pack_forget()
            self.text_controls.pack_forget()
            self.transcript_view_button.configure(text=t("win.show_live_text"))
            self.root.minsize(480, 1)
            self.fit_height(compact=True)
        else:
            self.root.minsize(640, 1)
            self.text_controls.pack(side="left", fill="x", expand=True)
            self.text_frame.pack(fill="both", expand=True, padx=8, pady=(0, 4))
            self.transcript_view_button.configure(text=t("win.hide_live_text"))
            self.fit_height()

    def apply_text_size(self) -> None:
        for text in (self.text, self.translation_text):
            if text is None:
                continue
            text.configure(font=(FONT, self.text_size))
            text.tag_configure("time", foreground=GREY, font=(FONT, max(8, self.text_size - 3)))
            text.tag_configure("draft", foreground=C.muted, font=(FONT, self.text_size, "italic"))
            text.tag_configure("hint", foreground=C.muted)
            text.tag_configure("info", foreground=C.muted, font=(FONT, max(8, self.text_size - 3), "italic"))
            text.tag_configure("me", foreground=C.link, font=(FONT, self.text_size, "bold"))
            text.tag_configure("others", foreground=GREEN, font=(FONT, self.text_size, "bold"))
            text.tag_configure("shot", foreground=C.link, underline=True, font=(FONT, max(8, self.text_size - 2)))
            # Being addressed: the name on a yellow background, a bar left of the paragraph.
            text.tag_configure("mention_para", lmargin1=10, lmargin2=10, lmargincolor=C.warn_border)
            text.tag_configure("mention", background=C.warn_bg, foreground=C.warn_text,
                               font=(FONT, self.text_size, "bold"))
            text.tag_raise("mention")
            for number, colour in enumerate(VOICE_COLOURS):
                text.tag_configure(f"voice{number}", foreground=colour, font=(FONT, self.text_size, "bold"))

    def change_size(self, step: int) -> None:
        self.text_size = min(28, max(9, self.text_size + step))
        self.apply_text_size()

    # --- model ------------------------------------------------------------------------------------

    def load_model(self, language: str | None) -> None:
        # Its messages go to the console; redirecting stdout here would swallow everything the
        # other threads print meanwhile, since the redirect is process-wide.
        try:
            model, hotwords = live.load_model(
                self.args, language, lambda line: print(line, flush=True),
                on_progress=lambda stage, done=0, total=0: self.events.put(("model_progress", (stage, done, total))))
            self.events.put(("model", (model, hotwords, "")))
        except Exception as error:
            self.events.put(("model_failed", str(error)))

    # --- recording --------------------------------------------------------------------------------

    def start(self) -> None:
        live_enabled = self.live_transcription.get()
        if live_enabled and (self.model is None or self.translation_loading):
            return
        microphone = self.chosen_microphone()
        speakers = [speaker for speaker, var in self.speakers if var.get()]
        if microphone is None and not speakers:
            messagebox.showwarning(t("win.nothing_title"), t("win.nothing_text"))
            return
        self.stop_probe()  # the recording opens the same devices
        language = self.languages[self.language.current()][0]
        self.args.language = language
        entered_folder = self.folder_var.get().strip()
        if entered_folder:
            self.base_folder = os.path.abspath(os.path.expanduser(entered_folder))
        self.save_ui_settings(self.chosen_settings())
        mention_enabled = live_enabled and self.mention_on.get()
        if mention_enabled and not mentions.names_from(self.mention_names.get()):
            messagebox.showwarning(t("win.mention_label"), t("win.mention_empty"))
            self.mention_names.focus_set()
            self.start_probe()
            return
        self.mention = mentions.Matcher(self.mention_names.get() if mention_enabled else "")
        self.mention_list = []  # (seconds, label, paragraph) of each mention, for mentions.txt
        self.mention_alerted = -1000.0  # when the last alert was given (time.monotonic)
        self.mention_shown = -1  # the mention the counter jumped to last
        hotwords = self.hotwords
        if self.mention:  # rare names are recognised better when Whisper is told them
            hotwords = ", ".join(part for part in (self.hotwords, ", ".join(self.mention.names)) if part)
        folder = os.path.join(self.base_folder, time.strftime("%Y-%m-%d %H-%M-%S"))
        original_folder = folder
        number = 2
        while os.path.exists(folder):
            folder = f"{original_folder} ({number})"
            number += 1
        try:
            self.session = live.LiveSession(
                self.model if live_enabled else None, folder, language, hotwords, microphone, speakers,
                on_final=lambda start, end, label, text: self.events.put(("final", (start, end, label, text))),
                on_draft=lambda label, text: self.events.put(("draft", (label, text))),
                on_levels=self.set_levels,
                on_mic_silent=lambda silent: self.events.put(("mic_silent", silent)),
                on_no_sound=lambda name: self.events.put(("no_sound", name)),
                on_info=lambda message: self.events.put(("info", message)))
            self.session.start()
        except Exception as error:
            messagebox.showerror(t("win.start_failed"), str(error))
            self.start_probe()
            return
        self.screen = "recording"
        self.header_band.configure(padx=8, pady=4)
        self.header_title.configure(font=(FONT, 12, "bold"))
        self.header_subtitle.pack_forget()
        self.timer.configure(font=(FONT, 12, "bold"))
        self.page_row.configure(padding=(8, 3, 8, 2))
        self.status.configure(padx=6, pady=1)
        self.back_bar.pack_forget()
        self.setup_frame.pack_forget()
        self.interface_box.pack_forget()  # the interface language is chosen before the recording
        self.text_frame.pack_forget()
        self.meters_frame.pack(fill="x", padx=8, pady=(0, 3))
        # Packed from the bottom first, so the buttons stay visible however long the text is.
        self.controls_frame.pack(side="bottom", fill="x", padx=8, pady=(0, 5))
        if live_enabled:
            self.transcript_view_button.pack(side="left")
        self.root.minsize(480, 1)
        self.fit_height(compact=True)
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.mark_set("draft", "end-1c")
        self.text.mark_gravity("draft", "left")  # the draft is typed after it, the mark stays put
        self.text.configure(state="disabled")
        self.status.configure(text=t("win.recording"), foreground=RED)
        set_icon(self.root, recording=True)
        self.folder = folder
        if self.video_on.get() and screen_video.supported():
            self.start_video()
        if not live_enabled:
            return
        target, name = self.targets[self.translate_to.current()]
        if target and not translator.translatable(language):
            target = None
            self.add_info(t("win.translate_unsupported"))
        if target:
            self.add_translation_column(name)
            self.live_translator = translator.LiveTranslator(
                target, language, os.path.join(folder, f"meeting.live.{target}.txt"),
                on_result=lambda *result: self.events.put(("translated", result)),
                on_info=lambda message: self.events.put(("translation_info", message)))
            self.live_translator.start()

    def recording_video(self) -> bool:
        return bool(self.videos) and self.videos[-1].running

    def toggle_video(self) -> None:
        """The button during the recording: starts a new piece of screen video, or stops this one."""
        if not self.session or self.session.stopping.is_set():
            return
        if self.recording_video():
            self.videos[-1].stop()
            self.video_button.configure(text=t("win.video_start"))
            self.video_note.configure(text=t("win.video_saved", n=len(self.videos)), foreground=GREY)
            self.add_info(t("win.video_stopped", time=tool.format_clock(self.session.seconds)))
        else:
            self.start_video()

    def start_video(self) -> None:
        """A piece of screen video next to the recording; when it fails, the meeting goes on without it."""
        recorder = screen_video.ScreenRecorder(
            self.folder, len(self.videos) + 1,
            on_error=lambda error: self.events.put(("video_failed", error)))

        def started():
            # The video's first frame belongs to this moment of the recording (and the transcript).
            recorder.offset = self.session.seconds
            self.events.put(("video", recorder.offset))

        recorder.on_started = started
        try:
            recorder.start()
        except OSError as error:
            self.add_info(t("win.video_failed", error=error))
            return
        self.videos.append(recorder)
        self.video_button.configure(text=t("win.video_stop"))

    def take_screenshot(self) -> None:
        """The chosen screen at this moment of the recording. If this window covers that screen,
        it steps aside for a moment so the screenshot shows the call, not this window."""
        if not self.session or self.session.stopping.is_set():
            return
        seconds = self.session.seconds
        path = screenshots.new_path(self.folder, seconds)
        open(path + ".partial", "wb").close()  # reserves the name until the PNG is written
        rect, hide = None, True
        if self.screens:
            rect = self.screens[self.screen_choice.current()][1]
            hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id())
            hide = screenshots.overlaps(rect, screenshots.window_rect(hwnd))
        self.shot_button.configure(state="disabled")
        if hide:
            self.root.withdraw()
        self.root.after(350 if hide else 0, lambda: self.capture_screen(rect, path, seconds, hide))

    def capture_screen(self, rect, path: str, seconds: float, hidden: bool) -> None:
        try:
            if rect is None:
                subprocess.run(["/usr/sbin/screencapture", "-x", "-m", "-t", "png", path + ".partial"],
                               check=True, timeout=5, capture_output=True, text=True)
                if not os.path.getsize(path + ".partial"):
                    raise OSError(t("win.shot_permission"))
                os.replace(path + ".partial", path)
            else:
                pixels = screenshots.capture(rect)
                saver = threading.Thread(target=screenshots.save_png, args=(pixels, path), daemon=True)
                saver.start()
                self.shot_savers.append(saver)
        except Exception as error:
            if os.path.exists(path + ".partial"):
                os.remove(path + ".partial")
            self.root.after_idle(lambda failure=error: messagebox.showwarning(
                t("win.shot"), t("win.shot_failed", error=failure), parent=self.root))
            return
        finally:
            if hidden:
                self.root.deiconify()
            self.shot_button.configure(state="normal")
        self.shot_count += 1
        self.shot_note.configure(text=t("win.shots_count", n=self.shot_count))
        self.pending_shots.append((seconds, path))
        if not self.text_frame.winfo_manager():
            self.fit_height(compact=True)

    def add_shot_marks(self, before: float | None) -> None:
        """The marks of the screenshots taken before `before` (all when None), as their own lines
        after the paragraph that was being said."""
        while self.pending_shots and (before is None or self.pending_shots[0][0] < before):
            seconds, path = self.pending_shots.pop(0)
            tag = f"shot{self.shot_count}_{int(seconds * 1000)}"
            self.text.tag_bind(tag, "<Button-1>", lambda _e, p=path: tool.open_path(p))
            self.text.tag_bind(tag, "<Enter>", lambda _e: self.text.configure(cursor="hand2"))
            self.text.tag_bind(tag, "<Leave>", lambda _e: self.text.configure(cursor=""))
            gap = "\n\n" if self.text.compare("draft", ">", "1.0") else ""
            self.append_final(gap, (), f"📷 {tool.format_clock(seconds)}", ("shot", tag))

    def set_levels(self, microphone: float, computer: float) -> None:
        self.levels = (max(microphone, self.levels[0] * 0.6), max(computer, self.levels[1] * 0.6))

    def stop(self) -> None:
        if not self.session or self.session.stopping.is_set():
            return  # a second click while stopping does nothing
        if not ask_yes_no(self.root, t("win.recording_title"), t("win.stop_question"), default=False):
            return
        self.stop_button.configure(text=t("win.stopping_short"), state="disabled")
        for recorder in self.videos:
            recorder.stop()
        self.status.configure(text=t("win.stopping"), foreground=GREY)
        if not self.live_transcription.get():
            self.stop_stage_phrases.configure(text=t("win.stage_save_recording"))
        if self.text_frame.winfo_manager():
            self.stopping_overlay.place(in_=self.text_frame, relx=0.5, rely=0.5, anchor="center")
        else:
            self.stopping_overlay.pack(fill="x", padx=14, pady=(4, 8))
            self.fit_height(compact=True)
        self.stopping_overlay.lift()
        if self.live_translator:
            self.stop_stage_translation.pack(fill="x", pady=2, before=self.stopping_progress)
        else:
            self.stop_stage_translation.pack_forget()
        if self.videos:
            self.stop_stage_video.pack(fill="x", pady=2, before=self.stopping_progress)
        else:
            self.stop_stage_video.pack_forget()
        self.stopping_progress.start(12)
        self.root.update_idletasks()
        threading.Thread(target=self.finish_session, daemon=True).start()

    def finish_session(self) -> None:
        try:
            self.session.stop()
            if self.live_translator:
                self.events.put(("stopping_stage", "translation"))
                self.live_translator.finish()  # translates what is still waiting
            if self.videos:
                self.events.put(("stopping_stage", "video"))
                self.finish_video()
            for saver in self.shot_savers:
                saver.join()
            if self.shot_count and self.live_transcription.get():
                folder = os.path.dirname(self.session.txt_path)
                screenshots.write_markdown_for(
                    [self.session.txt_path] + [os.path.join(folder, f"meeting.live.{code}.txt")
                                               for code in translator.LANGUAGES],
                    report=lambda line: print(line, flush=True))
            self.events.put(("stopped", None))
        except Exception as error:
            import traceback
            traceback.print_exc()
            self.events.put(("stop_failed", str(error)))
        finally:
            self.session.stopping.set()

    # --- text -------------------------------------------------------------------------------------

    def at_end(self) -> bool:
        return self.following_end(self.text)

    def scroll_to_end(self) -> None:
        self.following[str(self.text)] = True
        self.text.see("end")
        self.to_end.place_forget()

    # The mark "draft" sits where the final text ends; everything after it is the draft. Final
    # text is added by removing the draft, appending at the end and moving the mark there.

    def append_final(self, *chunks_and_tags) -> None:
        follow = self.at_end()
        self.text.configure(state="normal")
        self.text.delete("draft", "end-1c")
        self.text.insert("end-1c", *chunks_and_tags)
        self.text.mark_set("draft", "end-1c")
        self.text.configure(state="disabled")
        self.after_insert(follow)

    def add_final(self, start: float, end: float, label: str | None, text: str) -> None:
        new_paragraph = (self.last_end is None or label != self.last_label
                         or start - self.last_end >= PARAGRAPH_PAUSE
                         or start - self.paragraph_start >= PARAGRAPH_LONGEST)
        if self.live_translator:
            self.live_translator.add(start, label, text, new_paragraph, self.label_tag(label) if label else None)
        if new_paragraph:
            self.add_shot_marks(before=start)
            gap = "\n\n" if self.text.compare("draft", ">", "1.0") else ""
            name = (f"{label}: ", (self.label_tag(label),)) if label else ("", ())
            self.append_final(gap, (), f"[{tool.format_clock(start)}]  ", ("time",), *name, text, ())
            self.paragraph_start = start
        else:
            self.append_final(" " + text, ())
        self.last_end, self.last_label = end, label
        self.mark_mentions(start, label, text)
        self.render_drafts()

    # --- being addressed (mentions.py) ----------------------------------------------------------------

    def is_mine(self, label: str | None) -> bool:
        return bool(label) and self.label_tag(label) == "me"

    def checks(self, label: str | None) -> bool:
        """Whether a phrase is checked for mentions: the other side always, your microphone only
        with "also my microphone"."""
        return bool(self.mention) and (not self.is_mine(label) or self.mention_mic.get())

    def mark_mentions(self, start: float, label: str | None, text: str) -> None:
        """Highlights the names in the text just added (it ends where the draft begins), marks the
        paragraph, lists it and announces it. Your own words are not checked."""
        spans = self.mention.spans(text) if self.checks(label) else []
        if not spans:
            return
        begin = self.text.index(f"draft - {len(text)} chars")
        for a, b in spans:
            self.text.tag_add("mention", f"{begin} + {a} chars", f"{begin} + {b} chars")
        self.text.tag_add("mention_para", f"{begin} linestart", f"{begin} lineend")
        number = len(self.mention_list)
        self.text.mark_set(f"mention{number}", f"{begin} linestart")
        self.text.mark_gravity(f"mention{number}", "left")
        self.mention_list.append((start, label, text))
        self.update_mention_counter()
        self.alert_mention(start, label, text, jump_to=number)

    def check_draft_mention(self, label: str | None, text: str) -> None:
        """The draft shows a phrase seconds after it is said, long before the final text: an
        early alert, while the person is still waiting for an answer."""
        if self.checks(label) and self.mention.spans(text):
            self.alert_mention(self.session.seconds if self.session else 0, label, text, jump_to=None)

    def alert_mention(self, seconds: float, label: str | None, text: str, jump_to: int | None) -> None:
        """One alert per 45 seconds: the draft and then the final text of the same phrase (which
        comes 20-30 seconds later), or a name said twice in a row, are one mention. The final text
        of an alert already shown makes its "Show" lead there."""
        now = time.monotonic()
        if now - self.mention_alerted < 45:
            if jump_to is not None and self.mention_banner_jump is None and self.mention_banner.winfo_manager():
                self.mention_banner_jump = jump_to
            return
        self.mention_alerted = now
        quote = text if len(text) <= 120 else "…" + text[-117:]
        who = f"{label}: " if label else ""
        message = t("win.mention_alert", time=tool.format_clock(seconds), quote=f"{who}{quote}")
        self.mention_banner_text.configure(text=message)
        self.mention_banner_jump = jump_to
        if not self.mention_banner.winfo_manager():
            self.mention_banner.pack(fill="x", pady=(0, 6), before=self.panes)
        if self.mention_banner_timer:
            self.root.after_cancel(self.mention_banner_timer)
        self.mention_banner_timer = self.root.after(15000, self.mention_banner.pack_forget)
        if self.mention_sound.get():
            play_alert_sound(self.root)
        notify(self.root, t("win.mention_title"), message, None)  # only when the window is not in front

    def update_mention_counter(self) -> None:
        count = len(self.mention_list)
        self.mention_counter.configure(text=(theme.glyph("bell") + "  " if theme.ICON_FONT else "") +
                                       t("win.mention_count", n=count))
        if count and not self.mention_counter.winfo_manager():
            self.mention_counter.pack(side="left")

    def jump_to_mention(self, number: int | None = None) -> None:
        """Shows a mention in the text: the given one, or the next one after the last shown."""
        if not self.mention_list:
            self.scroll_to_end()
            return
        if number is None:
            number = (self.mention_shown + 1) % len(self.mention_list)
        self.mention_shown = number
        # New text must not pull the view away from the mention; "To the end" goes back.
        self.following[str(self.text)] = False
        self.text.see(f"mention{number}")
        self.to_end.place(relx=1.0, rely=1.0, x=-30, y=-12, anchor="se")
        self.mention_banner.pack_forget()

    def add_translation(self, start: float, label: str | None, text: str, new_paragraph: bool, tag) -> None:
        """A translated phrase in the second column, in the paragraphs of the original."""
        widget = self.translation_text
        if widget is None:
            return
        follow = self.following_end(widget)
        widget.configure(state="normal")
        if new_paragraph:
            gap = "\n\n" if widget.index("end-1c") != "1.0" else ""
            name = (f"{label}: ", (tag or "others",)) if label else ("", ())
            widget.insert("end-1c", gap, (), f"[{tool.format_clock(start)}]  ", ("time",), *name, text, ())
        else:
            widget.insert("end-1c", " " + text)
        if self.checks(label):
            begin = widget.index(f"end-1c - {len(text)} chars")
            for a, b in self.mention.spans(text):
                widget.tag_add("mention", f"{begin} + {a} chars", f"{begin} + {b} chars")
        widget.configure(state="disabled")
        if follow:
            widget.see("end")
            widget.after_idle(lambda: self.following_end(widget) and widget.see("end"))

    def add_translation_info(self, message: str) -> None:
        widget = self.translation_text
        if widget is None:
            return
        widget.configure(state="normal")
        widget.insert("end-1c", ("\n" if widget.index("end-1c") != "1.0" else "") + f"({message})\n", ("info",))
        widget.configure(state="disabled")
        widget.see("end")

    def label_tag(self, label: str) -> str:
        """Blue for you; a colour of its own for every voice of the other side ("Собеседник 2")."""
        mine = live.STREAM_LABELS.get(self.session.language or "", ("You",))[0] if self.session else ""
        if label == mine:
            return "me"
        number = label.rsplit(" ", 1)[-1]
        return f"voice{(int(number) - 1) % len(VOICE_COLOURS)}" if number.isdigit() else "others"

    def set_draft(self, label: str | None, text: str) -> None:
        self.drafts[label] = text.rstrip(" .…")
        self.check_draft_mention(label, text)
        self.render_drafts()

    def render_drafts(self) -> None:
        follow = self.at_end()
        self.text.configure(state="normal")
        self.text.delete("draft", "end-1c")
        self.text.configure(state="disabled")
        shown = [(f"{label}: " if label else "") + text for label, text in self.drafts.items() if text]
        if shown:
            self.draft_bar.configure(text=t("win.draft", text="  ·  ".join(shown)))
            if not self.draft_bar.winfo_manager():
                self.draft_bar.pack(side="bottom", fill="x", pady=(6, 0))
        else:
            self.draft_bar.pack_forget()
        if follow:
            self.root.update_idletasks()  # the text area takes its new height before scrolling
        self.after_insert(follow)

    def show_mic_warning(self, silent: bool, message: str | None = None) -> None:
        follow = self.at_end()
        if silent:
            sources = self.session.sources if self.session else []
            recorded = next((s.device.name for s in sources if not s.loopback), "—")
            self.mic_warning.configure(
                text=message or t("win.mic_warning") + "\n" + t("win.mic_recorded", name=recorded))
            self.mic_warning.grid(row=2, column=0, columnspan=3, sticky="we", pady=(4, 2))
        else:
            self.mic_warning.grid_remove()
        if not self.text_frame.winfo_manager():
            self.fit_height(compact=True)
            return
        self.root.update_idletasks()  # the text area changes height; keep following the end
        if follow:
            self.text.see("end")

    def add_info(self, message: str) -> None:
        if self.screen == "recording" and not self.text_frame.winfo_manager():
            self.recording_note.configure(text=message)
            self.recording_note.grid(row=3, column=0, columnspan=3, sticky="w", pady=(4, 0))
            self.fit_height(compact=True)
            return
        self.append_final(f"\n({message})\n", ("info",))
        self.render_drafts()

    def after_insert(self, follow: bool) -> None:
        if follow:
            self.text.see("end")
            # Once a draft or a banner that just appeared has taken its room, the end again.
            self.text.after_idle(lambda: self.following_end(self.text) and self.text.see("end"))
        else:
            self.to_end.place(relx=1.0, rely=1.0, x=-30, y=-12, anchor="se")

    def copy_text(self) -> None:
        self.root.clipboard_clear()
        self.root.clipboard_append(self.text.get("1.0", "draft"))

    def open_folder(self) -> None:
        folder = getattr(self, "folder", None) or self.base_folder
        if os.path.isdir(folder):
            tool.open_path(folder)

    # --- after the meeting ------------------------------------------------------------------------

    def show_after(self) -> None:
        if self.after_frame is not None:
            return
        self.stopping_progress.stop()
        self.stopping_overlay.place_forget()
        self.stopping_overlay.pack_forget()
        file_mode = self.files is not None
        compact = not file_mode and not self.live_transcription.get()
        self.root.minsize(640, 400)
        media = [path for path in self.files if os.path.isfile(path) and not path.lower().endswith(".txt")] if file_mode else []
        self.screen = "results"
        self.header_band.configure(padx=8, pady=5)
        self.header_title.configure(font=(FONT, 14, "bold"))
        self.header_subtitle.pack(anchor="w", pady=(1, 0))
        self.timer.configure(font=(FONT, 15, "bold"))
        self.page_row.configure(padding=(8, 4, 8, 1))
        self.page_row.pack(fill="x", after=self.header_band)
        self.status.configure(padx=10, pady=3)
        self.home_frame.pack_forget()
        self.back_bar.pack_forget()
        self.setup_frame.pack_forget()
        self.meters_frame.pack_forget()
        self.interface_box.pack_forget()
        self.controls_frame.pack_forget()
        self.transcript_view_button.pack_forget()
        self.text_frame.pack_forget()
        if file_mode:
            self.status.configure(text=t("win.files_chosen", count=len(self.files)), foreground=GREEN)
            self.text.configure(state="normal")
            self.text.delete("1.0", "end")  # no "the meeting text will appear here"
            self.text.configure(state="disabled")
        else:
            seconds = self.session.seconds
            self.status.configure(text=t("win.stopped", length=tool.format_clock(seconds)), foreground=GREEN)
            live.release_model(self.model)
            self.model = self.session.model = None
            folder = os.path.dirname(self.session.wav_path)
            add_recent("live", os.path.basename(folder), folder)
            if getattr(self, "mention_list", None):
                try:
                    mentions.write_list(os.path.join(folder, "mentions.txt"), self.mention_list,
                                        self.mention.names, tool.format_clock)
                except OSError as error:
                    print(f"mentions.txt not written: {error}", flush=True)
            self.mention_counter.pack_forget()
            self.mention_banner.pack_forget()
        self.timer.configure(text="")
        gc.collect()

        frame = ttk.LabelFrame(self.root, padding=5)
        frame.configure(labelwidget=heading(frame, "page" if file_mode else "results",
                                            (t("win.files_after") if file_mode else t("win.after")).strip()))
        self.after_frame = frame
        set_icon(self.root, recording=False)
        if self.pending_update:
            pending, self.pending_update = self.pending_update, None
            self.root.after(100, lambda result=pending: self.show_update_result(*result))
        # Pack the footer before the large settings frame. Tk allocates packed widgets in packing
        # order, so primary actions remain visible even at the minimum window height.
        footer = ttk.Frame(self.root)
        self.after_footer = footer
        footer.pack(side="bottom", fill="x", padx=8, pady=(0, 6))
        ttk.Button(footer, text=t("win.close"), command=self.on_close).pack(side="right")
        self.new_recording_button = ttk.Button(
            footer, text=t("win.back_to_start") if file_mode else t("win.new_recording"),
            command=self.new_recording)
        self.new_recording_button.pack(side="right", padx=(0, 8))
        frame.pack(fill="x", padx=8, pady=(0, 4))
        # The processing log, under "Details": shown on request and when something failed.
        self.log_frame, self.log_text = self.text_column(self.root)
        self.log_text.configure(font=(FONT, 9), foreground=C.text, height=10, state="disabled")
        if not file_mode and not compact:
            self.text_frame.pack(fill="both", expand=True, padx=8, pady=(0, 4))
        if file_mode:
            line = ttk.Frame(frame)
            line.grid(row=0, column=0, columnspan=3, sticky="ew")
            self.file_heading = ttk.Label(line, font=(FONT, 10, "bold"), wraplength=480, justify="left")
            self.file_heading.pack(side="left", anchor="w")
            self.update_file_heading()
            self.change_files_button = ttk.Button(
                line, text=t("win.change_files"), command=lambda: self.open_files(self.ask_files()))
            self.change_files_button.pack(side="right", anchor="n")
        else:
            saved_message = (t("win.live_saved", path=self.session.txt_path) if self.live_transcription.get()
                             else t("win.recording_saved", path=self.session.wav_path))
            ttk.Label(frame, text=saved_message, style="Note.TLabel",
                      wraplength=650).grid(row=0, column=0, columnspan=3, sticky="w")
        ttk.Label(frame, text=t("win.files_intro") if file_mode else t("win.after_intro"),
                  wraplength=650).grid(row=1, column=0, columnspan=3, sticky="w", pady=(6, 10))
        presets = ttk.Frame(frame)
        presets.grid(row=2, column=0, columnspan=3, sticky="w", pady=(0, 6))
        self.processing_advanced = False
        self.preset_buttons = []
        for preset in ("text", "translation", "summary"):
            label = t("win.preset_" + preset)
            if file_mode and not media:
                if preset == "text":
                    continue
                label = t("win.preset_only_" + preset)
            button = ttk.Button(presets, text=label, command=lambda selected=preset: self.apply_processing_preset(selected))
            button.pack(side="left", padx=(0, 6))
            self.preset_buttons.append(button)
        self.after_advanced_button = ttk.Button(presets, command=self.toggle_processing_advanced)
        self.after_advanced_button.pack(side="left")

        # The processing chosen last time is offered again; the AI steps once an AI is found.
        last = self.load_ui_settings("after")
        self.wanted_ai = {key: last.get(key) == "1" for key in ("check", "check_translation", "summary")}
        self.redo = tk.BooleanVar(value=bool(media) if file_mode else True)
        self.split = tk.BooleanVar(value=last.get("split") == "1")
        self.count = tk.StringVar(value=last.get("count", "0") if last.get("count", "0").isdigit() else "0")
        self.check = tk.BooleanVar(value=False)
        self.summary = tk.BooleanVar(value=False)
        self.delete_sound = tk.BooleanVar(value=False)
        self.redo_box = ttk.Checkbutton(frame, text=t("win.redo"), variable=self.redo, command=self.refresh_after)
        self.file_language = None
        if not file_mode and self.live_transcription.get():
            self.redo_box.grid(row=3, column=0, columnspan=3, sticky="w", pady=2)
        elif media:
            # A recording is always transcribed; only its language is asked (as at the start).
            line = ttk.Frame(frame)
            line.grid(row=3, column=0, columnspan=3, sticky="w", pady=2)
            ttk.Label(line, text=t("win.file_language")).pack(side="left")
            self.file_language = ttk.Combobox(line, state="readonly", width=34,
                                              values=[name for _, name in self.languages])
            # Detected by default: the language of the last live meeting says nothing about a
            # recording from elsewhere, and a wrong one makes Whisper translate instead.
            self.file_language.current(0)
            self.file_language.pack(side="left", padx=6)
        elif file_mode:
            ttk.Label(frame, text=t("win.transcripts_only"), style="Note.TLabel", wraplength=650).grid(
                row=3, column=0, columnspan=3, sticky="w", pady=2)
        call = len(self.session.streams) >= 2 if hasattr(self.session, "streams") else False
        self.is_call = call  # a call has "Вы" / "Собеседники" labels even without the separation
        self.split_box = ttk.Checkbutton(
            frame, text=t("win.split_call") if call else t("win.split"), variable=self.split,
            command=self.refresh_after)
        self.split_box.grid(row=4, column=0, sticky="w", padx=(22, 0), pady=2)
        self.count_box = ttk.Spinbox(frame, from_=0, to=20, width=4, textvariable=self.count)
        self.count_box.grid(row=4, column=1, sticky="w", pady=2)
        ttk.Label(frame, text=t("win.count_note_call") if call else t("win.count_note"),
                  style="Note.TLabel").grid(row=4, column=2, sticky="w", padx=6)
        self.check_box = ttk.Checkbutton(frame, text=t("win.check"),
                                         variable=self.check, command=self.refresh_after)
        self.check_box.grid(row=5, column=0, columnspan=3, sticky="w", padx=(22, 0), pady=2)
        live_target = self.live_translator.target if self.live_translator else None
        # A meeting translated while it ran is translated again from the better transcript.
        self.translate = tk.BooleanVar(value=bool(live_target) or last.get("translate") == "1")
        live_target = live_target or last.get("target")
        self.check_translation = tk.BooleanVar(value=False)
        line = ttk.Frame(frame)
        line.grid(row=6, column=0, columnspan=3, sticky="w", pady=(8, 2))
        self.translate_box = ttk.Checkbutton(line, text=t("win.after_translate"), variable=self.translate,
                                             command=self.refresh_after)
        self.translate_box.pack(side="left")
        self.after_targets = ui_text.meeting_languages()[:3]
        self.after_target = ttk.Combobox(line, state="readonly", width=16,
                                         values=[name for _, name in self.after_targets])
        self.after_target.current(next((i for i, (code, _) in enumerate(self.after_targets)
                                        if code == live_target), 0))
        self.after_target.bind("<<ComboboxSelected>>", lambda _event: self.refresh_after())
        self.after_target.pack(side="left", padx=6)
        ttk.Label(line, text=t("win.translate_local"), style="Note.TLabel").pack(side="left", padx=4)
        self.check_translation_box = ttk.Checkbutton(frame, text=t("win.check_translation"),
                                                     variable=self.check_translation, command=self.refresh_after)
        self.check_translation_box.grid(row=7, column=0, columnspan=3, sticky="w", padx=(22, 0), pady=2)
        self.summary_row = ttk.Frame(frame)
        self.summary_row.grid(row=8, column=0, columnspan=2, sticky="w", pady=(8, 2))
        self.summary_box = ttk.Checkbutton(self.summary_row, text=t("win.summary"), variable=self.summary,
                                           command=self.refresh_after)
        self.summary_box.pack(side="left")
        self.summary_language = ttk.Combobox(
            self.summary_row, state="disabled", width=28,
            values=(t("win.summary_original"), t("win.summary_translated", language=self.after_target.get())))
        self.summary_language.current(1 if last.get("summary_language") == "translation" else 0)
        self.summary_language.bind("<<ComboboxSelected>>", lambda _event: self.refresh_after())
        self.summary_language.pack(side="left", padx=(6, 0))
        # With one AI ready, the other one can still be connected (the wizard opens on it).
        self.other_ai_link = tk.Label(frame, text=t("win.install_other"), font=(FONT, 9, "underline"),
                                      foreground=C.link, cursor="hand2", takefocus=True)
        for sequence in ("<Button-1>", "<Return>", "<space>"):
            self.other_ai_link.bind(sequence, lambda _event: self.show_ai_install())
        self.other_ai_link.grid(row=8, column=2, sticky="e", pady=(8, 2))

        self.ai_row = ttk.Frame(frame)
        self.ai_row.grid(row=9, column=0, columnspan=3, sticky="w", padx=(22, 0), pady=(4, 2))
        ttk.Label(self.ai_row, text=t("win.ai")).pack(side="left")
        self.ai_choice = ttk.Combobox(self.ai_row, state="disabled", width=43)
        self.ai_choice.pack(side="left", padx=6)
        self.ai_note = ttk.Label(frame, text=t("win.searching"), style="Note.TLabel", wraplength=650)
        self.ai_note.grid(row=10, column=0, columnspan=3, sticky="w", padx=(22, 0))
        self.path_row = ttk.Frame(frame)
        ttk.Label(self.path_row, text=t("win.path"), wraplength=635).pack(anchor="w")
        entry_line = ttk.Frame(self.path_row)
        entry_line.pack(anchor="w", pady=(2, 0))
        self.path_entry = ttk.Entry(entry_line, width=46)
        self.path_entry.pack(side="left")
        self.try_button = ttk.Button(entry_line, text=t("win.try_path"), command=self.try_path)
        self.try_button.pack(side="left", padx=6)
        self.ai_warning = ttk.Label(frame, foreground=RED, wraplength=650, text=t("win.ai_rules"))
        self.ai_warning.grid(row=12, column=0, columnspan=3, sticky="w", padx=(22, 0), pady=(2, 4))
        # Without any usable AI its options are hidden; this says what to install instead.
        self.ai_state = "searching"  # then "ready" or "none"
        self.no_ai_panel = tk.Frame(frame, background=C.warn_bg, padx=10, pady=8)
        tk.Label(self.no_ai_panel, text=t("win.no_ai_install"), background=C.warn_bg, foreground=C.warn_text,
                 font=(FONT, 9), justify="left", anchor="w", wraplength=635).pack(anchor="w", fill="x")
        self.no_ai_reasons = tk.Label(self.no_ai_panel, background=C.warn_bg, foreground=C.warn_text,
                                      font=(FONT, 9), justify="left", anchor="w", wraplength=635)
        buttons = tk.Frame(self.no_ai_panel, background=C.warn_bg)
        buttons.pack(anchor="w", pady=(6, 0), side="bottom")
        self.search_again_button = ttk.Button(buttons, text=t("win.search_again"), command=self.search_ai)
        self.search_again_button.pack(side="left")
        if ai_install.GUIDES:  # Windows and macOS: the steps, with a button that runs them
            ttk.Button(buttons, text=t("win.install_ai"), command=self.show_ai_install).pack(
                side="left", padx=(6, 0))

        self.delete_box = ttk.Checkbutton(frame, text=t("win.delete_sound"), variable=self.delete_sound)
        if not file_mode:  # someone else's recording is never deleted from here
            self.delete_box.grid(row=13, column=0, columnspan=3, sticky="w", pady=(8, 2))
        self.extra_processing_widgets = frame.grid_slaves(row=4) + frame.grid_slaves(row=13)
        buttons = ttk.Frame(frame)
        buttons.grid(row=14, column=0, columnspan=3, sticky="w", pady=(10, 0))
        self.run_button = ttk.Button(buttons, text=t("win.run"), style="Big.Accent.TButton",
                                     command=self.run_processing)
        self.run_button.pack(side="left")
        # Takes the place of Run while the processing runs.
        self.cancel_button = ttk.Button(buttons, text=t("win.cancel"), style="Big.TButton",
                                        command=self.cancel_processing)
        self.folder_button = ttk.Button(buttons, text=t("win.open_folder"), command=self.open_folder)
        self.folder_button.pack(side="left", padx=(12, 0))
        # The texts with screenshots (Markdown) as HTML with the pictures inside, for any browser.
        self.export_button = ttk.Button(buttons, text=t("win.export_html"), command=self.export_html)
        if not file_mode:  # screenshots exist only for recordings made here
            self.export_button.pack(side="left", padx=(6, 0))
        ttk.Label(frame, text=t("win.processing_estimate"), style="Note.TLabel", wraplength=650).grid(
            row=15, column=0, columnspan=3, sticky="w", pady=(6, 0))
        # While it runs: the chosen steps with their state, instead of the raw log.
        self.processing_panel = ttk.Frame(frame)
        ttk.Label(self.processing_panel, text=t("win.processing_visible"), font=(FONT, 10, "bold")).pack(
            anchor="w", pady=(0, 4))
        self.step_file = ttk.Label(self.processing_panel, text="", style="Note.TLabel")
        self.steps_box = ttk.Frame(self.processing_panel)
        self.steps_box.pack(anchor="w", fill="x", pady=(2, 6))
        self.processing_progress = ttk.Progressbar(self.processing_panel, mode="indeterminate", length=520)
        self.processing_progress.pack(fill="x")
        line = ttk.Frame(self.processing_panel)
        line.pack(fill="x", pady=(4, 0))
        self.step_eta = ttk.Label(line, text="", style="Note.TLabel")
        self.step_eta.pack(side="left")
        self.details_buttons = [ttk.Button(line, text=t("win.details_show"), command=self.toggle_details)]
        self.details_buttons[0].pack(side="right")
        # When it is done: the results first, with the main text as the primary action.
        frame.columnconfigure(2, weight=1)  # the results panel spans the whole width
        self.done_panel = tk.Frame(frame, background=C.success_bg, highlightbackground=C.success_border,
                                   highlightthickness=1, padx=14, pady=12)
        self.queue_finished = False
        self.queue_rows = {}
        self.queue_current = None
        self.queue_panel = ttk.Frame(frame)
        self.queue_list = ttk.Treeview(self.queue_panel, columns=("status",), show="tree", height=4)
        self.queue_list.column("#0", width=360)
        self.queue_list.column("status", width=155, stretch=False)
        scroll = ttk.Scrollbar(self.queue_panel, orient="vertical", command=self.queue_list.yview)
        self.queue_list.configure(yscrollcommand=scroll.set)
        self.queue_list.grid(row=0, column=0, sticky="ew")
        scroll.grid(row=0, column=1, sticky="ns")
        self.queue_panel.columnconfigure(0, weight=1)
        self.queue_remove = ttk.Button(self.queue_panel, text=t("queue.remove"), command=self.remove_queue_files)
        self.queue_list.bind("<<TreeviewSelect>>", self.refresh_queue_remove)
        self.queue_retry = ttk.Button(self.queue_panel, text=t("queue.retry"), command=self.retry_queue_file)
        if len(self.files or []) > 1:
            self.queue_panel.grid(row=18, column=0, columnspan=3, sticky="ew", pady=(4, 0))
        self.steps = []
        self.refresh_export()
        self.search_ai()
        self.fit_height(compact=True)

    def update_file_heading(self) -> None:
        if self.history_item is not None:
            title = self.history_item["name"]
        elif len(self.files) == 1:
            title = os.path.basename(self.files[0])
        else:
            title = t("queue.title")
        self.file_heading.configure(text=title)

    def refresh_queue_remove(self, _event=None) -> None:
        removable = not self.processing and not self.queue_finished and (
            0 < len(self.queue_list.selection()) < len(self.files or []))
        self.queue_remove.configure(state="normal" if removable else "disabled")

    def remove_queue_files(self) -> None:
        selected = set(self.queue_list.selection())
        remaining = [path for path in self.files if self.queue_rows.get(path) not in selected]
        if self.processing or self.queue_finished or not remaining:
            return
        self.files = remaining
        self.folder = os.path.dirname(self.files[0])
        if all(path.lower().endswith(".txt") for path in self.files):
            self.redo.set(False)
        self.update_file_heading()
        self.refresh_after()

    def queue_inputs(self) -> list[str]:
        text_actions = self.check.get() or self.translate.get() or self.summary.get()
        return [path for path in (self.files or []) if (
            text_actions if path.lower().endswith(".txt") else self.redo.get() or text_actions)]

    def reset_queue(self, inputs) -> None:
        self.queue_list.delete(*self.queue_list.get_children())
        self.queue_retry.grid_remove()
        self.queue_current = None
        self.queue_rows = {
            path: self.queue_list.insert("", "end", text=os.path.basename(path),
                                         values=(t("queue.waiting" if path in inputs else "queue.no_action"),))
            for path in (self.files or []) if self.queue_panel.winfo_manager()
        }

    def retry_queue_file(self) -> None:
        selected = self.queue_list.selection()
        for path, row in self.queue_rows.items():
            if row in selected and self.queue_list.item(row, "values") == (t("queue.failed"),):
                self.open_files([path])
                return

    def search_ai(self) -> None:
        """Looks for installed and logged-in AIs in the background (also "Search again")."""
        self.ai_state = "searching"
        self.ai_note.configure(text=t("win.searching"))
        self.search_again_button.configure(state="disabled")
        self.refresh_after()
        threading.Thread(target=lambda: self.events.put(
            ("ai", ai_engines.verify_engines(ai_engines.find_engines()))), daemon=True).start()

    def refresh_after(self) -> None:
        if self.processing or self.folded:
            return  # locked until it ends; folded while the results are shown
        redo = self.redo.get()
        source_missing = self.history_item is not None and (
            not self.history_source_valid or not os.path.isfile(self.files[0]))
        self.run_button.configure(state="disabled" if source_missing else "normal")
        for button in self.preset_buttons:
            button.configure(state="disabled" if source_missing else "normal")
        if source_missing:
            self.status.configure(text=t("home.source_missing"), foreground=GREY)
        self.split_box.configure(state="normal" if redo else "disabled")
        self.count_box.configure(state="normal" if redo and self.split.get() else "disabled")
        # The AI options are usable only with an AI ready; while it is looked for they wait greyed
        # out, and when there is none they are not offered at all (no_ai_panel says what to do).
        ai_ready = self.ai_state == "ready"
        advanced = self.processing_advanced
        self.after_advanced_button.configure(text=("▾  " if advanced else "▸  ") + t("win.advanced"))
        for widget in self.extra_processing_widgets:
            widget.grid() if advanced else widget.grid_remove()
        can_check = redo and (self.split.get() or getattr(self, "is_call", False))
        if not (can_check and ai_ready):
            self.check.set(False)
        self.check_box.configure(state="normal" if can_check and ai_ready else "disabled")
        translate = self.translate.get()
        summary_language = self.summary_language.current()
        self.summary_language.configure(
            values=(t("win.summary_original"), t("win.summary_translated", language=self.after_target.get())),
            state="readonly" if ai_ready and self.summary.get() else "disabled")
        self.summary_language.current(summary_language)
        translating_summary = ai_ready and self.summary.get() and summary_language == 1
        self.after_target.configure(state="readonly" if translate or translating_summary else "disabled")
        if not (translate and ai_ready):
            self.check_translation.set(False)
        self.check_translation_box.configure(state="normal" if translate and ai_ready else "disabled")
        if not ai_ready:
            self.summary.set(False)
        actions = tuple(action for action, enabled in (
            ("transcribe", redo), ("translate", translate), ("summary", self.summary.get())
        ) if enabled)
        key = "win.run_" + "_".join(actions) if actions else "win.run"
        self.run_button.configure(text=t(key))
        if self.files is not None and not self.queue_finished:
            inputs = self.queue_inputs()
            self.reset_queue(inputs)
            if self.queue_panel.winfo_manager():
                self.queue_remove.grid(row=1, column=0, sticky="w")
                self.refresh_queue_remove()
            if not source_missing:
                self.status.configure(text=t("queue.count", ready=len(inputs), skipped=len(self.files) - len(inputs)),
                                      foreground=GREY)
                self.run_button.configure(state="normal" if inputs else "disabled")
        self.summary_box.configure(state="normal" if ai_ready else "disabled")
        for box, visible in ((self.check_box, advanced), (self.check_translation_box, advanced),
                             (self.summary_row, advanced or self.summary.get())):
            box.grid() if visible and self.ai_state != "none" else box.grid_remove()
        missing = [engine for engine in ai_install.GUIDES if engine not in self.found_ai]
        if advanced and self.ai_state == "ready" and missing:
            self.other_ai_link.grid()
        else:
            self.other_ai_link.grid_remove()
        if advanced and self.ai_state == "none":
            self.no_ai_panel.grid(row=9, column=0, columnspan=3, sticky="ew", pady=(8, 2))
        else:
            self.no_ai_panel.grid_remove()
        needs_ai = self.check.get() or self.summary.get() or self.check_translation.get()
        searching = self.ai_state == "searching"
        for widget in (self.ai_row, self.ai_warning):
            widget.grid() if needs_ai else widget.grid_remove()
        # "Looking for AIs..." while searching; afterwards the notes (installed, not logged in).
        if searching or (needs_ai and self.ai_note.cget("text")):
            self.ai_note.grid()
        else:
            self.ai_note.grid_remove()
        if advanced and self.ai_state == "none":
            self.path_row.grid(row=11, column=0, columnspan=3, sticky="w", padx=(10, 0), pady=(2, 4))
        else:
            self.path_row.grid_remove()

    def toggle_processing_advanced(self) -> None:
        self.processing_advanced = not self.processing_advanced
        self.refresh_after()
        self.fit_height()

    def apply_processing_preset(self, preset: str) -> None:
        if preset == "summary" and self.ai_state != "ready":
            self.processing_advanced = True
            self.refresh_after()
            self.fit_height()
            if self.ai_state == "searching":
                messagebox.showinfo(t("win.wait_title"), t("win.wait"), parent=self.root)
            return
        self.wanted_ai = None
        if self.files is None:
            self.redo.set(True)
        for option in (self.split, self.check, self.check_translation, self.delete_sound):
            option.set(False)
        self.translate.set(preset == "translation")
        self.summary.set(preset == "summary")
        self.refresh_after()
        self.fit_height()

    def show_ai(self, found: dict, left_out: dict) -> None:
        """Only tools that are installed and logged in are offered; the others are named with
        what to do."""
        self.found_ai = found
        self.ai_keys = list(found)
        self.ai_choice.configure(values=[ai_engines.describe(e, found[e]) for e in self.ai_keys],
                                 state="readonly" if found and not self.processing else "disabled")
        notes = [t("ai.installed_but", title=ai_engines.title(e), reason=reason) for e, reason in left_out.items()]
        self.ai_state = "ready" if found else "none"
        self.search_again_button.configure(state="normal")
        if found:
            self.ai_choice.current(0)
            self.ai_note.configure(text="\n".join(notes))
            if self.wanted_ai:  # the AI steps chosen last time, once there is an AI for them
                self.check.set(self.wanted_ai["check"])
                self.check_translation.set(self.wanted_ai["check_translation"])
                self.summary.set(self.wanted_ai["summary"])
                self.wanted_ai = None
        else:
            # Installed but not logged in, for example: said in the panel, where it helps.
            self.ai_note.configure(text="")
            self.no_ai_reasons.configure(text="\n".join(notes))
            if notes:
                self.no_ai_reasons.pack(anchor="w", fill="x", pady=(6, 0))
            else:
                self.no_ai_reasons.pack_forget()
        self.refresh_after()

    def try_path(self) -> None:
        if not self.path_entry.get().strip():
            self.search_ai()  # nothing entered: look again for installed tools, in the background
            return
        result = ai_engines.classify(self.path_entry.get())
        if not result:
            messagebox.showwarning(t("win.not_found_title"), t("ai.path_wrong").strip())
            return
        usable, left_out = ai_engines.verify_engines(dict([result]))
        if not usable:
            messagebox.showwarning(t("win.not_logged_title"),
                                   t("win.found_but", title=ai_engines.title(result[0]), reason=left_out[result[0]]))
            return
        ai_engines.remember(*result)
        self.show_ai(usable, {})

    def show_ai_install(self) -> None:
        if self.ai_setup is not None and self.ai_setup.window.winfo_exists():
            self.ai_setup.window.lift()
            return
        # Straight to the AI that is not ready yet, when only one of the two is; else the choice.
        missing = [engine for engine in ai_install.GUIDES if engine not in self.found_ai]
        self.ai_setup = AiSetupDialog(self, missing[0] if len(missing) == 1 else None)

    def copy_command(self, command: str) -> None:
        self.root.clipboard_clear()
        self.root.clipboard_append(command)

    def run_processing(self) -> None:
        if self.history_item is not None and (not self.history_source_valid or not os.path.isfile(self.files[0])):
            messagebox.showwarning(t("win.title"), t("home.source_missing"), parent=self.root)
            return
        inputs = self.queue_inputs() if self.files is not None else None
        if self.files is not None and len(inputs) < len(self.files):
            messagebox.showinfo(t("queue.title"), t("queue.text_options"), parent=self.root)
            if not inputs:
                return
        if not (self.redo.get() or self.summary.get() or self.translate.get()):
            messagebox.showinfo(t("win.nothing_to_do_title"), t("win.nothing_to_do"))
            return
        if (self.check.get() or self.summary.get() or self.check_translation.get()) and not self.found_ai:
            if self.ai_note.cget("text") == t("win.searching"):
                messagebox.showinfo(t("win.wait_title"), t("win.wait"))
            else:
                messagebox.showwarning(t("win.no_ai_title"), t("win.no_ai_text"))
            return
        ai = self.ai_keys[self.ai_choice.current()] if self.found_ai else None
        if self.files is not None:
            # Results in a folder named after each recording, next to it (transcribe.py's default).
            argv = list(inputs) + ["--force"]
            if self.redo.get():
                if self.history_item is not None:
                    argv += ["--out-dir", self.history_item["folder"]]
                argv.append("--srt")
                language = self.languages[self.file_language.current()][0] if self.file_language else None
                if language:
                    argv += ["--language", language]
                if self.split.get():
                    count = self.count.get().strip()
                    argv += ["--speakers"] + ([count] if count.isdigit() and int(count) > 0 else [])
                if self.check.get():
                    argv.append("--check")
        elif self.redo.get():
            folder = os.path.dirname(self.session.wav_path)
            argv = [self.session.wav_path, "--srt", "--out-dir", folder, "--force"]
            if self.args.language:
                argv += ["--language", self.args.language]
            if self.split.get():
                count = self.count.get().strip()
                argv += ["--speakers"] + ([count] if count.isdigit() and int(count) > 0 else [])
            if self.check.get():
                argv.append("--check")
        else:
            argv = [self.session.txt_path, "--force"]
        if self.summary.get():
            argv.append("--summary")
            if self.summary_language.current() == 1:
                argv += ["--summary-language", self.after_targets[self.after_target.current()][0]]
            if self.files is None and getattr(self, "mention", None):
                argv += ["--about-me", ", ".join(self.mention.names)]
        if self.translate.get():
            argv += ["--translate", self.after_targets[self.after_target.current()][0]]
            if self.check_translation.get():
                argv.append("--check-translation")
        if ai:
            argv += ["--ai", ai]
        self.cancelled = False
        # Read here: Tk variables are not to be read from the thread that follows the processing.
        self.delete_after = self.delete_sound.get()
        self.save_ui_settings(self.chosen_processing(), section="after")
        self.reset_queue(inputs or [])
        for path, row in self.queue_rows.items():
            if path not in inputs:
                self.queue_list.set(row, "status", t("queue.skipped"))
        self.queue_remove.grid_remove()
        self.queue_finished = False
        self.build_steps()
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")
        self.processing_started = time.time()
        self.lock_after(True)
        self.status.configure(text=t("win.processing"), foreground=GREY)
        command = [sys.executable, os.path.join(TOOL_DIR, "transcribe.py")] + argv
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1", PYTHONUNBUFFERED="1")
        # Its own process group, so Stop also ends what it started (the venv's python.exe
        # launcher on Windows, an AI tool).
        extra = ({"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}
                 if os.name == "nt" else {"start_new_session": True})
        try:
            self.processing = subprocess.Popen(
                command, cwd=TOOL_DIR, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", bufsize=1, **extra)
        except OSError as error:
            self.events.put(("log", f"FAILED: {error}"))
            self.events.put(("processed", 1))
            return
        if inputs and self.history_item is None:
            for path in reversed(inputs):
                add_recent("file", os.path.basename(path), os.path.dirname(self.file_base(path)), source=path)
        threading.Thread(target=self.follow_processing, args=(self.processing,), daemon=True).start()

    # --- progress as steps ----------------------------------------------------------------------

    # Lines of transcribe.py (English for everyone) that start, end or fail a step.
    STEP_LINES = [
        ("Separating voices", "speakers", "active"), ("Waiting for the voice separation", "speakers", "active"),
        ("Speakers:", "speakers", "done"),
        ("Transcript done in", "transcribe", "done"), ("Transcript exists, kept", "transcribe", "done"),
        ("FAILED:", "transcribe", "failed"),
        ("Checking the text with", "check", "active"), ("Check done", "check", "done"),
        ("Checked text exists", "check", "done"), ("No speaker labels", "check", "skipped"),
        ("Check FAILED", "check", "failed"),
        ("Translating ", "translate", "active"), ("Translation done", "translate", "done"),
        ("Translation exists", "translate", "done"), ("Translation skipped", "translate", "skipped"),
        ("Translation FAILED", "translate", "failed"),
        ("Checking the translation with", "check_translation", "active"),
        ("Translation check done", "check_translation", "done"),
        ("Checked translation exists", "check_translation", "done"),
        ("Summary with", "summary", "active"), ("Summary done", "summary", "done"),
        ("Summary exists", "summary", "done"), ("Summary FAILED", "summary", "failed"),
    ]
    @staticmethod
    def step_mark(state: str) -> tuple[str, str, bool]:
        marks = {"pending": ("○", "\uea3a", GREY, False), "active": ("●", "\ue91f", C.accent, True),
                 "done": ("✓", "\ue73e", GREEN, False), "skipped": ("–", "\ue738", GREY, False),
                 "failed": ("✗", "\ue711", RED, True)}
        text, glyph, colour, bold = marks[state]
        return (glyph if theme.ICON_FONT else text), colour, bold

    def build_steps(self) -> None:
        """The steps this run will take, from the chosen options."""
        for child in self.steps_box.winfo_children():
            child.destroy()
        wanted = []
        if self.redo.get():
            wanted.append(("transcribe", t("step.transcribe")))
            if self.split.get():
                wanted.append(("speakers", t("step.speakers")))
            if self.check.get():
                wanted.append(("check", t("step.check")))
        if self.translate.get():
            wanted.append(("translate", t("step.translate", language=self.after_target.get())))
            if self.check_translation.get():
                wanted.append(("check_translation", t("step.check_translation")))
        if self.summary.get():
            wanted.append(("summary", t("step.summary")))
        self.steps = []
        for key, title in wanted:
            row = ttk.Frame(self.steps_box)
            row.pack(anchor="w", fill="x")
            mark = tk.Label(row, width=2, font=(theme.ICON_FONT or FONT, 11), anchor="w")
            mark.pack(side="left")
            name = tk.Label(row, text=title, font=(FONT, 9), anchor="w")
            name.pack(side="left")
            detail = tk.Label(row, text="", font=(FONT, 9), foreground=GREY, anchor="w")
            detail.pack(side="left", padx=(8, 0))
            self.steps.append({"key": key, "state": "pending", "mark": mark, "name": name, "detail": detail})
        self.step_failed = False
        self.step_file.configure(text="")
        self.step_file.pack_forget()
        self.step_eta.configure(text="")
        self.reset_steps()
        if self.steps:
            self.set_step(self.steps[0]["key"], "active")

    def reset_steps(self) -> None:
        for step in self.steps:
            self.set_step(step["key"], "pending")
            step["detail"].configure(text="")

    def set_step(self, key: str, state: str, detail: str | None = None) -> None:
        step = next((step for step in self.steps if step["key"] == key), None)
        if step is None:
            return
        if state == "active" and step["state"] in ("done", "failed", "skipped"):
            return  # e.g. "Waiting for the voice separation" after it already finished
        if state == "active" and self.queue_current and key in ("transcribe", "translate", "summary"):
            self.queue_list.set(self.queue_current, "status", step["name"].cget("text"))
        step["state"] = state
        symbol, colour, bold = self.step_mark(state)
        step["mark"].configure(text=symbol, foreground=colour)
        step["name"].configure(foreground=C.text if state != "pending" else GREY,
                               font=(FONT, 10, "bold") if bold else (FONT, 10))
        if detail is not None:
            step["detail"].configure(text=detail)
        if state == "failed":
            self.step_failed = True
        if state != "active" and key == "transcribe":
            self.processing_progress.configure(mode="indeterminate")
            self.processing_progress.start(12)
            self.step_eta.configure(text="")
        if state in ("done", "skipped"):
            # The next step that has not started yet is what runs now.
            later = [s for s in self.steps if s["state"] == "pending"]
            if later and not any(s["state"] == "active" for s in self.steps):
                self.set_step(later[0]["key"], "active")

    def follow_step(self, line: str) -> None:
        if line.startswith("AI status: "):
            self.step_eta.configure(text=line.removeprefix("AI status: "))
            return
        """Moves the steps on from one line of the processing log."""
        import re
        text = line.strip()
        if text in ("Queue result: 0", "Queue result: 1"):
            if self.queue_current:
                self.queue_list.set(self.queue_current, "status", t("queue.done" if text.endswith("1") else "queue.failed"))
                self.queue_current = None
            return
        number = re.match(r"\[(\d+)/(\d+)\] (.+)", text)
        if number or (len(self.files or []) > 1 and text in self.files):
            # The next recording (or transcript) of several: its steps start again.
            self.processing_progress.configure(mode="indeterminate")
            self.processing_progress.start(12)
            self.reset_steps()
            path = number.group(3) if number else text
            self.queue_current = self.queue_rows.get(path)
            if self.queue_current:
                self.queue_list.set(self.queue_current, "status", t("queue.active"))
                self.queue_list.see(self.queue_current)
            index = self.files.index(path) + 1 if path in (self.files or []) else int(number.group(1))
            self.step_file.configure(text=t("step.file", n=index, total=len(self.files or [path]),
                                            name=os.path.basename(path)))
            if self.files and len(self.files) > 1:
                self.step_file.pack(anchor="w", before=self.steps_box)
            if self.steps:
                if not path.lower().endswith(".txt"):
                    self.set_step(self.steps[0]["key"], "active")
                else:  # a transcript is not transcribed again
                    self.set_step("transcribe", "skipped")
                    later = [s for s in self.steps if s["state"] == "pending"]
                    if later and not any(s["state"] == "active" for s in self.steps):
                        self.set_step(later[0]["key"], "active")
            return
        progress = re.search(r" / \S+ \((\d+)%\), elapsed (\S+)", text)
        if progress and not text.startswith("voices"):
            percent = int(progress.group(1))
            self.set_step("transcribe", "active", f"{percent}%")
            self.processing_progress.stop()
            self.processing_progress.configure(mode="determinate", maximum=100, value=percent)
            elapsed = clock_seconds(progress.group(2))
            if 3 <= percent < 100 and elapsed:
                left = elapsed * (100 - percent) / percent
                self.step_eta.configure(text=t("step.left", time=about_minutes(left)))
            return
        voices = re.match(r"voices (\d+)%", text)
        if voices:
            self.set_step("speakers", "active", f"{voices.group(1)}%")
            return
        part = re.match(r"checking part (\d+/\d+)", text)
        if part:
            active = next((s["key"] for s in self.steps if s["state"] == "active" and s["key"] != "speakers"), None)
            if active:
                self.set_step(active, "active", part.group(1))
            return
        if text.startswith(("GPU not usable", "GPU run failed")):
            self.set_step("transcribe", "active", t("step.on_cpu"))
            return
        for start, key, state in self.STEP_LINES:
            if text.startswith(start):
                if key == "speakers" and state == "active":
                    self.set_step(key, state, "")
                else:
                    self.set_step(key, state, t("step.skipped") if state == "skipped" else None)
                if state == "active" and key != "speakers":  # the voices run alongside the transcription
                    # A step that starts ends the previous one, which said nothing more.
                    for step in self.steps:
                        if step["state"] == "active" and step["key"] not in (key, "speakers"):
                            self.set_step(step["key"], "done")
                return

    def toggle_details(self, show: bool | None = None) -> None:
        visible = bool(self.log_frame.winfo_manager())
        show = not visible if show is None else show
        if show and not visible:
            if self.text_frame.winfo_manager():
                self.log_frame.pack(fill="both", expand=True, padx=8, pady=(0, 4), before=self.text_frame)
            else:
                self.log_frame.pack(fill="both", expand=True, padx=8, pady=(0, 4))
            self.log_text.see("end")
        elif not show and visible:
            self.log_frame.pack_forget()
        for button in self.details_buttons:
            if button.winfo_exists():
                button.configure(text=t("win.details_hide") if show else t("win.details_show"))

    def add_log(self, line: str) -> None:
        follow = self.log_text.yview()[1] >= 0.999
        self.log_text.configure(state="normal")
        self.log_text.insert("end", line + "\n")
        self.log_text.configure(state="disabled")
        if follow:
            self.log_text.see("end")
        if self.processing is not None:
            self.follow_step(line)

    def follow_processing(self, process: subprocess.Popen) -> None:
        for line in process.stdout:
            if line.strip():
                self.events.put(("log", line.rstrip()))
        code = process.wait()
        if (code == 0 and not self.cancelled and self.delete_after and self.session is not None
                and os.path.exists(self.session.wav_path)):
            os.remove(self.session.wav_path)
            self.events.put(("log", t("live.sound_deleted")))
        self.events.put(("processed", code))

    def lock_after(self, locked: bool) -> None:
        """While the processing runs, its settings cannot be changed and Run becomes Stop."""
        if locked:
            self.new_recording_button.configure(state="disabled")
            for widget in (self.redo_box, self.split_box, self.count_box, self.check_box, self.summary_box,
                           self.summary_language,
                           self.translate_box, self.after_target, self.check_translation_box,
                           self.ai_choice, self.path_entry, self.try_button, self.delete_box):
                widget.configure(state="disabled")
            self.search_again_button.configure(state="disabled")
            if self.files is not None:
                self.change_files_button.pack_forget()
                if self.file_language:
                    self.file_language.configure(state="disabled")
            self.run_button.pack_forget()
            self.cancel_button.configure(state="normal")
            self.cancel_button.pack(side="left", before=self.folder_button)
            # The locked options are folded away, so the steps get the room; only the file line
            # (row 0), the buttons (14) and the progress (16) stay.
            self.done_panel.grid_remove()
            self.fold_options(True, keep=(0, 14, 16, 18))
            self.processing_panel.grid(row=16, column=0, columnspan=3, sticky="ew", pady=(12, 2))
            self.processing_progress.configure(mode="indeterminate")
            self.processing_progress.start(12)
        else:
            self.new_recording_button.configure(state="normal")
            self.processing_progress.stop()
            self.processing_panel.grid_remove()
            self.cancel_button.pack_forget()
            self.run_button.pack(side="left", before=self.folder_button)
            for widget in (self.redo_box, self.summary_box, self.translate_box, self.path_entry, self.try_button,
                           self.delete_box):
                widget.configure(state="normal")
            self.ai_choice.configure(state="readonly" if self.found_ai else "disabled")
            if self.ai_state != "searching":
                self.search_again_button.configure(state="normal")
            if self.files is not None:
                self.change_files_button.pack(side="right", anchor="n")
                if self.file_language:
                    self.file_language.configure(state="readonly")
        self.refresh_export(locked)

    def fold_options(self, fold: bool, keep: tuple = ()) -> None:
        """Hides the rows of the options panel except those in keep, or shows them again."""
        if fold:
            hidden = [widget for widget in self.after_frame.grid_slaves()
                      if int(widget.grid_info()["row"]) not in keep]
            for widget in hidden:
                widget.grid_remove()
            self.folded += hidden
        else:
            folded, self.folded = self.folded, []
            for widget in folded:
                widget.grid()
            self.refresh_after()  # hides again what the choices do not need

    def refresh_export(self, locked: bool = False) -> None:
        if self.session is None:
            return  # no screenshots without a recording made here
        folder = os.path.dirname(self.session.wav_path)
        self.export_button.configure(state="normal" if screenshots.exportable(folder) and not locked else "disabled")

    def export_html(self) -> None:
        folder = os.path.dirname(self.session.wav_path)
        self.export_button.configure(state="disabled")
        self.status.configure(text=t("win.exporting"), foreground=GREY)

        def work():
            try:
                self.events.put(("exported", screenshots.export_html(folder)))
            except Exception as error:
                self.events.put(("exported", error))

        threading.Thread(target=work, daemon=True).start()

    def show_exported(self, result) -> None:
        self.refresh_export(bool(self.processing))
        if isinstance(result, Exception):
            self.status.configure(text=t("win.export_failed", error=result), foreground=RED)
            return
        self.status.configure(text=t("win.exported", files=", ".join(os.path.basename(p) for p in result)),
                              foreground=GREEN)
        if result:
            tool.open_path(result[0])

    def cancel_processing(self) -> None:
        if not self.processing or self.processing.poll() is not None:
            return
        self.cancelled = True
        self.cancel_button.configure(state="disabled")
        self.status.configure(text=t("win.cancelling"), foreground=GREY)
        stop_process_tree(self.processing)

    def show_results(self, code: int) -> None:
        if self.files is not None:
            folders = list(dict.fromkeys(os.path.dirname(self.file_base(path)) for path in self.files))
        else:
            folders = [os.path.dirname(self.session.wav_path)]
        self.queue_finished = True
        if self.queue_current:
            self.queue_list.set(self.queue_current, "status", t("queue.stopped" if self.cancelled else "queue.failed"))
        if any(self.queue_list.set(row, "status") == t("queue.failed") for row in self.queue_rows.values()):
            self.queue_retry.grid(row=1, column=0, sticky="w")
        self.processing = None
        self.lock_after(False)
        if self.cancelled:
            # A transcript is written to <name>.partial and renamed only when complete.
            for folder in folders:
                for leftover in glob.glob(os.path.join(glob.escape(folder), "*.partial")):
                    os.remove(leftover)
            self.status.configure(text=t("win.cancelled"), foreground=RED)
            self.events.put(("log", t("win.cancelled_note")))
            self.fold_options(False)
            return
        failed = code != 0 or self.step_failed
        self.status.configure(text="⚠  " + t("win.done_errors") if failed else "✓  " + t("win.done"),
                              foreground=RED if failed else GREEN)
        groups = self.result_files()
        if self.files is not None:
            first_folder = os.path.dirname(self.file_base(self.files[0]))
            if os.path.isdir(first_folder):
                self.folder = first_folder
        self.show_done(failed, groups)
        if self.files is not None:
            name = os.path.basename(self.files[0]) + (f" (+{len(self.files) - 1})" if len(self.files) > 1 else "")
        else:
            name = os.path.basename(folders[0])
        main = next((results[0][1] for _, results in groups if results), None)
        notify(self.root, t("win.title"), t("win.notify_errors" if failed else "win.notify_done", name=name),
               main or self.folder)

    def result_files(self) -> list:
        """[(recording name or None, [(label key, path), ...])], the main text first."""
        history_live = self.history_item is not None and self.history_item["kind"] == "live"
        if self.files is None or history_live:
            folder = self.history_item["folder"] if history_live else os.path.dirname(self.session.wav_path)
            names = [("meeting.checked.md", "win.text_with_shots"), ("meeting.md", "win.text_with_shots"),
                     ("meeting.checked.txt", "win.checked_text"), ("meeting.txt", "win.text"),
                     ("meeting.live.md", "win.text_with_shots")]
            for code in translator.LANGUAGES:
                names += [(f"meeting.{code}.checked.txt", "win.checked_translation"),
                          (f"meeting.{code}.txt", "win.translation"),
                          (f"meeting.live.{code}.checked.txt", "win.checked_translation"),
                          (f"meeting.live.{code}.txt", "win.translation")]
            names += [("meeting.summary.html", "win.summary_file"), ("meeting.live.summary.html", "win.summary_file"),
                      # Made by versions before 1.42.
                      ("meeting.summary.md", "win.summary_file"), ("meeting.live.summary.md", "win.summary_file"),
                      ("mentions.txt", "win.mentions_file")]
            names[4:4] = [("meeting.live.checked.txt", "win.checked_text"), ("meeting.live.txt", "win.text")]
            found, shown = [], []
            for name, key in names:
                path = os.path.join(folder, name)
                # One button per kind: the best one (checked before plain, after before live).
                if os.path.exists(path) and key not in shown:
                    shown.append(key)
                    found.append((key, path))
            return [(None, found)]
        groups = []
        for path in self.files:
            base = self.file_base(path)
            found, shown = [], []
            for suffix, key in result_suffixes():
                result = base + suffix
                # A .txt input is the transcript itself, not a result of this run.
                if (os.path.normcase(result) == os.path.normcase(path) or not os.path.isfile(result)
                        or key in shown):
                    continue
                shown.append(key)
                found.append((key, result))
            groups.append((os.path.basename(path), found))
        return groups

    def show_done(self, failed: bool, groups, *, saved: bool = False) -> None:
        """The results first: the main text as the primary action, the others beside it, then the
        details and a way back to the settings."""
        panel = self.done_panel
        for child in panel.winfo_children():
            child.destroy()
        background = C.bg
        panel.configure(background=background, highlightthickness=0, padx=4, pady=6)
        if saved:
            title = "✓  " + t("win.done")
        elif failed:
            title = "⚠  " + t("win.done_with_errors")
        else:
            title = "✓  " + t("win.done_in", time=about_minutes(time.time() - self.processing_started))
        tk.Label(panel, text=title, font=(FONT, 12, "bold"), foreground=RED if failed else GREEN,
                 background=background, anchor="w").pack(fill="x")
        several = len(groups) > 1
        if self.files is None:
            recordings = [self.session.wav_path]
        elif self.history_item is not None and self.history_item["kind"] == "live":
            recordings = [recent_source(self.history_item)]
        else:
            recordings = self.files
        for (name, results), recording in zip(groups, recordings, strict=True):
            audio = recording if not recording.lower().endswith(".txt") and os.path.isfile(recording) else None
            if several:
                tk.Label(panel, text=name, font=(FONT, 10, "bold"), background=background,
                         anchor="w").pack(fill="x", pady=(6, 2))
            line = tk.Frame(panel, background=background)
            line.pack(anchor="w", pady=(0 if several else 10, 0))
            for number, (key, path) in enumerate(results):
                label = t("win.open", what=t(key))
                if path.lower().endswith(".txt") or key in ("win.text_with_shots", "win.summary_file"):
                    action = lambda p, kind=key, source=audio: self.view_transcript(p, kind, audio=source)
                else:
                    action = tool.open_path
                style = "Big.Accent.TButton" if number == 0 and not several else "TButton"
                ttk.Button(line, text=label, style=style,
                           command=lambda p=path, callback=action: callback(p)).grid(
                               row=number // 2, column=number % 2, sticky="w", padx=(0, 6), pady=(0, 4))
            if not results:
                tk.Label(line, text=t("win.no_results"), font=(FONT, 9), background=background).grid(sticky="w")
        line = tk.Frame(panel, background=background)
        line.pack(fill="x", pady=(8, 0))
        ttk.Button(line, text=t("win.open_folder"), command=self.open_folder).pack(side="left", padx=(0, 6))
        if self.files is None and screenshots.exportable(os.path.dirname(self.session.wav_path)):
            ttk.Button(line, text=t("win.export_html"), command=self.export_html).pack(side="left", padx=(6, 0))
        if not saved or (self.history_source_valid and os.path.isfile(self.files[0])):
            again = tk.Label(line, text=t("win.run_again"), font=(FONT, 10, "underline"), foreground=C.link,
                             background=background, cursor="hand2", takefocus=True)
            for sequence in ("<Button-1>", "<Return>", "<space>"):
                again.bind(sequence, lambda _event: self.run_again())
            again.pack(side="left", padx=(0, 12))
        if not saved:
            details = ttk.Button(line, text=t("win.details_show"), style="Toolbutton", command=self.toggle_details)
            details.pack(side="left")
            self.details_buttons = [self.details_buttons[0], details]
        self.fold_options(True, keep=(0, 18))
        panel.grid(row=17, column=0, columnspan=3, sticky="ew", pady=(6, 2))
        self.toggle_details(failed)
        self.fit_height(compact=True)

    def view_transcript(self, path: str, kind: str = "win.text", *, audio: str | None = None) -> None:
        try:
            with open(path, encoding="utf-8-sig", errors="replace") as source:
                content = source.read()
        except OSError as error:
            messagebox.showerror(t("win.error"), str(error), parent=self.root)
            return

        window = tk.Toplevel(self.root)
        window.title(os.path.basename(path))
        window.minsize(560, 280)
        place_over(window, self.root, (670, 470))
        body = ttk.Frame(window, padding=5)
        body.pack(fill="both", expand=True)
        toolbar = ttk.Frame(body)
        toolbar.pack(fill="x", pady=(0, 8))
        query = tk.StringVar(master=window)
        ttk.Label(toolbar, text=t("win.find_transcript")).pack(side="left")
        entry = ttk.Entry(toolbar, textvariable=query, width=20)
        entry.pack(side="left", fill="x", expand=True, padx=6)
        column, text = self.text_column(body)
        column.pack(fill="both", expand=True)
        text.configure(font=(FONT, self.text_size))
        text.tag_configure("result_heading", font=(FONT, self.text_size + 3, "bold"))
        text.tag_configure("result_emphasis", font=(FONT, self.text_size, "bold"))
        text.tag_configure("result_italic", font=(FONT, self.text_size, "italic"))
        result_view.insert_result(text, content, path, kind, open_image=tool.open_path)
        text.configure(state="disabled")
        text.tag_configure("search_match", background=C.selection, foreground=C.text)
        match = None

        def find(direction: int = 0) -> str:
            nonlocal match
            text.tag_remove("search_match", "1.0", "end")
            needle = query.get()
            if not needle.strip():
                match = None
                status.configure(text="")
                return "break"
            backwards = direction < 0
            boundary = "end" if backwards else "1.0"
            start = boundary
            if direction and match:
                start = match[0] if backwards else match[1]
            count = tk.IntVar(master=window)
            hit = text.search(needle, start, nocase=True, backwards=backwards, count=count)
            if not hit and start != boundary:
                hit = text.search(needle, boundary, nocase=True, backwards=backwards, count=count)
            if not hit:
                match = None
                status.configure(text=t("win.transcript_no_match"))
                return "break"
            match = hit, text.index(f"{hit} + {count.get()} chars")
            text.tag_add("search_match", *match)
            text.see(hit)
            status.configure(text="")
            return "break"

        def focus_search(_event=None) -> str:
            entry.focus_set()
            entry.selection_range(0, "end")
            return "break"

        def copy() -> None:
            selected = text.tag_ranges("sel")
            window.clipboard_clear()
            window.clipboard_append(text.get(*selected) if selected else text.get("1.0", "end-1c"))

        ttk.Button(toolbar, text=t("win.transcript_previous"), command=lambda: find(-1)).pack(side="left")
        ttk.Button(toolbar, text=t("win.transcript_next"), command=lambda: find(1)).pack(side="left", padx=4)
        ttk.Button(toolbar, text=t("win.copy"), command=copy).pack(side="left")
        footer = ttk.Frame(body)
        footer.pack(fill="x", before=column, side="bottom", pady=(8, 0))
        status = ttk.Label(footer, style="Note.TLabel")
        status.pack(side="left")
        ttk.Button(footer, text=t("win.open_result_file"), command=lambda: tool.open_path(path)).pack(side="right")
        if audio:
            self.add_playback_controls(window, text, footer, audio)
        query.trace_add("write", lambda *_args: find())
        entry.bind("<Return>", lambda _event: find(1))
        entry.bind("<Shift-Return>", lambda _event: find(-1))
        window.bind("<Control-f>", focus_search)
        if sys.platform == "darwin":
            window.bind("<Command-f>", focus_search)
        focus_search()

    def add_playback_controls(self, window, text, footer, audio: str) -> None:
        active = None
        poll_id = None
        state = ttk.Label(footer, style="Note.TLabel")

        def cancel() -> None:
            nonlocal active, poll_id
            if poll_id is not None:
                window.after_cancel(poll_id)
                poll_id = None
            if active is not None:
                active.set()
                active = None

        def stop() -> None:
            cancel()
            state.configure(text=t("win.playback_hint"))
            stop_button.configure(state="disabled")

        stop_button = ttk.Button(footer, text=t("win.stop_playback"), command=stop, state="disabled")

        def play(seconds: int) -> str:
            nonlocal active, poll_id
            cancel()
            finished = queue.SimpleQueue()
            active = self.result_playback.play(audio, seconds, finished.put)
            state.configure(text=t("win.playing_from", time=tool.format_clock(seconds)))
            stop_button.configure(state="normal")

            def poll() -> None:
                nonlocal poll_id
                poll_id = None
                try:
                    error = finished.get_nowait()
                except queue.Empty:
                    poll_id = window.after(100, poll)
                    return
                stop()
                if error:
                    messagebox.showwarning(t("win.error"), t("win.playback_failed", error=error), parent=window)

            poll_id = window.after(100, poll)
            return "break"

        if result_view.bind_timestamps(text, play, C.link):
            state.configure(text=t("win.playback_hint"))
            state.pack(side="left", padx=(8, 0))
            stop_button.pack(side="right", padx=(0, 6))
            window.bind("<Destroy>", lambda event: cancel() if event.widget is window else None, add="+")

    def run_again(self) -> None:
        """Back from the results to the options, to run again with other choices."""
        self.done_panel.grid_remove()
        self.toggle_details(False)
        self.fold_options(False)


    # --- events -----------------------------------------------------------------------------------

    def poll(self) -> None:
        try:
            while True:
                kind, data = self.events.get_nowait()
                if kind == "model_progress":
                    self.model_stage = data
                    self.refresh_start_button()
                elif kind == "model":
                    self.model_loading = False
                    if self.files is not None:
                        live.release_model(data[0])
                        continue  # a recording was chosen meanwhile; its processing loads its own
                    self.model, self.hotwords, note = data
                    self.refresh_start_button()
                    self.interface.configure(state="readonly")
                    if self.screen == "live":
                        self.match_model_to_language()
                        self.prepare_translation()
                elif kind == "model_failed":
                    self.model_loading = False
                    if self.files is not None:
                        continue
                    self.model_error = True
                    self.refresh_start_button()
                    if self.screen == "live":
                        self.fit_height()
                    print(f"Model loading failed: {data}", flush=True)
                elif kind == "final":
                    self.add_final(*data)
                elif kind == "draft":
                    self.set_draft(*data)
                elif kind == "mic_silent":
                    self.show_mic_warning(data)
                elif kind == "no_sound":
                    self.show_mic_warning(True, t("win.no_sound", name=data))
                elif kind == "info":
                    self.add_info(data)
                elif kind == "stopped":
                    self.add_shot_marks(before=None)
                    self.show_after()
                elif kind == "video":
                    self.video_note.configure(text=t("win.video_on"), foreground=RED)
                    self.add_info(t("win.video_started", time=tool.format_clock(data)))
                elif kind == "video_failed":
                    self.video_note.configure(text="")
                    if self.session and not self.session.stopping.is_set():
                        self.video_button.configure(text=t("win.video_start"))
                    self.add_info(t("win.video_failed", error=data))
                elif kind == "stopping_stage":
                    phrases_label = "win.stage_phrases" if self.live_transcription.get() else "win.stage_save_recording"
                    if data == "video":
                        for label, key in ((self.stop_stage_phrases, phrases_label),
                                           (self.stop_stage_translation, "win.stage_translation")):
                            label.configure(text="✓  " + t(key), foreground=GREEN, font=(FONT, 9))
                        self.stop_stage_video.configure(
                            text="●  " + t("win.stage_video"), foreground=C.warn_text, font=(FONT, 11, "bold"))
                    if data == "translation":
                        self.stop_stage_phrases.configure(
                            text="✓  " + t("win.stage_phrases"), foreground=GREEN, font=(FONT, 9))
                        self.stop_stage_translation.configure(
                            text="●  " + t("win.stage_translation"), foreground=C.warn_text,
                            font=(FONT, 11, "bold"))
                elif kind == "stop_failed":
                    self.stopping_progress.stop()
                    self.stopping_overlay.place_forget()
                    self.stopping_overlay.pack_forget()
                    if not self.live_transcription.get():
                        self.fit_height(compact=True)
                    self.status.configure(text=t("win.error"), foreground=RED)
                    messagebox.showerror(t("win.error"), t("win.stop_failed", error=data))
                elif kind == "ai_setup_card":
                    if self.ai_setup is not None:
                        self.ai_setup.show_card(*data)
                elif kind == "ai_setup":
                    if self.ai_setup is not None:
                        self.ai_setup.checked(*data)
                elif kind == "ai":
                    self.show_ai(*data)
                elif kind == "log":
                    self.add_log(data)
                elif kind == "exported":
                    self.show_exported(data)
                elif kind == "translated":
                    self.add_translation(*data)
                elif kind == "translation_info":
                    self.add_translation_info(data)
                elif kind == "translation_progress":
                    request_id, downloaded = data
                    if request_id == self.translation_prepare_id:
                        done_mb = max(0, int(downloaded / (1024 * 1024)))
                        self.translation_progress.configure(value=min(done_mb, self.translation_expected_mb))
                        self.translation_note.configure(
                            text=t("win.translate_progress", done=done_mb, total=self.translation_expected_mb),
                            foreground=GREY)
                elif kind == "translation_prepared":
                    request_id, error = data
                    if request_id == self.translation_prepare_id:
                        self.translation_loading = False
                        self.translation_loading_pair = None
                        self.set_translation_busy(False)
                        self.translation_note.configure(
                            text=t("win.translate_failed", error=error) if error else t("win.translate_ready"),
                            foreground=RED if error else GREEN)
                        self.refresh_start_button()
                elif kind == "processed":
                    self.show_results(data)
                elif kind == "update":
                    version, manual = data
                    if self.session and not self.session.stopping.is_set():
                        self.pending_update = (version, manual)
                    else:
                        self.show_update_result(version, manual)
        except queue.Empty:
            pass
        if self.session and not self.session.stopping.is_set():
            self.timer.configure(text=tool.format_clock(self.session.seconds))
            self.draw_meters()
        elif self.probe:
            self.draw_setup_meters()
        self.root.after(100, self.poll)

    def draw_meters(self) -> None:
        levels = {"microphone": self.levels[0], "computer": self.levels[1]}
        for key, (canvas, bar, note, last_heard) in self.meters.items():
            if draw_level(canvas, bar, levels[key]) > -45:
                last_heard[0] = time.time()
                note.configure(text="")
            elif time.time() - last_heard[0] > 15:
                note.configure(text=t("win.silence"))

    def on_close(self) -> None:
        if self.processing and self.processing.poll() is None:
            if not ask_yes_no(self.root, t("win.processing_title"), t("win.close_processing")):
                return
            self.cancelled = True
            stop_process_tree(self.processing)
        elif self.session and not self.session.stopping.is_set():
            if not ask_yes_no(self.root, t("win.recording_title"), t("win.close_question")):
                return
            self.status.configure(text=t("win.stopping_short"), foreground=GREY)
            self.root.update()
            for recorder in self.videos:
                recorder.stop()
            self.session.stop()
            self.finish_video()
        self.stop_probe()
        self.root.destroy()

    def finish_video(self) -> None:
        """Every piece of screen video with its sound (after Stop, or when the window closes)."""
        for recorder in self.videos:
            try:
                screen_video.finish(recorder, self.session.wav_path, report=lambda line: print(line, flush=True))
            except Exception as error:  # the recording and its text are complete without the video
                print(f"Screen video not finished ({recorder.path}): {error}", flush=True)
                self.events.put(("video_failed", str(error)))

    def end_session(self) -> None:
        """Ends the application when Windows asks for it, without a question: a running
        processing is stopped (its finished files stay), a recording is stopped and saved."""
        print("Closing at the request of Windows (an update or logging off).", flush=True)
        if self.processing and self.processing.poll() is None:
            self.cancelled = True
            stop_process_tree(self.processing)
        if self.session and not self.session.stopping.is_set():
            for recorder in self.videos:
                recorder.stop()
            self.session.stop()
            self.finish_video()
        self.stop_probe()
        self.restart = False
        self.root.destroy()


class AiSetupDialog:
    """Connecting an AI in plain words (ai_install.py): first which account the person has,
    Claude or ChatGPT; then what will happen, one button that installs and signs in, and a status
    that the window keeps up to date by itself until the AI is ready. The commands are there too,
    folded away, for those who want to see or copy them. Closing it looks for the AIs again."""

    @staticmethod
    def colours(state: str) -> tuple[str, str]:
        return {"checking": (C.neutral_bg, GREY), "missing": (C.neutral_bg, C.text),
                "login": (C.warn_bg, C.warn_text), "ready": (C.success_bg, GREEN),
                "started": (C.info_bg, C.info_text)}[state]

    def __init__(self, app: "App", engine: str | None = None):
        """engine: open straight on it (the one AI not ready yet), instead of the choice."""
        self.app = app
        self.engine = None
        self.state = "checking"
        self.checking = False
        self.started = False
        self.window = tk.Toplevel(app.root)
        self.window.title(t("setup.title"))
        self.window.minsize(560, 360)
        self.window.transient(app.root)
        theme.title_bar(self.window)
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        self.window.bind("<Escape>", lambda _event: self.close())
        self.page = None
        self.show_engine(engine) if engine else self.show_choice()
        place_over(self.window, app.root)
        self.window.after(3000, self.watch)

    def new_page(self) -> ttk.Frame:
        if self.page is not None:
            self.page.destroy()
        self.page = ttk.Frame(self.window, padding=(10, 8, 10, 7))
        self.page.pack(fill="both", expand=True)
        return self.page

    @staticmethod
    def name(engine: str) -> str:
        return t("install.claude_name") if engine == "claude" else t("install.codex_name")

    # --- page 1: which account ----------------------------------------------------------------

    def show_choice(self) -> None:
        self.engine = None
        self.card_actions = {}
        page = self.new_page()
        heading(page, "ai", t("setup.title"), size=16).pack(anchor="w")
        ttk.Label(page, text=t("setup.intro"), font=(FONT, 9), wraplength=620, justify="left").pack(
            anchor="w", pady=(6, 14))
        cards = ttk.Frame(page)
        cards.pack(fill="x")
        cards.columnconfigure((0, 1), weight=1, uniform="card")
        for column, engine in enumerate(("claude", "codex")):
            card = tk.Frame(cards, background=C.surface, highlightbackground=C.border, highlightthickness=1,
                            padx=16, pady=14)
            card.grid(row=0, column=column, sticky="nsew", padx=(0, 6) if column == 0 else (6, 0))
            tk.Label(card, text=t(f"setup.{engine}_account"), font=(FONT, 14, "bold"), background=C.surface).pack()
            tk.Label(card, text=t(f"setup.{engine}_need"), font=(FONT, 9), foreground=GREY, background=C.surface,
                     wraplength=260, justify="center", height=4, anchor="n").pack(pady=(4, 10))
            # What the card offers depends on the AI's state on this computer, checked below:
            # connect it, only sign in, or nothing to do (connected).
            holder = tk.Frame(card, background=C.surface)
            holder.pack(fill="x")
            self.card_actions[engine] = holder
            self.show_card(engine, "checking", "")
            threading.Thread(target=self.check_card, args=(engine,), daemon=True).start()
        line = ttk.Frame(page)
        line.pack(anchor="w", pady=(16, 0))
        ttk.Label(line, text=t("setup.no_account"), style="Note.TLabel").pack(side="left")
        for engine in ("claude", "codex"):
            link = tk.Label(line, text=ai_install.SIGN_UP[engine].split("//")[1], font=(FONT, 9, "underline"),
                            foreground=C.link, cursor="hand2")
            link.bind("<Button-1>", lambda _event, e=engine: webbrowser.open(ai_install.SIGN_UP[e]))
            link.pack(side="left", padx=(6, 0))
        ttk.Button(page, text=t("win.close"), command=self.close).pack(side="bottom", anchor="e")

    def check_card(self, engine: str) -> None:
        try:
            state, account = ai_install.status(engine)
        except Exception as error:
            print(f"AI setup check failed: {error}", flush=True)
            return
        self.app.events.put(("ai_setup_card", (engine, state, account)))

    def show_card(self, engine: str, state: str, account: str) -> None:
        holder = self.card_actions.get(engine)
        if self.engine is not None or holder is None or not holder.winfo_exists():
            return  # the other page is shown meanwhile
        for child in holder.winfo_children():
            child.destroy()
        if state == "checking":
            tk.Label(holder, text=t("setup.state_checking"), font=(FONT, 9), foreground=GREY,
                     background=C.surface, pady=8).pack(fill="x")
            return
        if state == "ready":
            tk.Label(holder, text="✓  " + t("setup.card_ready"), font=(FONT, 11, "bold"), foreground=GREEN,
                     background=C.success_bg, pady=8).pack(fill="x")
            if "@" in account:
                tk.Label(holder, text=account, font=(FONT, 9), foreground=GREY, background=C.surface).pack(pady=(3, 0))
            return
        label = t("setup.choose", name=self.name(engine)) if state == "missing" else t("setup.card_login")
        primary_label(holder, label, ("#1f6fc5", "#195ba3"), lambda e=engine: self.show_engine(e),
                      size=11).pack(fill="x")

    # --- page 2: install and sign in ------------------------------------------------------------

    def show_engine(self, engine: str) -> None:
        self.engine = engine
        self.started = False
        self.state = "checking"
        name = self.name(engine)
        page = self.new_page()
        back = tk.Label(page, text="← " + t("setup.back_to_choice"), font=(FONT, 10, "underline"),
                        foreground=C.link, cursor="hand2")
        back.bind("<Button-1>", lambda _event: self.show_choice())
        back.pack(anchor="w")
        ttk.Label(page, text=t("setup.connect", name=name), font=(FONT, 12, "bold")).pack(anchor="w", pady=(8, 8))
        self.banner = tk.Label(page, font=(FONT, 11, "bold"), anchor="w", justify="left", padx=12, pady=9,
                               wraplength=600)
        self.banner.pack(fill="x", pady=(0, 12))
        steps = [t("setup.step_button", shell=ai_install.SHELL)]
        if os.name == "nt" and engine == "codex":
            steps.append(t("setup.step_uac"))
        steps += [t("setup.step_wait"), t("setup.step_browser", account=t(f"setup.{engine}_account")),
                  t("setup.step_back")]
        self.steps_frame = ttk.Frame(page)
        self.steps_frame.pack(fill="x")
        for number, text in enumerate(steps, start=1):
            row = ttk.Frame(self.steps_frame)
            row.pack(fill="x", pady=3)
            tk.Label(row, text=str(number), font=(FONT, 11, "bold"), foreground=C.on_accent, background=C.accent,
                     width=2).pack(side="left", anchor="n", padx=(0, 10))
            ttk.Label(row, text=text, font=(FONT, 9), wraplength=560, justify="left").pack(side="left", anchor="w")
        self.action_line = ttk.Frame(page)
        self.action_line.pack(fill="x", pady=(8, 3))
        self.action = None
        self.note = ttk.Label(page, text="", style="Note.TLabel", wraplength=600, justify="left")
        self.note.pack(anchor="w")
        # For whoever wants to see what runs: the commands, each with a Copy button.
        self.expert_button = ttk.Button(page, text=t("setup.expert_show"), command=self.toggle_expert)
        self.expert_button.pack(anchor="w", pady=(10, 0))
        self.expert = ttk.Frame(page)
        mono = ("Consolas", 9) if os.name == "nt" else ("Menlo", 11)
        for command in ai_install.commands(engine):
            line = ttk.Frame(self.expert)
            line.pack(fill="x", pady=1)
            field = ttk.Entry(line, font=mono)
            field.insert(0, command)
            field.configure(state="readonly")
            field.pack(side="left", fill="x", expand=True)
            ttk.Button(line, text=t("win.copy_short"), command=lambda c=command: self.app.copy_command(c)).pack(
                side="left", padx=(6, 0))
        self.footer = ttk.Frame(page)
        self.footer.pack(side="bottom", fill="x")
        ttk.Button(self.footer, text=t("win.close"), command=self.close).pack(side="right")
        self.show_state()
        self.check_now()

    def toggle_expert(self) -> None:
        if self.expert.winfo_manager():
            self.expert.pack_forget()
            self.expert_button.configure(text=t("setup.expert_show"))
        else:
            self.expert.pack(fill="x", pady=(6, 0), after=self.expert_button)
            self.expert_button.configure(text=t("setup.expert_hide"))

    def show_state(self, account: str = "") -> None:
        name = self.name(self.engine)
        shown = "started" if self.started and self.state in ("missing", "login") else self.state
        background, foreground = self.colours(shown)
        if "@" not in account:
            account = ""  # Codex says only "ChatGPT" here, which the name already says
        # The steps are what still has to happen: gone once the AI is ready.
        if self.state == "ready":
            self.steps_frame.pack_forget()
        elif not self.steps_frame.winfo_manager():
            self.steps_frame.pack(fill="x", after=self.banner)
        text = {"checking": t("setup.state_checking"),
                "missing": t("setup.state_missing", name=name),
                "login": t("setup.state_login", name=name),
                "started": t("setup.state_started", shell=ai_install.SHELL),
                "ready": t("setup.state_ready", name=name) + (f" ({account})" if account else "")}[shown]
        self.banner.configure(text=("✓  " if shown == "ready" else "") + text, background=background,
                              foreground=foreground)
        if self.action is not None:
            self.action.destroy()
        if self.state == "ready":
            self.action = primary_label(self.action_line, t("setup.done"), ("#168447", "#106a38"), self.close, size=13)
        elif self.state in ("missing", "login"):
            label = t("setup.install") if self.state == "missing" else t("setup.login")
            self.action = primary_label(self.action_line, ("↻  " if self.started else "▶  ") + label,
                                        ("#1f6fc5", "#195ba3"), self.start, size=13)
        else:
            self.action = None
        if self.action is not None:
            self.action.pack(anchor="w")
        self.note.configure(text=t("setup.started_note") if self.started and self.state != "ready" else "")

    def start(self) -> None:
        try:
            ai_install.run(self.engine, login_only=self.state == "login")
        except OSError as error:
            messagebox.showerror(t("win.error"), str(error), parent=self.window)
            return
        self.started = True
        self.show_state()

    # --- watching the result --------------------------------------------------------------------

    def check_now(self) -> None:
        if self.checking or self.engine is None:
            return
        self.checking = True
        engine = self.engine

        def work():
            try:
                state, account = ai_install.status(engine)
            except Exception as error:  # a check that fails is retried on the next round
                print(f"AI setup check failed: {error}", flush=True)
                state, account = "checking", ""
            self.app.events.put(("ai_setup", (engine, state, account)))

        threading.Thread(target=work, daemon=True).start()

    def checked(self, engine: str, state: str, account: str) -> None:
        self.checking = False
        if engine != self.engine or not self.window.winfo_exists():
            return
        changed = state != self.state
        self.state = state
        if changed or state == "ready":
            self.show_state(account)
            if state == "ready":
                self.window.lift()

    def watch(self) -> None:
        """Checks every few seconds while the window is open; the installer and the sign-in run
        in their own window, so this is how the result gets here."""
        if not self.window.winfo_exists():
            return
        if self.engine is not None and self.state != "ready":
            self.check_now()
        self.window.after(3000, self.watch)

    def close(self) -> None:
        if self.window.winfo_exists():
            self.window.destroy()
        self.app.ai_setup = None
        self.app.search_ai()  # an AI installed meanwhile is offered right away


def place_over(window, root, size: tuple[int, int] | None = None) -> None:
    """Shows a window centred over the main one. Without a position the system chooses one, on
    Windows near the top left corner of the screen. size: for a window not sized by its content."""
    window.withdraw()  # not seen at the system's position first
    if root.state() == "iconic":  # a minimized window has no place on the screen
        root.deiconify()
    root.update_idletasks()
    window.update_idletasks()
    least = window.minsize()
    width, height = size or (max(window.winfo_reqwidth(), least[0]), max(window.winfo_reqheight(), least[1]))
    x = root.winfo_rootx() + (root.winfo_width() - width) // 2
    y = max(root.winfo_rooty(), root.winfo_rooty() + (root.winfo_height() - height) // 3)
    if os.name == "nt":  # inside all screens together; a screen on the left has negative positions
        left, top = root.winfo_vrootx(), root.winfo_vrooty()
        x = max(left, min(x, left + root.winfo_vrootwidth() - width))
        y = max(top, min(y, top + root.winfo_vrootheight() - height - 60))
    window.geometry((f"{width}x{height}" if size else "") + f"+{x}+{y}")
    window.deiconify()
    window.lift()
    window.update_idletasks()


def ask_yes_no(root, title: str, text: str, *, default: bool = True) -> bool:
    """A question with Yes and No in the interface language. The system's own dialog shows its
    buttons in the language of the system (macOS: in English, since the app has no translations
    of its own), next to a question in the interface language."""
    window = tk.Toplevel(root)
    window.title(title)
    window.resizable(False, False)
    window.transient(root)
    theme.title_bar(window)
    answer = [False]

    def close(value: bool) -> None:
        answer[0] = value
        window.destroy()

    frame = ttk.Frame(window, padding=(10, 8, 10, 7))
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text=text, font=(FONT, 9), wraplength=440, justify="left").pack(anchor="w")
    buttons = ttk.Frame(frame)
    buttons.pack(anchor="e", pady=(18, 0))
    no = ttk.Button(buttons, text=t("no").capitalize(), command=lambda: close(False))
    yes = ttk.Button(buttons, text=t("yes").capitalize(), style="Accent.TButton", command=lambda: close(True))
    no.pack(side="left", padx=(0, 8))
    yes.pack(side="left")
    window.protocol("WM_DELETE_WINDOW", lambda: close(False))
    window.bind("<Escape>", lambda _event: close(False))
    def confirm_from_keyboard(event):
        close(default if event.widget not in (no, yes) else event.widget is yes)
        return "break"

    window.bind("<Return>", confirm_from_keyboard)
    place_over(window, root)
    (yes if default else no).focus_set()
    window.grab_set()
    root.wait_window(window)
    return answer[0]


def ask_recent_removal(root, name: str) -> str | None:
    window = tk.Toplevel(root)
    window.title(t("home.remove_recent"))
    window.resizable(False, False)
    window.transient(root)
    theme.title_bar(window)
    answer = None

    def close(choice=None) -> None:
        nonlocal answer
        answer = choice
        window.destroy()

    frame = ttk.Frame(window, padding=12)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text=name, wraplength=480).pack(anchor="w", pady=(0, 14))
    line = ttk.Frame(frame)
    line.pack(anchor="e")
    for key, choice in (("home.keep_recent", None), ("home.remove_only", "history"), ("home.delete_files", "files")):
        button = ttk.Button(line, text=t(key), command=lambda value=choice: close(value))
        button.pack(side="left", padx=(0, 6))
        if choice is None:
            keep = button
    window.bind("<Escape>", lambda _event: close())
    place_over(window, root)
    keep.focus_set()
    window.grab_set()
    root.wait_window(window)
    return answer


def stop_process_tree(process: subprocess.Popen) -> None:
    """Ends a process and everything it started."""
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True, timeout=30)
        else:
            os.killpg(process.pid, signal.SIGTERM)
    except (OSError, subprocess.SubprocessError):
        process.kill()


# A Windows notification ("toast") through the WinRT API that PowerShell 5.1 reaches without any
# package. It shows only for an app ID that a Start menu shortcut carries (installer.iss sets it
# to the one of run()); a click opens the main result.
TOAST_SCRIPT = (
    "$null = [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime];"
    "$null = [Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom, ContentType = WindowsRuntime];"
    "$xml = New-Object Windows.Data.Xml.Dom.XmlDocument; $xml.LoadXml($env:LIVE_TRANSCRIPTION_TOAST);"
    "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($env:LIVE_TRANSCRIPTION_APP_ID)"
    ".Show([Windows.UI.Notifications.ToastNotification]::new($xml))")
APP_ID = "transcribe.live"


# PowerShell's own app ID, registered on every Windows: used when this app's is not.
POWERSHELL_APP_ID = r"{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe"


def toast_app_id() -> str:
    """Windows shows a notification only for an app ID that a Start menu shortcut carries. The
    installer's shortcuts carry APP_ID; a run from the source folder has none, so its
    notifications are shown on behalf of PowerShell."""
    installed = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Live Transcription")
    if os.path.normcase(os.path.abspath(sys.executable)).startswith(os.path.normcase(installed)):
        return APP_ID
    return POWERSHELL_APP_ID


def notify(root: tk.Tk, title: str, message: str, target: str | None) -> None:
    """Tells that a long processing has ended when the window is not in front: the taskbar button
    flashes and a system notification shows. Nothing when the window is in use."""
    try:
        if root.focus_displayof() is not None:
            return
    except (KeyError, tk.TclError):
        pass  # a messagebox has the focus: the window is in use
    try:
        if os.name == "nt":
            from xml.sax.saxutils import escape, quoteattr
            import pathlib

            class FlashInfo(ctypes.Structure):
                _fields_ = [("cbSize", ctypes.c_uint), ("hwnd", ctypes.c_void_p), ("dwFlags", ctypes.c_uint),
                            ("uCount", ctypes.c_uint), ("dwTimeout", ctypes.c_uint)]
            hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
            # FLASHW_ALL | FLASHW_TIMERNOFG: flashes until the window comes to the front.
            info = FlashInfo(ctypes.sizeof(FlashInfo), hwnd, 0x3 | 0xC, 0, 0)
            ctypes.windll.user32.FlashWindowEx(ctypes.byref(info))
            launch = (f' activationType="protocol" launch={quoteattr(pathlib.Path(target).as_uri())}'
                      if target and os.path.exists(target) else "")
            xml = (f"<toast{launch}><visual><binding template=\"ToastGeneric\"><text>{escape(title)}</text>"
                   f"<text>{escape(message)}</text></binding></visual></toast>")
            env = dict(os.environ, LIVE_TRANSCRIPTION_TOAST=xml, LIVE_TRANSCRIPTION_APP_ID=toast_app_id())
            subprocess.Popen(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", TOAST_SCRIPT],
                             env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=subprocess.CREATE_NO_WINDOW)
        elif sys.platform == "darwin":
            script = f"display notification {json.dumps(message)} with title {json.dumps(title)}"
            subprocess.Popen(["osascript", "-e", script], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as error:  # only a convenience
        print(f"Notification not shown: {error}", flush=True)


ALERT_SOUND = paths.config("mention-alert.local.wav")  # made on first use, not in git


def make_alert_sound(path: str) -> None:
    """The app's own alert: two bright chimes going up (C6, G6) with a bell-like decay, played
    twice, about 1.3 seconds, near full volume. Made once instead of shipping a sound file."""
    import wave
    import numpy as np
    rate = 44100

    def chime(frequency: float, seconds: float):
        time_axis = np.arange(int(rate * seconds)) / rate
        tone = (np.sin(2 * np.pi * frequency * time_axis) + 0.35 * np.sin(2 * np.pi * 2 * frequency * time_axis)
                + 0.15 * np.sin(2 * np.pi * 3 * frequency * time_axis))
        envelope = np.minimum(1, time_axis / 0.005) * np.exp(-time_axis * 6)
        return tone * envelope

    gap = np.zeros(int(rate * 0.06))
    pair = np.concatenate([chime(1046.5, 0.22), gap, chime(1568.0, 0.36)])
    sound = np.concatenate([pair, np.zeros(int(rate * 0.12)), pair])
    sound = (sound / np.abs(sound).max() * 0.9 * 32767).astype(np.int16)
    with wave.open(path, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(sound.tobytes())


def play_alert_sound(root) -> None:
    """The alert sound for a mention, clearly audible during a call (the system's notification
    sounds are often quiet). It plays on the default output, so also in a headset."""
    try:
        if not os.path.isfile(ALERT_SOUND):
            make_alert_sound(ALERT_SOUND)
        if os.name == "nt":
            import winsound
            winsound.PlaySound(ALERT_SOUND, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
        elif sys.platform == "darwin":
            subprocess.Popen(["afplay", ALERT_SOUND])
        else:
            root.bell()
    except Exception as error:  # a sound is only an extra
        print(f"Alert sound not played: {error}", flush=True)
        root.bell()


def clock_seconds(clock: str) -> float:
    """Seconds of "hh:mm:ss" (as transcribe.format_clock writes it); 0 if it is not one."""
    try:
        return sum(int(part) * 60 ** power for power, part in enumerate(reversed(clock.split(":"))))
    except ValueError:
        return 0


def about_minutes(seconds: float) -> str:
    return t("step.minutes", n=round(seconds / 60)) if seconds >= 90 else t("step.under_minutes")


class StatusPill(tk.Label):
    """The state of the work as a small coloured pill. Callers set text and foreground as on a
    label (GREEN, RED, GREY); the pill picks its colours from that, and is invisible when empty."""

    def __init__(self, parent):
        super().__init__(parent, font=(FONT, 9, "bold"), padx=10, pady=3, background=C.bg)

    def configure(self, cnf=None, **options):
        if "foreground" in options or "text" in options:
            colour = options.pop("foreground", None) or self.cget("foreground")
            text = options.get("text", self.cget("text"))
            if not text:
                options.update(background=C.bg, foreground=C.bg)
            elif colour == GREEN:
                options.update(background=C.success_bg, foreground=C.success)
            elif colour == RED:
                options.update(background=C.error_bg, foreground=C.error)
            else:
                options.update(background=C.info_bg, foreground=C.info_text)
        return super().configure(cnf, **options)

    config = configure


def heading(parent, icon: str, text: str, size: int = 11, foreground: str | None = None) -> tk.Frame:
    """A heading with a small icon before it (theme.GLYPHS); without an icon font only the text."""
    frame = tk.Frame(parent, background=C.bg)
    symbol = theme.glyph(icon)
    if symbol:
        tk.Label(frame, text=symbol, font=(theme.ICON_FONT, size + 1), background=C.bg,
                 foreground=C.link).pack(side="left", padx=(0, 7))
    tk.Label(frame, text=text, font=(FONT, size, "bold"), background=C.bg,
             foreground=foreground or C.text).pack(side="left")
    return frame


def draw_level(canvas: tk.Canvas, bar, level: float) -> float:
    """Draws an RMS level on a meter, -60..0 dB over its width; returns the level in dB."""
    import math
    decibels = 20 * math.log10(level) if level > 1e-6 else -90
    fraction = min(1.0, max(0.0, (decibels + 60) / 60))
    canvas.coords(bar, 0, 0, int(int(canvas.cget("width")) * fraction), int(canvas.cget("height")))
    return decibels


def primary_label(parent, text: str, colours, command, size: int = 13) -> ttk.Button:
    """A primary action: the theme's accent button, larger for the main ones. (colours is left
    from the time these were coloured labels; one accent colour is used now.)"""
    style = "Big.Accent.TButton" if size >= 12 else "Accent.TButton"
    return ttk.Button(parent, text=text, command=command, style=style)


# Recent recordings store local paths and display names.
RECENT_FILE = paths.config("recent.local.json")
RECENT_COUNT = 5


def load_recent() -> list[dict]:
    try:
        with open(RECENT_FILE, encoding="utf-8") as source:
            items = json.load(source)
    except (OSError, ValueError):
        return []
    if not isinstance(items, list):
        return []
    valid = [item for item in items if isinstance(item, dict) and item.get("kind") in ("file", "live")
             and all(isinstance(item.get(key), str) and item[key] for key in ("name", "folder"))
             and recent_available(item)]
    if len(valid) != len(items):
        try:
            save_recent(valid)
        except OSError:
            pass
    return valid[:RECENT_COUNT]


def recent_available(item: dict) -> bool:
    if os.path.isfile(recent_source(item)):
        return True
    base = recent_base(item)
    suffixes = [suffix for suffix, _ in result_suffixes()]
    if item["kind"] == "live":
        suffixes += [".md", ".checked.md", ".live.md", *(".live" + suffix for suffix in suffixes)]
    return any(os.path.isfile(base + suffix) for suffix in suffixes)


def recent_key(item: dict) -> tuple:
    return item["kind"], os.path.normcase(item["folder"]), os.path.normcase(item["name"])


def recent_source(item: dict) -> str:
    folder = item["folder"]
    if item["kind"] == "live":
        return os.path.join(folder, "meeting.wav")
    if isinstance(item.get("source"), str) and item["source"]:
        return item["source"]
    name = os.path.basename(item["name"])
    # Older history kept the output folder, which is next to the original recording.
    return os.path.join(folder if name.lower().endswith(".txt") else os.path.dirname(folder), name)


def recent_base(item: dict) -> str:
    stem = "meeting" if item["kind"] == "live" else transcript_base(os.path.basename(item["name"]))
    return os.path.join(item["folder"], stem)


def transcript_base(path: str) -> str:
    if path.lower().endswith(".checked.txt"):
        return path[:-len(".checked.txt")]
    return os.path.splitext(path)[0]


def can_process_file(path: str) -> bool:
    """Check that the file contains readable transcript text or decodable audio."""
    import av

    if not os.path.isfile(path):
        return False
    try:
        if path.lower().endswith(".txt"):
            has_text = False
            with open(path, encoding="utf-8") as source:
                while block := source.read(65536):
                    if "\0" in block:
                        return False
                    has_text = has_text or bool(block.strip())
            return has_text
        with av.open(path, mode="r", metadata_errors="ignore") as container:
            return bool(container.streams.audio) and next(container.decode(audio=0), None) is not None
    except (OSError, UnicodeError, av.error.FFmpegError):
        return False


def result_suffixes() -> list[tuple[str, str]]:
    suffixes = [(".checked.txt", "win.checked_text"), (".txt", "win.text")]
    for code in translator.LANGUAGES:
        suffixes += [(f".{code}.checked.txt", "win.checked_translation"), (f".{code}.txt", "win.translation")]
    return suffixes + [(".summary.html", "win.summary_file"), (".summary.md", "win.summary_file")]


def recent_files(item: dict) -> list[str]:
    """Files belonging to this recording, including the original if it still exists."""
    folder, base = item["folder"], recent_base(item)
    suffixes = [suffix for suffix, _ in result_suffixes()] + [".srt"]
    source = recent_source(item)
    if source.lower().endswith(".checked.txt"):
        suffixes.remove(".txt")  # The unchecked sibling was not generated from this input.
    files = [source]
    if item["kind"] == "live":
        formats = (".md", ".checked.md", ".html", ".checked.html")
        documents = list(formats) + [f".{code}{suffix}" for code in translator.LANGUAGES for suffix in formats]
        suffixes += [".live" + suffix for suffix in suffixes + documents] + documents
        files.append(os.path.join(folder, "mentions.txt"))
        if os.path.isdir(folder):
            files += [os.path.join(folder, name) for name in os.listdir(folder)
                      if re.fullmatch(r"meeting(?:-\d+)?(?:\.partial)?\.mp4", name)]
        shots = os.path.join(folder, screenshots.FOLDER)
        if os.path.isdir(shots) and not (os.path.islink(shots) or os.path.isjunction(shots)):
            files += [os.path.join(shots, name) for _, name in screenshots.shots_in(folder)]
    for suffix in suffixes:
        path = base + suffix
        files.extend((path, path + ".partial"))
    return list(dict.fromkeys(path for path in files if os.path.isfile(path) or os.path.islink(path)))


def save_recent(items: list[dict]) -> None:
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=os.path.dirname(RECENT_FILE),
                                         delete=False) as out:
            temporary = out.name
            json.dump(items[:RECENT_COUNT], out, ensure_ascii=False, indent=1)
        os.replace(temporary, RECENT_FILE)
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)


def add_recent(kind: str, name: str, folder: str, *, source: str | None = None) -> None:
    item = {"kind": kind, "name": name, "folder": folder, "date": time.strftime("%d.%m.%Y %H:%M")}
    if source is not None:
        item["source"] = os.path.abspath(source)
    items = [entry for entry in load_recent() if recent_key(entry) != recent_key(item)]
    try:
        save_recent([item, *items])
    except OSError:
        pass  # only a convenience


def set_icon(root: tk.Tk, recording: bool = False) -> None:
    """Change the Dock/taskbar icon so an active recording is visible outside the window."""
    try:
        name = "live-recording" if recording else "live"
        if os.name == "nt":
            root.iconbitmap(default=os.path.join(ICONS, name + ".ico"))
        else:
            root.icon_image = tk.PhotoImage(file=os.path.join(ICONS, name + ".png"))
            root.iconphoto(True, root.icon_image)
    except tk.TclError:
        pass  # no icon is no reason not to start


def run(args) -> int:
    global FONT, GREY, RED, GREEN, VOICE_COLOURS
    if os.name == "nt":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)  # sharp text on high-DPI screens
            # Its own taskbar button with its own icon, not grouped under python.exe.
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        except Exception:
            pass
    loaded = None
    while True:  # once more for every change of the interface language
        root = tk.Tk()
        if sys.platform == "darwin":
            families = set(tkfont.families(root))
            FONT = next((name for name in ("SF Pro Text", "Helvetica Neue", "Helvetica")
                         if name in families), "TkDefaultFont")
        theme.apply(root, FONT)  # light or dark, as the system is set
        GREY, RED, GREEN, VOICE_COLOURS = C.muted, C.error, C.success, C.voices
        app = App(root, args, loaded)
        root.mainloop()
        if app.restart is False:
            return 0
        loaded = None if app.restart is True else app.restart
