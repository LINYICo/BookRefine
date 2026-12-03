import Foundation
import Security

let query: [String: Any] = [
    kSecClass as String: kSecClassGenericPassword,
    kSecAttrService as String: "BookRefine.WeRead",
    kSecAttrAccount as String: "api-key"
]

guard CommandLine.arguments.count == 2 else { exit(2) }
switch CommandLine.arguments[1] {
case "get":
    var lookup = query
    lookup[kSecReturnData as String] = true
    lookup[kSecMatchLimit as String] = kSecMatchLimitOne
    var result: CFTypeRef?
    let status = SecItemCopyMatching(lookup as CFDictionary, &result)
    if status == errSecItemNotFound { exit(3) }
    guard status == errSecSuccess, let data = result as? Data else { exit(1) }
    FileHandle.standardOutput.write(data)
case "set":
    guard let data = try? FileHandle.standardInput.read(upToCount: 4097),
          !data.isEmpty, data.count <= 4096,
          let key = String(data: data, encoding: .utf8),
          key.hasPrefix("wrk-"), key.count > 4,
          key.utf8.allSatisfy({ (33...126).contains($0) }) else { exit(2) }
    let attributes = [kSecValueData as String: data]
    let status = SecItemUpdate(query as CFDictionary, attributes as CFDictionary)
    if status == errSecItemNotFound {
        var item = query
        item[kSecValueData as String] = data
        guard SecItemAdd(item as CFDictionary, nil) == errSecSuccess else { exit(1) }
    } else if status != errSecSuccess {
        exit(1)
    }
case "clear":
    let status = SecItemDelete(query as CFDictionary)
    guard status == errSecSuccess || status == errSecItemNotFound else { exit(1) }
default:
    exit(2)
}
