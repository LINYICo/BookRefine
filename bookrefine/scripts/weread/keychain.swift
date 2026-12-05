import AppKit
import Foundation
import Security

let query: [String: Any] = [
    kSecClass as String: kSecClassGenericPassword,
    kSecAttrService as String: "BookRefine.WeRead",
    kSecAttrAccount as String: "api-key"
]

func validKey(_ data: Data) -> Bool {
    (5...4096).contains(data.count) && data.starts(with: "wrk-".utf8)
        && data.allSatisfy { (33...126).contains($0) }
}

@MainActor
func storeKey(_ data: Data) -> Bool {
    let status = SecItemUpdate(query as CFDictionary, [kSecValueData as String: data] as CFDictionary)
    if status == errSecItemNotFound {
        var item = query
        item[kSecValueData as String] = data
        return SecItemAdd(item as CFDictionary, nil) == errSecSuccess
    }
    return status == errSecSuccess
}

@MainActor
final class KeyEntry: NSObject {
    private let field = NSSecureTextField(frame: .zero)
    private let feedback = NSTextField(wrappingLabelWithString: "")
    private let chinese = Locale.preferredLanguages.first?.hasPrefix("zh") == true

    private func text(_ english: String, _ simplifiedChinese: String) -> String {
        chinese ? simplifiedChinese : english
    }

    private var descriptionText: String {
        text(
            "Save your API key in macOS Keychain to enable WeChat Reading search.",
            "将 API Key 保存到 macOS 钥匙串，即可启用微信读书搜索。"
        )
    }

    private func showFeedback(_ message: String) {
        guard feedback.stringValue != message else { return }
        feedback.stringValue = message
        guard let window = feedback.window, let content = window.contentView else { return }
        let size = content.fittingSize
        if content.frame.size != size {
            window.setContentSize(size)
        }
    }

    @objc private func pasteKey(_ sender: Any?) {
        guard let pasted = NSPasteboard.general.string(forType: .string) else {
            showFeedback(text("The clipboard has no text to paste.", "剪贴板中没有可粘贴的文本。"))
            return
        }
        let value = pasted.trimmingCharacters(in: .whitespacesAndNewlines)
        guard validKey(Data(value.utf8)) else {
            showFeedback(text("Copy a WeChat Reading API key that starts with wrk-.", "请复制以 wrk- 开头的微信读书 API Key。"))
            return
        }
        field.abortEditing()
        field.stringValue = value
        field.window?.makeFirstResponder(field)
        field.currentEditor()?.selectedRange = NSRange(location: value.utf16.count, length: 0)
        showFeedback(descriptionText)
    }

    @objc private func saveKey(_ sender: Any?) {
        let data = Data((field.currentEditor()?.string ?? field.stringValue).utf8)
        guard validKey(data) else {
            showFeedback(text("Enter an API key that starts with wrk-.", "请输入以 wrk- 开头的 API Key。"))
            field.window?.makeFirstResponder(field)
            return
        }
        guard storeKey(data) else {
            showFeedback(text(
                "Keychain could not save the key. Check access and try again.",
                "钥匙串未能保存密钥。请检查访问权限后重试。"
            ))
            return
        }
        NSApplication.shared.stopModal(withCode: .OK)
    }

    @objc private func cancel(_ sender: Any?) {
        NSApplication.shared.stopModal(withCode: .cancel)
    }

