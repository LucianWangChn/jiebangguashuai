package probe

import std.fs.*

main(): Int64 {
    let p = "probe_target.txt"
    let f = File(p, Read)
    let v = String.fromUtf8(Array<Byte>([]))
    println(v.toString())
    return 0
}

