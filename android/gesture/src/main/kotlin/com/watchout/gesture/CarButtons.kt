// 폰 🚗 로봇카 탭과 워치가 함께 쓰는 로봇카 명령 버튼 판 (#137).
// CarButton(버튼 한 칸)·CarButtonGroup(묶음)·CarButtons(전체 목록, 워치 빠른 버튼).
// 화면 코드 없이 순수한 목록이라 JVM 테스트(CarButtonsTest)가 모든 CarCommand에 버튼이 있는지 본다.
package com.watchout.gesture

/**
 * 로봇카 명령 버튼 한 칸 (#137).
 *
 * @property command 누르면 보낼 명령. 메시지는 [CarProtocol.command]로 만들고 `source`는 [CarButtons.SOURCE]
 * @property icon 버튼 앞 그림 글자
 * @property text 버튼 글자 (짧게. 긴 설명은 [CarCommand.label])
 */
data class CarButton(val command: CarCommand, val icon: String, val text: String) {
    /** 버튼에 적을 한 줄 "⬆ 앞으로" */
    val title: String get() = "$icon $text"
}

/** 버튼 묶음 ("움직이기", "가져오기" 등) */
data class CarButtonGroup(val title: String, val buttons: List<CarButton>)

/**
 * 폰·워치가 **함께 쓰는** 로봇카 버튼 판 (#137).
 *
 * 어떤 명령을 어떤 그림·글자로, 어떤 묶음에 보여 줄지를 한 곳에 둔다. 그래서
 * - 폰 🚗 로봇카 탭은 [CALL]·[STOP]을 크게, [GROUPS]를 "다른 명령"으로 그린다.
 * - 워치 🚗 화면은 [CALL]·[STOP] 아래에 [WATCH_GROUPS](모든 버튼 + 🐶 물어와)를 그린다 (2026-12-15 사용자 결정)
 *   (워치 → 폰 → 로봇카 길은 이미 있다: `WatchOutService.send(cmd)` → [WatchLink.MSG_CMD]).
 * - 새 [CarCommand]를 만들면 여기에도 넣어야 한다. 빠뜨리면 테스트(`CarButtonsTest`)가 실패한다.
 *
 * 이 파일은 화면 코드(Compose)를 모른다. 순수한 목록이라 폰·워치 어느 쪽 화면에서도 쓰고, JVM 테스트로 검사한다.
 */
object CarButtons {
    // ── 상수 ──

    /** 버튼으로 보낸 명령의 `source` 값 ([CarProtocol.SOURCE_BUTTON]와 같음) */
    const val SOURCE = CarProtocol.SOURCE_BUTTON

    // ── 버튼 판 (새 명령은 여기에 버튼을 더한다) ──

    /** 크게 보이는 "이리 와" */
    val CALL = CarButton(CarCommand.APPROACH, "📣", "이리 와")

    /** 멈춤은 묶음에 넣지 않고 늘 따로, 크게 보인다 (멈춤 명령이 가장 먼저, CLAUDE.md) */
    val STOP = CarButton(CarCommand.STOP, "✋", "멈춰")

    /**
     * 움직이기 (앞뒤·돌기·옆걸음). 폰 🚗 로봇카 탭은 이 묶음 대신 조이스틱·회전 버튼으로 그린다 (#205, [PHONE_GROUPS]).
     * 명령마다 버튼이 있다는 규칙(테스트)과 워치·나중 화면을 위해 목록에는 남겨 둔다.
     */
    val MOVE = CarButtonGroup(
        "움직이기",
        listOf(
            CarButton(CarCommand.FORWARD, "⬆", "앞으로"),
            CarButton(CarCommand.BACKWARD, "⬇", "뒤로"),
            CarButton(CarCommand.TURN_LEFT, "↺", "왼쪽 돌기"),
            CarButton(CarCommand.TURN_RIGHT, "↻", "오른쪽 돌기"),
            CarButton(CarCommand.STRAFE_LEFT, "⬅", "왼쪽으로"),
            CarButton(CarCommand.STRAFE_RIGHT, "➡", "오른쪽으로"),
        ),
    )

