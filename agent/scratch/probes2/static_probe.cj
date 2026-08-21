package probe

import std.sync.*

public class S {
    public static let m: Mutex = Mutex()
    public static var c: Int64 = 0
    public static func next(prefix: String): String {
        S.m.lock()
        try {
            S.c += 1
            return prefix + "-" + S.c.toString()
        } finally {
            S.m.unlock()
        }
    }
}

main(): Int64 {
    println(S.next("mode"))
    println(S.next("light"))
    println(S.next("light"))
    return 0
}
