// NOCA: a native Mac app around the NOCA console.
//
// The window shows the console page (the orb), served by the local NOCA console
// service. Listening is done here, natively, with macOS speech recognition on the
// device: no browser, no network round trip to hear you, and it stops as soon as
// you stop talking. Option-Space summons NOCA from anywhere and starts listening.

import AVFoundation
import Carbon.HIToolbox
import Cocoa
import Speech
import WebKit

let consoleURL = URL(string: "http://127.0.0.1:8765/")!

// MARK: - Utterance audio
//
// Each finished sentence also carries its audio (16 kHz mono 16-bit WAV) so the page can ask a
// cloud transcriber for a better transcript than the on-device one.

enum Utterance {
    static let sampleRate = 16000

    // Words a sentence rarely ends on: after one of these the speaker is most likely pausing to
    // think ("what's the... weather"), so wait longer before deciding they have finished.
    static let hangingWords: Set<String> = [
        "the", "a", "an", "and", "or", "but", "so", "to", "of", "for", "with", "in", "on", "at",
        "about", "from", "like", "um", "uh", "uhh", "er", "erm", "hmm", "because", "if", "that",
        "what", "what's", "where", "when", "how", "who", "why", "is", "are", "was", "my", "your",
        "can", "could", "would", "should", "please", "then", "also", "just",
    ]

    /// The pause that ends a sentence, given what has been heard so far.
    static func silenceTimeout(for text: String, base: TimeInterval) -> TimeInterval {
        let words = text.lowercased()
            .replacingOccurrences(of: "\u{2019}", with: "'")
            .split(whereSeparator: { $0.isWhitespace })
            .map { $0.trimmingCharacters(in: CharacterSet.punctuationCharacters.union(.symbols)) }
            .filter { !$0.isEmpty }
        guard let last = words.last else { return base }
        if words.count == 1 || hangingWords.contains(last) { return max(base * 1.8, 1.6) }
        return base
    }

    /// A WAV file (RIFF, PCM, mono, 16-bit) around little-endian 16-bit samples.
    static func wav(pcm16 samples: Data, sampleRate: Int) -> Data {
        var d = Data(capacity: 44 + samples.count)
        func tag(_ s: String) { d.append(contentsOf: Array(s.utf8)) }
        func u32(_ v: Int) { withUnsafeBytes(of: UInt32(truncatingIfNeeded: v).littleEndian) { d.append(contentsOf: $0) } }
        func u16(_ v: Int) { withUnsafeBytes(of: UInt16(truncatingIfNeeded: v).littleEndian) { d.append(contentsOf: $0) } }
        tag("RIFF"); u32(36 + samples.count); tag("WAVE")
        tag("fmt "); u32(16); u16(1); u16(1); u32(sampleRate); u32(sampleRate * 2); u16(2); u16(16)
        tag("data"); u32(samples.count)
        d.append(samples)
        return d
    }
}

/// Turns microphone buffers (any rate, any channel count) into 16 kHz mono 16-bit PCM.
/// Stateful (the resampler carries over between buffers): use one per stream, from one thread.
final class PCM16Converter: @unchecked Sendable {
    static let format = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: Double(Utterance.sampleRate),
                                      channels: 1, interleaved: true)!
    private let converter: AVAudioConverter

    init?(from input: AVAudioFormat) {
        guard input.sampleRate > 0, let c = AVAudioConverter(from: input, to: Self.format) else { return nil }
        c.downmix = true
        c.sampleRateConverterQuality = AVAudioQuality.high.rawValue
        converter = c
    }

    func convert(_ buffer: AVAudioPCMBuffer) -> Data {
        guard buffer.frameLength > 0 else { return Data() }
        let ratio = Self.format.sampleRate / buffer.format.sampleRate
        let capacity = AVAudioFrameCount((Double(buffer.frameLength) * ratio).rounded(.up)) + 64
        guard let out = AVAudioPCMBuffer(pcmFormat: Self.format, frameCapacity: capacity) else { return Data() }
        var given = false
        var error: NSError?
        let status = converter.convert(to: out, error: &error) { _, inputStatus in
            if given { inputStatus.pointee = .noDataNow; return nil }
            given = true
            inputStatus.pointee = .haveData
            return buffer
        }
        guard status != .error, out.frameLength > 0, let p = out.int16ChannelData?[0] else { return Data() }
        return Data(bytes: p, count: Int(out.frameLength) * 2)
    }
}

