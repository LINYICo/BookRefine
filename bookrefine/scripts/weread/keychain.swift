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
    let field = NSSecureTextField(frame: .zero)
    let feedback = NSTextField(wrappingLabelWithString: "")
    let chinese = Locale.preferredLanguages.first?.hasPrefix("zh") == true

    func text(_ english: String, _ simplifiedChinese: String) -> String {
        chinese ? simplifiedChinese : english
    }

    @objc func pasteKey(_ sender: Any?) {
        guard let pasted = NSPasteboard.general.string(forType: .string) else {
            feedback.stringValue = text("The clipboard has no text to paste.", "剪贴板中没有可粘贴的文本。")
            return
        }
        let value = pasted.trimmingCharacters(in: .whitespacesAndNewlines)
        guard validKey(Data(value.utf8)) else {
            feedback.stringValue = text("Copy a WeChat Reading API key that starts with wrk-.", "请复制以 wrk- 开头的微信读书 API Key。")
            return
        }
        if let editor = field.currentEditor() as? NSTextView {
            editor.insertText(value, replacementRange: NSRange(location: 0, length: editor.string.utf16.count))
        } else {
            field.stringValue = value
            field.window?.makeFirstResponder(field)
        }
        feedback.stringValue = text("Key pasted. Select Save Key to continue.", "已粘贴密钥。点击「保存密钥」继续。")
    }

    func run() -> Int32 {
        let app = NSApplication.shared
        guard app.setActivationPolicy(.regular) else { return 1 }
        app.finishLaunching()
        let alert = NSAlert()
        alert.messageText = text("Connect WeChat Reading", "连接微信读书")
        alert.informativeText = text(
            "Enter your API key to enable book searches in BookRefine. The key is stored in macOS Keychain.",
            "输入 API Key 后，BookRefine 即可搜索微信读书书籍。密钥保存在 macOS 钥匙串中。"
        )
        alert.addButton(withTitle: text("Save Key", "保存密钥"))
        alert.addButton(withTitle: text("Cancel", "取消")).keyEquivalent = "\u{1b}"

        field.placeholderString = "wrk-…"
        field.setAccessibilityLabel(text("WeChat Reading API key", "微信读书 API Key"))
        field.setContentHuggingPriority(.defaultLow, for: .horizontal)
        let paste = NSButton(title: text("Paste", "粘贴"), target: self, action: #selector(pasteKey(_:)))
        paste.setAccessibilityLabel(text("Paste API key", "粘贴 API Key"))
        paste.toolTip = text("Paste the API key from the clipboard (⌘V)", "从剪贴板粘贴 API Key（⌘V）")
        let row = NSStackView(views: [field, paste])
        row.alignment = .centerY
        row.spacing = 8
        feedback.font = .systemFont(ofSize: NSFont.smallSystemFontSize)
        feedback.textColor = .secondaryLabelColor
        feedback.stringValue = text("Paste with ⌘V or enter the key.", "使用 ⌘V 粘贴，或手动输入密钥。")
        let stack = NSStackView(views: [row, feedback])
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 8
        stack.translatesAutoresizingMaskIntoConstraints = false
        let accessory = NSView(frame: NSRect(x: 0, y: 0, width: 320, height: 61))
        accessory.addSubview(stack)
        NSLayoutConstraint.activate([
            stack.leadingAnchor.constraint(equalTo: accessory.leadingAnchor),
            stack.trailingAnchor.constraint(equalTo: accessory.trailingAnchor),
            stack.topAnchor.constraint(equalTo: accessory.topAnchor),
            row.widthAnchor.constraint(equalTo: stack.widthAnchor),
            feedback.widthAnchor.constraint(equalTo: stack.widthAnchor)
        ])
        alert.accessoryView = accessory
        let window = alert.window
        window.initialFirstResponder = field
        window.center()
        app.activate()
        window.makeKeyAndOrderFront(nil)
        window.makeFirstResponder(field)
        let monitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
            guard event.window === window, event.charactersIgnoringModifiers?.lowercased() == "v",
                  event.modifierFlags.intersection(.deviceIndependentFlagsMask) == .command else { return event }
            self?.pasteKey(nil)
            return nil
        }
        defer {
            if let monitor { NSEvent.removeMonitor(monitor) }
            field.stringValue = ""
        }
        while alert.runModal() == .alertFirstButtonReturn {
            let data = Data((field.currentEditor()?.string ?? field.stringValue).utf8)
            if validKey(data) {
                if storeKey(data) { return 0 }
                feedback.stringValue = text("Keychain could not save the key. Check access and try again.", "钥匙串未能保存密钥。请检查访问权限后重试。")
            } else {
                feedback.stringValue = text("Enter an API key that starts with wrk-.", "请输入以 wrk- 开头的 API Key。")
            }
        }
        return 4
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
