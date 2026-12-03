import AppKit
import AVFoundation
import Darwin
import Foundation
import Security
import ServiceManagement
import Speech

private let support = FileManager.default.homeDirectoryForCurrentUser
    .appendingPathComponent("Library/Application Support/Rufus", isDirectory: true)

private enum Secret {
    static var query: [String: Any] {
        [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: "com.gigafrosxh.rufus",
         kSecAttrAccount as String: "Gemini Live"]
    }

    static func read() -> String? {
        var request = query
        request[kSecReturnData as String] = true
        var item: CFTypeRef?
        guard SecItemCopyMatching(request as CFDictionary, &item) == errSecSuccess,
              let data = item as? Data else { return nil }
        return String(data: data, encoding: .utf8)
    }

    static func save(_ value: String) -> OSStatus {
        let data = Data(value.utf8)
        let updated = SecItemUpdate(query as CFDictionary, [kSecValueData as String: data] as CFDictionary)
        guard updated == errSecItemNotFound else { return updated }
        var item = query
        item[kSecValueData as String] = data
        return SecItemAdd(item as CFDictionary, nil)
    }
}

final class RufusApp: NSObject, NSApplicationDelegate {
    private let audio = AVAudioEngine()
    private let recognizer = SFSpeechRecognizer(locale: Locale(identifier: "de-DE"))
    private let access = NSLock()
    private let writer = DispatchQueue(label: "rufus.live.writer")
    private let badge = NSPanel(contentRect: NSRect(x: 0, y: 0, width: 220, height: 44),
        styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
    private let caption = NSTextField(labelWithString: "Rufus · Ich höre")
    private let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
    private var recognition: SFSpeechRecognitionTask?
    private var request: SFSpeechAudioBufferRecognitionRequest?
    private var live: Process?
    private var liveInput: FileHandle?
    private var liveOutput = Data()
    private var codex: Process?
    private var paused = false
    private var hasTap = false
    private var liveTimeout: DispatchWorkItem?
    private var latest = "Bereit"
    private var wakeRMS: Float = 0

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.accessory)
        item.button?.title = "Rufus"
        rebuildMenu()
        configureBadge()
        NSWorkspace.shared.notificationCenter.addObserver(self, selector: #selector(stopLive),
            name: NSWorkspace.sessionDidResignActiveNotification, object: nil)
        AVCaptureDevice.requestAccess(for: .audio) { allowed in
            DispatchQueue.main.async {
                if allowed { self.startAudio() }
                else { self.updateStatus("Mikrofonzugriff fehlt") }
            }
        }
        SFSpeechRecognizer.requestAuthorization { _ in
            DispatchQueue.main.async { self.armWake() }
        }
    }

    private func configureBadge() {
        let glass = NSVisualEffectView(frame: badge.contentView?.bounds ?? .zero)
        glass.material = .hudWindow
        glass.blendingMode = .behindWindow
        glass.state = .active
        glass.wantsLayer = true
        glass.layer?.cornerRadius = 21
        glass.layer?.masksToBounds = true
        caption.alignment = .center
        caption.font = .systemFont(ofSize: 13, weight: .semibold)
        caption.frame = NSRect(x: 0, y: 12, width: 220, height: 21)
        glass.addSubview(caption)
        badge.contentView = glass
        badge.backgroundColor = .clear
        badge.isOpaque = false
        badge.level = .floating
        badge.ignoresMouseEvents = true
        badge.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
    }

    private func showBadge(_ text: String) {
        caption.stringValue = text
        if let frame = NSScreen.main?.visibleFrame {
            badge.setFrameOrigin(NSPoint(x: frame.midX - 110, y: frame.maxY - 57))
        }
        badge.orderFrontRegardless()
    }

    private func updateStatus(_ text: String) {
        latest = text
        rebuildMenu()
    }

    private func rebuildMenu() {
        let menu = NSMenu()
        let status = NSMenuItem(title: String(latest.prefix(100)), action: nil, keyEquivalent: "")
        status.isEnabled = false
        menu.addItem(status)
        func add(_ title: String, _ action: Selector) {
            let entry = NSMenuItem(title: title, action: action, keyEquivalent: "")
            entry.target = self
            menu.addItem(entry)
        }
        add("Live-Gespräch starten", #selector(startLive))
        add("Gespräch beenden", #selector(stopLive))
        add(paused ? "Mikrofon fortsetzen" : "Mikrofon pausieren", #selector(togglePause))
        menu.addItem(.separator())
        add("Gemini-API-Schlüssel", #selector(editKey))
        add("Protokoll anzeigen", #selector(showStatus))
        if #available(macOS 13.0, *) {
            add(SMAppService.mainApp.status == .enabled ? "Autostart deaktivieren" : "Bei Anmeldung starten",
                #selector(toggleLogin))
        }
        add("Rufus beenden", #selector(quit))
        item.menu = menu
    }

    @objc private func editKey() {
        let entry = NSSecureTextField(frame: NSRect(x: 0, y: 0, width: 300, height: 24))
        entry.placeholderString = "Gemini-API-Schlüssel"
        let alert = NSAlert()
        alert.messageText = "Gemini Live einrichten"
        alert.informativeText = "Der Schlüssel wird im macOS-Schlüsselbund gespeichert."
        alert.accessoryView = entry
        alert.addButton(withTitle: "Speichern")
        alert.addButton(withTitle: "Abbrechen")
        NSApp.activate(ignoringOtherApps: true)
        if alert.runModal() == .alertFirstButtonReturn {
            let key = entry.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
            if !key.isEmpty {
                updateStatus(Secret.save(key) == errSecSuccess ? "Gemini Live eingerichtet" : "Schlüsselbund konnte den Schlüssel nicht speichern")
            }
        }
    }

    @objc private func showStatus() {
        let alert = NSAlert()
        alert.messageText = "Rufus"
        alert.informativeText = latest
        alert.addButton(withTitle: "OK")
        NSApp.activate(ignoringOtherApps: true)
        alert.runModal()
    }

    @objc private func toggleLogin() {
        if #available(macOS 13.0, *) {
            do {
                if SMAppService.mainApp.status == .enabled { try SMAppService.mainApp.unregister() }
                else { try SMAppService.mainApp.register() }
                updateStatus("Anmeldeeinstellung geändert")
            } catch { updateStatus("Autostart konnte nicht gesetzt werden: " + error.localizedDescription) }
        }
    }

    private func startAudio() {
        guard !hasTap else { return }
        let input = audio.inputNode
        let format = input.outputFormat(forBus: 0)
        guard format.channelCount > 0, format.sampleRate > 0,
              let output = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: 16_000,
                                         channels: 1, interleaved: true),
              let converter = AVAudioConverter(from: format, to: output) else {
            updateStatus("Keine nutzbare Audioeingabe")
            return
        }
        input.installTap(onBus: 0, bufferSize: 1024, format: format) { [weak self] buffer, _ in
            guard let self else { return }
            self.access.lock()
            let activeRequest = self.request
            let pipe = self.liveInput
            self.access.unlock()
            if let samples = buffer.floatChannelData?.pointee, buffer.frameLength > 0 {
                var sum: Float = 0
                for index in 0..<Int(buffer.frameLength) { sum += samples[index] * samples[index] }
                let rms = sqrt(sum / Float(buffer.frameLength))
                self.access.lock()
                self.wakeRMS = max(rms, self.wakeRMS * 0.94)
                self.access.unlock()
            }
            activeRequest?.append(buffer)
            guard let pipe, let converted = AVAudioPCMBuffer(pcmFormat: output,
                frameCapacity: AVAudioFrameCount(Double(buffer.frameLength) * 16_000 / format.sampleRate + 96)) else { return }
            var consumed = false
            var failure: NSError?
            converter.convert(to: converted, error: &failure) { _, flag in
                if consumed { flag.pointee = .noDataNow; return nil }
                consumed = true
                flag.pointee = .haveData
                return buffer
            }
            if failure == nil, converted.frameLength > 0, let samples = converted.int16ChannelData?.pointee {
                let frame = Data(bytes: samples, count: Int(converted.frameLength) * 2)
                self.send(["kind": "audio", "data": frame.base64EncodedString()], to: pipe)
            }
        }
        hasTap = true
        do {
            try audio.start()
            armWake()
        } catch { updateStatus("Mikrofon konnte nicht starten: " + error.localizedDescription) }
    }

    private func armWake() {
        guard hasTap, !paused, live == nil, recognition == nil,
              SFSpeechRecognizer.authorizationStatus() == .authorized else { return }
        guard let recognizer, recognizer.supportsOnDeviceRecognition else {
            updateStatus("Deutsche Offline-Erkennung nicht verfügbar. Starte Live über das Menü.")
            return
        }
        let speech = SFSpeechAudioBufferRecognitionRequest()
        speech.requiresOnDeviceRecognition = true
        speech.shouldReportPartialResults = true
        speech.contextualStrings = ["Rufus"]
        access.lock()
        request = speech
        access.unlock()
        recognition = recognizer.recognitionTask(with: speech) { [weak self] result, error in
            DispatchQueue.main.async {
                guard let self, self.request === speech, self.live == nil, !self.paused else { return }
                if let text = result?.bestTranscription.formattedString,
                   text.range(of: #"\brufus\b"#, options: [.regularExpression, .caseInsensitive]) != nil {
                    self.access.lock()
                    let loudEnough = self.wakeRMS >= 0.001
                    self.access.unlock()
                    if loudEnough { self.startLive(); return }
                }
                if error != nil || result?.isFinal == true {
                    self.disarmWake()
                    DispatchQueue.main.asyncAfter(deadline: .now() + 1) { self.armWake() }
                }
            }
        }
    }

    private func disarmWake() {
        access.lock()
        let current = request
        request = nil
        access.unlock()
        current?.endAudio()
        recognition?.cancel()
        recognition = nil
    }

    @objc private func startLive() {
        guard live == nil, !paused, audio.isRunning else { updateStatus("Mikrofon ist nicht bereit"); return }
        guard let key = Secret.read() else {
            disarmWake()
            editKey()
            armWake()
            return
        }
        let python = support.appendingPathComponent("venv/bin/python")
        guard FileManager.default.isExecutableFile(atPath: python.path),
              let script = Bundle.main.url(forResource: "gemini_live", withExtension: "py") else {
            updateStatus("Python-Umgebung fehlt. Führe Install-Mac.sh aus.")
            showStatus()
            return
        }
        disarmWake()
        let process = Process()
        let input = Pipe()
        let output = Pipe()
        process.executableURL = python
        process.arguments = ["-u", script.path]
        var environment = ProcessInfo.processInfo.environment
        environment["GEMINI_API_KEY"] = key
        environment["RUFUS_DESKTOP_PID"] = String(ProcessInfo.processInfo.processIdentifier)
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        process.environment = environment
        process.standardInput = input
        process.standardOutput = output
        process.standardError = FileHandle.nullDevice
        process.terminationHandler = { [weak self] _ in DispatchQueue.main.async {
            guard self?.live === process else { return }
            self?.stopLive()
        } }
        output.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let data = handle.availableData
            if data.isEmpty { handle.readabilityHandler = nil; return }
            DispatchQueue.main.async {
                guard let self, self.live === process else { return }
                self.receive(data, pipe: input.fileHandleForWriting)
            }
        }
        do {
            try process.run()
            live = process
            liveOutput = Data()
            showBadge("Rufus · Verbindet")
            updateStatus("Gemini Live verbindet sich")
            let timeout = DispatchWorkItem { [weak self] in self?.stopLive() }
            liveTimeout = timeout
            DispatchQueue.main.asyncAfter(deadline: .now() + 600, execute: timeout)
        } catch {
            output.fileHandleForReading.readabilityHandler = nil
            updateStatus("Gemini Live konnte nicht starten")
            armWake()
        }
    }

    private func receive(_ data: Data, pipe: FileHandle) {
        liveOutput.append(data)
        while let end = liveOutput.firstIndex(of: 10) {
            let line = Data(liveOutput[..<end])
            liveOutput.removeSubrange(...end)
            guard let payload = (try? JSONSerialization.jsonObject(with: line)) as? [String: Any],
                  let kind = payload["kind"] as? String else { continue }
            let text = payload["text"] as? String ?? ""
            switch kind {
            case "ready":
                access.lock()
                liveInput = pipe
                access.unlock()
                showBadge("Rufus · Live")
                updateStatus("Gemini Live ist aktiv")
            case "heard": updateStatus("Gehört: " + text)
            case "tool_status", "error": updateStatus(text)
            case "screen_share_on": showBadge("Rufus · Bildschirm")
            case "screen_share_off": showBadge("Rufus · Live")
            case "tool":
                if let id = payload["id"] as? String { runCodex(text, id: id, pipe: pipe) }
            default: break
            }
        }
    }

    private func send(_ payload: [String: Any], to pipe: FileHandle) {
        guard var data = try? JSONSerialization.data(withJSONObject: payload) else { return }
        data.append(10)
        writer.async { try? pipe.write(contentsOf: data) }
    }

    private func runCodex(_ task: String, id: String, pipe: FileHandle) {
        func answer(_ text: String) {
            send(["kind": "result", "id": id, "tool": "codex_auftrag", "answer": text], to: pipe)
        }
        guard codex == nil else { answer("Codex arbeitet bereits."); return }
        let inherited = ProcessInfo.processInfo.environment["PATH"] ?? ""
        let paths = inherited.split(separator: ":").map(String.init) + [
            "/opt/homebrew/bin", "/usr/local/bin", FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(".local/bin").path
        ]
        guard let cli = paths.map({ URL(fileURLWithPath: $0).appendingPathComponent("codex") })
            .first(where: { FileManager.default.isExecutableFile(atPath: $0.path) }) else {
            answer("Codex CLI fehlt. Installiere Codex und melde dich in der CLI an.")
            return
        }
        let folder = support.appendingPathComponent("Workspace", isDirectory: true)
        do { try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true) }
        catch { answer("Der Arbeitsordner ist nicht verfügbar."); return }
        let result = FileManager.default.temporaryDirectory.appendingPathComponent("rufus-(UUID().uuidString).txt")
        let process = Process()
        let input = Pipe()
        process.executableURL = cli
        process.currentDirectoryURL = folder
        process.arguments = ["-a", "never", "exec", "--model", "gpt-5.6-luna", "-c", "service_tier=priority",
            "--sandbox", "workspace-write", "--skip-git-repo-check", "--ephemeral", "--output-last-message", result.path, "-"]
        process.standardInput = input
        process.standardOutput = FileHandle.nullDevice
        process.standardError = FileHandle.nullDevice
        process.terminationHandler = { [weak self] finished in
            let response = (try? String(contentsOf: result, encoding: .utf8))?.trimmingCharacters(in: .whitespacesAndNewlines)
            try? FileManager.default.removeItem(at: result)
            DispatchQueue.main.async {
                guard let self, self.codex === finished else { return }
                self.codex = nil
                self.send(["kind": "result", "id": id, "tool": "codex_auftrag",
                           "answer": response?.isEmpty == false ? response! : "Codex konnte den Auftrag nicht abschließen."], to: pipe)
            }
        }
        do {
            try process.run()
            codex = process
            let prompt = "Du bist Rufus. Antworte knapp auf Deutsch. Bestätige nur tatsächlich ausgeführte Aktionen.\n\n" + task
            try input.fileHandleForWriting.write(contentsOf: Data(prompt.utf8))
            try input.fileHandleForWriting.close()
        } catch { answer("Codex konnte nicht gestartet werden.") }
    }

    @objc private func stopLive() {
        liveTimeout?.cancel()
        liveTimeout = nil
        access.lock()
        let pipe = liveInput
        liveInput = nil
        access.unlock()
        if let pipe { writer.async { try? pipe.close() } }
        let process = live
        live = nil
        if process?.isRunning == true { process?.terminate() }
        if codex?.isRunning == true { codex?.terminate() }
        codex = nil
        badge.orderOut(nil)
        if process != nil { updateStatus("Gespräch beendet") }
        armWake()
    }

    @objc private func togglePause() {
        paused.toggle()
        if paused { disarmWake(); stopLive(); updateStatus("Mikrofon pausiert") }
        else { updateStatus("Bereit"); armWake() }
    }

    @objc private func quit() {
        disarmWake()
        stopLive()
        NSApp.terminate(nil)
    }
}

let app = NSApplication.shared
signal(SIGPIPE, SIG_IGN)
let delegate = RufusApp()
app.delegate = delegate
app.run()
