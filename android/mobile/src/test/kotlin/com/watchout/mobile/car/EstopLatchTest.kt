// 강제 정지가 풀리는 명령 시험 (#301): 차 노드와 같은 규칙.
package com.watchout.mobile.car

import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test

class EstopLatchTest {
    @Test
    fun `사람이 새로 시킨 명령은 강제 정지를 푼다`() {
        assertTrue(EstopLatch.releasedBy("""{"cmd":"drive","vx":0.0,"vy":0.0,"wz":0.0,"source":"button"}"""))
        assertTrue(EstopLatch.releasedBy("""{"cmd":"approach","target":"user","source":"gesture"}"""))
        assertTrue(EstopLatch.releasedBy("""{"cmd":"go_home"}"""), "출처가 없어도 사람 명령")
    }

    @Test
    fun `멈춤과 팔 보호자 명령 깨진 글은 풀지 않는다`() {
        assertFalse(EstopLatch.releasedBy("""{"cmd":"stop","source":"button"}"""))
        assertFalse(EstopLatch.releasedBy("""{"cmd":"stop","emergency":true}"""))
        assertFalse(EstopLatch.releasedBy("""{"cmd":"drive","vx":0.1,"vy":0,"wz":0,"source":"guardian"}"""))
        assertFalse(EstopLatch.releasedBy("""{"cmd":"move","dist_cm":5,"source":"arm"}"""))
        assertFalse(EstopLatch.releasedBy("깨진 글"))
    }
}
