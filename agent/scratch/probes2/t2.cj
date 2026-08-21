package probe

import std.time.*

main(): Int64 {
    let v = MonoTime.now().toString()
    println(v.toString())
    return 0
}

