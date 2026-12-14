import Foundation
import DeviceCheck

// Usage: signin <google_id_token>
// Mints a DeviceCheck token and immediately POSTs /auth/google with it.
let idToken = CommandLine.arguments[1]
let sem = DispatchSemaphore(value: 0)

func post(_ dev: String) {
    var req = URLRequest(url: URL(string: "https://api.milq.ai/auth/google")!)
    req.httpMethod = "POST"
    req.setValue("phone_code", forHTTPHeaderField: "x-client-type")
    req.setValue("application/json", forHTTPHeaderField: "content-type")
    req.setValue("2.4.0", forHTTPHeaderField: "x-app-version")
    req.setValue(UUID().uuidString, forHTTPHeaderField: "x-device-id")
    req.httpBody = try! JSONSerialization.data(withJSONObject: [
        "device_check_token": dev,
        "identity_token": idToken,
    ])
    URLSession.shared.dataTask(with: req) { d, r, e in
        let code = (r as? HTTPURLResponse)?.statusCode ?? -1
        let text = d.flatMap { String(data: $0, encoding: .utf8) } ?? ""
        print("STATUS=\(code)")
        print("BODY=\(text.prefix(600))")
        sem.signal()
    }.resume()
    _ = sem.wait(timeout: .now() + 40)
}

if !DCDevice.current.isSupported {
    print("UNSUPPORTED")
    exit(2)
}
DCDevice.current.generateToken { data, err in
    guard let data else {
        print("MINT_ERR=\(String(describing: err))")
        sem.signal()
        return
    }
    print("MINTED=\(data.count)B")
    post(data.base64EncodedString())
}
_ = sem.wait(timeout: .now() + 30)
