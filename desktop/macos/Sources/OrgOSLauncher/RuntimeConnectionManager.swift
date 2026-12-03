import Foundation
import Combine

@MainActor
final class RuntimeConnectionManager: ObservableObject {
    enum State: Equatable {
        case checking
        case connected
        case unavailable(String)

        var label: String {
            switch self {
            case .checking: return "检测中"
            case .connected: return "已连接"
            case .unavailable: return "不可用"
            }
        }
    }

    @Published private(set) var apiState: State = .checking
    @Published private(set) var workspaceState: State = .checking

    private let session: URLSession
    private(set) var apiURL = URL(string: "http://127.0.0.1:8000/health/ready")!
    private(set) var workspaceURL = URL(string: "http://127.0.0.1:3000")!

    init() {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.timeoutIntervalForRequest = 4
        configuration.timeoutIntervalForResource = 6
        configuration.waitsForConnectivity = false
        session = URLSession(configuration: configuration)
    }

    func check() async {
        apiState = .checking
        workspaceState = .checking
        async let api = probe(apiURL)
        async let workspace = probe(workspaceURL)
        let (apiResult, workspaceResult) = await (api, workspace)
        apiState = apiResult ? .connected : .unavailable("API 未就绪，请检查本地服务日志。")
        workspaceState = workspaceResult ? .connected : .unavailable("Workspace 未就绪，请检查 Web 服务。")
    }

    func workspaceIsReady() async -> Bool {
        await probe(workspaceURL)
    }

    private func probe(_ url: URL) async -> Bool {
        var request = URLRequest(url: url)
        request.httpMethod = "GET"
        request.cachePolicy = .reloadIgnoringLocalCacheData
        do {
            let (_, response) = try await session.data(for: request)
            guard let http = response as? HTTPURLResponse else { return false }
            return (200..<400).contains(http.statusCode)
        } catch {
            return false
        }
    }
}
