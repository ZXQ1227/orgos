import SwiftUI
import WebKit
import AppKit
import CryptoKit

private enum LocalSessionTokenMinter {
    private static func base64URL(_ data: Data) -> String {
        data.base64EncodedString()
            .replacingOccurrences(of: "+", with: "-")
            .replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: "=", with: "")
    }

    /// Mints a short-lived HS256 bearer token using the local Keychain signing secret.
    /// The signing secret never enters the WebView; only the signed session token does.
    static func mintLocalOperatorToken(ttlSeconds: Int = 43_200) -> String? {
        let secret = SecretStore.shared.read("API_ACCESS_TOKEN_SECRET")
            ?? SecretStore.shared.read("APPROVAL_TOKEN_SECRET")
        guard let secret, secret.count >= 32 else { return nil }

        let now = Int(Date().timeIntervalSince1970)
        let header: [String: Any] = ["alg": "HS256", "typ": "JWT"]
        let claims: [String: Any] = [
            "iss": "orgos",
            "aud": "orgos-api",
            "sub": "user:local-founder",
            "actor_type": "human",
            "org_ids": ["*"],
            "agent_ids": ["*"],
            "permissions": ["*"],
            "iat": now,
            "nbf": now,
            "exp": now + ttlSeconds,
            "jti": "desktop-\(UUID().uuidString.lowercased())"
        ]

        guard
            let headerData = try? JSONSerialization.data(withJSONObject: header, options: [.sortedKeys]),
            let claimsData = try? JSONSerialization.data(withJSONObject: claims, options: [.sortedKeys])
        else { return nil }

        let signingInput = "\(base64URL(headerData)).\(base64URL(claimsData))"
        let key = SymmetricKey(data: Data(secret.utf8))
        let mac = HMAC<SHA256>.authenticationCode(for: Data(signingInput.utf8), using: key)
        return "\(signingInput).\(base64URL(Data(mac)))"
    }
}

struct WorkspaceWebView: NSViewRepresentable {
    let url: URL
    let reloadID: Int
    let onLoadState: (Bool, String?) -> Void

    func makeCoordinator() -> Coordinator {
        Coordinator(onLoadState: onLoadState)
    }

    func makeNSView(context: Context) -> WKWebView {
        let configuration = WKWebViewConfiguration()
        if let token = LocalSessionTokenMinter.mintLocalOperatorToken(),
           let encodedToken = try? JSONSerialization.data(withJSONObject: [token]),
           let tokenArrayLiteral = String(data: encodedToken, encoding: .utf8) {
            let source = """
            (function() {
              if (window.location.origin !== "http://127.0.0.1:3000") return;
              var existing = window.sessionStorage.getItem("orgos_access_token");
              if (!existing) {
                var t = (\(tokenArrayLiteral))[0];
                window.sessionStorage.setItem("orgos_access_token", t);
                window.dispatchEvent(new Event("orgos-auth-token-change"));
              }
            })();
            """
            let script = WKUserScript(
                source: source,
                injectionTime: .atDocumentStart,
                forMainFrameOnly: true
            )
            configuration.userContentController.addUserScript(script)
        }
        let webView = WKWebView(frame: .zero, configuration: configuration)
        webView.setValue(false, forKey: "drawsBackground")
        webView.navigationDelegate = context.coordinator
        webView.load(URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 20))
        return webView
    }

    func updateNSView(_ webView: WKWebView, context: Context) {
        context.coordinator.onLoadState = onLoadState
        if context.coordinator.lastReloadID != reloadID {
            context.coordinator.lastReloadID = reloadID
            webView.load(URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 20))
        }
    }

    final class Coordinator: NSObject, WKNavigationDelegate {
        var onLoadState: (Bool, String?) -> Void
        var lastReloadID = 0
        private let allowedHost = "127.0.0.1"
        private let allowedPort = 3000

        init(onLoadState: @escaping (Bool, String?) -> Void) {
            self.onLoadState = onLoadState
        }

        func webView(_ webView: WKWebView, didStartProvisionalNavigation navigation: WKNavigation!) {
            onLoadState(false, nil)
        }

        func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
            onLoadState(true, nil)
        }

        func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
            onLoadState(false, error.localizedDescription)
        }

        func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
            onLoadState(false, error.localizedDescription)
        }

        func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
            guard let target = navigationAction.request.url else {
                decisionHandler(.cancel)
                return
            }
            let isAllowedLocalOrigin = target.scheme == "http" && target.host == allowedHost && target.port == allowedPort
            if isAllowedLocalOrigin {
                decisionHandler(.allow)
                return
            }
            if navigationAction.navigationType == .linkActivated || navigationAction.targetFrame == nil {
                NSWorkspace.shared.open(target)
            }
            decisionHandler(.cancel)
        }
    }
}
