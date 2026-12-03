import AppKit
import CoreGraphics
import Foundation
import ImageIO
import SwiftUI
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
let maxResourceBytes = 16 * 1024 * 1024

struct RasterReport: Codable, Sendable {
    let member: String
    let status: String
    var dimensions: [Int]? = nil
    var frame_count: Int? = nil
}

struct ImageMeasurement: Codable, Sendable {
    let loaded: Bool
    let width: Int
    let height: Int
}

struct LayoutMeasurement: Codable, Sendable {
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
          let length = try? file.resourceValues(forKeys: [.fileSizeKey]).fileSize, length <= maxResourceBytes,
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

struct LocalResources: URLSchemeHandler {
    let root: URL
    let types: [String: String]

    func reply(for request: URLRequest) -> some AsyncSequence<URLSchemeTaskResult, any Error> {
        AsyncThrowingStream { continuation in
            guard let url = request.url, url.scheme == "bookrefine", url.host == "preview",
                  url.user == nil, url.password == nil, url.port == nil, url.query == nil else {
                continuation.finish(throwing: URLError(.unsupportedURL))
                return
            }
            let member = String(url.path.dropFirst())
            let file = root.appendingPathComponent(member).resolvingSymlinksInPath().standardizedFileURL
            guard let mime = types[member], file.path.hasPrefix(root.path + "/"),
                  let length = try? file.resourceValues(forKeys: [.fileSizeKey]).fileSize, length <= maxResourceBytes,
                  let data = try? Data(contentsOf: file, options: .mappedIfSafe), data.count <= maxResourceBytes else {
                continuation.finish(throwing: URLError(.fileDoesNotExist))
                return
            }
            guard let response = HTTPURLResponse(
                url: url,
                statusCode: 200,
                httpVersion: nil,
                headerFields: ["Content-Type": mime, "Content-Security-Policy": policy]
            ) else {
                continuation.finish(throwing: URLError(.cannotParseResponse))
                return
            }
            continuation.yield(.response(response))
            continuation.yield(.data(data))
            continuation.finish()
        }
    }
}

@MainActor
struct LocalNavigation: WebPage.NavigationDeciding {
    let document: URL

