// screen-recorder: records one screen of this Mac as an H.264 video (MP4) with ScreenCaptureKit.
// Used by app/screen_video.py during a live meeting; the sound is added afterwards from the
// meeting's own recording, so this program records picture only.
//
//   screen-recorder <output.mp4> [--display N] [--fps N] [--exclude-pid PID]
//   screen-recorder --list
//
// Prints "started" when the first frame is written, "finished" when the file is complete, and
// "error: <message>" when something fails. It stops when standard input closes, when it reads
// "stop", or on SIGINT/SIGTERM. Needs macOS 15 or later and the Screen Recording permission.
// The video stays on this computer; nothing here sends it anywhere.

import AppKit
import CoreGraphics
import CoreMedia
import Foundation
import ScreenCaptureKit

// H.264 hardware encoders accept at most 4096 pixels per side; larger screens are scaled down.
let maxSide = 3840

func say(_ line: String) {
    FileHandle.standardOutput.write((line + "\n").data(using: .utf8)!)
}

func fail(_ message: String) -> Never {
    say("error: " + message)
    exit(1)
}

func pixelSize(_ display: SCDisplay) -> (Int, Int) {
    var width = display.width, height = display.height
    if let mode = CGDisplayCopyDisplayMode(display.displayID) {
        width = mode.pixelWidth
        height = mode.pixelHeight
    }
    let scale = min(1.0, Double(maxSide) / Double(max(width, height)))
    // Even sizes: the encoder works on 2x2 blocks of colour.
    return (Int(Double(width) * scale) / 2 * 2, Int(Double(height) * scale) / 2 * 2)
}

final class Recorder: NSObject, SCRecordingOutputDelegate, SCStreamDelegate {
    var stream: SCStream?
    var stopping = false

    func start(output: URL, displayIndex: Int, fps: Int, excludePid: pid_t?) async {
        let content: SCShareableContent
        do {
            content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: true)
        } catch {
            fail("no access to the screen (System Settings > Privacy & Security > Screen Recording): \(error.localizedDescription)")
        }
        guard displayIndex >= 0 && displayIndex < content.displays.count else {
            fail("no screen \(displayIndex + 1); this Mac has \(content.displays.count)")
        }
        let display = content.displays[displayIndex]
        // The transcription window is left out, so the video shows the call, not the text.
        let hidden = content.applications.filter { excludePid != nil && $0.processID == excludePid! }
        let filter = SCContentFilter(display: display, excludingApplications: hidden, exceptingWindows: [])

        let config = SCStreamConfiguration()
        let (width, height) = pixelSize(display)
        config.width = width
        config.height = height
        config.minimumFrameInterval = CMTime(value: 1, timescale: CMTimeScale(fps))
        config.showsCursor = true
        config.capturesAudio = false
        config.queueDepth = 5

        let recording = SCRecordingOutputConfiguration()
        recording.outputURL = output
        recording.outputFileType = .mp4
        recording.videoCodecType = .h264

        let stream = SCStream(filter: filter, configuration: config, delegate: self)
        self.stream = stream
        do {
            try stream.addRecordingOutput(SCRecordingOutput(configuration: recording, delegate: self))
            try await stream.startCapture()
        } catch {
            fail(error.localizedDescription)
        }
    }

    func stop() {
        if stopping { return }
        stopping = true
        guard let stream = stream else { exit(0) }
        stream.stopCapture { error in
            if let error = error { fail(error.localizedDescription) }
            // recordingOutputDidFinishRecording ends the program once the file is complete.
        }
        // A file that never got a frame is not finished by ScreenCaptureKit: do not wait forever.
        DispatchQueue.main.asyncAfter(deadline: .now() + 10) { fail("the video was not completed") }
    }

    func recordingOutputDidStartRecording(_ recordingOutput: SCRecordingOutput) {
        say("started")
    }

    func recordingOutput(_ recordingOutput: SCRecordingOutput, didFailWithError error: Error) {
        fail(error.localizedDescription)
    }

    func recordingOutputDidFinishRecording(_ recordingOutput: SCRecordingOutput) {
        say("finished")
        exit(0)
    }

    func stream(_ stream: SCStream, didStopWithError error: Error) {
        if !stopping { fail(error.localizedDescription) }
    }
}

setvbuf(stdout, nil, _IOLBF, 0)
var arguments = Array(CommandLine.arguments.dropFirst())

func option(_ name: String) -> String? {
    guard let index = arguments.firstIndex(of: name), index + 1 < arguments.count else { return nil }
    let value = arguments[index + 1]
    arguments.removeSubrange(index...index + 1)
    return value
}

guard #available(macOS 15.0, *) else { fail("screen video needs macOS 15 or later") }

if arguments == ["--list"] {
    Task {
        do {
            let content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: true)
            for display in content.displays {
                let (width, height) = pixelSize(display)
                say("\(width)\t\(height)")
            }
            exit(0)
        } catch {
            fail("no access to the screen: \(error.localizedDescription)")
        }
    }
    dispatchMain()
}

let displayIndex = Int(option("--display") ?? "1").map { $0 - 1 } ?? 0
let fps = max(1, min(30, Int(option("--fps") ?? "5") ?? 5))
let excludePid = option("--exclude-pid").flatMap { pid_t($0) }
guard arguments.count == 1 else {
    fail("usage: screen-recorder <output.mp4> [--display N] [--fps N] [--exclude-pid PID] | --list")
}
let output = URL(fileURLWithPath: arguments[0])
try? FileManager.default.removeItem(at: output)

let recorder = Recorder()
for signalNumber in [SIGINT, SIGTERM] {
    signal(signalNumber, SIG_IGN)
    let source = DispatchSource.makeSignalSource(signal: signalNumber, queue: .main)
    source.setEventHandler { recorder.stop() }
    source.resume()
    // Kept alive by the dispatch system until the program ends.
    _ = Unmanaged.passRetained(source)
}
// The app keeps standard input open while recording; closed (also when the app ends) or
// "stop" stops the recording.
Thread.detachNewThread {
    while let line = readLine() {
        if line.trimmingCharacters(in: .whitespaces) == "stop" { break }
    }
    DispatchQueue.main.async { recorder.stop() }
}
Task { await recorder.start(output: output, displayIndex: displayIndex, fps: fps, excludePid: excludePid) }
// ScreenCaptureKit shows its recording indicator in the menu bar, which needs AppKit's main loop.
// No Dock icon and no menu of its own: .prohibited.
let application = NSApplication.shared
application.setActivationPolicy(.prohibited)
application.run()
