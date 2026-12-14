import Foundation
import DeviceCheck

let sem = DispatchSemaphore(value: 0)
DCDevice.current.generateToken { data, err in
    if let d = data {
        print("SUPPORTED=\(DCDevice.current.isSupported)")
        print("TOKEN_BEGIN")
        print(d.base64EncodedString())
        print("TOKEN_END")
    } else {
        print("SUPPORTED=\(DCDevice.current.isSupported)")
        print("ERR=\(String(describing: err))")
    }
    sem.signal()
}
_ = sem.wait(timeout: .now() + 30)