/// What the microphone tap shares with the main thread, behind one lock: where audio goes
/// (the live recognition request, or nowhere while NOCA speaks), a rolling half second of
/// pre-roll, and the audio of the utterance being recognised.
final class AudioTap: @unchecked Sendable {
    private static let bytesPerSecond = Utterance.sampleRate * 2
    private let preRollBytes = bytesPerSecond / 2
    private let maxBytes = bytesPerSecond * 30
    private let lock = NSLock()
    private var request: SFSpeechAudioBufferRecognitionRequest?
    private var blocked = false
    private var preRoll = Data()
    private var utterance = Data()

    /// Main thread. A new request starts a new utterance, seeded with the pre-roll; no request
    /// discards it. Blocking (NOCA is talking) also forgets the pre-roll, which would be its voice.
    func configure(request: SFSpeechAudioBufferRecognitionRequest?, blocked: Bool) {
        lock.lock(); defer { lock.unlock() }
        if blocked && !self.blocked { preRoll = Data() }
        if request !== self.request { utterance = request == nil ? Data() : preRoll }
        self.request = request
        self.blocked = blocked
    }

    func reset() {
        lock.lock(); defer { lock.unlock() }
        preRoll = Data()
        utterance = Data()
    }

    /// Main thread: the current utterance's audio (the most recent 30 s), which starts afresh.
    func takeUtterance() -> Data {
        lock.lock(); defer { lock.unlock() }
        let audio = utterance.count > maxBytes ? Data(utterance.suffix(maxBytes)) : utterance
        utterance = Data()
        return audio
    }

    /// Tap thread.
    func destination() -> (request: SFSpeechAudioBufferRecognitionRequest?, blocked: Bool) {
        lock.lock(); defer { lock.unlock() }
        return (request, blocked)
    }

    /// Tap thread: converted audio, kept in the pre-roll and, while a request is live, the utterance.
    func append(_ pcm: Data) {
        guard !pcm.isEmpty else { return }
        lock.lock(); defer { lock.unlock() }
        if blocked { return }
        preRoll.append(pcm)
        if preRoll.count > preRollBytes { preRoll = Data(preRoll.suffix(preRollBytes)) }
        guard request != nil else { return }
        utterance.append(pcm)
        // Trim in 2 s steps rather than on every buffer; takeUtterance cuts to exactly 30 s.
        if utterance.count > maxBytes + 2 * Self.bytesPerSecond { utterance = Data(utterance.suffix(maxBytes)) }
    }
}

// MARK: - Listening
//
// Two ways in: a click or Option-Space asks for one utterance ("explicit"); hands-free keeps
// the microphone open and recognises speech continuously, on this Mac only, handing every
// finished sentence to the page, which decides whether it was meant for NOCA. While NOCA is
// speaking, recognition pauses so it never hears itself. Each sentence's audio is kept too
// (from half a second before recognition started) and handed over as a WAV with the text.

// Its state lives on the main thread; the tap's thread touches only `tap` and hops to main.
final class Listener: @unchecked Sendable {
    var onPartial: (String, Bool) -> Void = { _, _ in }     // text so far, explicit
    var onLevel: (Float) -> Void = { _ in }
    var onUtterance: (String, Bool, Data?) -> Void = { _, _, _ in }   // finished sentence, explicit, its WAV
    var onIdle: () -> Void = {}                             // an explicit listen heard nothing
    var onError: (String) -> Void = { _ in }

    private let recognizer = SFSpeechRecognizer(locale: Locale(identifier: "en-US")) ?? SFSpeechRecognizer()!
    private let engine = AVAudioEngine()
    private let tap = AudioTap()
    private var request: SFSpeechAudioBufferRecognitionRequest? { didSet { syncTap() } }
    private var task: SFSpeechRecognitionTask?
    private var silence: Timer?
    private var refresh: Timer?
    private var heard = ""
    private var gen = 0
    private var running = false
    private var explicit = false { didSet { syncTap() } }
    private var muted = false { didSet { syncTap() } }
    private(set) var handsFree = false
    var endOfSpeech: TimeInterval = 0.85   // pause that ends a sentence; set from the user's settings

    // Audio goes to the live request, except while NOCA speaks (unless this is an explicit listen).
    private func syncTap() { tap.configure(request: request, blocked: muted && !explicit) }

