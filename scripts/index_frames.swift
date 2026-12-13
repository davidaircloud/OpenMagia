import Foundation
import Vision
import AppKit
var results: [[String:Any]] = []
for file in CommandLine.arguments.dropFirst() {
    let url = URL(fileURLWithPath: file)
    let classify = VNClassifyImageRequest()
    let text = VNRecognizeTextRequest()
    text.recognitionLevel = .accurate
    let handler = VNImageRequestHandler(url: url)
    try handler.perform([classify,text])
    let labels = (classify.results ?? []).filter { $0.confidence >= 0.15 }.prefix(12).map { $0.identifier.replacingOccurrences(of: "_", with: " ") }
    let recognized = (text.results ?? []).compactMap { $0.topCandidates(1).first?.string }
    results.append(["file":url.lastPathComponent,"text":(labels+recognized).joined(separator:" "),"labels":labels,"ocr":recognized])
}
let data = try JSONSerialization.data(withJSONObject: results)
FileHandle.standardOutput.write(data)
