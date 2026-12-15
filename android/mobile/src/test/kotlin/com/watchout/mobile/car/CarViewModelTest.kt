// CarViewModel 시험: 찾기·연결·다시 시도, 이리 와·멈춰·버튼 판, 개발용 낙상 시험 (#78·#124·#138·#141).
package com.watchout.mobile.car

import com.watchout.gesture.CarButtons
import com.watchout.gesture.CarCommand
import com.watchout.gesture.CarInfo
import com.watchout.gesture.CarProtocol
import com.watchout.gesture.LinkState
import com.watchout.mobile.MainDispatcherExtension
import com.watchout.gesture.CarStatus
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.extension.ExtendWith

/** 로봇카 연결 대신 쓰는 가짜: 연결 요청을 기록한다 */
private class FakeSession : CarSession {
    override val link = MutableStateFlow(CarLinkState())
    override val events = MutableStateFlow<List<String>>(emptyList())
    val connected = mutableListOf<CarInfo>()
    var disconnects = 0
    override fun connect(car: CarInfo) {
        connected += car
        link.value = CarLinkState(LinkState.CONNECTING, car, "연결 중…")
    }
    override fun disconnect() {
        disconnects++
        link.value = CarLinkState()
    }
    /** 저장한 로봇카 아이디·비밀번호 (#189) */
    val logins = mutableMapOf<String, CarLogin>()
    override fun savedLogin(car: CarInfo): CarLogin? = logins[car.id]
    override fun saveLogin(car: CarInfo, login: CarLogin) {
        logins[car.id] = login
    }

    var testFalls = 0
    override fun testFall(): Boolean {
        testFalls++
        return true
    }

    var emergencyStops = 0
    override fun emergencyStop(): Boolean {
        emergencyStops++
        return sendOk
    }

    /** 🔊/🔇 설정 (차 id → 켜짐)과 보낸 값들 */
    val speakers = mutableMapOf<String, Boolean>()
    val speakerSent = mutableListOf<Boolean>()
    /** 소리 크기 (차 id → %)와 보낸 크기들 (#254) */
    val volumes = mutableMapOf<String, Int>()
    val volumeSent = mutableListOf<Int>()
    override fun speakerOn(car: CarInfo): Boolean = speakers[car.id] ?: true
    override fun speakerVolume(car: CarInfo): Int = volumes[car.id] ?: CarProtocol.SPEAKER_VOLUME_DEFAULT
    override fun setSpeaker(on: Boolean, volume: Int): Boolean {
        speakerSent += on
        volumeSent += volume
        link.value.car?.let {
            speakers[it.id] = on
            volumes[it.id] = volume
        }
        return true
    }

    /** 버튼으로 보낸 명령들. [sendOk]가 false면 로봇카에 못 간 것처럼 한다 */
    val commands = mutableListOf<CarCommand>()
    var sendOk = true
    override fun sendCommand(cmd: CarCommand): Boolean {
        commands += cmd
        return sendOk
    }

    /** 🐶 물어와를 몇 번 눌렀나 (빛 신호와 같이 보내는 길) */
    var fetchGames = 0
    override fun sendFetchGame(): Boolean {
        fetchGames++
        return sendOk
    }

    /** 조이스틱으로 보낸 속도들과 손을 뗀 멈춤 수 (#205) */
    val drives = mutableListOf<DriveSpeed>()
    var driveStops = 0
    override fun sendDrive(speed: DriveSpeed): Boolean {
        drives += speed
        return sendOk
    }
    /** 조종 시작·끝 기록 (#281): (켜짐, 기록 줄) */
    val driveModes = mutableListOf<Pair<Boolean, String?>>()
    override fun setDriveMode(on: Boolean, line: String?) {
        driveModes += on to line
    }

    override fun sendDriveStop(): Boolean {
        driveStops++
        return true
    }
    override val carStatus = MutableSharedFlow<CarStatus>(extraBufferCapacity = 8)

