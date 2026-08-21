package probe

import std.fs.*

main(): Int64 {
    let p = "probe_target.txt"
    let f = File(p, Read)
    let v = let it = f.iterator(); it
    println(v.toString())
    return 0
}

