import AppKit
import CoreML
import Foundation
import ImageIO
import UniformTypeIdentifiers
import Vision
import WebKit

let policy = "default-src 'none'; img-src bookrefine:; style-src bookrefine: 'unsafe-inline'; font-src bookrefine:; media-src bookrefine:; connect-src 'none'; form-action 'none'; base-uri 'none'"

let rasterMedia = [
    "image/gif": UTType.gif.identifier,
    "image/jpeg": UTType.jpeg.identifier,
    "image/png": UTType.png.identifier,
    "image/webp": UTType.webP.identifier
]
let maxPixels = 5_600_000
let maxBytes = 16 * 1024 * 1024

func inspectRaster(_ file: URL, mime: String, qr: Bool) throws -> [String: Any] {
    let invalid: (String) -> [String: Any] = { ["status": $0] }
    guard let mimeType = rasterMedia[mime],
          let length = try? file.resourceValues(forKeys: [.fileSizeKey]).fileSize, length <= maxBytes,
          let source = CGImageSourceCreateWithURL(file as CFURL, nil),
          CGImageSourceGetType(source) as String? == mimeType,
          CGImageSourceGetStatus(source) == .statusComplete else {
        return invalid("invalid_image")
    }
    if let properties = CGImageSourceCopyProperties(source, nil) as? [CFString: Any],
       let width = properties[kCGImagePropertyPixelWidth] as? Int,
       let height = properties[kCGImagePropertyPixelHeight] as? Int,
       (width <= 0 || height <= 0 || width > maxPixels / height) {
        return invalid("image_limit")
    }
    let count = CGImageSourceGetCount(source)
    guard (1...60).contains(count) else { return invalid("image_limit") }
    var frames: [(width: Int, height: Int)] = []
    var total = 0
    for index in 0..<count {
        guard let properties = CGImageSourceCopyPropertiesAtIndex(source, index, nil) as? [CFString: Any],
              let width = properties[kCGImagePropertyPixelWidth] as? Int,
              let height = properties[kCGImagePropertyPixelHeight] as? Int,
              width > 0, height > 0 else { return invalid("invalid_image") }
        guard width <= maxPixels / height else { return invalid("image_limit") }
        total += width * height
        guard total <= 4 * maxPixels else { return invalid("image_limit") }
        frames.append((width, height))
    }
    var qrCount = 0
    var hosts = Set<String>()
    for (index, size) in frames.enumerated() {
        let options = [kCGImageSourceShouldCacheImmediately: true] as CFDictionary
        guard let image = CGImageSourceCreateImageAtIndex(source, index, options),
              CGImageSourceGetStatusAtIndex(source, index) == .statusComplete,
              image.width == size.width, image.height == size.height,
              let bitmap = CGContext(
                data: nil, width: size.width, height: size.height, bitsPerComponent: 8,
                bytesPerRow: 0, space: CGColorSpaceCreateDeviceRGB(),
                bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
              ) else { return invalid("invalid_image") }
        bitmap.draw(image, in: CGRect(x: 0, y: 0, width: size.width, height: size.height))
        if qr {
            guard let decoded = bitmap.makeImage() else { return invalid("invalid_image") }
            let request = VNDetectBarcodesRequest()
            request.symbologies = [.qr]
            for (stage, devices) in try request.supportedComputeStageDevices {
                let cpu = devices.first { device in
                    if case .cpu = device { return true }
                    return false
                }
                if let cpu {
                    request.setComputeDevice(cpu, for: stage)
                }
            }
            try VNImageRequestHandler(cgImage: decoded).perform([request])
            let results = request.results ?? []
            qrCount += results.count
            for result in results {
                if let payload = result.payloadStringValue, let url = URLComponents(string: payload),
                   let host = url.host, ["https", "http"].contains(url.scheme?.lowercased() ?? "") {
                    hosts.insert(host)
                }
            }
        }
    }
    return ["status": "ok", "dimensions": [frames[0].width, frames[0].height],
            "frame_count": count, "qr_count": qrCount, "hosts": hosts.sorted()]
}

final class LocalResources: NSObject, WKURLSchemeHandler {
    let root: URL
    let types: [String: String]

    init(root: URL, types: [String: String]) {
        self.root = root
        self.types = types
    }

    func webView(_ webView: WKWebView, start task: WKURLSchemeTask) {
        guard let url = task.request.url, url.host == "preview" else {
            task.didFailWithError(URLError(.unsupportedURL))
            return
        }
        let member = String(url.path.dropFirst())
        let file = root.appendingPathComponent(member).standardizedFileURL
        guard let mime = types[member], file.path.hasPrefix(root.path + "/"),
              let data = try? Data(contentsOf: file) else {
            task.didFailWithError(URLError(.fileDoesNotExist))
            return
        }
        guard let response = HTTPURLResponse(
            url: url,
            statusCode: 200,
            httpVersion: nil,
            headerFields: ["Content-Type": mime, "Content-Security-Policy": policy]
        ) else {
            task.didFailWithError(URLError(.cannotParseResponse))
            return
        }
        task.didReceive(response)
        task.didReceive(data)
        task.didFinish()
    }

    func webView(_ webView: WKWebView, stop task: WKURLSchemeTask) {}
}

final class LayoutView: NSObject, WKNavigationDelegate {
    let view: WKWebView
    var result: [String: Any]?
    var failed = false
    var expectedDocument: URL?

