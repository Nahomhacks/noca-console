// Draws NOCA's app icon (a glowing holographic core) to a 1024px PNG.
import Cocoa

let size: CGFloat = 1024
let out = CommandLine.arguments[1]
let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: Int(size), pixelsHigh: Int(size), bitsPerSample: 8,
                           samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
let ctx = NSGraphicsContext.current!.cgContext
let c = CGPoint(x: size / 2, y: size / 2)
let cyan = CGColor(red: 0.31, green: 0.85, blue: 1, alpha: 1)

// Rounded-square base
let base = CGPath(roundedRect: CGRect(x: 100, y: 100, width: 824, height: 824), cornerWidth: 185, cornerHeight: 185, transform: nil)
ctx.addPath(base); ctx.clip()
let bg = CGGradient(colorsSpace: CGColorSpaceCreateDeviceRGB(), colors: [CGColor(red: 0.03, green: 0.10, blue: 0.16, alpha: 1), CGColor(red: 0.005, green: 0.015, blue: 0.03, alpha: 1)] as CFArray, locations: [0, 1])!
ctx.drawRadialGradient(bg, startCenter: c, startRadius: 0, endCenter: c, endRadius: 560, options: [])

// Core glow
let glow = CGGradient(colorsSpace: CGColorSpaceCreateDeviceRGB(), colors: [CGColor(red: 0.85, green: 0.97, blue: 1, alpha: 1), CGColor(red: 0.31, green: 0.85, blue: 1, alpha: 0.75), CGColor(red: 0.31, green: 0.85, blue: 1, alpha: 0)] as CFArray, locations: [0, 0.35, 1])!
ctx.drawRadialGradient(glow, startCenter: c, startRadius: 0, endCenter: c, endRadius: 190, options: [])

// Segmented rings
ctx.setLineCap(.butt)
let rings: [(CGFloat, CGFloat, Int, CGFloat)] = [(250, 16, 7, 0.3), (310, 22, 5, 1.1), (370, 10, 11, 0.6)]
for (r, w, segs, offset) in rings {
    ctx.setLineWidth(w)
    ctx.setStrokeColor(cyan.copy(alpha: 0.9)!)
    ctx.setShadow(offset: .zero, blur: 28, color: cyan)
    let step = 2 * CGFloat.pi / CGFloat(segs)
    for i in 0..<segs {
        let a0 = offset + CGFloat(i) * step
        ctx.addArc(center: c, radius: r, startAngle: a0, endAngle: a0 + step * 0.68, clockwise: false)
        ctx.strokePath()
    }
}
// Fine tick ring
ctx.setLineWidth(3); ctx.setShadow(offset: .zero, blur: 0, color: nil)
ctx.setStrokeColor(cyan.copy(alpha: 0.45)!)
for i in 0..<120 {
    let a = CGFloat(i) * .pi / 60, r1: CGFloat = i % 10 == 0 ? 392 : 400
    ctx.move(to: CGPoint(x: c.x + cos(a) * r1, y: c.y + sin(a) * r1))
    ctx.addLine(to: CGPoint(x: c.x + cos(a) * 412, y: c.y + sin(a) * 412))
}
ctx.strokePath()

NSGraphicsContext.current = nil
try! rep.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: out))
