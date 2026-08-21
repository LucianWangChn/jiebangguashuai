package probe

import std.fs.*

main(): Int64 {
    let p = "probe_target.txt"
    let f = File(p, Read)
    let buf = Array<Byte>(16, { _ => 0 })
    let v = f.read(buf)
    println(v.toString())
    return 0
}