    init(width: Int, height: Int, resources: LocalResources, blocker: WKContentRuleList) {
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .nonPersistent()
        configuration.defaultWebpagePreferences.allowsContentJavaScript = false
        configuration.setURLSchemeHandler(resources, forURLScheme: "bookrefine")
        configuration.userContentController.add(blocker)
        view = WKWebView(frame: NSRect(x: 0, y: 0, width: width, height: height), configuration: configuration)
        super.init()
        view.navigationDelegate = self
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigation: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        let url = navigation.request.url
        decisionHandler(url == expectedDocument && navigation.targetFrame?.isMainFrame == true ? .allow : .cancel)
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        webView.callAsyncJavaScript("""
          const root = document.documentElement;
          const body = document.body;
          if (root.localName !== 'html' || !body || body.localName !== 'body') return null;
          const elements = Array.from(body.querySelectorAll('img, svg image, input[type=image]'));
          if (elements.length > 512) return null;
          const images = await Promise.all(elements.map(async element => {
            let image = element;
            if (element.localName !== 'img') {
              image = new Image();
              image.src = element.getAttribute('src') ?? element.getAttribute('href')
                ?? element.getAttributeNS('http://www.w3.org/1999/xlink', 'href') ?? '';
            } else {
              image.loading = 'eager';
            }
            let loaded = false;
            try {
              await image.decode();
              loaded = image.naturalWidth > 0;
            } catch {}
            const box = element.getBoundingClientRect();
            return {loaded, width: Math.ceil(box.width), height: Math.ceil(box.height)};
          }));
          const viewportWidth = root.clientWidth;
          const viewportEscapes = Array.from(body.querySelectorAll('img, svg, table, pre')).some(element => {
            const box = element.getBoundingClientRect();
            if (!box.width || !box.height || getComputedStyle(element).visibility === 'hidden') return false;
            for (let parent = element.parentElement; parent && parent !== body; parent = parent.parentElement) {
              if (['auto', 'scroll'].includes(getComputedStyle(parent).overflowX)
                  && parent.scrollWidth > parent.clientWidth) {
                const clip = parent.getBoundingClientRect();
                return clip.left < -1 || clip.right > viewportWidth + 1;
              }
            }
            return box.left < -1 || box.right > viewportWidth + 1;
          });
          return {
            viewport_width: viewportWidth,
            content_width: Math.max(root.scrollWidth, body.scrollWidth),
            viewport_height: window.innerHeight,
            content_height: Math.max(root.scrollHeight, body.scrollHeight),
            viewport_escapes: viewportEscapes,
            images: images
          };
        """, arguments: [:], in: nil, in: .defaultClient) { [weak self] outcome in
            switch outcome {
            case .success(let value):
                self?.result = value as? [String: Any]
                self?.failed = self?.result == nil
            case .failure:
                self?.failed = true
            }
        }
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        failed = true
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        failed = true
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        failed = true
    }
}

func waitUntil(seconds: TimeInterval, done: () -> Bool) {
    let deadline = Date().addingTimeInterval(seconds)
    while !done() && Date() < deadline {
        RunLoop.main.run(until: Date().addingTimeInterval(0.02))
    }
}

func inspectLayout(root: URL, types: [String: String], members: [String]) throws -> [[String: Any]] {
    _ = NSApplication.shared
    let rules = """
    [
      {"trigger":{"url-filter":"^http"},"action":{"type":"block"}},
      {"trigger":{"url-filter":"^ws"},"action":{"type":"block"}},
      {"trigger":{"url-filter":"^ftp:"},"action":{"type":"block"}},
      {"trigger":{"url-filter":"^file:"},"action":{"type":"block"}}
    ]
    """
    let rulePath = root.deletingLastPathComponent().appendingPathComponent("rules")
    let store = WKContentRuleListStore(url: rulePath)
    var blocker: WKContentRuleList?
    var compiled = false
    store?.compileContentRuleList(forIdentifier: "offline", encodedContentRuleList: rules) { result, _ in
        blocker = result
        compiled = true
    }
    waitUntil(seconds: 12) { compiled }
    guard let blocker else { throw URLError(.cannotLoadFromNetwork) }
    let resources = LocalResources(root: root, types: types)
    var checks: [[String: Any]] = []
    for member in members {
        for width in [390, 900] {
            let reader = LayoutView(width: width, height: 780, resources: resources, blocker: blocker)
            var location = URLComponents()
            location.scheme = "bookrefine"
            location.host = "preview"
            location.path = "/" + member
            guard let url = location.url else { throw URLError(.badURL) }
            reader.expectedDocument = url
            reader.view.load(URLRequest(url: url))
            waitUntil(seconds: 8) { reader.result != nil || reader.failed }
            var result = reader.result ?? ["incomplete": true]
            result["member"] = member
            result["width"] = width
            checks.append(result)
        }
    }
    return checks
}

let args = Array(CommandLine.arguments.dropFirst())
guard args.count >= 4, ["layout", "raster", "qr"].contains(args[0]) else { exit(2) }
let directory = URL(fileURLWithPath: args[1], isDirectory: true).standardizedFileURL
do {
    let types = try JSONDecoder().decode([String: String].self, from: Data(contentsOf: URL(fileURLWithPath: args[2])))
    let result: [[String: Any]]
    if args[0] == "layout" {
        result = try inspectLayout(root: directory, types: types, members: Array(args.dropFirst(4)))
    } else {
        result = types.keys.sorted().map { member in
            let target = directory.appendingPathComponent(member).standardizedFileURL
            guard target.path.hasPrefix(directory.path + "/"), let mime = types[member] else {
                return ["member": member, "status": "invalid_image"]
            }
            let report = (try? inspectRaster(target, mime: mime, qr: args[0] == "qr")) ?? ["status": "scan_failed"]
            return report.merging(["member": member]) { value, _ in value }
        }
    }
    let report = try JSONSerialization.data(withJSONObject: result, options: [.sortedKeys])
    try report.write(to: URL(fileURLWithPath: args[3]), options: .atomic)
} catch {
    FileHandle.standardError.write(Data("Native EPUB check failed\n".utf8))
    exit(1)
}
