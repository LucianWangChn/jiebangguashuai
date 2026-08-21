package probe

import std.fs.*
import std.collection.*

main(): Int64 {
    let p = "probe_target.txt"
    let f = File(p, Read)
    let buf = Array<Byte>(4096, { _ => 0 })
    let parts = ArrayList<Byte>()
    var total: Int64 = 0
    while (true) {
        let n = f.read(buf)
        if (n <= 0) { break }
        for (i in 0..n) { parts.add(buf[i]) }
        total += n
        if (n < 4096) { break }
    }
    f.close()
    let text = String.fromUtf8(parts.toArray())
    println("BYTES=" + total.toString() + " TEXT=[" + text + "]")
    return 0
}
