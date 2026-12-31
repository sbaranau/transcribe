"""Interface texts in English, German and Russian: the live window, the console questions, the
names of the shortcuts and menu entries.

The language is, in this order: --ui-language (which is also remembered), the one chosen last
in the window or with --ui-language (app/ui.local.ini, [ui] language), the language of the
shortcuts already in the tool folder (an installation from before 2026-11-13 stays Russian
although the system may be English), the system's display language if it is one of these, else
English.

Only what people read is translated. Progress messages and errors are in English for everyone;
the transcript itself, its speaker labels ("Вы", "Speaker 2") and the summary follow the
language of the meeting, not this one.
"""
import configparser
import os

import paths

LANGUAGES = {"en": "English", "de": "Deutsch", "ru": "Русский"}
DEFAULT = "en"
SETTINGS_FILE = paths.config("ui.local.ini")

_current = None

# key -> (English, German, Russian). {name} placeholders are filled by t(key, name=...).
TEXTS = {
    # --- shared -------------------------------------------------------------------------------
    "yes": ("yes", "ja", "да"),
    "no": ("no", "nein", "нет"),
    "your_choice": ("Your choice: ", "Ihre Wahl: ", "Ваш выбор: "),
    "not_understood": ("  Not understood. Type a number from the list or just press Enter.",
                       "  Nicht verstanden. Geben Sie eine Nummer aus der Liste ein oder drücken Sie einfach Enter.",
                       "  Не понял ответ, введите номер из списка или просто нажмите Enter."),
    "meeting.auto": ("Detect automatically", "Automatisch erkennen", "Определить автоматически"),
    "meeting.en": ("English", "Englisch", "Английский"),
    "meeting.de": ("German", "Deutsch", "Немецкий"),
    "meeting.ru": ("Russian", "Russisch", "Русский"),
    "meeting.fr": ("French", "Französisch", "Французский"),
    "meeting.pl": ("Polish", "Polnisch", "Польский"),
    "summary.note": ("Summary of {name}, made by {ai}; check it against the transcript.",
                     "Zusammenfassung von {name}, erstellt von {ai}; prüfen Sie sie am Transkript.",
                     "Выжимка из {name}, сделана {ai}; сверяйте её с расшифровкой."),
    "meeting.multi": ("Several languages", "Mehrere Sprachen", "Несколько языков"),

    # --- console questions (drop-files-here, --ask) ---------------------------------------------
    "drop_files": ("Drag the recording (or several) into this window and press Enter:",
                   "Ziehen Sie die Aufnahme (oder mehrere) in dieses Fenster und drücken Sie Enter:",
                   "Перетащите файл записи (или несколько) в это окно и нажмите Enter:"),
    "ask.language": ("Language of the recording:", "Sprache der Aufnahme:", "Язык записи:"),
    "ask.detect": ("don't know, detect automatically", "weiß nicht, automatisch erkennen",
                   "не знаю, определить автоматически"),
    "ask.split": ("Split the text by speaker (by voice)? This adds a few minutes.",
                  "Text nach Sprechern (nach Stimme) trennen? Das dauert ein paar Minuten länger.",
                  "Разделить текст по говорящим (по голосам)? Это добавит несколько минут."),
    "ask.count": ("How many people speak in the recording?", "Wie viele Personen sprechen in der Aufnahme?",
                  "Сколько человек говорит на записи?"),
    "ask.count_option": ("1-20 - number of speakers", "1-20 - Anzahl der Sprecher", "1-20 - число говорящих"),
    "ask.check": (
        "Check the text with an AI? It puts in names instead of \"Speaker N\" where people\n"
        "introduced themselves or were addressed by name, and repairs phrases split between\n"
        "speakers. The original text is kept; the checked one goes to <name>.checked.txt.",
        "Text mit einer KI prüfen? Sie setzt Namen statt „Sprecher N“ ein, wo sich Personen\n"
        "vorgestellt haben oder mit Namen angesprochen wurden, und repariert Sätze, die zwischen\n"
        "Sprechern zerrissen sind. Der Originaltext bleibt, der geprüfte steht in <Name>.checked.txt.",
        "Проверить текст с помощью ИИ? ИИ подставит имена вместо «Говорящий N», где люди\n"
        "представились или к ним обратились по имени, и исправит разорванные между\n"
        "говорящими фразы. Исходный текст сохранится, исправленный будет в <имя>.checked.txt."),
    "ask.summary": ("Make a summary with an AI?", "Eine Zusammenfassung mit einer KI erstellen?",
                    "Сделать выжимку с помощью ИИ?"),
    "ask.translate": ("Translate the text into another language? Locally, nothing leaves the computer.",
                      "Den Text in eine andere Sprache übersetzen? Lokal, nichts verlässt den Computer.",
                      "Перевести текст на другой язык? Локально, текст никуда не уходит."),
    "ask.check_translation": ("Check the translation with an AI? It corrects clear mistakes of meaning,\n"
                              "numbers and names; the machine translation is kept next to it.",
                              "Die Übersetzung mit einer KI prüfen? Sie korrigiert klare Fehler bei Sinn,\n"
                              "Zahlen und Namen; die maschinelle Übersetzung bleibt daneben erhalten.",
                              "Проверить перевод с помощью ИИ? Он исправит явные ошибки в смысле, числах\n"
                              "и именах; машинный перевод сохранится рядом."),
    "ask.ai_rules": (
        "\nFor the check and the summary the transcript goes to the chosen AI under your account\n"
        "(a local model keeps it on the computer), so only if the rules you work under allow it.",
        "\nFür die Prüfung und die Zusammenfassung geht der Text an die gewählte KI unter Ihrem Konto\n"
        "(ein lokales Modell behält ihn auf dem Computer), also nur, wenn Ihre Regeln das erlauben.",
        "\nДля проверки и выжимки текст расшифровки уйдёт в выбранный ИИ под вашим аккаунтом\n"
        "(у локальной модели останется на компьютере), поэтому только если ваши правила это разрешают."),

    # --- finding the AI -------------------------------------------------------------------------
    "ai.waiting_response": ("Waiting for {engine} ({elapsed} s).",
                            "Warte auf {engine} ({elapsed} s).",
                            "{engine} · ожидание ответа {elapsed} с."),
    "ai.codex_starting": ("Waiting for Codex to start ({elapsed} s).",
                          "Warte auf den Start von Codex ({elapsed} s).",
                          "Ожидаю начала работы Codex ({elapsed} с)."),
    "ai.codex_working": ("Codex request running for {elapsed} s. Last update {idle} s ago.",
                         "Codex-Anfrage läuft seit {elapsed} s. Letztes Signal vor {idle} s.",
                         "Запрос к Codex выполняется {elapsed} с. Последнее обновление {idle} с назад."),
    "ai.codex_reconnecting": ("Codex CLI is reconnecting ({elapsed} s elapsed).",
                              "Codex CLI verbindet sich erneut ({elapsed} s vergangen).",
                              "Codex CLI восстанавливает подключение. Прошло {elapsed} с."),
    "ai.codex_connection_failed": ("Codex CLI could not reconnect. Retry using the saved transcript.",
                                   "Codex CLI konnte die Verbindung nicht wiederherstellen. Versuchen Sie es mit dem gespeicherten Transkript erneut.",
                                   "Codex CLI не восстановил подключение. Повторите обработку сохранённой расшифровки."),
    "ai.searching_console": (
        "\nLooking for installed AIs (Claude Code, Codex (ChatGPT), Gemini CLI, Copilot CLI, Qwen "
        "Code, local models in Ollama, LM Studio, Jan and others) and checking the login...",
        "\nSuche installierte KIs (Claude Code, Codex (ChatGPT), Gemini CLI, Copilot CLI, Qwen "
        "Code, lokale Modelle in Ollama, LM Studio, Jan u. a.) und prüfe die Anmeldung...",
        "\nИщу установленные ИИ (Claude Code, Codex (ChatGPT), Gemini CLI, Copilot CLI, Qwen "
        "Code, локальные модели Ollama, LM Studio, Jan и др.) и проверяю, выполнен ли в них вход..."),
    "ai.installed_but": ("{title}: installed, but {reason}", "{title}: installiert, aber {reason}",
                         "{title}: установлен, но {reason}"),
    "ai.nothing": ("nothing", "nichts", "ничего"),
    "ai.ready": ("Ready ({seconds} s): {names}.", "Bereit ({seconds} s): {names}.",
                 "Готово к работе ({seconds} с): {names}."),
    "ai.which": ("Which AI should be used?", "Welche KI soll verwendet werden?", "Какой ИИ использовать?"),
    "ai.none_found": ("\nNo AI found: neither Claude Code, Codex (ChatGPT), Gemini CLI, Copilot CLI, Qwen Code nor a local model.",
                      "\nKeine KI gefunden: weder Claude Code, Codex (ChatGPT), Gemini CLI, Copilot CLI, Qwen Code noch ein lokales Modell.",
                      "\nИИ не найден: нет ни Claude Code, ни Codex (ChatGPT), ни Gemini CLI, ни Copilot CLI, ни Qwen Code, ни локальной модели."),
    "ai.what_now": ("What now?", "Was nun?", "Что сделать?"),
    "ai.option_skip": ("1 - skip the check and the summary (the text is made anyway)",
                       "1 - Prüfung und Zusammenfassung auslassen (der Text entsteht trotzdem)",
                       "1 - отменить проверку и выжимку (текст всё равно будет)"),
    "ai.option_path": ("2 - enter the path to an installed AI", "2 - Pfad zu einer installierten KI angeben",
                       "2 - указать путь к установленному ИИ"),
    "ai.skip": ("skip", "auslassen", "отменить"),
    "ai.path_prompt": ("Path to claude, codex, gemini, copilot or qwen (or its folder), or the address of a local server,\n"
                       "for example http://127.0.0.1:11434:",
                       "Pfad zu claude, codex, gemini, copilot oder qwen (oder dessen Ordner) oder die Adresse eines lokalen Servers,\n"
                       "zum Beispiel http://127.0.0.1:11434:",
                       "Путь к claude, codex, gemini, copilot или qwen (можно папку с ним), или адрес локального сервера,\n"
                       "например http://127.0.0.1:11434:"),
    "ai.found_but": ("  Found, but {reason}.", "  Gefunden, aber {reason}.", "  Найден, но {reason}."),
    "ai.found_saved": ("Found: {name}. The path is remembered for next time.",
                       "Gefunden: {name}. Der Pfad wird für die nächsten Male gespeichert.",
                       "Найдено: {name}. Путь запомнен для следующих запусков."),
    "ai.path_wrong": ("  No known AI tool at this path, and no local server answers there.",
                      "  Unter diesem Pfad gibt es kein bekanntes KI-Werkzeug, und kein lokaler Server antwortet.",
                      "  По этому пути не нашлось известного ИИ, и локальный сервер не отвечает."),
    "ai.local": ("local model", "lokales Modell", "локальная модель"),
    "login.server": ("the server does not answer", "der Server antwortet nicht", "сервер не отвечает"),
    "login.old_claude": ("login not checked (old version of Claude Code)",
                         "Anmeldung nicht geprüft (alte Version von Claude Code)",
                         "вход не проверен (старая версия Claude Code)"),
    "login.claude": ("not logged in: start claude and log in (/login)",
                     "nicht angemeldet: claude starten und anmelden (/login)",
                     "вход не выполнен: запустите claude и войдите (/login)"),
    "login.codex": ("not logged in: run codex login", "nicht angemeldet: codex login ausführen",
                    "вход не выполнен: выполните codex login"),
    "login.gemini": ("Gemini CLI: if it is not logged in, start gemini and choose Sign in with Google",
                     "Gemini CLI: falls nicht angemeldet, gemini starten und Sign in with Google wählen",
                     "Gemini CLI: если вход не выполнен, запустите gemini и выберите Sign in with Google"),
    "login.copilot": ("Copilot CLI: if it is not logged in, run copilot login (needs a Copilot subscription)",
                      "Copilot CLI: falls nicht angemeldet, copilot login ausführen (braucht ein Copilot-Abo)",
                      "Copilot CLI: если вход не выполнен, выполните copilot login (нужна подписка Copilot)"),
    "login.qwen": ("Qwen Code: if it is not logged in, start qwen and run /auth",
                   "Qwen Code: falls nicht angemeldet, qwen starten und /auth ausführen",
                   "Qwen Code: если вход не выполнен, запустите qwen и выполните /auth"),
    "login.unknown": ("login not checked", "Anmeldung nicht geprüft", "вход не проверен"),

    # --- live mode in the console ---------------------------------------------------------------
    "live.language": ("Language of the meeting:", "Sprache der Besprechung:", "Язык встречи:"),
    "live.detect": ("don't know, detect from the first phrases", "weiß nicht, aus den ersten Sätzen erkennen",
                    "не знаю, определить по первым фразам"),
    "live.recording": ("\n=== Recording and transcribing. Press Enter to stop. ===\n",
                       "\n=== Aufnahme und Transkription laufen. Enter beendet sie. ===\n",
                       "\n=== Идёт запись и расшифровка. Нажмите Enter, чтобы остановить. ===\n"),
    "live.what_now": ("What should be done with the recording?", "Was soll mit der Aufnahme geschehen?",
                      "Что сделать с записью?"),
    "live.option_full": ("1 - process it fully: transcribe it again in one piece (better quality), and if\n"
                         "      wanted split it by speaker, check the text and make a summary",
                         "1 - vollständig verarbeiten: komplett neu transkribieren (bessere Qualität), auf\n"
                         "      Wunsch nach Sprechern trennen, Text prüfen und zusammenfassen",
                         "1 - обработать полностью: расшифровать заново целиком (лучше качество), по желанию\n"
                         "      разделить по говорящим, проверить текст и сделать выжимку"),
    "live.option_summary": ("2 - make a summary of the live text", "2 - den Live-Text zusammenfassen",
                            "2 - сделать выжимку по тексту, который получился на лету"),
    "live.nothing": ("nothing, finish", "nichts, beenden", "ничего, закончить"),
    "live.keep_sound": ("Keep the meeting sound ({file}, needed to process it again)?",
                        "Den Ton der Besprechung behalten ({file}, nötig für eine erneute Verarbeitung)?",
                        "Оставить звук встречи ({file}, нужен для повторной обработки)?"),
    "live.keep": ("1 - keep", "1 - behalten", "1 - оставить"),
    "live.delete": ("2 - delete", "2 - löschen", "2 - удалить"),
    "live.keep_default": ("keep", "behalten", "оставить"),
    "live.sound_deleted": ("Meeting sound deleted.", "Ton der Besprechung gelöscht.", "Звук встречи удалён."),
    "live.all_in": ("\nEverything is in {folder}", "\nAlles liegt in {folder}", "\nВсё лежит в {folder}"),

    # --- live window ----------------------------------------------------------------------------
    "win.title": ("Meeting transcription", "Besprechung transkribieren", "Расшифровка встречи"),
    "win.subtitle": ("Local recording, transcription and translation",
                     "Lokale Aufnahme, Transkription und Übersetzung",
                     "Локальная запись, расшифровка и перевод"),
    "win.update_title": ("Update available", "Aktualisierung verfügbar", "Доступно обновление"),
    "win.update_text": ("Live Transcription {version} is available. Open the download page?",
                        "Live Transcription {version} ist verfügbar. Downloadseite öffnen?",
                        "Доступна Live Transcription {version}. Открыть страницу загрузки?"),
    "win.update_text_macos": (
        "Live Transcription {version} is available. Download it now?\n\n"
        "The download starts in the browser and Live Transcription closes, so that the new version can "
        "replace it. Then open the downloaded file, drag Live Transcription to Applications and choose "
        "Replace.\n\n"
        "This independent build is not notarized by Apple: macOS asks you once more to allow the new "
        "version in System Settings → Privacy & Security.",
        "Live Transcription {version} ist verfügbar. Jetzt herunterladen?\n\n"
        "Der Download startet im Browser, und Live Transcription wird beendet, damit die neue Version "
        "sie ersetzen kann. Öffnen Sie dann die geladene Datei, ziehen Sie Live Transcription in "
        "Programme und wählen Sie Ersetzen.\n\n"
        "Diese unabhängige Version ist nicht von Apple notarisiert: macOS fragt noch einmal nach der "
        "Erlaubnis in Systemeinstellungen → Datenschutz & Sicherheit.",
        "Доступна Live Transcription {version}. Скачать сейчас?\n\n"
        "Загрузка начнётся в браузере, а Live Transcription закроется, чтобы новая версия могла её "
        "заменить. Затем откройте скачанный файл, перетащите Live Transcription в «Программы» и "
        "выберите «Заменить».\n\n"
        "Эта независимая сборка не нотарифицирована Apple: macOS ещё раз попросит разрешить новую "
        "версию в разделе «Системные настройки → Конфиденциальность и безопасность»."),
    "win.update_quit_later": (
        "The processing still runs. When it is done, close Live Transcription before you replace it "
        "in Applications.",
        "Die Verarbeitung läuft noch. Beenden Sie Live Transcription, wenn sie fertig ist, bevor Sie "
        "die App in Programme ersetzen.",
        "Обработка ещё идёт. Когда она закончится, закройте Live Transcription и только потом "
        "заменяйте её в «Программах»."),
    "win.update": ("Check for updates", "Aktualisieren", "Обновить"),
    "win.update_checking": ("Checking...", "Prüfe...", "Проверяю…"),
    "win.update_current": ("You have the latest version ({version}).",
                           "Sie haben die aktuelle Version ({version}).",
                           "У вас последняя версия ({version})."),
    "win.update_failed": ("Could not check for updates. Check the internet connection and try again.",
                          "Die Aktualisierung konnte nicht geprüft werden. Prüfen Sie die Internetverbindung.",
                          "Не удалось проверить обновления. Проверьте интернет и попробуйте ещё раз."),
    "win.help": ("Help", "Hilfe", "Справка"),
    "win.about": ("About", "Über", "О программе"),
    "win.about_text": (
        "Live Transcription {version}\n\nLocal recording, transcription and translation. "
        "Audio and text stay on this PC unless you explicitly select an external AI.\n\n"
        "Models and settings: {folder}",
        "Live Transcription {version}\n\nLokale Aufnahme, Transkription und Übersetzung. "
        "Audio und Text bleiben auf diesem PC, sofern Sie nicht ausdrücklich eine externe KI wählen.\n\n"
        "Modelle und Einstellungen: {folder}",
        "Live Transcription {version}\n\nЛокальная запись, расшифровка и перевод. "
        "Аудио и текст остаются на этом PC, если вы явно не выбрали внешний ИИ.\n\n"
        "Модели и настройки: {folder}"),
    "win.loading": ("Loading the speech recognition model...", "Lade das Spracherkennungsmodell...",
                    "Загружаю модель распознавания..."),
    "win.before": (" Before you start ", " Vor dem Start ", " Перед началом "),
    "win.interface": ("Interface language:", "Sprache der Oberfläche:", "Язык интерфейса:"),
    "win.advanced": ("Additional settings", "Weitere Einstellungen", "Дополнительные настройки"),
    "win.language": ("Meeting language:", "Sprache der Besprechung:", "Язык встречи:"),
    "win.microphone": ("Microphone (your voice):", "Mikrofon (Ihre Stimme):", "Микрофон (ваш голос):"),
    "win.mic_default": ("System microphone (now: {name})", "Systemmikrofon (jetzt: {name})",
                        "Системный микрофон (сейчас: {name})"),
    "win.mic_recorded": ("Recorded now: {name}. If you speak into a headset, choose it before the next meeting.",
                         "Aufgenommen wird: {name}. Wenn Sie in ein Headset sprechen, wählen Sie es vor der "
                         "nächsten Besprechung.",
                         "Сейчас записывается: {name}. Если вы говорите в гарнитуру, выберите её перед "
                         "следующей встречей."),
    "win.no_microphone": ("Do not record the microphone", "Mikrofon nicht aufnehmen", "Не записывать микрофон"),
    "win.computer": ("Computer sound\n(the other side):", "Computerton\n(die anderen):",
                     "Звук компьютера\n(собеседники):"),
    "win.all_devices": ("All devices are checked, so the other side is heard wherever the call's sound goes.",
                        "Alle Geräte sind ausgewählt, damit die anderen zu hören sind, egal wohin der Ton des Anrufs geht.",
                        "Отмечены все устройства: так собеседники будут слышны, куда бы ни шёл звук созвона."),
    "win.translate_to": ("Translate into:", "Übersetzen in:", "Переводить на:"),
    "win.translate_none": ("No translation", "Keine Übersetzung", "Без перевода"),
    "win.translate_note": ("Locally, nothing leaves the computer. The first time, the model for the "
                           "language pair is downloaded.",
                           "Lokal, nichts verlässt den Computer. Beim ersten Mal wird das Modell für "
                           "das Sprachpaar heruntergeladen.",
                           "Локально, текст никуда не уходит. В первый раз скачивается модель для "
                           "этой пары языков."),
    "win.translate_loading": ("Downloading the translation model for this language pair...",
                              "Das Übersetzungsmodell für dieses Sprachpaar wird heruntergeladen...",
                              "Скачивается модель перевода для этой пары языков..."),
    "win.translate_progress": ("Downloaded {done} of about {total} MB",
                               "{done} von ungefähr {total} MB heruntergeladen",
                               "Скачано {done} из примерно {total} МБ"),
    "win.translate_ready": ("Translation model is ready.", "Übersetzungsmodell ist bereit.",
                            "Модель перевода готова."),
    "win.translate_unsupported": ("The translation does not read this language; the meeting is "
                                  "transcribed without it.",
                                  "Die Übersetzung kennt diese Sprache nicht; die Besprechung wird ohne "
                                  "Übersetzung transkribiert.",
                                  "Перевод не знает этого языка; встреча расшифровывается без перевода."),
    "win.translate_choose_source": ("Choose the meeting language to download the model before recording.",
                                    "Wählen Sie die Besprechungssprache, um das Modell vor der Aufnahme zu laden.",
                                    "Выберите язык встречи, чтобы скачать модель до начала записи."),
    "win.translate_failed": ("Could not download the translation model: {error}",
                             "Das Übersetzungsmodell konnte nicht geladen werden: {error}",
                             "Не удалось скачать модель перевода: {error}"),
    "win.translation_head": ("Translation ({language})", "Übersetzung ({language})", "Перевод ({language})"),
    "win.transcript_head": ("Transcript", "Transkript", "Расшифровка"),
    "win.draft": ("Recognizing: {text}", "Erkennung: {text}", "Распознаётся: {text}"),
    "win.after_translate": ("Translate the text into:", "Den Text übersetzen in:", "Перевести текст на:"),
    "win.translate_local": ("(locally)", "(lokal)", "(локально)"),
    "win.check_translation": ("Check the translation with an AI: meaning, numbers, names",
                              "Übersetzung mit einer KI prüfen: Sinn, Zahlen, Namen",
                              "Проверить перевод с помощью ИИ: смысл, числа, имена"),
    "win.translation": ("translation", "Übersetzung", "Перевод"),
    "win.checked_translation": ("checked translation", "geprüfte Übersetzung", "Проверенный перевод"),
    "win.shots_of": ("Screenshots of:", "Bildschirmfotos von:", "Снимки экрана:"),
    "win.screen_n": ("Screen {n} ({w}×{h})", "Bildschirm {n} ({w}×{h})", "Экран {n} ({w}×{h})"),
    "win.screen_all": ("All screens", "Alle Bildschirme", "Все экраны"),
    "win.shots_note": ("Taken with a button during the recording and put into the text at their moment "
                       "(meeting.md). They stay on this computer.",
                       "Per Knopf während der Aufnahme, im Text an ihrer Stelle eingefügt (meeting.md). "
                       "Sie bleiben auf diesem Computer.",
                       "Делаются кнопкой во время записи и встают в текст в свой момент (meeting.md). "
                       "Остаются на этом компьютере."),
    "win.video_label": ("Screen video:", "Bildschirmvideo:", "Видео экрана:"),
    "win.video": ("Start the video of the main screen with the recording (meeting.mp4)",
                  "Video des Hauptbildschirms mit der Aufnahme starten (meeting.mp4)",
                  "Сразу записывать видео главного экрана (meeting.mp4)"),
    "win.video_note": ("Or start and stop it with the 🎥 button during the recording. A few frames a second, "
                       "enough for slides and documents; this window is left out. The video stays on this "
                       "computer. Tell the participants that the screen is recorded.",
                       "Oder während der Aufnahme mit dem 🎥-Knopf starten und beenden. Wenige Bilder pro "
                       "Sekunde, genug für Folien und Dokumente; dieses Fenster wird ausgelassen. Das Video "
                       "bleibt auf diesem Computer. Sagen Sie den Teilnehmenden, dass der Bildschirm "
                       "aufgenommen wird.",
                       "Или запускайте и останавливайте кнопкой 🎥 во время записи. Несколько кадров в "
                       "секунду, этого хватает для слайдов и документов; это окно в видео не попадает. Видео "
                       "остаётся на этом компьютере. Предупредите участников, что экран записывается."),
    "win.video_on": ("🎥 video", "🎥 Video", "🎥 видео"),
    "win.stop_question": ("Stop and save this recording?", "Aufnahme stoppen und speichern?",
                          "Остановить и сохранить запись?"),
    "win.show_live_text": ("Show transcript", "Transkript anzeigen", "Показать текст"),
    "win.hide_live_text": ("Hide transcript", "Transkript ausblenden", "Скрыть текст"),
    "win.video_started": ("Screen video from {time}", "Bildschirmvideo ab {time}", "Видео экрана с {time}"),
    "win.video_stopped": ("Screen video stopped at {time}", "Bildschirmvideo bei {time} beendet",
                          "Видео экрана остановлено на {time}"),
    "win.video_start": ("🎥  Record screen", "🎥  Bildschirm aufnehmen", "🎥  Записать экран"),
    "win.video_stop": ("■  Stop video", "■  Video beenden", "■  Остановить видео"),
    "win.video_saved": ("videos: {n}", "Videos: {n}", "видео: {n}"),
    "win.video_failed": ("Screen video failed: {error}. The sound and the text are recorded as usual.",
                         "Bildschirmvideo fehlgeschlagen: {error}. Ton und Text werden wie gewohnt aufgenommen.",
                         "Видео экрана не записывается: {error}. Звук и текст записываются как обычно."),
    "win.stage_video": ("Adding the sound to the video", "Füge den Ton zum Video hinzu",
                        "Добавляю звук в видео"),
    "win.shot": ("📷  Screenshot", "📷  Bildschirmfoto", "📷  Снимок экрана"),
    "win.shots_count": ("{n} taken", "{n} aufgenommen", "сделано: {n}"),
    "win.shot_failed": ("Screenshot failed: {error}", "Bildschirmfoto fehlgeschlagen: {error}",
                        "Снимок не удался: {error}"),
    "win.text_with_shots": ("text with screenshots", "Text mit Bildschirmfotos", "Текст со снимками"),
    "win.export_html": ("Export to HTML", "Als HTML exportieren", "Экспорт в HTML"),
    "win.exporting": ("Exporting to HTML...", "Exportiere als HTML...", "Экспортирую в HTML..."),
    "win.exported": ("Exported: {files}", "Exportiert: {files}", "Готово: {files}"),
    "win.export_failed": ("Export failed: {error}", "Export fehlgeschlagen: {error}", "Экспорт не удался: {error}"),
    "win.folder": ("Folder:", "Ordner:", "Папка:"),
    "win.choose_folder": ("Choose...", "Auswählen...", "Выбрать..."),
    "win.date_time": ("<date time>", "<Datum Uhrzeit>", "<дата время>"),
    "win.tell_people": ("Before starting, tell the participants that the meeting is being transcribed.",
                        "Sagen Sie den Teilnehmenden, dass die Besprechung transkribiert wird.",
                        "Перед началом предупредите участников, что встреча расшифровывается."),
    "win.start": ("●  Start recording", "●  Aufnahme starten", "●  Начать запись"),
    "win.start_video": ("●  Start video recording", "●  Videoaufnahme starten", "●  Начать запись видео"),
    "win.meter_mic": ("Microphone", "Mikrofon", "Микрофон"),
    "win.meter_computer": ("Computer sound", "Computerton", "Звук компьютера"),
    "win.silence": ("silence", "Stille", "тишина"),
    "win.mic_warning": (
        "The other side is heard, but your microphone has been silent for more than 20 seconds. Check "
        "that it is not muted (a button on the headset or in the call program) and that the same "
        "microphone is chosen here as in the call program.",
        "Die anderen sind zu hören, aber Ihr Mikrofon ist seit über 20 Sekunden still. Prüfen Sie, dass "
        "es nicht stummgeschaltet ist (Taste am Headset oder im Anrufprogramm) und dass hier dasselbe "
        "Mikrofon gewählt ist wie im Anrufprogramm.",
        "Собеседников слышно, а ваш микрофон молчит уже больше 20 секунд. Проверьте, что он не "
        "выключен (кнопка на гарнитуре или в программе созвона) и что здесь выбран тот же "
        "микрофон, что в программе созвона."),
    "win.text_hint": ("The text of the meeting will appear here.\n", "Hier erscheint der Text der Besprechung.\n",
                      "Здесь появится текст встречи.\n"),
    "win.to_end": ("↓ To the end", "↓ Zum Ende", "↓ К концу"),
    "win.stop": ("■  Stop", "■  Beenden", "■  Остановить"),
    "win.open_folder": ("Open folder", "Ordner öffnen", "Открыть папку"),
    "win.copy": ("Copy text", "Text kopieren", "Копировать текст"),
    "win.find_transcript": ("Find", "Suchen", "Найти"),
    "win.transcript_previous": ("Previous", "Zurück", "Назад"),
    "win.transcript_next": ("Next", "Weiter", "Далее"),
    "win.transcript_no_match": ("No matches", "Keine Treffer", "Совпадений нет"),
    "win.open_result_file": ("Open file", "Datei öffnen", "Открыть файл"),
    "win.playback_hint": ("Click a timestamp to listen from there.", "Zum Abspielen auf einen Zeitstempel klicken.",
                          "Нажмите на таймкод, чтобы прослушать запись с этого места."),
    "win.playing_from": ("Playing from {time}", "Wiedergabe ab {time}", "Воспроизведение с {time}"),
    "win.stop_playback": ("Stop playback", "Wiedergabe stoppen", "Остановить звук"),
    "win.playback_failed": ("Could not play the recording. {error}", "Die Aufnahme konnte nicht abgespielt werden. {error}",
                            "Не удалось воспроизвести запись. {error}"),
    "win.hide_translation": ("Hide translation", "Übersetzung ausblenden", "Скрыть перевод"),
    "win.show_translation": ("Show translation", "Übersetzung anzeigen", "Показать перевод"),
    "win.nothing_title": ("Nothing to record", "Nichts aufzunehmen", "Нечего записывать"),
    "win.nothing_text": ("Choose a microphone or at least one sound device.",
                         "Wählen Sie ein Mikrofon oder mindestens ein Tongerät.",
                         "Выберите микрофон или хотя бы одно устройство звука."),
    "win.no_sound": ("No sound comes from “{name}”: nothing is being recorded. Stop, check or choose another microphone, and start again.",
                     "Von „{name}“ kommt kein Ton: Es wird nichts aufgenommen. Beenden Sie, prüfen oder wechseln Sie das Mikrofon und starten Sie neu.",
                     "Звук с «{name}» не поступает: запись не идёт. Остановите её, проверьте или смените микрофон и начните снова."),
    "win.start_failed": ("Could not start recording", "Aufnahme konnte nicht starten", "Не удалось начать запись"),
    "win.recording": ("●  Recording", "●  Aufnahme läuft", "●  Идёт запись"),
    "win.stopping": ("Stopping, writing the last phrases...", "Beende, schreibe die letzten Sätze...",
                     "Останавливаю, дописываю последние фразы..."),
    "win.stopping_safe": ("The recording is already saved. Please keep this window open.",
                          "Die Aufnahme ist bereits gespeichert. Bitte lassen Sie dieses Fenster offen.",
                          "Запись уже сохранена. Не закрывайте окно."),
    "win.stop_failed": ("Could not finish the recording: {error}",
                       "Die Aufnahme konnte nicht abgeschlossen werden: {error}",
                       "Не удалось завершить запись: {error}"),
    "win.stage_recorded": ("Recording stopped", "Aufnahme beendet", "Запись остановлена"),
    "win.stage_phrases": ("Recognizing the last phrases", "Erkenne die letzten Sätze",
                          "Распознаю последние фразы"),
    "win.stage_translation": ("Finishing the translation", "Beende die Übersetzung",
                              "Завершаю перевод"),
    "win.stopped": ("Recording stopped: {length}", "Aufnahme beendet: {length}", "Запись остановлена: {length}"),
    "win.after": (" Results ", " Ergebnisse ", " Результаты "),
    "win.after_intro": ("Choose what should be prepared from this recording.",
                        "Wählen Sie, was aus dieser Aufnahme erstellt werden soll.",
                        "Выберите, что подготовить из этой записи."),
    "win.section_transcript": ("TRANSCRIPT", "TRANSKRIPT", "РАСШИФРОВКА"),
    "win.live_saved": ("Live text saved: {path}", "Live-Text gespeichert: {path}", "Текст на лету сохранён: {path}"),
    "win.recording_saved": ("Recording saved to {path}", "Aufnahme gespeichert unter {path}",
                            "Запись сохранена в {path}"),
    "queue.waiting": ("Waiting", "Wartet", "Ожидает"),
    "queue.active": ("Processing", "In Bearbeitung", "Обрабатывается"),
    "queue.done": ("Done", "Fertig", "Готово"),
    "queue.failed": ("Failed", "Fehlgeschlagen", "Ошибка"),
    "queue.skipped": ("Skipped", "Übersprungen", "Пропущен"),
    "queue.stopped": ("Stopped", "Gestoppt", "Остановлен"),
    "queue.retry": ("Retry selected file", "Ausgewählte Datei erneut verarbeiten", "Повторить для выбранного файла"),
    "queue.title": ("File queue", "Dateiwarteschlange", "Очередь файлов"),
    "queue.count": ("Ready to process: {ready} · Will skip: {skipped}",
                    "Bereit: {ready} · Werden übersprungen: {skipped}",
                    "К обработке: {ready} · Будет пропущено: {skipped}"),
    "queue.no_action": ("No action selected", "Keine Aktion ausgewählt", "Действие не выбрано"),
    "queue.empty": ("No supported files found.", "Keine unterstützten Dateien gefunden.",
                    "Поддерживаемые файлы не найдены."),
    "queue.remove": ("Remove from queue", "Aus der Warteschlange entfernen", "Убрать из очереди"),
    "queue.text_options": ("Text files will be skipped because no text processing is selected.",
                           "Textdateien werden übersprungen, da keine Textverarbeitung ausgewählt ist.",
                           "Текстовые файлы будут пропущены: для них не выбрано ни одного действия."),
    "win.live_transcription": ("Transcribe while recording", "Während der Aufnahme transkribieren",
                               "Транскрибировать во время записи"),
    "win.model_wait_failed": ("The model failed to load. Turn off live transcription to record.",
                              "Das Modell konnte nicht geladen werden. Deaktivieren Sie die Live-Transkription, um aufzunehmen.",
                              "Модель не загрузилась. Чтобы начать запись, отключите расшифровку во время записи."),
    "win.record_only": ("Translation is available after recording.", "Die Übersetzung ist nach der Aufnahme verfügbar.",
                        "Перевод доступен после записи."),
    "win.record_now": ("Record without transcription", "Ohne Transkription aufnehmen",
                        "Записать без расшифровки"),
    "win.retry_model": ("Retry", "Erneut versuchen", "Повторить"),
    "win.model_download": ("Downloading the recognition model (about 1.6 GB)…",
                            "Spracherkennungsmodell wird heruntergeladen (ca. 1,6 GB)…",
                            "Скачиваю модель распознавания (около 1,6 ГБ)…"),
    "win.model_download_progress": ("Downloading the recognition model ({done} of {total} MB)…",
                                     "Spracherkennungsmodell wird heruntergeladen ({done} von {total} MB)…",
                                     "Скачиваю модель распознавания ({done} из {total} МБ)…"),
    "win.preset_text": ("Text only", "Nur Text", "Только текст"),
    "win.preset_translation": ("Text and translation", "Text und Übersetzung", "Текст и перевод"),
    "win.preset_summary": ("Text and summary", "Text und Zusammenfassung", "Текст и выжимка"),
    "win.preset_only_translation": ("Translate", "Übersetzen", "Перевести"),
    "win.preset_only_summary": ("Summarize", "Zusammenfassen", "Сделать выжимку"),
    "win.stage_save_recording": ("Saving the recording", "Aufnahme wird gespeichert", "Сохраняю запись"),
    "win.shot_permission": ("Allow screen recording for the app in macOS System Settings.",
                             "Erlauben Sie Bildschirmaufnahmen für die App in den macOS-Systemeinstellungen.",
                             "Разрешите приложению запись экрана в системных настройках macOS."),
    "win.redo": ("Create an improved transcript from the full recording",
                 "Ein verbessertes Transkript aus der vollständigen Aufnahme erstellen",
                 "Создать улучшенную расшифровку из полной записи"),
    "win.split_call": ("Split the other side by voice, people in total:",
                       "Die anderen nach Stimme trennen, Personen insgesamt:",
                       "Разделить собеседников по голосам, всего человек:"),
    "win.split": ("Split by speaker, people:", "Nach Sprechern trennen, Personen:", "Разделить по говорящим, человек:"),
    "win.count_note_call": ("including you; 0 = don't know", "Sie mitgezählt; 0 = weiß nicht",
                            "вместе с вами; 0 = не знаю"),
    "win.count_note": ("0 = don't know", "0 = weiß nicht", "0 = не знаю"),
    "win.check": ("Check the text with an AI: names instead of numbers, phrases with the wrong speaker",
                  "Text mit einer KI prüfen: Namen statt Nummern, Sätze beim falschen Sprecher",
                  "Проверить текст с помощью ИИ: имена вместо номеров, реплики с чужой меткой"),
    "win.summary": ("Make a summary with an AI", "Zusammenfassung mit einer KI erstellen",
                    "Сделать выжимку с помощью ИИ"),
    "win.summary_original": ("Original language", "Originalsprache", "На языке оригинала"),
    "win.summary_translated": ("Translation language ({language})", "Übersetzungssprache ({language})",
                               "Язык перевода ({language})"),
    "win.ai": ("AI:", "KI:", "ИИ:"),
    "win.searching": ("Looking for installed AIs and checking the login...",
                      "Suche installierte KIs und prüfe die Anmeldung...",
                      "Ищу установленные ИИ и проверяю вход..."),
    "win.path": ("Path to claude, codex, gemini, copilot or qwen (or their folder), or the address of a local server, "
                 "for example http://127.0.0.1:11434:",
                 "Pfad zu claude, codex, gemini, copilot oder qwen (oder deren Ordner) oder die Adresse eines lokalen Servers, "
                 "zum Beispiel http://127.0.0.1:11434:",
                 "Путь к claude, codex, gemini, copilot или qwen (или к их папке), или адрес локального сервера, "
                 "например http://127.0.0.1:11434:"),
    "win.try_path": ("Check", "Prüfen", "Проверить"),
    "win.mention_label": ("Mentions of me:", "Erwähnungen von mir:", "Обращения ко мне:"),
    "win.mention_on": ("Tell me when I am named or addressed", "Melden, wenn ich genannt oder angesprochen werde",
                       "Сообщать, когда ко мне обращаются"),
    "win.mention_note": ("Names separated by commas, e.g. Sergey, Serge, Baranov; Russian case forms are found too.",
                         "Namen durch Kommas getrennt, z. B. Sergej, Serge, Baranow; russische Fälle werden mit erkannt.",
                         "Через запятую, например: Сергей, Серёжа, Sergey. Падежи (Сергея, Сергею…) находятся сами."),
    "win.mention_sound": ("with a sound", "mit Ton", "со звуком"),
    "win.mention_mic": ("also my microphone (people next to me)", "auch mein Mikrofon (Personen neben mir)",
                        "также мой микрофон (люди рядом со мной)"),
    "win.mention_empty": ("Enter how you are called, or untick the mention check.",
                          "Geben Sie ein, wie Sie genannt werden, oder schalten Sie die Erwähnungen aus.",
                          "Введите, как вас называют, или снимите галочку обращений."),
    "win.mention_title": ("You were mentioned", "Sie wurden erwähnt", "Вас упомянули"),
    "win.mention_alert": ("You were mentioned ({time}): {quote}", "Sie wurden erwähnt ({time}): {quote}",
                          "Вас упомянули ({time}): {quote}"),
    "win.mention_count": ("Mentions: {n}", "Erwähnungen: {n}", "Упоминаний: {n}"),
    "win.mention_show": ("Show", "Anzeigen", "Перейти"),
    "win.mentions_file": ("mentions", "Erwähnungen", "Упоминания"),
    "win.install_ai": ("Connect an AI…", "KI verbinden…", "Подключить ИИ…"),
    "win.install_other": ("Connect another AI…", "Weitere KI verbinden…", "Подключить другой ИИ…"),
    "win.copy_short": ("Copy", "Kopieren", "Копировать"),
    "setup.title": ("Connect an AI", "KI verbinden", "Подключение ИИ"),
    "setup.intro": ("An AI is only needed for checking the text and writing the summary. The program connects to "
                    "your own account, just as you sign in on a website; it costs nothing extra. Which account do "
                    "you have?",
                    "Eine KI wird nur für die Textprüfung und die Zusammenfassung gebraucht. Das Programm verbindet "
                    "sich mit Ihrem eigenen Konto, so wie Sie sich auf einer Website anmelden; das kostet nichts "
                    "extra. Welches Konto haben Sie?",
                    "ИИ нужен только для проверки текста и выжимки. Программа подключается к вашему собственному "
                    "аккаунту — так же, как вы входите на сайт; ничего дополнительно платить не нужно. Какой "
                    "аккаунт у вас есть?"),
    "setup.claude_account": ("Claude", "Claude", "Claude"),
    "setup.codex_account": ("ChatGPT", "ChatGPT", "ChatGPT"),
    "setup.claude_need": ("A Claude account with a paid plan (Pro, Max or a company plan); the free plan is not "
                          "enough.",
                          "Ein Claude-Konto mit einem bezahlten Abo (Pro, Max oder Firmen-Abo); das kostenlose "
                          "reicht nicht.",
                          "Аккаунт Claude с платной подпиской (Pro, Max или рабочей); бесплатного не хватит."),
    "setup.codex_need": ("A ChatGPT account; with Plus, Pro or a company plan it works for sure.",
                         "Ein ChatGPT-Konto; mit Plus, Pro oder einem Firmen-Abo funktioniert es sicher.",
                         "Аккаунт ChatGPT; с подпиской Plus, Pro или рабочей точно работает."),
    "setup.choose": ("Connect {name}", "{name} verbinden", "Подключить {name}"),
    "setup.no_account": ("No account yet? Create one first:", "Noch kein Konto? Erst eines anlegen:",
                         "Нет аккаунта? Сначала заведите его:"),
    "setup.back_to_choice": ("Back to the choice of AI", "Zurück zur Auswahl der KI", "Назад к выбору ИИ"),
    "setup.card_ready": ("Connected", "Verbunden", "Подключён"),
    "setup.card_login": ("Sign in", "Anmelden", "Войти в аккаунт"),
    "setup.connect": ("Connect {name}", "{name} verbinden", "Подключение {name}"),
    "setup.step_button": ("Press the blue button below. A {shell} window with text opens: you do not have to type "
                          "anything in it.",
                          "Drücken Sie die blaue Schaltfläche unten. Ein {shell}-Fenster mit Text öffnet sich: Sie "
                          "müssen darin nichts eintippen.",
                          "Нажмите синюю кнопку ниже. Откроется окно {shell} с текстом — печатать в нём ничего не "
                          "нужно."),
    "setup.step_uac": ("If Windows asks “Do you want to allow this app to make changes?”, press Yes.",
                       "Wenn Windows fragt „Möchten Sie zulassen, dass durch diese App Änderungen vorgenommen "
                       "werden?“, klicken Sie auf Ja.",
                       "Если Windows спросит «Разрешить этому приложению вносить изменения?», нажмите «Да»."),
    "setup.step_wait": ("Wait one to three minutes while it installs.",
                        "Warten Sie ein bis drei Minuten, während installiert wird.",
                        "Подождите одну–три минуты, пока идёт установка."),
    "setup.step_browser": ("Your browser opens. Sign in to your {account} account there and confirm (Authorize / "
                           "Continue).",
                           "Ihr Browser öffnet sich. Melden Sie sich dort bei Ihrem {account}-Konto an und "
                           "bestätigen Sie (Authorize / Continue).",
                           "Откроется браузер. Войдите в свой аккаунт {account} и подтвердите вход (кнопка "
                           "Authorize или Continue)."),
    "setup.step_back": ("Come back here. This window notices by itself when everything is ready.",
                        "Kommen Sie hierher zurück. Dieses Fenster merkt selbst, wenn alles fertig ist.",
                        "Вернитесь сюда. Это окно само заметит, когда всё готово."),
    "setup.state_checking": ("Checking this computer…", "Dieser Computer wird geprüft…", "Проверяю компьютер…"),
    "setup.state_missing": ("{name} is not installed on this computer yet.",
                            "{name} ist auf diesem Computer noch nicht installiert.",
                            "{name} ещё не установлен на этом компьютере."),
    "setup.state_login": ("{name} is installed; only the sign-in is missing.",
                          "{name} ist installiert; es fehlt nur noch die Anmeldung.",
                          "{name} установлен, осталось только войти в аккаунт."),
    "setup.state_started": ("Running in the {shell} window. Follow the steps there and sign in in the browser.",
                            "Läuft im {shell}-Fenster. Folgen Sie dort den Schritten und melden Sie sich im "
                            "Browser an.",
                            "Идёт в окне {shell}. Следите за шагами там и войдите в браузере."),
    "setup.state_ready": ("{name} is connected and ready", "{name} ist verbunden und bereit",
                          "{name} подключён и готов"),
    "setup.install": ("Install and sign in", "Installieren und anmelden", "Установить и войти"),
    "setup.login": ("Sign in", "Anmelden", "Войти в аккаунт"),
    "setup.done": ("✓  Done", "✓  Fertig", "✓  Готово"),
    "setup.started_note": ("Closed the window by mistake, or nothing happens? Press the button again.",
                           "Fenster versehentlich geschlossen oder passiert nichts? Drücken Sie die Schaltfläche "
                           "erneut.",
                           "Случайно закрыли окно или ничего не происходит? Нажмите кнопку ещё раз."),
    "setup.expert_show": ("For specialists: the commands ▸", "Für Fachleute: die Befehle ▸",
                          "Для специалистов: команды ▸"),
    "setup.expert_hide": ("For specialists: the commands ▾", "Für Fachleute: die Befehle ▾",
                          "Для специалистов: команды ▾"),
    "install.claude_name": ("Claude", "Claude", "Claude"),
    "install.codex_name": ("ChatGPT", "ChatGPT", "ChatGPT"),
    "install.shell_intro": ("Connecting {name} to Live Transcription. Please do not close this window; you do not "
                            "need to type anything.",
                            "{name} wird mit Live Transcription verbunden. Bitte dieses Fenster nicht schließen; "
                            "Sie müssen nichts eintippen.",
                            "Подключаю {name} к Live Transcription. Не закрывайте это окно; печатать ничего не "
                            "нужно."),
    "install.shell_step": ("Step {n} of {total}: {what}", "Schritt {n} von {total}: {what}",
                           "Шаг {n} из {total}: {what}"),
    "install.do_claude": ("installing Claude…", "Claude wird installiert…", "устанавливаю Claude…"),
    "install.do_codex": ("installing the ChatGPT program (Codex)…", "das ChatGPT-Programm (Codex) wird installiert…",
                         "устанавливаю программу ChatGPT (Codex)…"),
    "install.do_node": ("installing Node.js, which the ChatGPT program needs (Windows may ask you to allow it)…",
                        "Node.js wird installiert, das das ChatGPT-Programm braucht (Windows fragt eventuell nach "
                        "Erlaubnis)…",
                        "устанавливаю Node.js, он нужен программе ChatGPT (Windows может спросить разрешения)…"),
    "install.do_path": ("making it available in Terminal…", "im Terminal verfügbar machen…",
                        "делаю доступным в Терминале…"),
    "install.do_login": ("the browser opens now: sign in to your account and confirm.",
                         "der Browser öffnet sich jetzt: Melden Sie sich an und bestätigen Sie.",
                         "сейчас откроется браузер: войдите в свой аккаунт и подтвердите вход."),
    "install.shell_failed": ("The installation did not work. Check the internet connection and press the blue "
                             "button in Live Transcription again.",
                             "Die Installation hat nicht geklappt. Prüfen Sie die Internetverbindung und drücken "
                             "Sie die blaue Schaltfläche in Live Transcription erneut.",
                             "Установка не удалась. Проверьте интернет и снова нажмите синюю кнопку в Live "
                             "Transcription."),
    "install.shell_done": ("Done. You can close this window and go back to Live Transcription.",
                           "Fertig. Sie können dieses Fenster schließen und zu Live Transcription zurückkehren.",
                           "Готово. Это окно можно закрыть и вернуться в Live Transcription."),
    "win.ai_rules": ("The text goes to the chosen AI under your account (a local model keeps it on the "
                     "computer), so only if the rules you work under allow it.",
                     "Der Text geht an die gewählte KI unter Ihrem Konto (ein lokales Modell behält ihn auf "
                     "dem Computer), also nur, wenn Ihre Regeln das erlauben.",
                     "Текст уйдёт в выбранный ИИ под вашим аккаунтом (у локальной модели останется на "
                     "компьютере), поэтому только если ваши правила это разрешают."),
    "win.delete_sound": ("Delete the meeting sound (meeting.wav) after processing",
                         "Ton der Besprechung (meeting.wav) nach der Verarbeitung löschen",
                         "Удалить звук встречи (meeting.wav) после обработки"),
    "win.run": ("Create results", "Ergebnisse erstellen", "Выполнить расшифровку"),
    "win.run_transcribe": ("Transcribe", "Transkribieren",
        "Выполнить расшифровку"),
    "win.run_translate": ("Translate", "Übersetzen",
        "Выполнить перевод"),
    "win.run_summary": ("Create summary", "Zusammenfassung erstellen",
        "Сделать выжимку"),
    "win.run_transcribe_translate": ("Transcribe and translate", "Transkribieren und übersetzen",
        "Выполнить расшифровку и перевод"),
    "win.run_transcribe_summary": ("Transcribe and summarize", "Transkribieren und zusammenfassen",
        "Выполнить расшифровку и сделать выжимку"),
    "win.run_translate_summary": ("Translate and summarize", "Übersetzen und zusammenfassen",
        "Перевести и сделать выжимку"),
    "win.run_transcribe_translate_summary": ("Transcribe, translate and summarize", "Transkribieren, übersetzen und zusammenfassen",
        "Выполнить расшифровку, перевод и выжимку"),
    # --- a recording made elsewhere (Teams, Zoom, phone, ...) ------------------------------------
    # --- home screen: the two ways in -------------------------------------------------------------
    "home.live_title": ("Meeting now", "Besprechung jetzt", "Встреча сейчас"),
    "home.live_text": ("The text appears during the call in Teams, Zoom or a meeting room.",
                       "Der Text erscheint während des Gesprächs in Teams, Zoom oder im Raum.",
                       "Текст появляется прямо во время созвона в Teams, Zoom или в переговорной."),
    "home.live_button": ("Start", "Starten", "Начать"),
    "home.file_title": ("Existing recording", "Vorhandene Aufnahme", "Готовая запись"),
    "home.file_text": ("An audio or video file recorded earlier, or a .txt transcript.",
                       "Eine früher aufgenommene Audio- oder Videodatei oder ein .txt-Transkript.",
                       "Аудио- или видеофайл, записанный раньше, либо расшифровка .txt."),
    "home.file_button": ("Choose file…", "Datei wählen…", "Выбрать файл…"),
    "home.file_drop_text": ("Drop audio, video or transcript files into this window.",
                           "Audio-, Video- oder Transkriptdateien hierher ziehen.",
                           "Перетащите в это окно аудио, видео или текст расшифровки."),
    "home.recent": ("RECENT RECORDINGS", "LETZTE AUFNAHMEN", "НЕДАВНИЕ ЗАПИСИ"),
    "home.kind_live": ("meeting", "Besprechung", "встреча"),
    "home.kind_file": ("recording", "Aufnahme", "запись"),
    "home.source_missing": ("The original recording is unavailable.", "Die Originalaufnahme ist nicht verfügbar.",
                            "Исходная запись недоступна."),
    "home.remove_recent": ("Remove…", "Entfernen…", "Удалить…"),
    "home.keep_recent": ("Cancel", "Abbrechen", "Отмена"),
    "home.remove_only": ("Remove from history", "Aus dem Verlauf entfernen", "Убрать из истории"),
    "home.delete_files": ("Delete all files", "Alle Dateien löschen", "Удалить все файлы"),
    "home.delete_confirm": ("Permanently delete {count} files belonging to this recording, including the original if it is still available?\n\nOriginal: {source}\nResults: {folder}",
                            "{count} Dateien dieser Aufnahme einschließlich des Originals, sofern vorhanden, endgültig löschen?\n\nOriginal: {source}\nErgebnisse: {folder}",
                            "Удалить безвозвратно все файлы этой записи ({count}), включая оригинал, если он ещё доступен?\n\nОригинал: {source}\nРезультаты: {folder}"),
    "win.back": ("←  Back", "←  Zurück", "←  Назад"),
    "win.pick_title": ("Choose recordings to transcribe", "Aufnahmen zum Transkribieren wählen",
                       "Выберите записи для расшифровки"),
    "win.media_files": ("Recordings and transcripts", "Aufnahmen und Transkripte", "Записи и расшифровки"),
    "win.invalid_files_title": ("Files could not be opened", "Dateien konnten nicht geöffnet werden",
                               "Не удалось открыть файлы"),
    "win.invalid_files": ("These files could not be read as recordings with audio or UTF-8 transcripts.\n\n{files}",
                         "Diese Dateien konnten weder als Aufnahmen mit Ton noch als UTF-8-Transkripte gelesen werden.\n\n{files}",
                         "Эти файлы не удалось прочитать как записи со звуком или расшифровки в UTF-8.\n\n{files}"),
    "win.all_files": ("All files", "Alle Dateien", "Все файлы"),
    "win.files_after": (" Transcribe a recording ", " Aufnahme transkribieren ", " Расшифровка записи "),
    "win.files_chosen": ("{count} file(s) chosen", "{count} Datei(en) gewählt", "Выбрано файлов: {count}"),
    "win.files_intro": ("Choose what should be prepared. The results go into a folder named after "
                        "each recording, next to it.",
                        "Wählen Sie, was erstellt werden soll. Die Ergebnisse kommen in einen Ordner "
                        "mit dem Namen der Aufnahme, gleich daneben.",
                        "Выберите, что подготовить. Результаты появятся в папке с именем записи рядом "
                        "с ней."),
    "win.change_files": ("Other files…", "Andere Dateien…", "Другие файлы…"),
    "win.file_language": ("Language of the recording:", "Sprache der Aufnahme:", "Язык записи:"),
    "win.transcripts_only": ("Only .txt transcripts are chosen: they can be translated or summarized.",
                             "Nur .txt-Transkripte gewählt: sie können übersetzt oder zusammengefasst werden.",
                             "Выбраны только расшифровки .txt: их можно перевести или сделать выжимку."),
    "win.back_to_start": ("Back to start", "Zurück zum Start", "На начальный экран"),
    "win.processing_estimate": ("This may take several minutes; you can work on meanwhile. The window tells you when it is done.",
                                "Dies kann einige Minuten dauern; Sie können weiterarbeiten. Das Fenster meldet, wenn es fertig ist.",
                                "Это может занять несколько минут; можно заниматься другим. Окно сообщит, когда всё будет готово."),
    "win.close": ("Close", "Schließen", "Закрыть"),
    "win.new_recording": ("New recording", "Neue Aufnahme", "Новая запись"),
    "win.no_ai": ("No AI ready to use (installed and logged in).",
                  "Keine KI einsatzbereit (installiert und angemeldet).",
                  "Нет ИИ, готового к работе (установленного и с выполненным входом)."),
    "win.not_found_title": ("Not found", "Nicht gefunden", "Не найдено"),
    "win.not_logged_title": ("Not logged in", "Nicht angemeldet", "Вход не выполнен"),
    "win.found_but": ("{title} found, but {reason}.", "{title} gefunden, aber {reason}.", "{title} найден, но {reason}."),
    "win.nothing_to_do_title": ("Nothing to do", "Nichts zu tun", "Нечего делать"),
    "win.nothing_to_do": ("Check what should be done with the recording, or press \"Close\".",
                          "Wählen Sie aus, was mit der Aufnahme geschehen soll, oder klicken Sie auf „Schließen“.",
                          "Отметьте, что сделать с записью, или нажмите «Закрыть»."),
    "win.wait_title": ("Please wait", "Bitte warten", "Подождите"),
    "win.wait": ("Still checking which AIs are installed and logged in. This takes a few seconds.",
                 "Prüfe noch, welche KIs installiert und angemeldet sind. Das dauert ein paar Sekunden.",
                 "Ещё проверяю, какие ИИ установлены и где выполнен вход. Это несколько секунд."),
    "win.no_ai_install": (
        "The text check, the summary and the translation check need an AI, and none is ready on this "
        "computer. To use them, install one and sign in with your account: Claude Code (claude, then "
        "/login), ChatGPT through the Codex CLI (codex login), Gemini CLI (gemini, Sign in with Google), "
        "GitHub Copilot CLI (copilot login) or Qwen Code (qwen, then /auth); or start a local model in "
        "Ollama, LM Studio, Jan or GPT4All. Then press Search again. Transcription, speakers and "
        "translation work without an AI.",
        "Textprüfung, Zusammenfassung und Übersetzungsprüfung brauchen eine KI, und auf diesem Computer "
        "ist keine einsatzbereit. Installieren Sie eine und melden Sie sich mit Ihrem Konto an: Claude "
        "Code (claude, dann /login), ChatGPT über die Codex CLI (codex login), Gemini CLI (gemini, Sign "
        "in with Google), GitHub Copilot CLI (copilot login) oder Qwen Code (qwen, dann /auth); oder "
        "starten Sie ein lokales Modell in Ollama, LM Studio, Jan oder GPT4All. Dann auf Erneut suchen "
        "klicken. Transkription, Sprecher und Übersetzung funktionieren auch ohne KI.",
        "Проверка текста, выжимка и проверка перевода делаются с помощью ИИ, а на этом компьютере нет "
        "ни одного готового к работе. Чтобы они появились, установите один из них и войдите своим "
        "аккаунтом: Claude Code (claude, затем /login), ChatGPT через Codex CLI (codex login), Gemini CLI "
        "(gemini, Sign in with Google), GitHub Copilot CLI (copilot login) или Qwen Code (qwen, затем "
        "/auth); либо запустите локальную модель в Ollama, LM Studio, Jan или GPT4All. Затем нажмите "
        "«Искать снова». Расшифровка, разделение по говорящим и перевод работают и без ИИ."),
    "win.search_again": ("Search again", "Erneut suchen", "Искать снова"),
    "win.no_ai_title": ("No AI", "Keine KI", "Нет ИИ"),
    "win.no_ai_text": ("The check and the summary need an AI: enter a path or uncheck them.",
                       "Prüfung und Zusammenfassung brauchen eine KI: Pfad angeben oder die Häkchen entfernen.",
                       "Для проверки и выжимки нужен ИИ: укажите путь или снимите эти галочки."),
    "win.processing": ("Processing...", "Verarbeitung...", "Обработка..."),
    "win.processing_visible": ("Creating the selected results. You can stop the process safely.",
                               "Die ausgewählten Ergebnisse werden erstellt. Der Vorgang kann sicher beendet werden.",
                               "Создаю выбранные результаты. Обработку можно безопасно остановить."),
    "win.cancel": ("■  Stop processing", "■  Verarbeitung abbrechen", "■  Остановить обработку"),
    "win.cancelling": ("Stopping the processing...", "Breche die Verarbeitung ab...", "Останавливаю обработку..."),
    "win.cancelled": ("Processing stopped", "Verarbeitung abgebrochen", "Обработка остановлена"),
    "win.cancelled_note": ("Processing stopped. Files that were already finished are kept; the meeting sound "
                           "is not deleted. Run starts it again.",
                           "Verarbeitung abgebrochen. Bereits fertige Dateien bleiben erhalten; der Ton der "
                           "Besprechung wird nicht gelöscht. „Ausführen“ startet sie erneut.",
                           "Обработка остановлена. Уже готовые файлы сохранены, звук встречи не удалён. "
                           "«Выполнить» запустит её заново."),
    "win.processing_title": ("Processing", "Verarbeitung läuft", "Идёт обработка"),
    "win.close_processing": ("Stop the processing and close the window?\nFiles that are already finished are kept.",
                             "Verarbeitung abbrechen und Fenster schließen?\nBereits fertige Dateien bleiben erhalten.",
                             "Остановить обработку и закрыть окно?\nУже готовые файлы сохранятся."),
    "win.done": ("Done", "Fertig", "Готово"),
    "win.done_errors": ("Done, with errors", "Fertig, mit Fehlern", "Готово, но с ошибками"),
    "win.done_in": ("Done in {time}", "Fertig in {time}", "Готово за {time}"),
    "win.done_with_errors": ("Finished with errors: see the details",
                             "Mit Fehlern beendet: siehe Details",
                             "Закончено с ошибками: см. подробности"),
    "win.no_results": ("No result file was made.", "Es wurde keine Ergebnisdatei erstellt.",
                       "Файлы результатов не созданы."),
    "win.run_again": ("Change the settings and run again", "Einstellungen ändern und erneut ausführen",
                      "Изменить настройки и запустить снова"),
    "win.details_show": ("Details ▸", "Details ▸", "Подробности ▸"),
    "win.details_hide": ("Details ▾", "Details ▾", "Подробности ▾"),
    "win.notify_done": ("{name}: the results are ready.", "{name}: Die Ergebnisse sind fertig.",
                        "{name}: результаты готовы."),
    "win.notify_errors": ("{name}: finished with errors.", "{name}: mit Fehlern beendet.",
                          "{name}: закончено с ошибками."),
    "win.probe_mic_silent": ("no sound: say something to test it", "kein Ton: sagen Sie etwas zum Test",
                             "нет звука: скажите что-нибудь для проверки"),
    "win.probe_computer": ("moves when the computer plays sound", "bewegt sich, wenn der Computer Ton abspielt",
                           "двигается, когда компьютер воспроизводит звук"),
    "step.transcribe": ("Transcription", "Transkription", "Расшифровка"),
    "step.speakers": ("Speakers", "Sprecher", "Разделение по говорящим"),
    "step.check": ("AI check of the text", "KI-Prüfung des Textes", "Проверка текста ИИ"),
    "step.translate": ("Translation: {language}", "Übersetzung: {language}", "Перевод: {language}"),
    "step.check_translation": ("AI check of the translation", "KI-Prüfung der Übersetzung", "Проверка перевода ИИ"),
    "step.summary": ("Summary", "Zusammenfassung", "Выжимка"),
    "step.file": ("File {n} of {total}: {name}", "Datei {n} von {total}: {name}", "Файл {n} из {total}: {name}"),
    "step.left": ("about {time} left", "noch etwa {time}", "осталось около {time}"),
    "step.minutes": ("{n} min", "{n} Min.", "{n} мин"),
    "step.under_minutes": ("1 min", "1 Min.", "1 мин"),
    "step.on_cpu": ("on the CPU, slower", "auf der CPU, langsamer", "на процессоре, медленнее"),
    "step.skipped": ("skipped", "übersprungen", "пропущено"),
    "win.open": ("Open: {what}", "Öffnen: {what}", "Открыть: {what}"),
    "win.checked_text": ("checked text", "geprüfter Text", "Проверенный текст"),
    "win.text": ("text", "Text", "Текст"),
    "win.summary_file": ("summary", "Zusammenfassung", "Выжимку"),
    "win.ready": ("Ready to record", "Bereit zur Aufnahme", "Готово к записи"),
    "win.model_failed": ("The model did not load", "Das Modell wurde nicht geladen", "Модель не загрузилась"),
    "win.error": ("Error", "Fehler", "Ошибка"),
    "win.model_failed_text": ("The speech recognition model did not load:\n{error}\n\nRun {setup}.",
                              "Das Spracherkennungsmodell wurde nicht geladen:\n{error}\n\nFühren Sie {setup} aus.",
                              "Модель распознавания не загрузилась:\n{error}\n\nЗапустите {setup}."),
    "win.recording_title": ("Recording", "Aufnahme läuft", "Идёт запись"),
    "win.close_question": ("Stop recording and close the window?\nThe text and the sound are kept.",
                           "Aufnahme beenden und Fenster schließen?\nText und Ton bleiben erhalten.",
                           "Остановить запись и закрыть окно?\nТекст и звук сохранятся."),
    "win.stopping_short": ("Stopping...", "Beende...", "Останавливаю..."),

    # --- shortcuts and menu entries -------------------------------------------------------------
    "link.transcribe": ("Transcribe a recording", "Aufnahme transkribieren", "Расшифровать запись"),
    "link.live": ("Live meeting transcription", "Besprechung live transkribieren", "Расшифровка встречи на лету"),
    "link.setup": ("Setup and update", "Installation und Update", "Установка и обновление"),
}