    private func authorize(_ then: @escaping () -> Void) {
        SFSpeechRecognizer.requestAuthorization { status in
            DispatchQueue.main.async {
                guard status == .authorized else {
                    return self.onError("I need permission to recognise speech. Allow NOCA in System Settings, Privacy and Security, Speech Recognition.")
                }
                AVCaptureDevice.requestAccess(for: .audio) { ok in
                    DispatchQueue.main.async {
                        ok ? then() : self.onError("I need microphone access to hear you. Allow NOCA in System Settings, Privacy and Security, Microphone.")
                    }
                }
            }
        }
    }

    func setHandsFree(_ on: Bool) {
        if on && !recognizer.supportsOnDeviceRecognition {
            return onError("Hands-free listening needs on-device speech recognition, which this Mac doesn't offer for English.")
        }
        handsFree = on
        if on {
            authorize { if self.ensureRunning() && !self.muted && self.task == nil { self.newUtterance() } }
        } else if !explicit {
            stopAll()
        }
    }

    func listenOnce() {
        authorize {
            guard self.ensureRunning() else { return }
            self.explicit = true
            self.muted = false
            self.newUtterance()
            self.armSilence(6)   // nothing said at all: give up after 6 seconds
        }
    }

    func stopExplicit() { if explicit { finishUtterance() } }

    func setMuted(_ on: Bool) {
        guard on != muted else { return }
        muted = on
        if on {
            if !explicit { cancelUtterance() }
        } else {
            // Let the room settle after NOCA stops talking, then listen again.
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.35) {
                if !self.muted && self.handsFree && self.task == nil { self.newUtterance() }
            }
        }
    }

    private func ensureRunning() -> Bool {
        if running { return true }
        let input = engine.inputNode
        let format = input.outputFormat(forBus: 0)
        input.removeTap(onBus: 0)
        tap.reset()
        do { try installTap(on: input, format: format) } catch {
            onError("I couldn't open the microphone.")
            return false
        }
        engine.prepare()
        do { try engine.start() } catch {
            input.removeTap(onBus: 0)
            onError("I couldn't open the microphone.")
            return false
        }
        running = true
        return true
    }

    /// Send microphone audio to the recognizer, the utterance recorder and the level meter.
    private func installTap(on input: AVAudioInputNode, format: AVAudioFormat) throws {
        let tap = self.tap
        let pcm = PCM16Converter(from: format)   // used only on the tap's thread
        let handle = { [weak self] (audio: () -> AVAudioPCMBuffer) in
            let out = tap.destination()
            if out.blocked { return }
            let buffer = audio()
            out.request?.append(buffer)
            if let pcm = pcm { tap.append(pcm.convert(buffer)) }
            guard let data = buffer.floatChannelData?[0] else { return }
            let n = Int(buffer.frameLength)
            var sum: Float = 0
            for i in 0..<n { sum += data[i] * data[i] }
            let rms = n > 0 ? sqrt(sum / Float(n)) : 0
            DispatchQueue.main.async { self?.onLevel(min(1, rms * 12)) }
        }
        #if compiler(>=6.4)   // the macOS 27 SDK; older ones don't have this call
        if #available(macOS 27.0, *) {
            try input.installAudioTap(onBus: 0, bufferSize: 1024, format: format) { readOnly, _ in
                handle { AVAudioPCMBuffer(copying: readOnly) }
            }
            return
        }
        #endif
        // The older call crashes on an unusable format instead of throwing, so check first.
        guard format.sampleRate > 0, format.channelCount > 0 else { throw CocoaError(.featureUnsupported) }
        input.installTap(onBus: 0, bufferSize: 1024, format: format) { buffer, _ in handle { buffer } }
    }

    private func newUtterance() {
        cancelUtterance()
        gen += 1
        let g = gen
        heard = ""
        let req = SFSpeechAudioBufferRecognitionRequest()
        req.shouldReportPartialResults = true
        req.addsPunctuation = true
        if recognizer.supportsOnDeviceRecognition { req.requiresOnDeviceRecognition = true }
        request = req
        // Recognition tasks don't run forever: start a fresh one every 50 quiet seconds.
        refresh?.invalidate()
        refresh = Timer.scheduledTimer(withTimeInterval: 50, repeats: false) { [weak self] _ in
            guard let self = self, g == self.gen, self.heard.isEmpty, !self.explicit else { return }
            self.newUtterance()
        }
        task = recognizer.recognitionTask(with: req) { [weak self] result, error in
            DispatchQueue.main.async {
                guard let self = self, g == self.gen else { return }
                if let result = result {
                    let text = result.bestTranscription.formattedString
                    if !text.isEmpty {
                        self.heard = text
                        self.onPartial(text, self.explicit)
                        // End of speech: answer quickly, but wait longer after "the", "um", ...
                        self.armSilence(Utterance.silenceTimeout(for: text, base: self.endOfSpeech))
                    }
                    if result.isFinal { return self.finishUtterance() }
                }
                if error != nil { self.finishUtterance() }
            }
        }
    }

    private func armSilence(_ seconds: TimeInterval) {
        silence?.invalidate()
        silence = Timer.scheduledTimer(withTimeInterval: seconds, repeats: false) { [weak self] _ in self?.finishUtterance() }
    }

    private func cancelUtterance() {
        gen += 1
        silence?.invalidate()
        refresh?.invalidate()
        request?.endAudio()
        task?.cancel()
        request = nil
        task = nil
    }

    private func finishUtterance() {
        let text = heard.trimmingCharacters(in: .whitespacesAndNewlines)
        let wasExplicit = explicit
        let audio = text.isEmpty ? Data() : tap.takeUtterance()
        explicit = false
        heard = ""
        cancelUtterance()
        onLevel(0)
        if !text.isEmpty {
            onUtterance(text, wasExplicit, audio.isEmpty ? nil : Utterance.wav(pcm16: audio, sampleRate: Utterance.sampleRate))
        } else if wasExplicit { onIdle() }
        if handsFree {
            if !muted { newUtterance() }
        } else {
            stopAll()
        }
    }

    private func stopAll() {
        cancelUtterance()
        if running {
            engine.stop()
            engine.inputNode.removeTap(onBus: 0)
            running = false
        }
        onLevel(0)
    }
}