    /**
     * 함께하기. 예전의 따라오기(`follow`, 🐾)는 차에서 이리 와와 똑같이 움직이고 빛 신호만 안 켜져 헷갈려서 뺐다
     * (2026-12-15 사용자 결정). 부르기는 크게 보이는 [CALL] 하나다
     */
    val TOGETHER = CarButtonGroup(
        "함께하기",
        listOf(
            CarButton(CarCommand.GO_HOME, "🏠", "집으로"), // 2026-12-11 사용자 결정 (명령은 그대로 go_home)
        ),
    )

    /** 재롱잔치 (#252): 재롱 1·2. 폰 🎮 다른 명령의 둘째 줄 */
    val SHOW = CarButtonGroup(
        "재롱잔치",
        listOf(
            CarButton(CarCommand.SHOW_DANCE, "🎉", "재롱 1"),
            CarButton(CarCommand.SHOW_DANCE2, "🎊", "재롱 2"),
        ),
    )

    /** 가져오기 (로봇팔). 폰은 이 묶음을 버튼 하나([FETCH_TITLE])로 그리고, 누르면 물건을 고른다 */
    val FETCH = CarButtonGroup(
        "가져오기 (로봇팔)",
        listOf(
            CarButton(CarCommand.GRAB_PHONE, "📱", "휴대폰"),
            CarButton(CarCommand.GRAB_MEDICINE, "💊", "약"),
            CarButton(CarCommand.GRAB_REMOTE, "📺", "리모컨"),
            CarButton(CarCommand.GRAB_GLASSES, "👓", "안경"),
            CarButton(CarCommand.GRAB_CUP, "🥤", "컵"),
        ),
    )

    /**
     * 🐶 물어와 (2026-12-15 사용자 결정): 누르면 바로 `{"cmd":"grab","target":"remote"}`를 보낸다.
     * 차 쪽 물어와 시험 도구(`fetch_run.py --wait-signal`, 차에서 손으로 켬)가 `grab` 명령을 "물어와" 신호로 기다리고,
     * 인형은 팀 물건 이름에 없어 그 도구도 `remote`로 넘긴다. 차 노드만 켜져 있으면 "로봇팔은 아직…"으로 답만 한다.
     * [ALL]에는 넣지 않는다 (리모컨 가져오기와 같은 명령이라 [of]가 헷갈리지 않게)
     */
    val FETCH_GAME = CarButton(CarCommand.GRAB_REMOTE, "🐶", "물어와")

    /** 폰 "🎮 다른 명령"에서 [FETCH] 묶음 대신 보이는 버튼 한 칸의 글자 */
    const val FETCH_TITLE = "🦾 가져오기"

    val GROUPS: List<CarButtonGroup> = listOf(MOVE, TOGETHER, FETCH, SHOW)

    // ── 화면별 목록과 찾기 ──

    /** 폰 🚗 로봇카 탭의 "🎮 다른 명령": 움직이기는 조이스틱이 맡아서 뺀다 (#205) */
    val PHONE_GROUPS: List<CarButtonGroup> = GROUPS - MOVE

    /** 모든 버튼 (이리 와·멈춰 포함) */
    val ALL: List<CarButton> = listOf(CALL, STOP) + GROUPS.flatMap { it.buttons }

    /** 워치 화면에 바로 보이는 버튼 (작은 화면이라 자주 쓰는 것만) */
    val WATCH_QUICK: List<CarButton> = listOf(CALL, STOP, of(CarCommand.SHOW_DANCE))

    /**
     * 워치 🚗 화면의 묶음 (2026-12-15 사용자 결정: 워치에서도 모든 버튼). [CALL]·[STOP]은 맨 위에 따로 크게.
     * 함께하기에 🐶 물어와([FETCH_GAME])를 넣는다.
     */
    val WATCH_GROUPS: List<CarButtonGroup> = listOf(
        CarButtonGroup(TOGETHER.title, TOGETHER.buttons + FETCH_GAME),
        SHOW,
        FETCH,
        MOVE,
    )

    /** 이 명령의 버튼 */
    fun of(cmd: CarCommand): CarButton = ALL.first { it.command == cmd }
}
