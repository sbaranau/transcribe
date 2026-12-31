"""Screen video during the live mode: the main screen as an H.264 video, with the
meeting's sound added after Stop, on the same clock as the transcript.

- On macOS 15 or later the ScreenCaptureKit helper records the main display and excludes the
  application window. Windows captures the main display using GDI and encodes it with PyAV.
- The video can be started and stopped during the meeting; each piece is its own file:
  meeting.mp4, meeting-2.mp4, ...
- After Stop, add_sound() writes meeting.mp4: the recorded picture, unchanged, with meeting.wav as
  AAC. The video starts at the moment of the recording it was started at, so a [00:12:30] in the
  transcript is 12:30 in the video too.
- A few frames a second are enough for slides and documents and keep the file small.

The video stays on the computer; nothing here sends it anywhere.

    python screen_video.py --build    builds the helper (setup.command and the release build)
"""
import heapq
import os
import platform
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from fractions import Fraction

HERE = os.path.dirname(os.path.abspath(__file__))
HELPER = os.path.join(HERE, "bin", "screen-recorder")
SOURCE = os.path.join(HERE, "..", "macos", "screen-recorder", "main.swift")
VIDEO = "meeting.mp4"
FPS = 5


def macos_version() -> tuple[int, ...]:
    try:
        return tuple(int(part) for part in platform.mac_ver()[0].split("."))
    except ValueError:
        return ()


def supported() -> bool:
    return sys.platform == "win32" or (
        sys.platform == "darwin" and macos_version() >= (15,) and os.access(HELPER, os.X_OK))


def build(report: Callable[[str], object] = print) -> bool:
    """Compiles the helper from macos/screen-recorder with the Command Line Tools' swiftc."""
    if sys.platform != "darwin" or not os.path.isfile(SOURCE):
        return False
    os.makedirs(os.path.dirname(HELPER), exist_ok=True)
    command = ["swiftc", "-O", "-swift-version", "5", "-target", "arm64-apple-macos15.0",
               os.path.abspath(SOURCE), "-o", HELPER + ".partial"]
    try:
        result = subprocess.run(command, capture_output=True, text=True)
    except FileNotFoundError:
        report("Screen video is not available: swiftc was not found (xcode-select --install).")
        return False
    if result.returncode != 0:
        report("Screen video is not available, the helper did not build:\n" + result.stderr.strip())
        return False
    os.replace(HELPER + ".partial", HELPER)
    return True


def video_name(number: int) -> str:
    """meeting.mp4 for the first piece of video of a meeting, meeting-2.mp4 for the second, ..."""
    return VIDEO if number == 1 else f"meeting-{number}.mp4"


