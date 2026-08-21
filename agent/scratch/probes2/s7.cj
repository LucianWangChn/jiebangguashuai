package probe

main(): Int64 {
    let s = "  Hello 中文 "
    let v = s.replace("H", "h")
    println(v.toString())
    return 0
}