    /** 🔁 다시 하기를 보낸 수 (#269) */
    var retries = 0
    override fun sendRetry(): Boolean {
        retries++
        return sendOk
    }

    /** 갤럭시 낙상 알림 흉내 요청들 (true = 괜찮아요). [watchOk]가 false면 워치가 없는 것처럼 */
    val samsungSims = mutableListOf<Boolean>()
    var watchOk = true
    override suspend fun simulateSamsungFall(answerOk: Boolean): Boolean {
        samsungSims += answerOk
        return watchOk
    }
}

@ExtendWith(MainDispatcherExtension::class)
class CarViewModelTest {

    private val car = CarInfo("demo-car", "데모 로봇카(PC)", "192.168.0.34", 1883)
    private val session = FakeSession()
    private var found: List<CarInfo>? = listOf(car)
    private val vm by lazy { CarViewModel({ found ?: error("wifi off") }, session) }

    @Test
    fun `연결이 끊겼을 때 다시 시도하면 같은 로봇카로 다시 연결한다`() {
        session.link.value = CarLinkState(LinkState.ERROR, car, "연결 실패")

        vm.retry()

        assertEquals(listOf(car), session.connected)
    }

    @Test
    fun `연결돼 있으면 다시 시도해도 아무것도 안 한다`() {
        session.link.value = CarLinkState(LinkState.CONNECTED, car, "연결됨")

        vm.retry()

        assertTrue(session.connected.isEmpty())
    }

    @Test
    fun `찾기를 누르면 로봇카 목록과 안내를 보여준다`() {
        vm.scan()

        assertEquals(listOf(car), vm.state.value.cars)
        assertFalse(vm.state.value.scanning)
        assertTrue(vm.state.value.scanMessage!!.startsWith("1대"))
    }

    @Test
    fun `못 찾거나 Wi-Fi 오류면 이유를 알려준다`() {
        found = emptyList()
        vm.scan()
        assertTrue(vm.state.value.scanMessage!!.contains("켜져 있고"))

        found = null
        vm.scan()
        assertTrue(vm.state.value.scanMessage!!.contains("Wi-Fi"))
    }

    @Test
    fun `로봇카를 고르면 폰이 직접 연결하고 상태를 보여준다`() {
        vm.connect(car)

        assertEquals(listOf(car), session.connected)
        assertEquals(LinkState.CONNECTING, vm.state.value.link.state)

        session.link.value = CarLinkState(LinkState.CONNECTED, car, "대기 중")
        assertEquals("대기 중", vm.state.value.link.message)
    }

    @Test
    fun `끊기를 누르면 연결을 끊는다`() {
        vm.connect(car)
        vm.disconnect()

        assertEquals(1, session.disconnects)
        assertEquals(LinkState.OFF, vm.state.value.link.state)
    }

    @Test
    fun `최근 일을 보여준다`() {
        session.events.value = listOf("✋ 부르기 → 이리 와")
        assertEquals(listOf("✋ 부르기 → 이리 와"), vm.state.value.events)
    }

    @Test
    fun `개발용 낙상 테스트는 로봇카에 연결됐을 때만 보낸다 (#78)`() {
        vm.testFall()
        assertEquals(0, session.testFalls)
        assertEquals("로봇카에 연결된 뒤에 눌러 주세요", vm.state.value.testFallMessage)

        session.link.value = CarLinkState(LinkState.CONNECTED, car, "대기 중")
        vm.testFall()

        assertEquals(1, session.testFalls)
        assertTrue(vm.state.value.testFallMessage!!.startsWith("🆘 낙상 의심을 보냈어요"))
    }

    // ---------- 📣 이리 와 · ✋ 멈춰 버튼 (#124) ----------

    @Test
    fun `연결되면 이리 와 버튼이 approach를 보낸다`() {
        session.link.value = CarLinkState(LinkState.CONNECTED, car, "대기 중")
        assertTrue(vm.state.value.canCommand)

        vm.callCar()

        assertEquals(listOf(CarCommand.APPROACH), session.commands)
        assertTrue(vm.state.value.commandMessage!!.startsWith("📣"))
    }

