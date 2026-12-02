import AppKit
import Foundation
import UniformTypeIdentifiers
import Vision
import WebKit

let policy = "default-src 'none'; img-src bookrefine: data:; style-src bookrefine: 'unsafe-inline'; font-src bookrefine:; media-src bookrefine:; connect-src 'none'; form-action 'none'; base-uri 'none'"

final class LocalResources: NSObject, WKURLSchemeHandler {
    let root: URL

    init(root: URL) {
        self.root = root
    }

    func webView(_ webView: WKWebView, start task: WKURLSchemeTask) {
        guard let url = task.request.url, url.host == "preview" else {
            task.didFailWithError(URLError(.unsupportedURL))
            return
        }
        let file = root.appendingPathComponent(String(url.path.dropFirst())).standardizedFileURL
        guard file.path.hasPrefix(root.path + "/"), let data = try? Data(contentsOf: file) else {
            task.didFailWithError(URLError(.fileDoesNotExist))
            return
        }
        let fileType = file.pathExtension.lowercased()
        let mime = ["html": "application/xhtml+xml", "xhtml": "application/xhtml+xml", "css": "text/css"][fileType]
            ?? UTType(filenameExtension: fileType)?.preferredMIMEType ?? "application/octet-stream"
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
        decisionHandler(url?.scheme == "bookrefine" && url?.host == "preview" ? .allow : .cancel)
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        webView.evaluateJavaScript("""
        (() => {
          const root = document.documentElement;
          const body = document.body;
          const images = Array.from(document.querySelectorAll('img, image')).map(image => ({
            loaded: image.localName === 'image' ? image.getBBox().width > 0 : image.complete && image.naturalWidth > 0,
            width: Math.ceil(image.getBoundingClientRect().width),
            height: Math.ceil(image.getBoundingClientRect().height)
          }));
          return {
            viewport_width: root.clientWidth,
            content_width: Math.max(root.scrollWidth, body.scrollWidth),
            viewport_height: window.innerHeight,
            content_height: Math.max(root.scrollHeight, body.scrollHeight),
            viewport_escapes: Array.from(body.querySelectorAll('img, svg, table')).some(element => {
              const box = element.getBoundingClientRect();
              return box.left < -1 || box.right > root.clientWidth + 1;
            }),
            images: images
          }
        })()
        """, in: nil, in: .defaultClient) { [weak self] outcome in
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

func inspectLayout(root: URL, members: [String]) throws -> [[String: Any]] {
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
    let resources = LocalResources(root: root)
    var checks: [[String: Any]] = []
    for member in members {
        for width in [390, 900] {
            let reader = LayoutView(width: width, height: 780, resources: resources, blocker: blocker)
            var location = URLComponents()
            location.scheme = "bookrefine"
            location.host = "preview"
            location.path = "/" + member
            guard let url = location.url else { throw URLError(.badURL) }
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

func inspectQR(root: URL) throws -> [[String: Any]] {
    var findings: [[String: Any]] = []
    for file in try FileManager.default.contentsOfDirectory(at: root, includingPropertiesForKeys: nil) {
        let request = VNDetectBarcodesRequest()
        request.symbologies = [.qr]
        try VNImageRequestHandler(url: file).perform([request])
        let matches = request.results ?? []
        guard !matches.isEmpty else { continue }
        let hosts = matches.compactMap { item in
            item.payloadStringValue.flatMap { URLComponents(string: $0)?.host }
        }
        findings.append(["image": file.lastPathComponent, "qr_count": matches.count, "hosts": Array(Set(hosts)).sorted()])
    }
    return findings
}

let args = Array(CommandLine.arguments.dropFirst())
guard args.count >= 2 else { exit(2) }
let directory = URL(fileURLWithPath: args[1], isDirectory: true).standardizedFileURL
do {
    let result = args[0] == "qr" ? try inspectQR(root: directory) : try inspectLayout(root: directory, members: Array(args.dropFirst(2)))
    FileHandle.standardOutput.write(try JSONSerialization.data(withJSONObject: result, options: [.sortedKeys]))
} catch {
    FileHandle.standardError.write(Data("Native EPUB check failed\n".utf8))
    exit(1)
}
