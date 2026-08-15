import Foundation

actor AutopilotAPI {
    static let shared = AutopilotAPI()

    private let encoder: JSONEncoder = {
        let encoder = JSONEncoder()
        encoder.keyEncodingStrategy = .convertToSnakeCase
        return encoder
    }()

    private let decoder: JSONDecoder = {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        decoder.dateDecodingStrategy = .custom { decoder in
            let value = try decoder.singleValueContainer().decode(String.self)
            let fractional = ISO8601DateFormatter()
            fractional.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
            if let date = fractional.date(from: value) { return date }
            let standard = ISO8601DateFormatter()
            standard.formatOptions = [.withInternetDateTime]
            if let date = standard.date(from: value) { return date }
            throw DecodingError.dataCorruptedError(
                in: try decoder.singleValueContainer(),
                debugDescription: "Invalid ISO 8601 date: \(value)"
            )
        }
        return decoder
    }()

    func exchangePairingCode(_ code: String, deviceName: String) async throws -> PairingExchangeResponse {
        let body = ["code": code, "device_name": deviceName]
        return try await request(
            "devices/exchange",
            method: "POST",
            body: try encoder.encode(body),
            authenticated: false
        )
    }

    func capture(_ text: String, source: String = "voice") async throws -> CaptureResponse {
        let body = [
            "workspace_id": CompanionConfiguration.workspaceId,
            "text": text,
            "source_kind": source,
        ]
        return try await request("capture", method: "POST", body: try encoder.encode(body))
    }

    func today() async throws -> TodayResponse {
        try await request("today/\(CompanionConfiguration.workspaceId)")
    }

    func updateBlock(_ blockId: String, operation: String) async throws -> ScheduleBlock {
        try await request(
            "blocks/\(blockId)/\(operation)",
            method: "POST",
            body: try encoder.encode([String: String]())
        )
    }

    private func request<Response: Decodable>(
        _ path: String,
        method: String = "GET",
        body: Data? = nil,
        authenticated: Bool = true
    ) async throws -> Response {
        let root = CompanionConfiguration.serverRoot
        guard let url = URL(string: "\(root)/api/autopilot/v1/\(path)") else { throw APIError.invalidURL }
        var request = URLRequest(url: url)
        request.httpMethod = method
        request.timeoutInterval = 30
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        if authenticated {
            guard let token = CompanionKeychain.readToken() else { throw APIError.notPaired }
            request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        }
        request.httpBody = body
        let (data, response) = try await URLSession.shared.data(for: request)
        guard let http = response as? HTTPURLResponse else { throw APIError.invalidResponse }
        guard (200..<300).contains(http.statusCode) else {
            throw APIError.server(http.statusCode, String(data: data, encoding: .utf8) ?? "")
        }
        return try decoder.decode(Response.self, from: data)
    }

    enum APIError: Error {
        case invalidURL
        case invalidResponse
        case notPaired
        case server(Int, String)
    }
}