// MARK: - Global hotkey (Option-Space)

var hotKeyAction: () -> Void = {}

func registerHotKey() {
    var spec = EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed))
    InstallEventHandler(GetApplicationEventTarget(), { _, _, _ in
        DispatchQueue.main.async { hotKeyAction() }
        return noErr
    }, 1, &spec, nil, nil)
    var ref: EventHotKeyRef?
    let id = EventHotKeyID(signature: OSType(0x4E4F4341), id: 1)   // "NOCA"
    RegisterEventHotKey(UInt32(kVK_Space), UInt32(optionKey), id, GetApplicationEventTarget(), 0, &ref)
}

// MARK: - App

final class AppDelegate: NSObject, NSApplicationDelegate, WKScriptMessageHandler, WKNavigationDelegate {
    var window: NSWindow?
    var web: WKWebView?
    let listener = Listener()
    var retry: Timer?

    func applicationDidFinishLaunching(_ note: Notification) {
        let config = WKWebViewConfiguration()
        config.mediaTypesRequiringUserActionForPlayback = []
        let content = WKUserContentController()
        content.add(self, name: "noca")
        content.addUserScript(WKUserScript(source: "window.NOCA_NATIVE = true;", injectionTime: .atDocumentStart, forMainFrameOnly: true))
        config.userContentController = content

        let web = WKWebView(frame: NSRect(x: 0, y: 0, width: 1100, height: 760), configuration: config)
        self.web = web
        web.autoresizingMask = [.width, .height]
        web.navigationDelegate = self
        web.setValue(false, forKey: "drawsBackground")

        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1100, height: 760),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView],
                          backing: .buffered, defer: false)
        self.window = window
        window.isReleasedWhenClosed = false   // closing only hides it; the Dock icon brings it back
        window.titlebarAppearsTransparent = true
        window.titleVisibility = .hidden
        window.title = "NOCA"
        window.backgroundColor = NSColor(red: 0.01, green: 0.02, blue: 0.04, alpha: 1)
        window.isMovableByWindowBackground = true
        window.minSize = NSSize(width: 480, height: 480)
        window.contentView = web
        window.setContentSize(NSSize(width: 1100, height: 760))
        window.center()
        window.setFrameAutosaveName("NOCAMain")
        window.makeKeyAndOrderFront(nil)

        listener.onPartial = { [weak self] text, explicit in self?.js("window.nocaNative && nocaNative.partial(\(Self.quote(text)), \(explicit))") }
        listener.onLevel = { [weak self] level in self?.js("window.nocaNative && nocaNative.level(\(level))") }
        listener.onUtterance = { [weak self] text, explicit, wav in
            // Base64 is only A-Z a-z 0-9 + / =, so it is safe inside double quotes as is.
            let audio = wav.map { "\"" + $0.base64EncodedString() + "\"" } ?? "null"
            self?.js("window.nocaNative && nocaNative.heard(\(Self.quote(text)), \(explicit), \(audio))")
        }
        listener.onIdle = { [weak self] in self?.js("window.nocaNative && nocaNative.idle()") }
        listener.onError = { [weak self] message in self?.js("window.nocaNative && nocaNative.error(\(Self.quote(message)))") }

        hotKeyAction = { [weak self] in
            guard let self = self else { return }
            NSApp.activate(ignoringOtherApps: true)
            self.window?.makeKeyAndOrderFront(nil)
            self.js("window.nocaNative && nocaNative.hotkey()")
        }
        registerHotKey()
        buildMenu()
        load()
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ app: NSApplication) -> Bool { false }

    func applicationShouldHandleReopen(_ app: NSApplication, hasVisibleWindows: Bool) -> Bool {
        window?.makeKeyAndOrderFront(nil)
        return true
    }

    // The console service normally runs from login; if it isn't up yet, wake it and keep trying.
    func load() {
        retry?.invalidate()
        web?.load(URLRequest(url: consoleURL, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 5))
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        print("NOCA: console not reachable (\(error.localizedDescription)); retrying"); fflush(stdout)
        let kick = Process()
        kick.executableURL = URL(fileURLWithPath: "/bin/launchctl")
        kick.arguments = ["kickstart", "gui/\(getuid())/com.noca.console"]
        try? kick.run()
        retry = Timer.scheduledTimer(withTimeInterval: 2, repeats: false) { [weak self] _ in self?.load() }
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) { print("NOCA: console loaded"); fflush(stdout) }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) { print("NOCA: load failed: \(error.localizedDescription)"); fflush(stdout) }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) { load() }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        guard let body = message.body as? [String: Any], let cmd = body["cmd"] as? String else { return }
        switch cmd {
        case "listen": listener.listenOnce()
        case "stop": listener.stopExplicit()
        case "handsfree": listener.setHandsFree(body["on"] as? Bool ?? false)
        case "speaking": listener.setMuted(body["on"] as? Bool ?? false)
        case "config":
            if let ms = body["endOfSpeechMs"] as? Double { listener.endOfSpeech = min(2.5, max(0.5, ms / 1000)) }
        case "fullscreen": window?.toggleFullScreen(nil)
        default: break
        }
    }

    func js(_ source: String) { web?.evaluateJavaScript(source, completionHandler: nil) }

    static func quote(_ s: String) -> String {
        let data = try? JSONSerialization.data(withJSONObject: [s])
        let arr = data.flatMap { String(data: $0, encoding: .utf8) } ?? "[\"\"]"
        return String(arr.dropFirst().dropLast())
    }

    func buildMenu() {
        let main = NSMenu()
        let appItem = NSMenuItem()
        main.addItem(appItem)
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "Talk to NOCA  (⌥Space)", action: #selector(talk), keyEquivalent: "")
        appMenu.addItem(withTitle: "Reload", action: #selector(reload), keyEquivalent: "r")
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "Hide NOCA", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        appMenu.addItem(withTitle: "Quit NOCA", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        appItem.submenu = appMenu

        let editItem = NSMenuItem()
        main.addItem(editItem)
        let edit = NSMenu(title: "Edit")
        edit.addItem(withTitle: "Cut", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        edit.addItem(withTitle: "Copy", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        edit.addItem(withTitle: "Paste", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        edit.addItem(withTitle: "Select All", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        editItem.submenu = edit

        let winItem = NSMenuItem()
        main.addItem(winItem)
        let win = NSMenu(title: "Window")
        win.addItem(withTitle: "Minimize", action: #selector(NSWindow.miniaturize(_:)), keyEquivalent: "m")
        win.addItem(withTitle: "Enter Full Screen", action: #selector(NSWindow.toggleFullScreen(_:)), keyEquivalent: "f")
        winItem.submenu = win
        NSApp.mainMenu = main
    }

    @objc func talk() { hotKeyAction() }
    @objc func reload() { load() }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
