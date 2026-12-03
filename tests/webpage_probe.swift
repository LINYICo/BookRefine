import Foundation
import WebKit

if #available(macOS 26.0, *) {
    let page = WebPage()
    let html = "<html><body><div style='width:700px'>Probe</div></body></html>"
    do {
        for try await _ in page.load(html: html, baseURL: URL(fileURLWithPath: "/")) {}
        let value = try await page.callJavaScript("return JSON.stringify({width:document.documentElement.clientWidth, height:window.innerHeight, scroll:document.documentElement.scrollWidth})")
        print("WebPage without WebView: \(String(describing: value))")
    } catch {
        print("WebPage probe failed: \(error)")
        exit(1)
    }
} else {
    print("WebPage unavailable on this macOS")
    exit(2)
}