    @Test
    fun `연결 안 됐으면 이리 와는 보내지 않고 안내만 한다`() {
        assertFalse(vm.state.value.canCommand)

        vm.callCar()

        assertTrue(session.commands.isEmpty())
        assertEquals(CarViewModel.NOT_CONNECTED, vm.state.value.commandMessage)
    }

    @Test
    fun `같은 안내가 다시 와도 번호가 바뀌고 못 보냄만 화면에 띄울 것으로 본다 (#254)`() {
        vm.callCar()
        val first = vm.state.value.commandSeq
        vm.callCar()
        assertEquals(first + 1, vm.state.value.commandSeq) // 같은 "연결 안 됨"도 또 띄운다
        assertTrue(CarViewModel.isProblem(CarViewModel.NOT_CONNECTED))
        assertTrue(CarViewModel.isProblem(CarViewModel.SEND_FAILED))
        assertTrue(CarViewModel.isProblem(CarViewModel.ESTOP_FAILED))
        assertFalse(CarViewModel.isProblem("✋ 멈추라고 했어요"))
        assertFalse(CarViewModel.isProblem(null))
    }

    @Test
    fun `연결 중이거나 끊긴 동안에도 버튼은 쓸 수 없다`() {
        session.link.value = CarLinkState(LinkState.CONNECTING, car, "연결 중…")
        assertFalse(vm.state.value.canCommand)
        session.link.value = CarLinkState(LinkState.ERROR, car, "끊김")
        assertFalse(vm.state.value.canCommand)
    }

    @Test
    fun `멈춰 버튼은 stop을 보낸다`() {
        session.link.value = CarLinkState(LinkState.CONNECTED, car, "다가가는 중")

        vm.stopCar()

        assertEquals(listOf(CarCommand.STOP), session.commands)
        assertTrue(vm.state.value.commandMessage!!.startsWith("✋"))
    }

    @Test
    fun `멈춤은 가장 먼저 - 연결 상태를 따지기 전에 일단 보낸다 (워치 빛도 끄게)`() {
        session.sendOk = false // 로봇카에는 못 감

        vm.stopCar()

        assertEquals(listOf(CarCommand.STOP), session.commands)
        assertEquals(CarViewModel.NOT_CONNECTED, vm.state.value.commandMessage)
    }

    @Test
    fun `연결됐는데 보내지 못하면 확인하라고 알려준다`() {
        session.link.value = CarLinkState(LinkState.CONNECTED, car, "대기 중")
        session.sendOk = false

        vm.callCar()

        assertEquals(CarViewModel.SEND_FAILED, vm.state.value.commandMessage)
    }

    // ---------- 🎮 다른 명령 (CarButtons 버튼 판) ----------

    @Test
    fun `다른 명령 버튼은 그 명령을 보내고 무엇을 보냈는지 알려준다`() {
        session.link.value = CarLinkState(LinkState.CONNECTED, car, "대기 중")

        vm.press(CarButtons.of(CarCommand.TURN_LEFT))
        assertEquals("↺ 왼쪽 돌기 보냈어요", vm.state.value.commandMessage)
        vm.press(CarButtons.of(CarCommand.GRAB_CUP))

        assertEquals(listOf(CarCommand.TURN_LEFT, CarCommand.GRAB_CUP), session.commands)
    }

    @Test
    fun `물어와는 빛 신호 길로 보내고 리모컨 가져오기가 아니라 물어와로 알린다`() {
        session.link.value = CarLinkState(LinkState.CONNECTED, car, "대기 중")

        vm.press(CarButtons.FETCH_GAME)

        assertEquals(1, session.fetchGames)
        assertTrue(session.commands.isEmpty())
        assertEquals(CarViewModel.FETCH_GAME_SENT, vm.state.value.commandMessage)
    }

