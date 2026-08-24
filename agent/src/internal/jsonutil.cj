// jsonutil.cj —— 轻量 JSON 工具层（agent.internal 包，仅用仓颉标准库）
//
// 说明：
//   - 仓颉 1.0.0 标准库不提供 std.json / std.serialize，因此这里用 std.core 的
//     Rune / StringBuilder / ArrayList 等手写一个足够严格的 JSON DOM、解析器与序列化器。
//   - 本文件是契约模块的内部实现（AGENTS.md：内部实现放 internal/），对外仅暴露
//     JsonValue / JsonUtil / ContractError，供 agent.contract 包的反序列化使用。
//   - 序列化输出为紧凑 JSON（无多余空白），对象字段保持插入顺序。

package agent.internal

import std.collection.*
import std.convert.*

/// 契约校验 / JSON 解析错误。fromJson 解析失败或字段违反 Device Contract 约束时抛出。
public class ContractError <: Exception {
    public init(msg: String) {
        super(msg)
    }
}

/// JSON 值 DOM。对象用「有序键值对数组」表示，保证序列化字段顺序与契约一致。
public enum JsonValue {
    | JNull
    | JBool(Bool)
    | JInt(Int64)
    | JDouble(Float64)
    | JString(String)
    | JArray(Array<JsonValue>)
    | JObject(Array<(String, JsonValue)>)
}

/// 递归下降 JSON 解析器（严格模式）。
/// 支持：嵌套对象/数组、字符串转义（\" \\ \/ \b \f \n \r \t \uXXXX 及代理对）、
/// 整数 / 浮点 / 指数、true / false / null。
/// 拒绝：尾随内容、未转义控制字符、孤立代理对、非法数字等。
public class JsonParser {
    private let runes: Array<Rune>
    private var pos: Int64

    public init(json: String) {
        runes = json.toRuneArray()
        pos = 0
    }

    /// 解析完整 JSON 文档；解析结束后必须已消费全部输入。
    public func parse(): JsonValue {
        skipWs()
        let v = parseValue()
        skipWs()
        if (pos != runes.size) {
            throw ContractError("JsonParser: unexpected trailing content at position ${pos}")
        }
        return v
    }

    private func peek(): Rune {
        if (pos >= runes.size) {
            throw ContractError("JsonParser: unexpected end of input")
        }
        return runes[pos]
    }

    private func skipWs() {
        while (pos < runes.size) {
            let r = runes[pos]
            if (r == Rune(0x20) || r == Rune(0x09) || r == Rune(0x0A) || r == Rune(0x0D)) {
                pos += 1
            } else {
                break
            }
        }
    }

    private func isDigit(r: Rune): Bool {
        return r >= Rune(0x30) && r <= Rune(0x39)
    }

    private func parseValue(): JsonValue {
        let r = peek()
        if (r == Rune(0x7B)) { return parseObject() }          // '{'
        if (r == Rune(0x5B)) { return parseArray() }           // '['
        if (r == Rune(0x22)) { return JString(parseString()) } // '"'
        if (r == Rune(0x74)) { return parseWord("true", JBool(true)) }
        if (r == Rune(0x66)) { return parseWord("false", JBool(false)) }
        if (r == Rune(0x6E)) { return parseWord("null", JNull) }
        if (r == Rune(0x2D) || isDigit(r)) { return parseNumber() }
        throw ContractError("JsonParser: unexpected character '${r}' at position ${pos}")
    }

    private func parseWord(word: String, value: JsonValue): JsonValue {
        let w = word.toRuneArray()
        for (i in 0..w.size) {
            if (pos + i >= runes.size || runes[pos + i] != w[i]) {
                throw ContractError("JsonParser: expected '${word}' at position ${pos}")
            }
        }
        pos += w.size
        return value
    }

    private func parseObject(): JsonValue {
        expect(Rune(0x7B))
        skipWs()
        let fields = ArrayList<(String, JsonValue)>()
        if (peek() == Rune(0x7D)) {
            pos += 1
            return JObject(fields.toArray())
        }
        while (true) {
            skipWs()
            let key = parseString()
            skipWs()
            expect(Rune(0x3A))
            skipWs()
            let v = parseValue()
            fields.add((key, v))
            skipWs()
            let r = peek()
            if (r == Rune(0x2C)) { // ','
                pos += 1
                continue
            }
            if (r == Rune(0x7D)) { // '}'
                pos += 1
                break
            }
            throw ContractError("JsonParser: expected ',' or '}' in object at position ${pos}")
        }
        return JObject(fields.toArray())
    }