def system_language() -> str:
    """The display language of the system, if it is one of LANGUAGES; else the default."""
    code = ""
    if os.name == "nt":
        try:
            import ctypes
            primary = ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF  # LANGID's primary language
            code = {0x09: "en", 0x07: "de", 0x19: "ru"}.get(primary, "")
        except (AttributeError, OSError):
            pass
    else:
        for variable in ("LC_ALL", "LC_MESSAGES", "LANG", "LANGUAGE"):
            value = os.environ.get(variable, "")
            if value and value not in ("C", "POSIX") and not value.startswith("C."):
                code = value[:2].lower()
                break
    return code if code in LANGUAGES else DEFAULT


def saved_language() -> str | None:
    settings = configparser.ConfigParser()
    settings.read(SETTINGS_FILE, encoding="utf-8")
    code = settings.get("ui", "language", fallback=None)
    return code if code in LANGUAGES else None


def save_language(code: str) -> None:
    """Remembers the language in ui.local.ini, keeping its other sections."""
    settings = configparser.ConfigParser()
    settings.read(SETTINGS_FILE, encoding="utf-8")
    if not settings.has_section("ui"):
        settings.add_section("ui")
    settings.set("ui", "language", code)
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as out:
            settings.write(out)
    except OSError:
        pass  # only a convenience


def set_language(code: str) -> None:
    global _current
    _current = code if code in LANGUAGES else DEFAULT


def shortcuts_language() -> str | None:
    """The language of the shortcuts already in the tool folder (Windows), so an installation
    from before the interface had a choice stays in the language its users know."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for code in LANGUAGES:
        if os.path.isfile(os.path.join(root, text_in(code, "link.transcribe") + ".lnk")):
            return code
    return None


def language() -> str:
    if _current is None:
        code = saved_language()
        if code is None:
            code = shortcuts_language()
            if code:
                save_language(code)  # from now on a choice like any other
        set_language(code or system_language())
    return _current


def t(key: str, **values) -> str:
    text = TEXTS[key][list(LANGUAGES).index(language())]
    return text.format(**values) if values else text


def text_in(code: str, key: str) -> str:
    """A text in a given language, e.g. to find the shortcuts made in another one."""
    return TEXTS[key][list(LANGUAGES).index(code)]


def meeting_languages() -> list[tuple[str, str]]:
    """(code, name) of the meeting languages offered, the interface language first."""
    order = [language()] + [code for code in ("en", "de", "ru", "fr", "pl") if code != language()]
    return [(code, t("meeting." + code)) for code in order] + [("multi", t("meeting.multi"))]