    @Test
    fun `연결 안 됐으면 다른 명령은 보내지 않는다`() {
        vm.press(CarButtons.of(CarCommand.FORWARD))

        assertTrue(session.commands.isEmpty())
        assertEquals(CarViewModel.NOT_CONNECTED, vm.state.value.commandMessage)
    }

    @Test
    fun `버튼 판의 멈춰는 연결 상태를 따지지 않고 일단 보낸다`() {
        vm.press(CarButtons.STOP)

        assertEquals(listOf(CarCommand.STOP), session.commands)
    }

    @Test
    fun `버튼 판의 이리 와는 위 이리 와 버튼과 같은 안내를 한다`() {
        session.link.value = CarLinkState(LinkState.CONNECTED, car, "대기 중")

        vm.press(CarButtons.CALL)

        assertEquals(listOf(CarCommand.APPROACH), session.commands)
        assertTrue(vm.state.value.commandMessage!!.startsWith("📣 불렀어요"))
    }

    @Test
    fun `연결됐는데 다른 명령을 못 보내면 확인하라고 알려준다`() {
        session.link.value = CarLinkState(LinkState.CONNECTED, car, "대기 중")
        session.sendOk = false

        vm.press(CarButtons.of(CarCommand.BACKWARD))

        assertEquals(CarViewModel.SEND_FAILED, vm.state.value.commandMessage)
    }

    @Test
    fun `갤럭시 낙상 알림 흉내를 워치에 보내고 결과를 알려 준다`() {
        vm.simulateSamsungFall(answerOk = false)
        assertEquals(listOf(false), session.samsungSims)
        assertTrue(vm.state.value.samsungSimMessage!!.contains("5초"))

        session.watchOk = false
        vm.simulateSamsungFall(answerOk = true)
        assertEquals(listOf(false, true), session.samsungSims)
        assertTrue(vm.state.value.samsungSimMessage!!.contains("워치가 연결돼 있지 않아요"))
    }

    // ── 로봇카 비밀번호 (#189) ──

    private fun rejected(prompt: LoginPrompt) =
        CarLinkState(LinkState.ERROR, car, "로봇카 비밀번호가 필요해요", loginPrompt = prompt)

    @Test
    fun `차가 비밀번호로 거절하면 팝업을 띄우고, 평소에는 띄우지 않는다`() {
        session.link.value = CarLinkState(LinkState.ERROR, car, "연결 실패")
        assertFalse(vm.state.value.showLogin)

        session.link.value = rejected(LoginPrompt.REQUIRED)
        assertTrue(vm.state.value.showLogin)
    }

    @Test
    fun `잘못 입력하면 저장·연결하지 않고 까닭을 보여 준다`() {
        session.link.value = rejected(LoginPrompt.REQUIRED)

        assertFalse(vm.submitLogin("watchout", ""))

        assertEquals("비밀번호를 입력해 주세요", vm.state.value.loginError)
        assertTrue(session.logins.isEmpty())
        assertTrue(session.connected.isEmpty())
    }

    @Test
    fun `맞게 입력하면 이 차에 저장하고 바로 다시 연결한다`() {
        session.link.value = rejected(LoginPrompt.WRONG)

        assertTrue(vm.submitLogin("  watchout ", "s3cret"))

        assertEquals(CarLogin("watchout", "s3cret"), session.logins[car.id]) // 아이디 앞뒤 빈칸은 뺀다
        assertEquals(listOf(car), session.connected)
        assertEquals(null, vm.state.value.loginError)
        assertFalse(vm.state.value.showLogin) // 연결 중으로 바뀌어 팝업이 닫힌다
    }

    @Test
    fun `팝업에는 저장한 아이디만 채운다`() {
        session.logins[car.id] = CarLogin("watchout", "s3cret")
        session.link.value = rejected(LoginPrompt.WRONG)

        assertEquals("watchout", vm.savedLoginUser())
    }