    private func parseArray(): JsonValue {
        expect(Rune(0x5B))
        skipWs()
        let items = ArrayList<JsonValue>()
        if (peek() == Rune(0x5D)) {
            pos += 1
            return JArray(items.toArray())
        }
        while (true) {
            skipWs()
            let v = parseValue()
            items.add(v)
            skipWs()
            let r = peek()
            if (r == Rune(0x2C)) { // ','
                pos += 1
                continue
            }
            if (r == Rune(0x5D)) { // ']'
                pos += 1
                break
            }
            throw ContractError("JsonParser: expected ',' or ']' in array at position ${pos}")
        }
        return JArray(items.toArray())
    }

    private func expect(r: Rune) {
        let cur = peek()
        if (cur != r) {
            throw ContractError("JsonParser: expected '${r}' at position ${pos}, found '${cur}'")
        }
        pos += 1
    }

    private func parseString(): String {
        expect(Rune(0x22))
        let sb = StringBuilder()
        while (true) {
            if (pos >= runes.size) {
                throw ContractError("JsonParser: unterminated string")
            }
            let r = runes[pos]
            if (r == Rune(0x22)) { // closing quote
                pos += 1
                break
            }
            if (r == Rune(0x5C)) { // backslash escape
                pos += 1
                if (pos >= runes.size) {
                    throw ContractError("JsonParser: unterminated escape")
                }
                let e = runes[pos]
                pos += 1
                if (e == Rune(0x22)) { sb.append(Rune(0x22)) }
                else if (e == Rune(0x5C)) { sb.append(Rune(0x5C)) }
                else if (e == Rune(0x2F)) { sb.append(Rune(0x2F)) }
                else if (e == Rune(0x62)) { sb.append(Rune(0x08)) } // \b
                else if (e == Rune(0x66)) { sb.append(Rune(0x0C)) } // \f
                else if (e == Rune(0x6E)) { sb.append(Rune(0x0A)) } // \n
                else if (e == Rune(0x72)) { sb.append(Rune(0x0D)) } // \r
                else if (e == Rune(0x74)) { sb.append(Rune(0x09)) } // \t
                else if (e == Rune(0x75)) { sb.append(parseUnicodeEscape()) }
                else { throw ContractError("JsonParser: invalid escape sequence") }
            } else {
                if (UInt32(r) < UInt32(0x20)) {
                    throw ContractError("JsonParser: unescaped control character in string")
                }
                sb.append(r)
                pos += 1
            }
        }
        return sb.toString()
    }

    /// 解析 \uXXXX，必要时合并代理对（\uD800-\uDBFF + \uDC00-\uDFFF）。
    private func parseUnicodeEscape(): Rune {
        let hi = parseHex4()
        if (hi >= 0xD800 && hi <= 0xDBFF) {
            if (pos + 1 < runes.size && runes[pos] == Rune(0x5C) && runes[pos + 1] == Rune(0x75)) {
                pos += 2
                let lo = parseHex4()
                if (lo < 0xDC00 || lo > 0xDFFF) {
                    throw ContractError("JsonParser: invalid low surrogate in \\u escape")
                }
                let cp = 0x10000 + (hi - 0xD800) * 0x400 + (lo - 0xDC00)
                return Rune(cp)
            }
            throw ContractError("JsonParser: missing low surrogate after high surrogate")
        }
        if (hi >= 0xDC00 && hi <= 0xDFFF) {
            throw ContractError("JsonParser: lone low surrogate in \\u escape")
        }
        return Rune(hi)
    }

    private func parseHex4(): Int64 {
        var v: Int64 = 0
        for (_ in 0..4) {
            if (pos >= runes.size) {
                throw ContractError("JsonParser: unterminated \\u escape")
            }
            let d = hexDigit(runes[pos])
            if (d < 0) {
                throw ContractError("JsonParser: invalid hex digit in \\u escape")
            }
            v = v * 16 + d
            pos += 1
        }
        return v
    }

