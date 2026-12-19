// macOS Vision OCR worker for agentob.pro_ob (backend "vision").
// stdin : repeated [u8 level: 0 accurate, 1 fast][u32 LE length][PNG bytes]
// stdout: repeated [u32 LE length][UTF-8 JSON: [{"t": text, "c": conf, "x","y","w","h" in pixels, top-left origin}]]
import Foundation
import ImageIO
import Vision

func readExact(_ n: Int) -> Data? {
    var d = Data()
    while d.count < n {
        let c = FileHandle.standardInput.readData(ofLength: n - d.count)
        if c.isEmpty { return nil }
        d.append(c)
    }
    return d
}

while let level = readExact(1), let head = readExact(4) {
    let n = head.withUnsafeBytes { Int(UInt32(littleEndian: $0.loadUnaligned(as: UInt32.self))) }
    guard let png = readExact(n) else { break }
    autoreleasepool {
        var rows: [[String: Any]] = []
        if let src = CGImageSourceCreateWithData(png as CFData, nil),
           let im = CGImageSourceCreateImageAtIndex(src, 0, nil) {
            let req = VNRecognizeTextRequest()
            req.recognitionLevel = level[level.startIndex] == 1 ? .fast : .accurate
            req.usesLanguageCorrection = false
            req.recognitionLanguages = ["en-US"]
            do {
                try VNImageRequestHandler(cgImage: im, options: [:]).perform([req])
            } catch {
                FileHandle.standardError.write("vision error: \(error)\n".data(using: .utf8)!)
                exit(2)  // never report a failure as "no text"
            }
            let W = Double(im.width), H = Double(im.height)
            for o in req.results ?? [] {
                guard let c = o.topCandidates(1).first else { continue }
                let b = o.boundingBox
                rows.append(["t": c.string, "c": Double(c.confidence), "x": b.minX * W,
                             "y": (1 - b.maxY) * H, "w": b.width * W, "h": b.height * H])
            }
        } else {
            FileHandle.standardError.write("vision: cannot decode image\n".data(using: .utf8)!)
            exit(3)
        }
        let out = try! JSONSerialization.data(withJSONObject: rows)
        var len = UInt32(out.count).littleEndian
        FileHandle.standardOutput.write(Data(bytes: &len, count: 4))
        FileHandle.standardOutput.write(out)
    }
}
