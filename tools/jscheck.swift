// Syntax-check JavaScript files with the JavaScriptCore engine that ships with macOS.
//   swiftc -o build/jscheck tools/jscheck.swift && build/jscheck noca-console/web/app.js
import Foundation
import JavaScriptCore

var failed = false
for path in CommandLine.arguments.dropFirst() {
    guard let source = try? String(contentsOfFile: path, encoding: .utf8) else {
        print("\(path): can't read"); failed = true; continue
    }
    let ctx = JSContext()!
    ctx.setObject(source, forKeyedSubscript: "src" as NSString)
    let result = ctx.evaluateScript("(function () { try { new Function(src); return 'ok'; } catch (e) { return String(e); } })()")!.toString()!
    print("\(path): \(result)")
    if result != "ok" { failed = true }
}
exit(failed ? 1 : 0)
