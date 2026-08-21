package probe

main(): Int64 {
    let s = "  Hello 中文 "
    let v = s.substring(3, 8)
    println(v.toString())
    return 0
}

