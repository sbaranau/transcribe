"""Apple Silicon backend for live Whisper transcription."""
import os
import platform
import sys
import time
from types import SimpleNamespace

import numpy as np

import paths

MODEL_REPO = "mlx-community/whisper-large-v3-turbo"
MODEL_REVISION = "a4aaeec0636e6fef84abdcbe3544cb2bf7e9f6fb"


def available_platform() -> bool:
    return (sys.platform == "darwin" and platform.machine() == "arm64"
            and int(platform.mac_ver()[0].split(".")[0]) >= 14)


class LiveMLX:
    def __init__(self, cpu_model, report, on_progress=None):
        import mlx.core as mx
        import mlx_whisper
        from huggingface_hub import snapshot_download
        from mlx_whisper.transcribe import ModelHolder

        if mx.default_device() != mx.gpu:
            raise RuntimeError("MLX GPU is unavailable")
        self.infer = mlx_whisper.transcribe
        self.model_holder = ModelHolder
        self.clear_cache = mx.clear_cache
        self.model_path = os.path.join(paths.MODELS_DIR, "large-v3-turbo-mlx")
        filenames = ("config.json", "weights.safetensors")
        if not all(os.path.isfile(os.path.join(self.model_path, name)) for name in filenames):
            report("Downloading Whisper large-v3-turbo for MLX (about 1.6 GB)...")
            options = {}
            if on_progress is not None:
                from tqdm.auto import tqdm

                class DownloadProgress(tqdm):
                    def __init__(self, *args, **kwargs):
                        # The Hub also reports network transfer. Use bytes written to the model,
                        # since cached data can reduce the amount received over the network.
                        self.tracks_model_size = kwargs.get("desc", "").startswith("Reconstructing")
                        super().__init__(*args, **kwargs)

                    def refresh(self, *args, **kwargs):
                        if self.tracks_model_size and self.unit == "B" and self.total:
                            on_progress("download", self.n, self.total)
                        return super().refresh(*args, **kwargs)

                on_progress("download")
                options["tqdm_class"] = DownloadProgress
            snapshot_download(MODEL_REPO, revision=MODEL_REVISION, allow_patterns=filenames,
                              local_dir=self.model_path, **options)
            if on_progress is not None:
                on_progress("loading")

        self.load_cpu_model = cpu_model
        self.cpu_model = None
        self.report = report
        self.failed = False
        started = time.monotonic()
        try:
            self.infer(np.zeros(16000, dtype=np.float32), path_or_hf_repo=self.model_path,
                       language="en", temperature=0.0, verbose=None)
        except Exception:
            self.close()
            raise
        report(f"Whisper loaded on MLX GPU in {time.monotonic() - started:.1f}s")

    def close(self):
        # mlx-whisper caches the weights at module level. Release them before file processing.
        if self.model_holder.model_path == self.model_path:
            self.model_holder.model = self.model_holder.model_path = None
            self.clear_cache()

    def transcribe(self, audio, **options):
        # MLX chooses one language per fragment. CTranslate2 can detect changes within it.
        if not self.failed and not options["multilingual"]:
            try:
                return self.transcribe_mlx(audio, options)
            except Exception as error:
                self.failed = True
                self.close()
                self.report(f"MLX inference failed ({error}). Using CTranslate2 on CPU.")
        if self.cpu_model is None:
            if not self.failed:
                self.report("Using CTranslate2 on CPU for multilingual recognition.")
            self.cpu_model = self.load_cpu_model()
        return self.cpu_model.transcribe(audio, **options)

    def transcribe_mlx(self, audio, options):
        from faster_whisper.transcribe import restore_speech_timestamps
        from faster_whisper.vad import get_speech_timestamps

        # Use the same VAD as the CPU backend and restore positions in the original audio.
        chunks = get_speech_timestamps(audio) if options["vad_filter"] else None
        if chunks == []:
            return (), SimpleNamespace(language=options["language"])
        if chunks:
            audio = np.concatenate([audio[chunk["start"]:chunk["end"]] for chunk in chunks])
        result = self.infer(
            audio, path_or_hf_repo=self.model_path, verbose=None,
            language=options["language"], word_timestamps=options["word_timestamps"],
            initial_prompt=options["initial_prompt"] or options["hotwords"],
            condition_on_previous_text=options["condition_on_previous_text"],
        )
        segments = [
            SimpleNamespace(
                start=segment["start"], end=segment["end"], text=segment["text"],
                words=[SimpleNamespace(**word) for word in segment.get("words", [])],
            )
            for segment in result["segments"]
        ]
        if chunks:
            segments = list(restore_speech_timestamps(segments, chunks, 16000))
        return segments, SimpleNamespace(language=result["language"])
