package probe

import std.fs.*

main(): Int64 {
    let p = "probe_target.txt"
    let f = File(p, Read)
    let v = let buf = Array<Byte>(16, { _ => 0 }); f.read(buf, 0, 16)
    println(v.toString())
    return 0
}

