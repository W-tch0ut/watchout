// 학습한 낙상 모델(#163): 충격 앞뒤 4초 창 하나 → 낙상다움 점수(0~1).
// 트리 모델 두 개(v1: 가속도+자이로 17개 특징, v2: 가속도만 11개 특징)의 확률을 각자 "일상 충격 중 몇 등"으로 바꿔 평균 낸다.
// 학습·내보내기는 tools/fall_model/train_export.py (공개 낙상 데이터 + 2026-12-05 팀원 녹화). 특징 계산은 그 파일과 같아야 한다.
package com.watchout.gesture

import java.io.InputStream
import kotlin.math.abs
import kotlin.math.acos
import kotlin.math.max
import kotlin.math.sqrt

/**
 * 학습한 낙상 모델 (#163). 딥러닝이 아니라 **결정 트리를 200개씩 더하는 모델**(sklearn HistGradientBoosting) 두 개다.
 *
 * - 입력: 50Hz 창 하나 [Window] (충격 앞 [pre]개 + 충격과 그 뒤 [post]개, 가속도 g·자이로 rad/s, 왼손 기준 축)
 * - 출력: [Score.score] 0~1. 일상 충격(학습 때 따로 떼어 둔 것) 중 몇 %보다 낙상 같은지를 두 모델에서 재어 평균 낸 값.
 *   [cut](0.97) 이상이면 낙상다움으로 본다
 *
 * 2026-12-07 학습 결과(사람·녹화 1분 단위로 떼어 놓고 잰 값): 공개 데이터 낙상 91% 잡고 일상 충격 2.2% 잘못 잡음.
 * 우리 워치 녹화는 낙상 5/5, 일부러 세게 한 일상 동작 충격 6/27을 낙상으로 봤다. 그래서 알림이 아니라 "보러 오기"에만 쓴다.
 */
class FallModel private constructor(
    val pre: Int,
    val post: Int,
    val cut: Double,
    private val v1: GradientTrees,
    private val v2: GradientTrees,
) {
    /** 50Hz 창. [acc]·[gyr]는 [pre] + [post]행 × 3열 (가속도 g, 자이로 rad/s) */
    class Window(val acc: Array<DoubleArray>, val gyr: Array<DoubleArray>)

    /** @property p1 v1 확률 @property p2 v2 확률 @property score 두 모델 순위 평균 (0~1) */
    data class Score(val p1: Double, val p2: Double, val score: Double)

    fun score(w: Window): Score {
        require(w.acc.size == pre + post && w.gyr.size == pre + post) { "창 길이는 ${pre + post}" }
        val p1 = v1.proba(FallFeatures.v1(w, pre))
        val p2 = v2.proba(FallFeatures.v2(w, pre))
        return Score(p1, p2, (v1.rank(p1) + v2.rank(p2)) / 2)
    }

    companion object {
        /** 이 모듈에 들어 있는 모델 (resources/fall_model.txt) */
        fun load(): FallModel =
            FallModel::class.java.getResourceAsStream("/fall_model.txt")?.use { parse(it) }
                ?: error("fall_model.txt가 없다")

        /** tools/fall_model/train_export.py가 쓴 글자 형식을 읽는다 (머리 줄 + [GradientTrees] v1·v2) */
        fun parse(input: InputStream): FallModel {
            val lines = GradientTrees.contentLines(input.bufferedReader().readText())
            val kv = GradientTrees.header(lines.next(), "fallmodel")
            require(kv["fs"] == "50") { "50Hz 모델만 읽는다" }
            val models = List(2) { GradientTrees.read(lines) }.associateBy { it.name }
            return FallModel(
                pre = kv.getValue("pre").toInt(),
                post = kv.getValue("post").toInt(),
                cut = kv.getValue("cut").toDouble(),
                v1 = models.getValue("v1"),
                v2 = models.getValue("v2"),
            )
        }
    }
}

/** 낙상 모델 특징. tools/fall_model/train_export.py의 v1feats·v2feats와 같은 순서·같은 계산이다 (표준편차는 모집단, ddof=0) */
internal object FallFeatures {
    private const val EPS = 1e-6

    fun v1(w: Window, pre: Int): DoubleArray {
        val g = mags(w.acc)
        val gm = mags(w.gyr)
        val n = g.size
        val post = pre + 15 until n
        val late = pre + 50 until n
        val oriPre = mean(w.acc, 0 until 20)
        val oriPost = mean(w.acc, n - 40 until n)
        val cos = dot(oriPre, oriPost) / (norm(oriPre) * norm(oriPost) + EPS)
        val uPost = unit(oriPost)
        val uPre = unit(oriPre)
        return doubleArrayOf(
            g[pre],
            minIn(g, 0 until pre),
            (0 until pre).count { g[it] < 0.5 }.toDouble(),
            std(g, 0 until pre),
            maxIn(gm, 0 until pre),
            maxIn(gm, pre - 10 until pre + 10),
            std(g, post),
            late.sumOf { abs(g[it] - 1) } / late.count(),
            late.sumOf { gm[it] } / late.count(),
            maxIn(gm, late),
            cos,
            uPost[0], uPost[1], uPost[2],
            uPre[0], uPre[1], uPre[2],
        )
    }

    fun v2(w: Window, pre: Int): DoubleArray {
        val a = w.acc
        val g = mags(a)
        val n = g.size
        val early = mean(a, 0 until 15)
        val latePre = mean(a, pre - 12 until pre - 3)
        val oPost = mean(a, n - 40 until n)
        val mid = mean(a, pre + 30 until pre + 60)
        val after = pre + 50 until n
        var maxDiff = 0.0
        for (i in pre - 10 until pre + 9) maxDiff = max(maxDiff, abs(g[i + 1] - g[i]))
        return doubleArrayOf(
            angle(early, latePre),
            angle(early, oPost),
            angle(mid, oPost),
            (pre - 25 until pre + 25).sumOf { abs(g[it] - 1) } / 50,
            std(g, after),
            after.maxOf { abs(g[it] - 1) },
            after.count { abs(g[it] - 1) < 0.1 }.toDouble() / after.count(),
            g[pre],
            minIn(g, 0 until pre),
            std(g, 0 until pre),
            maxDiff,
        )
    }

    // ── 작은 계산 ──

    private fun mags(rows: Array<DoubleArray>) = DoubleArray(rows.size) { norm(rows[it]) }
    private fun norm(v: DoubleArray) = sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    private fun dot(a: DoubleArray, b: DoubleArray) = a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
    private fun unit(v: DoubleArray): DoubleArray = norm(v).let { n -> DoubleArray(3) { v[it] / (n + EPS) } }

    private fun angle(u: DoubleArray, v: DoubleArray): Double =
        Math.toDegrees(acos(dot(unit(u), unit(v)).coerceIn(-1.0, 1.0)))

    private fun mean(rows: Array<DoubleArray>, r: IntRange): DoubleArray {
        val s = DoubleArray(3)
        for (i in r) for (k in 0..2) s[k] += rows[i][k]
        return DoubleArray(3) { s[it] / r.count() }
    }

    private fun minIn(x: DoubleArray, r: IntRange) = r.minOf { x[it] }
    private fun maxIn(x: DoubleArray, r: IntRange) = r.maxOf { x[it] }

    private fun std(x: DoubleArray, r: IntRange): Double {
        val m = r.sumOf { x[it] } / r.count()
        return sqrt(r.sumOf { (x[it] - m) * (x[it] - m) } / r.count())
    }
}

private typealias Window = FallModel.Window
