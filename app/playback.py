"""Play the audio of a local recording from a transcript timestamp."""
import threading


RATE = 48000
CHUNK_FRAMES = 2048


def audio_blocks(path: str, seconds: int):
    import av

    with av.open(path, mode="r", metadata_errors="ignore") as container:
        stream = container.streams.audio[0]
        start = (stream.start_time or 0) * stream.time_base
        target = start + seconds
        if seconds:
            container.seek(int(target / stream.time_base), stream=stream, backward=True)
        resampler = av.AudioResampler(format="fltp", layout="stereo", rate=RATE)
        for frame in container.decode(stream):
            for output in resampler.resample(frame):
                samples = output.to_ndarray().T
                skip = max(0, round((target - output.time) * RATE)) if output.time is not None else 0
                if skip < len(samples):
                    yield samples[skip:]
        for output in resampler.resample(None):
            yield output.to_ndarray().T


class Playback:
    def __init__(self):
        self.active = None
        self.output_lock = threading.Lock()

    def play(self, path: str, seconds: int, finished) -> threading.Event:
        if self.active is not None:
            self.active.set()
        stop = self.active = threading.Event()
        threading.Thread(target=self._play, args=(path, seconds, stop, finished), daemon=True).start()
        return stop

    def _play(self, path, seconds, stop, finished) -> None:
        from contextlib import closing

        error = None
        try:
            import soundcard

            with self.output_lock, closing(audio_blocks(path, seconds)) as blocks:
                if stop.is_set():
                    return
                speaker = soundcard.default_speaker()
                channels = min(speaker.channels, 2)
                # The output device chooses a supported hardware buffer size.
                with speaker.player(samplerate=RATE, channels=channels) as player:
                    for samples in blocks:
                        if channels == 1:
                            samples = samples.mean(axis=1, keepdims=True)
                        for offset in range(0, len(samples), CHUNK_FRAMES):
                            if stop.is_set():
                                return
                            player.play(samples[offset:offset + CHUNK_FRAMES])
        except Exception as failure:
            if not stop.is_set():
                error = str(failure)
        finally:
            finished(error)
