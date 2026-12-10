// 워치 감지 서비스(WatchOutService)가 시작 요청을 받았을 때 무엇을 먼저 할지 (#242).
// "포그라운드로 시작하겠다"고 한 요청(startForegroundService)은 끝내기 전에 늘 startForeground를 먼저 부르게 정한다.
// 안드로이드 없이 PC에서 테스트하려고 여기(:gesture)에 둔다.
package com.watchout.gesture

/**
 * 감지 서비스가 받은 시작 요청을 어떻게 처리할지 (#242).
 *
 * 안드로이드는 `startForegroundService()`로 켠 서비스가 정해진 시간(약 10초) 안에 `startForeground()`를 부르지 않거나,
 * **부르기 전에 끝나면**(stopSelf·stopService) 앱을 죽인다 (`ForegroundServiceDidNotStartInTimeException`,
 * 2026-12-09 23:19 실물). 그래서:
 * - 포그라운드 시작 요청([Request.START])은 켜 둘 때가 아니더라도 **먼저 포그라운드로 올리고** 그다음 끈다.
 * - 끌 때는 늘 그 요청의 번호로 끈다(`stopSelf(startId)`). 뒤에 온 포그라운드 시작 요청이 남아 있으면 끄지 않아서
 *   그 요청이 `startForeground()` 전에 끝나 버리지 않게 한다 (서비스 쪽에서 지킨다).
 */
object ServiceStartPlan {
    /** 서비스가 받은 요청 */
    enum class Request {
        /** 시스템이 죽은 서비스를 다시 켰다 (START_STICKY, intent 없음). 포그라운드 시작 요청이 아니다 */
        RESTART,

        /** 앱이 `startForegroundService()`로 켰다 (sync). 반드시 `startForeground()`를 불러야 한다 */
        START,

        /** 이미 돌고 있는 서비스에 보낸 일 (명령 보내기·낙상 시험 등, `startService()`) */
        WORK,
    }

    /** 할 일 */
    enum class Step {
        /** 포그라운드로 올리고 감지를 시작한다 */
        FOREGROUND_AND_RUN,

        /** 포그라운드로 올린 뒤 바로 끈다 (켜 둘 때가 아님) */
        FOREGROUND_THEN_STOP,

        /** 포그라운드로 올리지 않고 끈다 (포그라운드 시작 요청이 아니라 괜찮다) */
        STOP,

        /** 요청받은 일을 한다 */
        DO_WORK,
    }

    /**
     * @param shouldRun 지금 감지를 켜 둘 때인가 (WatchOutService.shouldRun)
     * @param ready 감지 준비(센서·낙상 흐름)가 끝난 서비스인가. 아니면 [Request.WORK]를 할 수 없다
     */
    fun decide(request: Request, shouldRun: Boolean, ready: Boolean): Step = when (request) {
        Request.START -> if (shouldRun) Step.FOREGROUND_AND_RUN else Step.FOREGROUND_THEN_STOP
        Request.RESTART -> if (shouldRun) Step.FOREGROUND_AND_RUN else Step.STOP
        Request.WORK -> if (ready) Step.DO_WORK else Step.STOP
    }
}