    private func installEditMenu(on app: NSApplication) {
        let edit = NSMenu(title: text("Edit", "编辑"))
        let paste = edit.addItem(withTitle: text("Paste", "粘贴"), action: #selector(pasteKey(_:)), keyEquivalent: "v")
        paste.target = self
        let mainMenu = NSMenu()
        let editItem = NSMenuItem()
        mainMenu.addItem(editItem)
        mainMenu.setSubmenu(edit, for: editItem)
        app.mainMenu = mainMenu
    }

    private func makePanel() -> NSPanel {
        let width: CGFloat = 408
        let horizontalInset: CGFloat = 24
        let verticalInset: CGFloat = 20
        let window = NSPanel(
            contentRect: NSRect(x: 0, y: 0, width: width, height: 160),
            styleMask: [.titled, .fullSizeContentView],
            backing: .buffered,
            defer: false
        )
        let title = text("Connect WeChat Reading", "连接微信读书")
        window.title = title
        window.titleVisibility = .hidden
        window.titlebarAppearsTransparent = true
        window.isMovableByWindowBackground = true

        let heading = NSTextField(labelWithString: title)
        heading.font = .systemFont(ofSize: 14, weight: .semibold)
        feedback.font = .systemFont(ofSize: 13)
        feedback.textColor = .secondaryLabelColor
        feedback.maximumNumberOfLines = 2
        feedback.preferredMaxLayoutWidth = width - 2 * horizontalInset

        field.placeholderString = "wrk-…"
        field.setAccessibilityLabel(text("WeChat Reading API key", "微信读书 API Key"))
        let dismiss = NSButton(title: text("Cancel", "取消"), target: self, action: #selector(cancel(_:)))
        dismiss.keyEquivalent = "\u{1b}"
        let save = NSButton(title: text("Save Key", "保存密钥"), target: self, action: #selector(saveKey(_:)))
        save.keyEquivalent = "\r"
        window.defaultButtonCell = save.cell as? NSButtonCell
        let buttons = NSStackView(views: [dismiss, save])
        buttons.alignment = .centerY
        buttons.spacing = 8

        let content = NSView()
        window.contentView = content
        for view in [heading, feedback, field, buttons] as [NSView] {
            view.translatesAutoresizingMaskIntoConstraints = false
            content.addSubview(view)
        }
        NSLayoutConstraint.activate([
            content.widthAnchor.constraint(equalToConstant: width),
            heading.topAnchor.constraint(equalTo: content.topAnchor, constant: verticalInset),
            heading.leadingAnchor.constraint(equalTo: content.leadingAnchor, constant: horizontalInset),
            feedback.topAnchor.constraint(equalTo: heading.bottomAnchor, constant: 6),
            feedback.leadingAnchor.constraint(equalTo: heading.leadingAnchor),
            feedback.trailingAnchor.constraint(equalTo: content.trailingAnchor, constant: -horizontalInset),
            field.topAnchor.constraint(equalTo: feedback.bottomAnchor, constant: 12),
            field.leadingAnchor.constraint(equalTo: feedback.leadingAnchor),
            field.trailingAnchor.constraint(equalTo: feedback.trailingAnchor),
            field.heightAnchor.constraint(equalToConstant: 28),
            buttons.trailingAnchor.constraint(equalTo: field.trailingAnchor),
            buttons.topAnchor.constraint(equalTo: field.bottomAnchor, constant: 12),
            buttons.bottomAnchor.constraint(equalTo: content.bottomAnchor, constant: -verticalInset)
        ])
        showFeedback(descriptionText)
        window.initialFirstResponder = field
        return window
    }

    func run() -> Int32 {
        let app = NSApplication.shared
        guard app.setActivationPolicy(.regular) else { return 1 }
        app.finishLaunching()
        let window = makePanel()
        installEditMenu(on: app)
        window.center()
        app.activate()
        let monitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
            guard app.modalWindow === window else { return event }
            let shortcuts: NSEvent.ModifierFlags = [.command, .control, .option, .shift]
            switch (event.modifierFlags.intersection(shortcuts), event.charactersIgnoringModifiers?.lowercased()) {
            case (.command, "v"):
                self?.pasteKey(nil)
            case ([], "\u{1b}"):
                self?.cancel(nil)
            case ([], "\r"):
                self?.saveKey(nil)
            default:
                return event
            }
            return nil
        }
        defer {
            if let monitor { NSEvent.removeMonitor(monitor) }
            window.makeFirstResponder(nil)
            field.stringValue = ""
            window.orderOut(nil)
        }
        return app.runModal(for: window) == .OK ? 0 : 4
    }
}

guard CommandLine.arguments.count == 2 else { exit(2) }
switch CommandLine.arguments[1] {
case "get":
    var lookup = query
    lookup[kSecReturnData as String] = true
    lookup[kSecMatchLimit as String] = kSecMatchLimitOne
    var result: CFTypeRef?
    let status = SecItemCopyMatching(lookup as CFDictionary, &result)
    if status == errSecItemNotFound { exit(3) }
    guard status == errSecSuccess, let data = result as? Data, (5...4096).contains(data.count) else { exit(1) }
    do { try FileHandle.standardOutput.write(contentsOf: data) } catch { exit(1) }
case "set":
    var data = Data()
    do {
        while data.count <= 4096,
              let chunk = try FileHandle.standardInput.read(upToCount: 4097 - data.count), !chunk.isEmpty {
            data.append(chunk)
        }
    } catch { exit(1) }
    guard validKey(data) else { exit(2) }
    guard storeKey(data) else { exit(1) }
case "prompt":
    exit(KeyEntry().run())
case "clear":
    let status = SecItemDelete(query as CFDictionary)
    guard status == errSecSuccess || status == errSecItemNotFound else { exit(1) }
default:
    exit(2)
}
