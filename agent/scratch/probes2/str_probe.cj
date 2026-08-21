package probe

main(): Int64 {
    let s = "  Hello 中文 "
    println("startsWith=" + s.startsWith("  He").toString())
    println("contains=" + s.contains("中").toString())
    println("trim=[" + s.trim() + "]")
    println("lower=[" + s.toLower() + "]")
    println("upper=[" + s.toUpper() + "]")
    return 0
}
