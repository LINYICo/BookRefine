import AppKit
import Foundation
import ImageIO
import UniformTypeIdentifiers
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

struct RasterReport: Codable {
    let member: String
    let status: String
    var dimensions: [Int]? = nil
    var frame_count: Int? = nil
}

struct ImageMeasurement: Codable {
    let loaded: Bool
    let width: Int
    let height: Int
}

struct LayoutMeasurement: Codable {
    let viewport_width: Int
    let content_width: Int
    let viewport_height: Int
    let content_height: Int
    let viewport_escapes: Bool
    let images: [ImageMeasurement]
}

struct LayoutReport: Encodable {
    let member: String
    let width: Int
    let measurement: LayoutMeasurement?

    enum CodingKeys: String, CodingKey {
        case member, width, incomplete
        case viewport_width, content_width, viewport_height, content_height, viewport_escapes, images
    }

    func encode(to encoder: any Encoder) throws {
        var values = encoder.container(keyedBy: CodingKeys.self)
        try values.encode(member, forKey: .member)
        try values.encode(width, forKey: .width)
        guard let measurement else {
            try values.encode(true, forKey: .incomplete)
            return
        }
        try values.encode(measurement.viewport_width, forKey: .viewport_width)
        try values.encode(measurement.content_width, forKey: .content_width)
        try values.encode(measurement.viewport_height, forKey: .viewport_height)
        try values.encode(measurement.content_height, forKey: .content_height)
        try values.encode(measurement.viewport_escapes, forKey: .viewport_escapes)
        try values.encode(measurement.images, forKey: .images)
    }
}

func inspectRaster(_ file: URL, member: String, mime: String, cover: Bool) -> RasterReport {
    let invalid: (String) -> RasterReport = { RasterReport(member: member, status: $0) }
    let pixelLimit = cover ? 40_000_000 : maxPixels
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
       (width <= 0 || height <= 0 || width > pixelLimit / height) {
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
        guard width <= pixelLimit / height else { return invalid("image_limit") }
        total += width * height
        guard total <= (cover ? pixelLimit : 4 * pixelLimit) else { return invalid("image_limit") }
        frames.append((width, height))
    }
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
    }
    return RasterReport(member: member, status: "ok", dimensions: [frames[0].width, frames[0].height], frame_count: count)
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

@MainActor
final class LayoutView: NSObject, WKNavigationDelegate {
    let view: WKWebView
    var expectedDocument: URL?
    private var continuation: CheckedContinuation<LayoutMeasurement?, Never>?
    private var timeout: Task<Void, Never>?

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

    func measure(_ url: URL) async -> LayoutMeasurement? {
        await withCheckedContinuation { continuation in
            self.continuation = continuation
            expectedDocument = url
            timeout = Task { @MainActor [weak self] in
                do { try await Task.sleep(for: .seconds(8)) } catch { return }
                self?.finish(nil)
            }
            if view.load(URLRequest(url: url)) == nil { finish(nil) }
        }
    }

    private func finish(_ result: LayoutMeasurement?) {
        guard let continuation else { return }
        self.continuation = nil
        timeout?.cancel()
        timeout = nil
        view.stopLoading()
        view.navigationDelegate = nil
        continuation.resume(returning: result)
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        Task { @MainActor [weak self] in
            guard let self else { return }
            do {
                let result = try await webView.callAsyncJavaScript("""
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
          await document.fonts.ready;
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
          return JSON.stringify({
            viewport_width: viewportWidth,
            content_width: Math.max(root.scrollWidth, body.scrollWidth),
            viewport_height: window.innerHeight,
            content_height: Math.max(root.scrollHeight, body.scrollHeight),
            viewport_escapes: viewportEscapes,
            images: images
          });
        """, arguments: [:], in: nil, contentWorld: .defaultClient)
                guard let json = result as? String else { finish(nil); return }
                finish(try JSONDecoder().decode(LayoutMeasurement.self, from: Data(json.utf8)))
            } catch {
                finish(nil)
            }
        }
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        finish(nil)
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        finish(nil)
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        finish(nil)
    }
}

@MainActor
func inspectLayout(root: URL, types: [String: String], members: [String]) async throws -> [LayoutReport] {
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
    guard let store = WKContentRuleListStore(url: rulePath),
          let blocker = try await store.compileContentRuleList(forIdentifier: "offline", encodedContentRuleList: rules)
    else { throw URLError(.cannotLoadFromNetwork) }
    let resources = LocalResources(root: root, types: types)
    var checks: [LayoutReport] = []
    for member in members {
        for width in [390, 900] {
            let reader = LayoutView(width: width, height: 780, resources: resources, blocker: blocker)
            var location = URLComponents()
            location.scheme = "bookrefine"
            location.host = "preview"
            location.path = "/" + member
            guard let url = location.url else { throw URLError(.badURL) }
            let measurement = await reader.measure(url)
            checks.append(LayoutReport(member: member, width: width, measurement: measurement))
        }
    }
    return checks
}

let args = Array(CommandLine.arguments.dropFirst())
guard args.count >= 4, ["layout", "raster"].contains(args[0]) else { exit(2) }
let directory = URL(fileURLWithPath: args[1], isDirectory: true).standardizedFileURL
do {
    let types = try JSONDecoder().decode([String: String].self, from: Data(contentsOf: URL(fileURLWithPath: args[2])))
    let encoder = JSONEncoder()
    encoder.outputFormatting = [.sortedKeys]
    let report: Data
    if args[0] == "layout" {
        report = try encoder.encode(await inspectLayout(root: directory, types: types, members: Array(args.dropFirst(4))))
    } else {
        let result = types.keys.sorted().map { member in
            let target = directory.appendingPathComponent(member).standardizedFileURL
            guard target.path.hasPrefix(directory.path + "/"), let mime = types[member] else {
                return RasterReport(member: member, status: "invalid_image")
            }
            return inspectRaster(target, member: member, mime: mime, cover: args.dropFirst(4).contains(member))
        }
        report = try encoder.encode(result)
    }
    try report.write(to: URL(fileURLWithPath: args[3]), options: .atomic)
} catch {
    FileHandle.standardError.write(Data("Native EPUB check failed\n".utf8))
    exit(1)
}
