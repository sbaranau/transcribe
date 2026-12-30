"""Streaming live transcription with TinyASR (https://github.com/dkaraush/tinyasr) on the CPU.

The recognizer takes each new block of sound once and finishes sentences by itself, so the live
text needs no second recognizer. One session knows one language; mixed-language meetings use
Whisper (live.load_model). The library is built by macos/build-tinyasr.sh, the language packs
(about 30 MB each) are downloaded on first use.
"""
import ctypes
import gzip
import hashlib
import json
import os
import sys
import time
import urllib.request

import numpy as np

import paths

API_VERSION = 10
LIBRARY = os.path.join(paths.APP_DIR, "bin", "libtinyasr.dylib")
MODEL_DIR = os.path.join(paths.MODELS_DIR, "tinyasr")
MODEL_REVISION = "0b8ad96c026b90e3d47e20fa2b3d7b0c87a68239"
MODEL_URL = f"https://huggingface.co/TelegramMessenger/TinyASR/resolve/{MODEL_REVISION}/models"
VAD = "silero_vad.onnx"
# name: (size, SHA-256) of the compressed file
FILES = {
    "en-ru-uk.tzf": (33400935, "5215d4e6c90b9c119f1267862d83833ba5b6ea9c28c5df4ebefe4265e26f2f53"),
    "fr-de.tzf": (32274593, "bad824503ae2250abab9004e36e863746e540209e01200a2294314e185a6b226"),
    "pl-cs-sk.tzf": (31813763, "66ecf9a7b787e9dc77e8b1eb56357e38f309101ea8c531825b34961f8da891fd"),
    VAD: (1936861, "4f4fd094f7d05a852d037c5c190c91fd2c0b87047f4f788da63ad7322e7fbc13"),
}
PACKS = {"en": "en-ru-uk.tzf", "ru": "en-ru-uk.tzf", "de": "fr-de.tzf", "fr": "fr-de.tzf",
         "pl": "pl-cs-sk.tzf"}
# Measured on an M2 with both sides of a synthetic 31 s call, fed faster than real time: one thread
# in the low-CPU mode took 6.7 s of CPU time, two threads in the full mode 15.4 s, with the same
# final text after the same sound; only the drafts are rougher.
THREADS = 1
LOW_CPU = 1
ERROR_BYTES = 512


def pack_for(language: str | None) -> str | None:
    """The language pack for a meeting language; None when TinyASR cannot be used for it."""
    if sys.platform != "darwin" or not os.path.isfile(LIBRARY):
        return None
    return PACKS.get(language or "")


def load_library():
    library = ctypes.CDLL(LIBRARY)
    pointer, text, size = ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t
    samples = ctypes.POINTER(ctypes.c_float)
    signatures = {
        "tinyasr_version": (ctypes.c_uint32, []),
        "tinyasr_load_file": (pointer, [text, text, text, size]),
        "tinyasr_free": (None, [pointer]),
        "tinyasr_set_threads": (None, [pointer, ctypes.c_uint32]),
        "tinyasr_session_new": (pointer, [pointer, text, pointer, ctypes.c_uint32, ctypes.c_int, text, size]),
        "tinyasr_session_push": (text, [pointer, samples, size]),
        "tinyasr_session_finish": (text, [pointer]),
        "tinyasr_session_set_context": (None, [pointer, text, text, text, ctypes.c_float]),
        "tinyasr_session_free": (None, [pointer]),
    }
    for name, (result, arguments) in signatures.items():
        function = getattr(library, name)
        function.restype, function.argtypes = result, arguments
    if library.tinyasr_version() != API_VERSION:
        raise RuntimeError(f"unexpected TinyASR version {library.tinyasr_version()}")
    return library


def download(names: list[str], on_progress=None) -> None:
    """Downloads the missing files, checked against their SHA-256."""
    missing = [name for name in names if not os.path.isfile(os.path.join(MODEL_DIR, name))]
    if not missing:
        return
    os.makedirs(MODEL_DIR, exist_ok=True)
    total, done = sum(FILES[name][0] for name in missing), 0
    for name in missing:
        data = bytearray()
        with urllib.request.urlopen(f"{MODEL_URL}/{name}.gz", timeout=60) as response:
            while chunk := response.read(1 << 18):
                data += chunk
                done += len(chunk)
                if on_progress is not None:
                    on_progress("download", done, total)
        if hashlib.sha256(data).hexdigest() != FILES[name][1]:
            raise RuntimeError(f"{name}: the downloaded file is damaged")
        target = os.path.join(MODEL_DIR, name)
        with open(target + ".partial", "wb") as out:
            out.write(gzip.decompress(data))
        os.replace(target + ".partial", target)


class LiveTiny:
    """One loaded language pack; open() starts a recognizer for one sound stream."""

    streaming = True  # LiveSession feeds it block by block instead of in 20-29 s pieces

    def __init__(self, pack: str, report, on_progress=None):
        self.library = load_library()
        download([pack, VAD], on_progress)
        if on_progress is not None:
            on_progress("loading")
        started = time.monotonic()
        error = ctypes.create_string_buffer(ERROR_BYTES)
        self.handle = self.library.tinyasr_load_file(
            os.fsencode(os.path.join(MODEL_DIR, pack)), os.fsencode(os.path.join(MODEL_DIR, VAD)),
            error, ERROR_BYTES)
        if not self.handle:
            raise RuntimeError(error.value.decode("utf-8", "replace") or "the model did not load")
        self.library.tinyasr_set_threads(self.handle, THREADS)
        report(f"TinyASR ({pack}) loaded in {time.monotonic() - started:.1f}s")

    def open(self, language: str, hotwords: str | None) -> "Recognizer":
        return Recognizer(self, language, hotwords)

    def close(self) -> None:
        if self.handle:
            self.library.tinyasr_free(self.handle)
            self.handle = None


class Recognizer:
    """Recognizes one stream. push() and finish() return TinyASR's events: "commit" has the words
    that are final, "partial" the words that may still change."""

    def __init__(self, model: LiveTiny, language: str, hotwords: str | None):
        self.model = model  # keeps the weights alive
        self.library = model.library
        error = ctypes.create_string_buffer(ERROR_BYTES)
        self.handle = self.library.tinyasr_session_new(
            model.handle, language.encode(), None, 0, LOW_CPU, error, ERROR_BYTES)
        if not self.handle:
            raise RuntimeError(error.value.decode("utf-8", "replace") or "the recognizer did not start")
        if hotwords:
            self.library.tinyasr_session_set_context(self.handle, hotwords.encode(), None, None, 0.0)

    @staticmethod
    def events(result: bytes | None) -> list[dict]:
        if result is None:
            raise RuntimeError("TinyASR returned no result")
        return json.loads(result)

    def push(self, audio: np.ndarray) -> list[dict]:
        audio = np.ascontiguousarray(audio, dtype=np.float32)
        return self.events(self.library.tinyasr_session_push(
            self.handle, audio.ctypes.data_as(ctypes.POINTER(ctypes.c_float)), len(audio)))

    def finish(self) -> list[dict]:
        return self.events(self.library.tinyasr_session_finish(self.handle))

    def close(self) -> None:
        if self.handle:
            self.library.tinyasr_session_free(self.handle)
            self.handle = None
