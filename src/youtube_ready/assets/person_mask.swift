// Local subject matting using macOS Vision. No media or model network requests.
// Combines the person mask (hair/skin detail) with the foreground-instance mask
// (macOS 14+), which also keeps things the person holds — a guitar, a pedal, a
// phone — that person segmentation alone cuts off.
import AppKit
import CoreImage
import CoreVideo
import Vision

if #available(macOS 12.0, *) {
    do {
        guard CommandLine.arguments.count == 3,
              let image = NSImage(contentsOfFile: CommandLine.arguments[1]),
              let source = image.cgImage(forProposedRect: nil, context: nil, hints: nil)
        else { throw NSError(domain: "PersonMask", code: 1) }
        let extent = CGRect(x: 0, y: 0, width: source.width, height: source.height)
        let handler = VNImageRequestHandler(cgImage: source, options: [:])

        func scaled(_ buffer: CVPixelBuffer) -> CIImage {
            let mask = CIImage(cvPixelBuffer: buffer)
            return mask.transformed(by: CGAffineTransform(
                scaleX: CGFloat(source.width) / mask.extent.width,
                y: CGFloat(source.height) / mask.extent.height))
        }

        var combined: CIImage? = nil
        let person = VNGeneratePersonSegmentationRequest()
        person.qualityLevel = .accurate
        person.outputPixelFormat = kCVPixelFormatType_OneComponent8
        if (try? handler.perform([person])) != nil, let buffer = person.results?.first?.pixelBuffer {
            combined = scaled(buffer)
        }
        if #available(macOS 14.0, *) {
            let foreground = VNGenerateForegroundInstanceMaskRequest()
            if (try? handler.perform([foreground])) != nil, let observation = foreground.results?.first,
               let buffer = try? observation.generateScaledMaskForImage(forInstances: observation.allInstances, from: handler) {
                let objects = scaled(buffer)
                if let existing = combined, let maximum = CIFilter(name: "CIMaximumCompositing") {
                    maximum.setValue(objects, forKey: kCIInputImageKey)
                    maximum.setValue(existing, forKey: kCIInputBackgroundImageKey)
                    combined = maximum.outputImage
                } else {
                    combined = objects
                }
            }
        }
        guard let mask = combined else { throw NSError(domain: "PersonMask", code: 2) }
        let context = CIContext()
        guard let result = context.createCGImage(mask.cropped(to: extent), from: extent,
                                                 format: .L8, colorSpace: CGColorSpaceCreateDeviceGray()),
              let data = NSBitmapImageRep(cgImage: result).representation(using: .png, properties: [:])
        else { throw NSError(domain: "PersonMask", code: 3) }
        try data.write(to: URL(fileURLWithPath: CommandLine.arguments[2]))
    } catch {
        fputs("Local subject segmentation failed: \(error)\n", stderr)
        exit(1)
    }
} else {
    fputs("Subject segmentation requires macOS 12 or later.\n", stderr)
    exit(1)
}