class ScreenRecorder:
    """Records the main screen until stop(): piece `number` of the meeting's video, the picture
    alone in <folder>/meeting.screen[-N].mp4. on_started() runs when the first frame is written,
    on_error(message) when the recording fails; both in a background thread. `offset` is set by
    the caller: the moment of the meeting's recording at which the first frame was written."""

    def __init__(self, folder: str, number: int = 1, on_started: Callable[[], object] | None = None,
                 on_error: Callable[[str], object] | None = None, fps: int = FPS):
        self.number: int = number
        self.out: str = os.path.join(folder, video_name(number))
        # The picture alone while recording (meeting.screen.mp4, meeting.screen-2.mp4, ...);
        # removed once the video with the sound is written.
        self.path: str = os.path.join(folder, "meeting.screen" + video_name(number)[len("meeting"):])
        self.offset: float = 0.0
        self.on_started: Callable[[], object] = on_started or (lambda: None)
        self.on_error: Callable[[str], object] = on_error or (lambda message: None)
        self.fps: int = fps
        self.started: threading.Event = threading.Event()
        self.error: str | None = None
        self.process: subprocess.Popen[str] | None = None
        self.reader: threading.Thread | None = None
        self.stopping: bool = False
        self.capture_stop = threading.Event()
        self.capture_thread: threading.Thread | None = None

    def start(self) -> None:
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        if sys.platform == "win32":
            self.capture_thread = threading.Thread(target=self.capture_windows, daemon=True)
            self.capture_thread.start()
            return
        self.process = subprocess.Popen(
            [HELPER, self.path, "--fps", str(self.fps), "--exclude-pid", str(os.getpid())],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace")
        self.reader = threading.Thread(target=self.read_loop, daemon=True)
        self.reader.start()

    def capture_windows(self) -> None:
        import av
        import screenshots

        try:
            rect = screenshots.monitors()[0]
            with av.open(self.path, "w", format="mp4") as output:
                try:
                    stream = output.add_stream("libx264", rate=self.fps, options={"preset": "ultrafast", "tune": "zerolatency"})
                except av.codec.codec.UnknownCodecError:
                    stream = output.add_stream("mpeg4", rate=self.fps)
                stream.width = (rect[2] - rect[0]) // 2 * 2
                stream.height = (rect[3] - rect[1]) // 2 * 2
                stream.pix_fmt = "yuv420p"
                first_time = None
                next_frame = 0
                while not self.capture_stop.is_set():
                    pixels = screenshots.capture(rect)
                    now = time.monotonic()
                    if first_time is None:
                        first_time = now
                        self.on_started()
                        self.started.set()
                    frame = av.VideoFrame.from_ndarray(pixels, format="rgb24")
                    frame.pts = max(next_frame, round((now - first_time) * self.fps))
                    frame.time_base = Fraction(1, self.fps)
                    next_frame = frame.pts + 1
                    for packet in stream.encode(frame):
                        output.mux(packet)
                    self.capture_stop.wait(max(0, first_time + next_frame / self.fps - time.monotonic()))
                if self.started.is_set():
                    for packet in stream.encode():
                        output.mux(packet)
        except Exception as error:
            self.error = str(error)
            self.on_error(self.error)

    def read_loop(self) -> None:
        assert self.process is not None and self.process.stdout is not None
        for line in self.process.stdout:
            line = line.strip()
            if line == "started":
                self.started.set()
                self.on_started()
            elif line.startswith("error: ") and self.error is None:
                error = line[len("error: "):]
                self.error = error
                self.on_error(error)

    @property
    def running(self) -> bool:
        """Recording, and not asked to stop yet."""
        if self.capture_thread is not None:
            return self.capture_thread.is_alive() and not self.stopping
        return self.process is not None and self.process.poll() is None and not self.stopping

    def stop(self) -> None:
        """Asks the helper to finish the file; returns at once (wait() waits for it). Asking again
        does nothing: the helper's input is closed, and it may still be writing the file."""
        if self.stopping:
            return
        self.stopping = True
        self.capture_stop.set()
        if self.process and self.process.stdin and self.process.poll() is None:
            try:
                self.process.stdin.write("stop\n")
                self.process.stdin.close()
            except OSError:
                pass  # it has ended already

    def wait(self, timeout: float = 20) -> str | None:
        """The picture file once complete, or None when there is none."""
        if self.capture_thread is not None:
            self.stop()
            self.capture_thread.join(timeout)
            if not self.capture_thread.is_alive() and not self.error and self.started.is_set():
                return self.path
            return None
        if not self.process:
            return None
        self.stop()
        try:
            self.process.wait(timeout)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        if self.reader:
            self.reader.join(5)
        if self.process.returncode == 0 and self.started.is_set() and os.path.isfile(self.path):
            return self.path
        return None


def add_sound(picture: str, wav: str, offset: float, out: str) -> str:
    """<out>: the picture, copied unchanged, starting `offset` seconds into the recording, with
    the WAV as AAC. Written next to it and renamed when complete."""
    import av
    partial = out + ".partial.mp4"
    with av.open(picture) as video_in, av.open(wav) as sound_in, \
            av.open(partial, "w", format="mp4", options={"movflags": "+faststart"}) as output:
        video = video_in.streams.video[0]
        video_out = output.add_stream_from_template(video, opaque=True)  # copied, not re-encoded
        sound = sound_in.streams.audio[0]
        # A WAV without a channel mask reads as "2 channels", which the AAC encoder does not take.
        layout = "stereo" if sound.channels == 2 else "mono"
        sound_out = output.add_stream("aac", rate=sound.rate, layout=layout)
        sound_out.bit_rate = 64000
        time_base = video.time_base
        if time_base is None:
            raise ValueError("the screen video has no time base")
        shift = round(offset / time_base)

        def video_packets():
            first = None
            for packet in video_in.demux(video):
                if packet.dts is None or packet.pts is None:  # the flush packet at the end
                    continue
                # The first frame is shown at `offset`; decoding starts a little earlier (B-frames).
                first = packet.pts if first is None else first
                packet.dts += shift - first
                packet.pts += shift - first
                time = float(packet.dts * time_base)
                packet.stream = video_out
                yield time, packet

        def sound_packets():
            # The encoder's packets come without times: counted here in samples, from 0.
            samples = Fraction(1, sound.rate)
            position = 0

            def timed(packets):
                nonlocal position
                for packet in packets:
                    packet.time_base = samples
                    packet.pts = packet.dts = position
                    position += packet.duration
                    yield float(packet.dts * samples), packet

            for frame in sound_in.decode(sound):
                frame.pts = None
                yield from timed(sound_out.encode(frame))
            yield from timed(sound_out.encode(None))

        # Interleaved by time, so the muxer never has to hold the whole of one stream.
        for _, packet in heapq.merge(video_packets(), sound_packets(), key=lambda item: item[0]):
            output.mux(packet)
    os.replace(partial, out)
    return out


def finish(recorder: ScreenRecorder, wav: str, report: Callable[[str], object] = print) -> str | None:
    """After Stop: meeting.mp4 (meeting-2.mp4, ...) with the sound; the picture alone when the
    sound cannot be added."""
    picture = recorder.wait()
    if picture is None:
        if recorder.error:
            report(f"Screen video failed: {recorder.error}")
        return None
    out = recorder.out
    try:
        add_sound(picture, wav, recorder.offset, out)
        os.remove(picture)
    except Exception as error:
        report(f"The sound could not be added to the screen video ({error}); it is kept without sound.")
        if os.path.exists(out + ".partial.mp4"):
            os.remove(out + ".partial.mp4")
        os.replace(picture, out)
    return out


if __name__ == "__main__":
    if sys.argv[1:] == ["--build"]:
        sys.exit(0 if build() else 1)
    print(__doc__)
