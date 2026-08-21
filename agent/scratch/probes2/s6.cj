package probe

main(): Int64 {
    let s = "  Hello 中文 "
    let v = s.endsWith(" ")
    println(v.toString())
    return 0
}