    @Test
    fun `나중에로 닫아도 다시 시도해서 또 거절되면 다시 뜬다`() {
        session.link.value = rejected(LoginPrompt.REQUIRED)
        vm.dismissLogin()
        assertFalse(vm.state.value.showLogin)

        vm.retry() // 가짜 세션은 연결 중으로 바뀐다
        session.link.value = rejected(LoginPrompt.REQUIRED)

        assertTrue(vm.state.value.showLogin)
    }

    // ── 🕹 조이스틱 조종 (#205) ──

    private var now = 10_000_000L
    private val driveVm by lazy { CarViewModel({ listOf(car) }, session) { now } }

    private fun connect() {
        session.link.value = CarLinkState(LinkState.CONNECTED, car, "연결됨")
    }

    @Test
    fun `잠겨 있으면 조이스틱을 밀어도 로봇카에 아무것도 안 보내고 잠겼다고 알려 준다`() {
        connect()
        driveVm.setDriveInput(DriveInput(y = 1f))

        assertTrue(session.drives.isEmpty())
        assertEquals(CarViewModel.LOCKED_HINT, driveVm.state.value.drive.message)
    }

    @Test
    fun `연결 전에는 조종 시작이 안 된다`() {
        driveVm.startDriving()

        assertFalse(driveVm.state.value.drive.unlocked)
        assertEquals(CarViewModel.NOT_CONNECTED, driveVm.state.value.drive.message)
    }

    @Test
    fun `조종 시작 뒤 밀면 drive를 보내고, 손을 떼면 멈춤을 보낸다`() {
        connect()
        driveVm.startDriving()
        assertTrue(driveVm.state.value.drive.unlocked)

        driveVm.setDriveInput(DriveInput(y = 1f))
        assertEquals(DriveControl.MAX_FORWARD_MPS, session.drives.single().vx, 1e-9)

        driveVm.setDriveInput(DriveInput())
        assertEquals(1, session.driveStops)
        assertTrue(session.commands.isEmpty()) // 버튼 명령 길(기록·빛 신호)은 쓰지 않는다
    }

    @Test
    fun `조종은 시작과 끝만 기록한다 - 밀고 떼는 것은 기록하지 않는다`() {
        connect()
        driveVm.startDriving()
        driveVm.startDriving() // 열려 있을 때 또 눌러도 한 번만
        repeat(3) {
            driveVm.setDriveInput(DriveInput(y = 1f))
            driveVm.setDriveInput(DriveInput())
        }
        driveVm.endDriving()
        driveVm.endDriving() // 이미 잠겼으면 또 남기지 않는다

        assertEquals(
            listOf(true to CarViewModel.DRIVE_STARTED_LOG, false to CarViewModel.DRIVE_ENDED_LOG),
            session.driveModes,
        )
    }

    @Test
    fun `연결이 끊겨 잠기면 조종 끝에 까닭을 붙인다`() {
        connect()
        driveVm.startDriving()
        session.link.value = CarLinkState(LinkState.ERROR, car, "끊김")

        assertEquals(false to "🔒 조종 끝 (연결 끊김)", session.driveModes.last())
        assertEquals("🔒 조종 끝 (1분 동안 안 만짐)", CarViewModel.driveEndedLog(CarViewModel.AUTO_LOCKED))
    }

    @Test
    fun `한 번도 못 보냈으면 손을 떼도 멈춤을 또 보내지 않는다`() {
        connect()
        session.sendOk = false
        driveVm.startDriving()
        driveVm.setDriveInput(DriveInput(y = 1f))
        driveVm.setDriveInput(DriveInput())
        assertEquals(0, session.driveStops)
    }

    @Test
    fun `조종 중 연결이 끊기면 멈추고 잠근다`() {
        connect()
        driveVm.startDriving()
        driveVm.setDriveInput(DriveInput(x = -1f))

        session.link.value = CarLinkState(LinkState.ERROR, car, "끊김")

        assertEquals(1, session.driveStops)
        assertFalse(driveVm.state.value.drive.unlocked)
        assertEquals(CarViewModel.LOCK_DISCONNECTED, driveVm.state.value.drive.message)
    }