    private func hexDigit(r: Rune): Int64 {
        if (r >= Rune(0x30) && r <= Rune(0x39)) { return Int64(UInt32(r) - UInt32(0x30)) }
        if (r >= Rune(0x61) && r <= Rune(0x66)) { return Int64(UInt32(r) - UInt32(0x61)) + 10 }
        if (r >= Rune(0x41) && r <= Rune(0x46)) { return Int64(UInt32(r) - UInt32(0x41)) + 10 }
        return -1
    }

    /// 按 JSON 语法解析数字：-?(0|[1-9][0-9]*)(\.[0-9]+)?([eE][+-]?[0-9]+)?
    /// 整数存 JInt；带小数/指数存 JDouble。
    private func parseNumber(): JsonValue {
        let sb = StringBuilder()
        if (peek() == Rune(0x2D)) { // '-'
            sb.append(Rune(0x2D))
            pos += 1
        }
        if (pos >= runes.size || !isDigit(runes[pos])) {
            throw ContractError("JsonParser: invalid number at position ${pos}")
        }
        if (runes[pos] == Rune(0x30)) {
            sb.append(Rune(0x30))
            pos += 1
        } else {
            while (pos < runes.size && isDigit(runes[pos])) {
                sb.append(runes[pos])
                pos += 1
            }
        }
        var isFloat = false
        if (pos < runes.size && runes[pos] == Rune(0x2E)) { // '.'
            isFloat = true
            sb.append(Rune(0x2E))
            pos += 1
            if (pos >= runes.size || !isDigit(runes[pos])) {
                throw ContractError("JsonParser: invalid fraction in number")
            }
            while (pos < runes.size && isDigit(runes[pos])) {
                sb.append(runes[pos])
                pos += 1
            }
        }
        if (pos < runes.size && (runes[pos] == Rune(0x65) || runes[pos] == Rune(0x45))) { // e / E
            isFloat = true
            sb.append(runes[pos])
            pos += 1
            if (pos < runes.size && (runes[pos] == Rune(0x2B) || runes[pos] == Rune(0x2D))) {
                sb.append(runes[pos])
                pos += 1
            }
            if (pos >= runes.size || !isDigit(runes[pos])) {
                throw ContractError("JsonParser: invalid exponent in number")
            }
            while (pos < runes.size && isDigit(runes[pos])) {
                sb.append(runes[pos])
                pos += 1
            }
        }
        let token = sb.toString()
        if (isFloat) {
            return JDouble(Float64.parse(token))
        }
        try {
            return JInt(Int64.parse(token))
        } catch (e: Exception) {
            throw ContractError("JsonParser: integer out of range: '${token}'")
        }
    }
}

/// JSON 解析 / 序列化 / 反序列化辅助入口。
public class JsonUtil {
    /// 解析 JSON 字符串为 JsonValue；语法错误抛 ContractError。
    public static func parse(json: String): JsonValue {
        return JsonParser(json).parse()
    }

    /// 序列化 JsonValue 为紧凑 JSON 字符串。
    public static func stringify(v: JsonValue): String {
        let sb = StringBuilder()
        writeValue(v, sb)
        return sb.toString()
    }

    // ---- 反序列化辅助（供 agent.contract 的 fromValue 使用）----

    /// 要求 v 是 JSON 对象，返回其有序字段。
    public static func expectObject(v: JsonValue, ctx: String): Array<(String, JsonValue)> {
        match (v) {
            case JObject(fields) => return fields
            case _ => throw ContractError("${ctx}: expected JSON object")
        }
    }

    public static func objectGet(fields: Array<(String, JsonValue)>, key: String): Option<JsonValue> {
        for ((k, v) in fields) {
            if (k == key) {
                return Some(v)
            }
        }
        return None
    }

    /// 取必填字段，缺失抛 ContractError。
    public static func require(fields: Array<(String, JsonValue)>, key: String, ctx: String): JsonValue {
        match (objectGet(fields, key)) {
            case Some(v) => return v
            case None => throw ContractError("${ctx}: missing required field '${key}'")
        }
    }

    /// 取可选字段。
    public static func optional(fields: Array<(String, JsonValue)>, key: String): Option<JsonValue> {
        return objectGet(fields, key)
    }

    /// additionalProperties=false 语义：出现未声明字段直接拒绝。
    public static func rejectUnknown(fields: Array<(String, JsonValue)>, allowed: Array<String>, ctx: String) {
        for ((k, _) in fields) {
            var known = false
            for (a in allowed) {
                if (a == k) {
                    known = true
                    break
                }
            }
            if (!known) {
                throw ContractError("${ctx}: unknown field '${k}' (additionalProperties=false)")
            }
        }
    }

