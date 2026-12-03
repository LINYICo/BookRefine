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
    guard !data.isEmpty, data.count <= 4096,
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