    @Test
    fun `조종 중 로봇카가 막혀 섰다고 하면 빨간 알림을 띄운다`() {
        connect()
        driveVm.startDriving()
        driveVm.setDriveInput(DriveInput(y = 1f))

        session.carStatus.tryEmit(CarStatus("stopped", "🚧 앞에 장애물이 있어 앞으로 못 가요"))

        assertTrue(driveVm.state.value.drive.blocked)
    }

    @Test
    fun `조종 끝을 누르면 멈추고 잠근다`() {
        connect()
        driveVm.startDriving()
        driveVm.setDriveInput(DriveInput(rotate = 1))
        driveVm.endDriving()

        assertEquals(1, session.driveStops)
        assertFalse(driveVm.state.value.drive.unlocked)
    }

    @Test
    fun `소리 버튼은 켜짐에서 꺼짐으로 바꾸고 로봇카에 보낸다`() {
        session.link.value = CarLinkState(LinkState.CONNECTED, car, "연결됨")
        assertTrue(vm.state.value.speakerOn)

        vm.toggleSpeaker()
        assertFalse(vm.state.value.speakerOn)
        vm.toggleSpeaker()

        assertTrue(vm.state.value.speakerOn)
        assertEquals(listOf(false, true), session.speakerSent)
    }

    @Test
    fun `소리 크기를 고르면 그 크기로 켜서 보내고 켜기·끄기는 크기를 그대로 둔다`() {
        session.link.value = CarLinkState(LinkState.CONNECTED, car, "연결됨")
        assertEquals(CarProtocol.SPEAKER_VOLUME_DEFAULT, vm.state.value.speakerVolume)

        vm.setSpeakerOn(false)
        vm.setSpeakerVolume(50) // 꺼 둔 채 크기를 고르면 켠다
        assertTrue(vm.state.value.speakerOn)
        assertEquals(50, vm.state.value.speakerVolume)
        vm.toggleSpeaker() // 끄기: 크기는 50 그대로 보낸다

        assertEquals(listOf(false, true, false), session.speakerSent)
        assertEquals(listOf(50, 50, 50), session.volumeSent)
    }

    @Test
    fun `소리 크기는 5퍼센트 단위로 5에서 100까지 맞춘다`() {
        session.link.value = CarLinkState(LinkState.CONNECTED, car, "연결됨")
        vm.setSpeakerVolume(63)
        assertEquals(65, vm.state.value.speakerVolume)
        vm.setSpeakerVolume(140)
        assertEquals(100, vm.state.value.speakerVolume)
        vm.setSpeakerVolume(-10)
        assertEquals(5, vm.state.value.speakerVolume)
        assertEquals(listOf(65, 100, 5), session.volumeSent)
    }

    @Test
    fun `연결하면 저장해 둔 소리 크기를 보여 준다`() {
        session.volumes[car.id] = 25
        session.link.value = CarLinkState(LinkState.CONNECTED, car, "연결됨")

        assertEquals(25, vm.state.value.speakerVolume)
    }

    @Test
    fun `연결하면 저장해 둔 소리 설정을 보여 준다`() {
        session.speakers[car.id] = false
        session.link.value = CarLinkState(LinkState.CONNECTED, car, "연결됨")

        assertFalse(vm.state.value.speakerOn)
    }

    @Test
    fun `강제 정지는 조종 중에도 조이스틱을 잠그고 보낸다`() {
        connect()
        driveVm.startDriving()
        driveVm.setDriveInput(DriveInput(rotate = 1))

        driveVm.emergencyStop()

        assertEquals(1, session.emergencyStops)
        assertFalse(driveVm.state.value.drive.unlocked)
        assertTrue(driveVm.state.value.commandMessage!!.startsWith("🛑"))
    }

    @Test
    fun `강제 정지를 못 보내면 전원 스위치를 알려 준다`() {
        session.sendOk = false
        vm.emergencyStop()

        assertEquals(CarViewModel.ESTOP_FAILED, vm.state.value.commandMessage)
    }

