package probe

import std.time.*

main(): Int64 {
    let v = (MonoTime.now() - MonoTime.epoch).toMilliseconds()
    println(v.toString())
    return 0
}

