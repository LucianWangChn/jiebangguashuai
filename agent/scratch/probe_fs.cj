// probe_fs.cj —— temporary probe: verify std.fs read API (scratch, deleted after use)
package probe

import std.fs.*

main(): Int64 {
    let f = File("probe_target.txt", Read)
    let bytes = f.readToEnd()
    let text = String.fromUtf8(bytes)
    println("CONTENT_BEGIN|" + text + "|CONTENT_END")
    return 0
}