    // ── 멈춤 카드·🔁 다시 하기 (#269) ──

    private val obstacle = CarStatus("stopped", "🚧 앞에 장애물이 있어 멈췄어요", reason = "obstacle", retry = true)

    /** vm은 처음 쓸 때 만들어지므로, status를 흘리기 전에 먼저 만들어 듣게 한다 (SharedFlow는 지난 값을 안 줌) */
    private fun connectAndListen() {
        vm.state.value
        connect()
    }

    @Test
    fun `멈춘 까닭을 받으면 카드를 띄우고 다시 하기를 누르면 보내고 닫는다`() {
        connectAndListen()
        session.carStatus.tryEmit(obstacle)

        val notice = vm.state.value.stopNotice!!
        assertEquals("⏸ 멈췄어요 · 장애물", notice.title)
        assertTrue(notice.retryable)

        vm.retryStopped()

        assertEquals(1, session.retries)
        assertEquals(null, vm.state.value.stopNotice)
    }

    @Test
    fun `차가 다시 할 수 없다고 하면 눌러도 보내지 않는다`() {
        connectAndListen()
        session.carStatus.tryEmit(CarStatus("stopped", "강제 정지로 멈췄어요", reason = "estop", retry = false))

        assertFalse(vm.state.value.stopNotice!!.retryable)
        vm.retryStopped()

        assertEquals(0, session.retries)
    }

    @Test
    fun `못 보냈으면 카드를 남겨 다시 누를 수 있다`() {
        connectAndListen()
        session.carStatus.tryEmit(obstacle)
        session.sendOk = false

        vm.retryStopped()

        assertEquals(CarViewModel.SEND_FAILED, vm.state.value.commandMessage)
        assertTrue(vm.state.value.stopNotice != null)
    }

    @Test
    fun `연결이 끊기거나 닫기를 누르면 카드가 사라진다`() {
        connectAndListen()
        session.carStatus.tryEmit(obstacle)
        session.link.value = CarLinkState(LinkState.ERROR, car, "로봇카 응답 없음")
        assertEquals(null, vm.state.value.stopNotice)

        connectAndListen()
        session.carStatus.tryEmit(obstacle)
        vm.dismissStopNotice()
        assertEquals(null, vm.state.value.stopNotice)
        assertEquals(0, session.retries) // 닫기는 로봇카에 아무것도 안 보낸다
    }

    @Test
    fun `멈춰나 강제 정지를 누르면 다시 하기 카드를 닫는다 (팔 담당 의견)`() {
        connectAndListen()
        session.carStatus.tryEmit(obstacle)
        vm.stopCar()
        assertEquals(null, vm.state.value.stopNotice)

        session.carStatus.tryEmit(obstacle)
        vm.emergencyStop()
        assertEquals(null, vm.state.value.stopNotice)
        assertEquals(0, session.retries)
    }

    @Test
    fun `멈춘 지 1분이 지나면 다시 하기를 보내지 않고 카드를 닫는다`() {
        driveVm.state.value // 시험 시계(now)를 쓰는 vm
        connect()
        session.carStatus.tryEmit(obstacle)
        now += CarProtocol.RETRY_VALID_MS

        driveVm.retryStopped()

        assertEquals(0, session.retries)
        assertEquals(null, driveVm.state.value.stopNotice)
        assertEquals(CarViewModel.RETRY_EXPIRED, driveVm.state.value.commandMessage)
    }

    @Test
    fun `낙상 확인 중(checking)에 온 fall_check도 카드를 띄운다`() {
        connectAndListen()
        session.carStatus.tryEmit(CarStatus("checking", "낙상 확인 중이라 멈춤만 받아요", reason = "fall_check", retry = false))

        val notice = vm.state.value.stopNotice!!
        assertFalse(notice.retryable)
        session.carStatus.tryEmit(CarStatus("checking", "카메라로 확인 중"))
        assertEquals(notice, vm.state.value.stopNotice) // 확인 안내가 더 와도 그대로
    }
}
