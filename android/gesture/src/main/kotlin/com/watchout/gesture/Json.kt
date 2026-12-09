// 아주 작은 JSON 도구: 한 단계짜리 객체 만들기(obj, quote)와 읽기(parseFlat), 그런 객체의 배열(arr, parseFlatArray, #215).
// 순수 Kotlin 모듈이라 org.json을 못 써서 직접 만들었다. CarProtocol·WatchLink·BeaconBlinker가 쓴다.
package com.watchout.gesture

/**
 * 아주 작은 JSON 도구. 이 규약은 한 단계짜리 객체(문자열·숫자·참거짓·null)만 쓴다.
 * 순수 Kotlin 모듈이라 안드로이드의 org.json을 쓸 수 없어서 직접 만들었다.
 *
 * 읽을 때 배열·객체 값은 건너뛰고 null로 둔다. 로봇카가 나중에 그런 필드를 더해도
 * 메시지 전체를 버리지 않게 (CLAUDE.md: 받는 쪽은 모르는 필드를 무시한다).
 */
object Json {
    // ── 쓰기 ──

    /** 한 단계짜리 JSON 객체 글자를 만든다. 넣은 순서를 지킨다. 숫자가 무한·NaN이면 null */
    fun obj(values: Map<String, Any?>): String = values.entries.joinToString(",", "{", "}") { (k, v) ->
        "${quote(k)}:${value(v)}"
    }

    /** 한 단계짜리 객체들의 배열 (펫 채팅 대화 목록, [WatchLink.chatList]) */
    fun arr(items: List<Map<String, Any?>>): String = items.joinToString(",", "[", "]") { obj(it) }

    private fun value(v: Any?): String = when (v) {
        null -> "null"
        is String -> quote(v)
        is Boolean, is Int, is Long -> v.toString()
        is Float -> if (v.isFinite()) v.toString() else "null"
        is Double -> if (v.isFinite()) v.toString() else "null"
        else -> quote(v.toString())
    }

    fun quote(s: String): String = buildString {
        append('"')
        for (c in s) {
            when (c) {
                '"' -> append("\\\"")
                '\\' -> append("\\\\")
                '\n' -> append("\\n")
                '\r' -> append("\\r")
                '\t' -> append("\\t")
                else -> if (c < ' ') append(String.format("\\u%04x", c.code)) else append(c)
            }
        }
        append('"')
    }

    // ── 읽기 ──

    /** 한 단계짜리 JSON 객체를 읽는다. 숫자는 Long 또는 Double, 배열·객체 값은 null. 형식이 틀리면 예외 */
    fun parseFlat(text: String): Map<String, Any?> {
        val p = Parser(text.trim())
        val result = p.obj()
        p.skipWs()
        require(p.done()) { "JSON 뒤에 남은 글자가 있어요" }
        return result
    }

    /** 한 단계짜리 객체들의 배열 `[{...},{...}]`을 읽는다. 형식이 틀리면 예외 */
    fun parseFlatArray(text: String): List<Map<String, Any?>> {
        val p = Parser(text.trim())
        val result = p.array()
        p.skipWs()
        require(p.done()) { "JSON 뒤에 남은 글자가 있어요" }
        return result
    }

    private class Parser(private val s: String) {
        private var i = 0

        fun done() = i >= s.length
        fun skipWs() { while (i < s.length && s[i].isWhitespace()) i++ }

        private fun expect(c: Char) {
            skipWs()
            require(i < s.length && s[i] == c) { "'$c'가 필요해요 (위치 $i)" }
            i++
        }

        fun array(): List<Map<String, Any?>> {
            val out = mutableListOf<Map<String, Any?>>()
            expect('[')
            skipWs()
            if (s.getOrNull(i) == ']') { i++; return out }
            while (true) {
                out += obj()
                skipWs()
                when (s.getOrNull(i)) {
                    ',' -> i++
                    ']' -> { i++; return out }
                    else -> throw IllegalArgumentException("',' 또는 ']'가 필요해요 (위치 $i)")
                }
            }
        }

        fun obj(): Map<String, Any?> {
            val out = LinkedHashMap<String, Any?>()
            expect('{')
            skipWs()
            if (s.getOrNull(i) == '}') { i++; return out }
            while (true) {
                skipWs()
                val key = string()
                expect(':')
                skipWs()
                out[key] = value()
                skipWs()
                when (s.getOrNull(i)) {
                    ',' -> i++
                    '}' -> { i++; return out }
                    else -> throw IllegalArgumentException("',' 또는 '}'가 필요해요 (위치 $i)")
                }
            }
        }

        private fun value(): Any? = when (val c = s.getOrNull(i)) {
            '"' -> string()
            '[', '{' -> { skipNested(); null }
            't' -> literal("true", true)
            'f' -> literal("false", false)
            'n' -> literal("null", null)
            else -> if (c != null && (c == '-' || c.isDigit())) number() else throw IllegalArgumentException("값이 아니에요 (위치 $i)")
        }

        /** 배열·객체 하나를 통째로 건너뛴다 (안의 문자열 속 괄호는 세지 않는다) */
        private fun skipNested() {
            var depth = 0
            while (i < s.length) {
                when (s[i]) {
                    '"' -> { string(); continue }
                    '[', '{' -> depth++
                    ']', '}' -> if (--depth == 0) { i++; return }
                }
                i++
            }
            throw IllegalArgumentException("배열·객체가 끝나지 않았어요")
        }

        private fun literal(word: String, v: Any?): Any? {
            require(s.startsWith(word, i)) { "$word 가 필요해요" }
            i += word.length
            return v
        }

        private fun number(): Number {
            val start = i
            while (i < s.length && (s[i].isDigit() || s[i] in "+-.eE")) i++
            val t = s.substring(start, i)
            return if (t.any { it in ".eE" }) t.toDouble() else t.toLong()
        }

        private fun string(): String {
            require(s.getOrNull(i) == '"') { "문자열이 필요해요 (위치 $i)" }
            i++
            val sb = StringBuilder()
            while (true) {
                require(i < s.length) { "문자열이 끝나지 않았어요" }
                val c = s[i++]
                when (c) {
                    '"' -> return sb.toString()
                    '\\' -> {
                        when (val e = s[i++]) {
                            'n' -> sb.append('\n')
                            't' -> sb.append('\t')
                            'r' -> sb.append('\r')
                            'b' -> sb.append('\b')
                            'f' -> sb.append('\u000c')
                            'u' -> { sb.append(s.substring(i, i + 4).toInt(16).toChar()); i += 4 }
                            else -> sb.append(e) // \" \\ \/
                        }
                    }
                    else -> sb.append(c)
                }
            }
        }
    }
}