    public static func expectBool(v: JsonValue, key: String): Bool {
        match (v) {
            case JBool(b) => return b
            case _ => throw ContractError("field '${key}': expected boolean")
        }
    }

    public static func expectInt(v: JsonValue, key: String): Int64 {
        match (v) {
            case JInt(i) => return i
            case _ => throw ContractError("field '${key}': expected integer")
        }
    }

    /// JSON Schema 的 number 同时接受整数与浮点数。
    public static func expectNumber(v: JsonValue, key: String): Float64 {
        match (v) {
            case JInt(i) => return Float64(i)
            case JDouble(d) => return d
            case _ => throw ContractError("field '${key}': expected number")
        }
    }

    public static func expectString(v: JsonValue, key: String): String {
        match (v) {
            case JString(s) => return s
            case _ => throw ContractError("field '${key}': expected string")
        }
    }

    /// 字符串字段必须是给定常量（如 schema_version = "0.1-rc1"、type = "state"）。
    public static func expectConstString(
        fields: Array<(String, JsonValue)>, key: String, expected: String, ctx: String
    ): String {
        let s = expectString(require(fields, key, ctx), key)
        if (s != expected) {
            throw ContractError("${ctx}: field '${key}' must be '${expected}', got '${s}'")
        }
        return s
    }

    /// 整数字段必须 >= 0（schema: seq / uptime_ms / last_state_age_ms 的 minimum=0）。
    public static func expectNonNegInt(fields: Array<(String, JsonValue)>, key: String, ctx: String): Int64 {
        let i = expectInt(require(fields, key, ctx), key)
        if (i < 0) {
            throw ContractError("${ctx}: field '${key}' must be >= 0, got ${i}")
        }
        return i
    }

    // ---- 序列化内部 ----

    private static func writeValue(v: JsonValue, sb: StringBuilder): Unit {
        match (v) {
            case JNull => sb.append("null")
            case JBool(b) =>
                if (b) { sb.append("true") } else { sb.append("false") }
            case JInt(i) => sb.append(i.toString())
            case JDouble(d) => sb.append(d.toString())
            case JString(s) => writeString(s, sb)
            case JArray(items) =>
                sb.append(Rune(0x5B))
                for (i in 0..items.size) {
                    if (i > 0) { sb.append(Rune(0x2C)) }
                    writeValue(items[i], sb)
                }
                sb.append(Rune(0x5D))
            case JObject(fields) =>
                sb.append(Rune(0x7B))
                for (i in 0..fields.size) {
                    if (i > 0) { sb.append(Rune(0x2C)) }
                    let (k, v) = fields[i]
                    writeString(k, sb)
                    sb.append(Rune(0x3A))
                    writeValue(v, sb)
                }
                sb.append(Rune(0x7D))
        }
    }

    private static func writeString(s: String, sb: StringBuilder): Unit {
        sb.append(Rune(0x22))
        for (r in s.toRuneArray()) {
            let u = UInt32(r)
            if (r == Rune(0x22)) { sb.append(Rune(0x5C)); sb.append(Rune(0x22)) }      // \"
            else if (r == Rune(0x5C)) { sb.append(Rune(0x5C)); sb.append(Rune(0x5C)) } // \\
            else if (u < UInt32(0x20)) {
                if (r == Rune(0x08)) { sb.append("\\b") }
                else if (r == Rune(0x09)) { sb.append("\\t") }
                else if (r == Rune(0x0A)) { sb.append("\\n") }
                else if (r == Rune(0x0C)) { sb.append("\\f") }
                else if (r == Rune(0x0D)) { sb.append("\\r") }
                else {
                    sb.append("\\u")
                    appendHex4(u, sb)
                }
            } else {
                sb.append(r)
            }
        }
        sb.append(Rune(0x22))
    }

    private static func appendHex4(u: UInt32, sb: StringBuilder) {
        let digits = "0123456789abcdef"
        for (i in 0..4) {
            let shift = (3 - i) * 4
            let idx = Int64((u >> UInt32(shift)) & UInt32(0xF))
            sb.append(digits[idx])
        }
    }
}
