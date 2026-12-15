// 사용자가 등록한 "내 제스처"를 워치 안 파일(custom_gestures.json)에 저장한다.
// 읽기·쓰기·추가·삭제, 폰 백업용 내보내기/불러오기(#110). 모양(템플릿)만 저장하고 센서 원본은 저장하지 않는다.
package com.watchout.wear.core

import android.content.Context
import com.watchout.gesture.CarCommand
import com.watchout.gesture.CustomGesture
import com.watchout.gesture.MotionMeta
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

/**
 * 사용자가 등록한 "내 제스처"를 워치 안 파일(custom_gestures.json)에 저장한다.
 * 동작 모양(템플릿)만 저장하고 센서 원본 녹화는 저장하지 않는다.
 */
class CustomGestureStore(context: Context) {

    private val file = File(context.filesDir, "custom_gestures.json")

    // ── 읽기·쓰기 ──

    fun load(): List<CustomGesture> {
        if (!file.exists()) return emptyList()
        return parse(file.readText()) ?: emptyList()
    }

    fun save(gestures: List<CustomGesture>) {
        file.writeText(toJson(gestures, digits = null))
    }

    fun add(gesture: CustomGesture) = save(load().filterNot { it.id == gesture.id } + gesture)

    fun delete(id: String) = save(load().filterNot { it.id == id })

    // ── 백업 (#110) ──

    /** 백업용으로 제스처 전체를 JSON으로 (#110). 소수점 4자리로 줄여 폰에 보낼 메시지 크기를 줄인다 */
    fun exportJson(): String = toJson(load(), digits = 4)

    /**
     * 백업에서 받은 제스처로 통째로 바꾼다 (#110). "[]"이면 모두 지운다.
     * @return 넣은 제스처 수. 모양이 잘못됐으면 null이고 지금 제스처는 그대로 둔다
     */
    fun importJson(text: String): Int? {
        val list = parse(text) ?: return null
        save(list)
        return list.size
    }

    // ── JSON 변환 ──

    private fun parse(text: String): List<CustomGesture>? {
        return runCatching {
            val arr = JSONArray(text)
            (0 until arr.length()).mapNotNull { i ->
                val o = arr.getJSONObject(i)
                val command = CarCommand.fromId(o.getString("command")) ?: return@mapNotNull null
                val t = o.getJSONArray("templates")
                CustomGesture(
                    id = o.getString("id"),
                    name = o.getString("name"),
                    command = command,
                    templates = (0 until t.length()).map { k ->
                        val a = t.getJSONArray(k)
                        FloatArray(a.length()) { a.getDouble(it).toFloat() }
                    },
                    threshold = o.getDouble("threshold").toFloat(),
                    metas = parseMetas(o.optJSONArray("metas")),
                )
            }
        }.getOrNull()
    }

    /** 시연마다 시작 자세·길이 (#291). 없거나 모양이 이상하면 빈 목록(확인을 건너뜀) */
    private fun parseMetas(a: JSONArray?): List<MotionMeta> {
        if (a == null) return emptyList()
        return runCatching {
            (0 until a.length()).map { k ->
                val m = a.getJSONArray(k)
                MotionMeta(m.getDouble(0).toFloat(), m.getDouble(1).toFloat(), m.getDouble(2).toFloat(), m.getLong(3))
            }
        }.getOrDefault(emptyList())
    }

    /** @param digits 소수점 자리수 (null이면 그대로) */
    private fun toJson(gestures: List<CustomGesture>, digits: Int?): String {
        val scale = digits?.let { Math.pow(10.0, it.toDouble()) }
        fun num(v: Float): Double = scale?.let { Math.round(v * it) / it } ?: v.toDouble()
        val arr = JSONArray()
        for (g in gestures) {
            arr.put(
                JSONObject()
                    .put("id", g.id)
                    .put("name", g.name)
                    .put("command", g.command.id)
                    .put("threshold", g.threshold.toDouble())
                    .put(
                        "templates",
                        JSONArray().apply { g.templates.forEach { t -> put(JSONArray().apply { t.forEach { put(num(it)) } }) } },
                    )
                    .apply {
                        // 시연마다 [아래 x, y, z, 길이 ms] (#291). 예전 제스처는 없음
                        if (g.hasMeta) {
                            put(
                                "metas",
                                JSONArray().apply {
                                    g.metas.forEach { m ->
                                        put(JSONArray().put(num(m.downX)).put(num(m.downY)).put(num(m.downZ)).put(m.durationMs))
                                    }
                                },
                            )
                        }
                    },
            )
        }
        return arr.toString()
    }
}
