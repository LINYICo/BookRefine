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
func promptKey() -> Int32 {
    let app = NSApplication.shared
    guard app.setActivationPolicy(.regular) else { return 1 }
    app.finishLaunching()
    let chinese = Locale.preferredLanguages.first?.hasPrefix("zh") == true
    func text(_ english: String, _ chineseText: String) -> String { chinese ? chineseText : english }

    let field = NSSecureTextField(frame: NSRect(x: 0, y: 0, width: 320, height: 28))
    field.placeholderString = "wrk-…"
    field.setAccessibilityLabel(text("WeChat Reading API key", "微信读书 API Key"))
    let alert = NSAlert()
    alert.messageText = text("Connect WeChat Reading", "连接微信读书")
    alert.informativeText = text("Save your API key in macOS Keychain.", "将 API Key 保存到 macOS 钥匙串。")
    alert.accessoryView = field
    alert.addButton(withTitle: text("Save Key", "保存密钥"))
    alert.addButton(withTitle: text("Cancel", "取消"))
    alert.window.initialFirstResponder = field
    app.activate()

    // Secure fields may reject standard paste. Handle only this dialog's shortcut.
    let monitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { event in
        let shortcuts: NSEvent.ModifierFlags = [.command, .control, .option, .shift]
        guard app.modalWindow === alert.window, event.charactersIgnoringModifiers?.lowercased() == "v",
              event.modifierFlags.intersection(shortcuts) == .command else { return event }
        if let value = NSPasteboard.general.string(forType: .string)?.trimmingCharacters(in: .whitespacesAndNewlines),
           validKey(Data(value.utf8)) {
            field.abortEditing()
            field.stringValue = value
            alert.window.makeFirstResponder(field)
            field.currentEditor()?.selectedRange = NSRange(location: value.utf16.count, length: 0)
        } else {
            NSSound.beep()
        }
        return nil
    }
    defer {
        if let monitor { NSEvent.removeMonitor(monitor) }
        alert.window.makeFirstResponder(nil)
        field.stringValue = ""
    }
    while alert.runModal() == .alertFirstButtonReturn {
        let data = Data((field.currentEditor()?.string ?? field.stringValue).utf8)
        if !validKey(data) {
            alert.informativeText = text("Enter an API key starting with wrk-.", "请输入以 wrk- 开头的 API Key。")
        } else if storeKey(data) {
            return 0
        } else {
            alert.informativeText = text("Keychain could not save the key. Check access and retry.",
                                         "钥匙串未能保存密钥。请检查访问权限后重试。")
        }
        alert.window.initialFirstResponder = field
    }
    return 4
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
    exit(promptKey())
case "clear":
    let status = SecItemDelete(query as CFDictionary)
    guard status == errSecSuccess || status == errSecItemNotFound else { exit(1) }
default:
    exit(2)
}