    func decidePolicy(for action: WebPage.NavigationAction,
                      preferences: inout WebPage.NavigationPreferences) async -> WKNavigationActionPolicy {
        preferences.allowsContentJavaScript = false
        return action.request.url == document && action.target?.isMainFrame == true && !action.shouldPerformDownload
            ? .allow : .cancel
    }
}

@MainActor
func measurePage(_ url: URL, width: Int, height: Int, resources: LocalResources, blocker: WKContentRuleList) async -> LayoutMeasurement? {
    var configuration = WebPage.Configuration()
    configuration.websiteDataStore = .nonPersistent()
    configuration.defaultNavigationPreferences.allowsContentJavaScript = false
    guard let scheme = URLScheme("bookrefine") else { return nil }
    configuration.urlSchemeHandlers[scheme] = resources
    configuration.userContentController.add(blocker)
    let page = WebPage(configuration: configuration, navigationDecider: LocalNavigation(document: url))
    let size = NSSize(width: CGFloat(width), height: CGFloat(height))
    let host = NSHostingView(rootView: WebView(page).frame(width: size.width, height: size.height))
    let window = NSWindow(contentRect: NSRect(origin: .zero, size: size), styleMask: [.borderless],
                          backing: .buffered, defer: false)
    window.isReleasedWhenClosed = false
    window.contentView = host
    window.setContentSize(size)
    host.frame = NSRect(origin: .zero, size: size)
    host.layoutSubtreeIfNeeded()
    defer {
        page.stopLoading()
        window.contentView = nil
        window.close()
    }
    let (results, resultSink) = AsyncStream<LayoutMeasurement?>.makeStream(bufferingPolicy: .bufferingOldest(1))
    let work = Task { @MainActor in
        var measurement: LayoutMeasurement?
        defer {
            resultSink.yield(measurement)
            resultSink.finish()
        }
        do {
            var finished = false
            for try await event in page.load(URLRequest(url: url)) {
                try Task.checkCancellation()
                if case .finished = event {
                    finished = true
                    break
                }
            }
            try Task.checkCancellation()
            guard finished, page.url == url else { return }
            let result = try await page.callJavaScript("""
          await document.fonts.ready;
          if (window.innerWidth !== expectedWidth || window.innerHeight !== expectedHeight) return null;
          const root = document.documentElement;
          const body = document.body;
          if (root.localName !== 'html' || !body || body.localName !== 'body') return null;
          const elements = Array.from(body.querySelectorAll('img, svg image, input[type=image]'));
          if (elements.length > 512) return null;
          const loadedImages = await Promise.all(elements.map(async element => {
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
            return loaded;
          }));
          await document.fonts.ready;
          if (window.innerWidth !== expectedWidth || window.innerHeight !== expectedHeight) return null;
          const images = elements.map((element, index) => {
            const box = element.getBoundingClientRect();
            return {loaded: loadedImages[index], width: Math.ceil(box.width), height: Math.ceil(box.height)};
          });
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
        """, arguments: ["expectedWidth": width, "expectedHeight": height], contentWorld: .defaultClient)
            try Task.checkCancellation()
            guard let json = result as? String else { return }
            measurement = try JSONDecoder().decode(LayoutMeasurement.self, from: Data(json.utf8))
        } catch {
            return
        }
    }
    let timeout = Task { @MainActor in
        do { try await Task.sleep(for: .seconds(8)) } catch { return }
        resultSink.yield(nil)
        resultSink.finish()
        work.cancel()
        page.stopLoading()
    }
    defer {
        timeout.cancel()
        work.cancel()
    }
    var iterator = results.makeAsyncIterator()
    return await iterator.next() ?? nil
}

@MainActor
func inspectLayout(root: URL, types: [String: String], members: [String],
                   viewport: PreviewRequest.Viewport) async throws -> [LayoutReport] {
    _ = NSApplication.shared
    guard NSApplication.shared.setActivationPolicy(.accessory) else { throw URLError(.cannotCreateFile) }
    let rules = """
    [
      {"trigger":{"url-filter":".*"},"action":{"type":"block"}},
      {"trigger":{"url-filter":"^bookrefine://preview/"},"action":{"type":"ignore-previous-rules"}}
    ]
    """
    let rulePath = root.deletingLastPathComponent().appendingPathComponent("rules")
    guard let store = WKContentRuleListStore(url: rulePath),
          let blocker = try await store.compileContentRuleList(forIdentifier: "offline", encodedContentRuleList: rules)
    else { throw URLError(.cannotLoadFromNetwork) }
    let resources = LocalResources(root: root.resolvingSymlinksInPath().standardizedFileURL, types: types)
    var checks: [LayoutReport] = []
    for member in members {
        for width in viewport.widths {
            var location = URLComponents()
            location.scheme = "bookrefine"
            location.host = "preview"
            location.path = "/" + member
            guard let url = location.url else { throw URLError(.badURL) }
            let measurement = await measurePage(url, width: width, height: viewport.height, resources: resources, blocker: blocker)
            checks.append(LayoutReport(member: member, width: width, measurement: measurement))
        }
    }
    return checks
}

struct PreviewRequest: Decodable {
    enum Mode: String, Decodable { case layout, raster }
    struct Viewport: Decodable {
        let widths: [Int]
        let height: Int
    }

    let version: Int
    let viewport: Viewport?
    let mode: Mode
    let types: [String: String]
    let members: [String]
}

let args = Array(CommandLine.arguments.dropFirst())
guard args.count == 3 else { exit(2) }
let directory = URL(fileURLWithPath: args[0], isDirectory: true).standardizedFileURL
do {
    let request = try JSONDecoder().decode(PreviewRequest.self, from: Data(contentsOf: URL(fileURLWithPath: args[1])))
    guard request.version == 1 else { throw URLError(.cannotParseResponse) }
    let types = request.types
    let encoder = JSONEncoder()
    encoder.outputFormatting = [.sortedKeys]
    let report: Data
    if request.mode == .layout {
        guard let viewport = request.viewport,
              (1...12).contains(request.members.count),
              (1...4).contains(viewport.widths.count),
              Set(viewport.widths).count == viewport.widths.count,
              viewport.widths.allSatisfy({ (1...4096).contains($0) }),
              (1...4096).contains(viewport.height) else { throw URLError(.cannotParseResponse) }
        report = try encoder.encode(
            await inspectLayout(root: directory, types: types, members: request.members, viewport: viewport)
        )
    } else {
        let result = types.keys.sorted().map { member in
            let target = directory.appendingPathComponent(member).standardizedFileURL
            guard target.path.hasPrefix(directory.path + "/"), let mime = types[member] else {
                return RasterReport(member: member, status: "invalid_image")
            }
            return inspectRaster(target, member: member, mime: mime, cover: request.members.contains(member))
        }
        report = try encoder.encode(result)
    }
    try report.write(to: URL(fileURLWithPath: args[2]), options: .atomic)
} catch {
    try? FileHandle.standardError.write(contentsOf: Data("Native EPUB check failed\n".utf8))
    exit(1)
}
