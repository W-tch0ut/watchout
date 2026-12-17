// 🚗 로봇카 화면의 두뇌: 찾기·연결·끊기·다시 시도, 📣 이리 와 · ✋ 멈춰 · 🎮 다른 명령, 🕹 조이스틱 조종, 개발용 낙상 시험
// (#78·#124·#139·#141·#205).
// CarSession(연결 약속)과 ServiceCarSession(실제: CarConnectionService), DriveUiState·CarUiState(화면에 그릴 것), CarViewModel.
package com.watchout.mobile.car

import android.content.Context
import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.viewModelScope
import androidx.lifecycle.viewmodel.initializer
import androidx.lifecycle.viewmodel.viewModelFactory
import com.watchout.gesture.CarButton
import com.watchout.mobile.activity.ActivityLog
import com.watchout.mobile.activity.ActivityOrigin
import com.watchout.gesture.CarButtons
import com.watchout.gesture.CarCommand
import com.watchout.gesture.CarInfo
import com.watchout.gesture.CarProtocol
import com.watchout.gesture.CarStatus
import com.watchout.gesture.LinkState
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.emptyFlow
import kotlinx.coroutines.flow.launchIn
import kotlinx.coroutines.flow.onEach
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch

// ── 로봇카 연결 약속 (실제·가짜) ──

/** 로봇카 연결을 켜고 끄는 "약속". 실제는 [ServiceCarSession], 테스트는 가짜 */
interface CarSession {
    val link: StateFlow<CarLinkState>
    val events: StateFlow<List<String>>
    fun connect(car: CarInfo)
    fun disconnect()

    /**
     * 폰 버튼으로 로봇카에 명령 (#124, 📣 이리 와 · ✋ 멈춰). 메시지 형식(#34)은 그대로, `source:"button"`.
     * 워치 빛 신호도 함께 맞춘다 (#125). 로봇카로 보냈으면 true.
     */
    fun sendCommand(cmd: CarCommand): Boolean

    /**
     * 🐶 물어와 (2026-12-15 사용자 결정): `grab remote`를 보내되(차 쪽 물어와 도구의 신호) 기록에는 "물어와"로 남기고,
     * 이리 와처럼 워치(없으면 폰) 빛 신호를 켠다 → 차가 빛으로 주인을 찾은 뒤 인형을 가져온다.
     * 기본은 그냥 명령만 보낸다 (시험용 가짜).
     */
    fun sendFetchGame(): Boolean = sendCommand(CarButtons.FETCH_GAME.command)

    /**
     * 바로 앞 [sendCommand]·[sendFetchGame]이 연결 문제가 아니라 폰이 일부러 막아서 못 보냈으면 그 까닭
     * ("물어와 중이라 안 보냈어요" 등, #300). 보냈거나 연결 문제면 null (#325: 전에는 늘 "연결을 확인해 주세요"가 떴다)
     */
    fun lastBlockReason(): String? = null

    /** 이 로봇카에 저장한 MQTT 아이디·비밀번호 (#189). 없으면 null */
    fun savedLogin(car: CarInfo): CarLogin?

    /** 이 로봇카의 MQTT 아이디·비밀번호를 저장한다 (#189). 다음 연결부터 쓴다 */
    fun saveLogin(car: CarInfo, login: CarLogin)

    /** 조이스틱 조종 한 번 (#205, QoS 0, 기록 안 남김). 로봇카로 보냈으면 true */
    fun sendDrive(speed: DriveSpeed): Boolean = false

    /** 조이스틱에서 손을 뗐다: 멈춤 (QoS 1, 기록·빛 신호는 건드리지 않음). 보냈으면 true */
    fun sendDriveStop(): Boolean = false

    /**
     * 조종 시작·끝 (#281). 기록에 [line] 한 줄을 남기고, 조종 중에는 로봇카의 움직임·멈춤 답을 기록하지 않게 한다
     * ([CarHub.driving]). [line]이 null이면 기록 없이 바꾸기만 한다.
     */
    fun setDriveMode(on: Boolean, line: String?) {}

    /** 🛑 강제 정지 (무엇을 하든 멈춤 + 팔 멈춤). 로봇카로 보냈으면 true */
    fun emergencyStop(): Boolean = sendCommand(CarCommand.STOP)

    /** 이 로봇카의 소리 안내가 켜져 있나 (앱 🔊/🔇, 저장한 값) */
    fun speakerOn(car: CarInfo): Boolean = true

    /** 이 로봇카의 소리 크기 (%, 저장한 값, #254) */
    fun speakerVolume(car: CarInfo): Int = CarProtocol.SPEAKER_VOLUME_DEFAULT

    /** 로봇카 소리 안내 켜기·끄기·크기. 로봇카로 보냈으면 true (못 보냈어도 설정은 저장해 다음 연결 때 보낸다) */
    fun setSpeaker(on: Boolean, volume: Int): Boolean = false

    /** 로봇카 status 하나하나 (#205, 같은 값이 다시 와도 흘러온다) */
    val carStatus: Flow<CarStatus> get() = emptyFlow()

    /** 🔁 다시 하기 (#269): 로봇카가 멈춘 일을 처음부터 다시. 로봇카로 보냈으면 true */
    fun sendRetry(): Boolean = false

    /** 🛑 강제 정지 뒤 아직 안 풀렸다고 보나 (#301, [CarHub.estopped]) */
    val estopped: StateFlow<Boolean> get() = MutableStateFlow(false)

    /**
     * 🔓 강제 정지 풀기 (#301). 차는 사람이 새로 시킨 명령을 받으면 잠금을 푸니, 움직이지 않는 조이스틱 한 번
     * (`drive` 0·0·0, `source:"button"`)을 보낸다. 차가 `resume`을 알게 되면(#299) 그것으로 바꾼다. 보냈으면 true
     */
    fun releaseEstop(): Boolean = false
}

/** [CarConnectionService]를 켜고 끄고, 상태는 [CarHub]에서 본다 */
class ServiceCarSession(context: Context) : CarSession {
    private val app = context.applicationContext
    private val logins: CarLoginStore = PrefsCarLoginStore(app)
    override fun savedLogin(car: CarInfo): CarLogin? = logins.get(car.id)
    override fun saveLogin(car: CarInfo, login: CarLogin) = logins.save(car.id, login)
    override val link: StateFlow<CarLinkState> = CarHub.link
    override val events: StateFlow<List<String>> = CarHub.events
    override fun connect(car: CarInfo) = CarConnectionService.connect(app, car)
    override fun disconnect() = CarConnectionService.disconnect(app)
    /** 바로 앞 명령이 막힌 까닭 ([lastBlockReason]) */
    @Volatile private var blockReason: String? = null

    override fun lastBlockReason(): String? = blockReason

    override fun sendCommand(cmd: CarCommand): Boolean {
        val json = CarProtocol.command(cmd, CarButtons.SOURCE, gesture = null, ts = System.currentTimeMillis())
        val result = PhoneCarCommands.send(app, json)
        blockReason = result.watchWhy
        record("📱 ${cmd.label}" + result.note, result == ForwardResult.SENT) // 막힌 까닭도 그대로 (#300)
        return result == ForwardResult.SENT
    }

    override fun sendFetchGame(): Boolean {
        val json = CarProtocol.fetchGame(CarButtons.SOURCE, System.currentTimeMillis())
        val result = PhoneCarCommands.sendWithBeacon(app, json)
        blockReason = result.watchWhy
        val what = if (result == ForwardResult.SENT) " (빛으로 주인 찾고 인형 가져오기)" else result.note
        record("📱 ${CarButtons.FETCH_GAME.title}$what", result == ForwardResult.SENT)
        return result == ForwardResult.SENT
    }

    override fun sendDrive(speed: DriveSpeed): Boolean = CarConnectionService.forwardDrive(
        CarProtocol.drive(speed.vx, speed.vy, speed.wz, CarButtons.SOURCE, System.currentTimeMillis()),
    )

    override fun sendDriveStop(): Boolean = CarConnectionService.forwardCommand(
        CarProtocol.command(CarCommand.STOP, CarButtons.SOURCE, gesture = null, ts = System.currentTimeMillis()),
    ) == ForwardResult.SENT

    override fun setDriveMode(on: Boolean, line: String?) {
        CarHub.driving = on
        line?.let(CarHub::log)
    }

    override val carStatus: Flow<CarStatus> = CarHub.carStatus

    override val estopped: StateFlow<Boolean> = CarHub.estopped

    override fun releaseEstop(): Boolean {
        val result = CarConnectionService.forwardCommand(
            CarProtocol.drive(0.0, 0.0, 0.0, CarButtons.SOURCE, System.currentTimeMillis()),
        )
        record("📱 🔓 강제 정지 풀기" + result.note, result == ForwardResult.SENT)
        return result == ForwardResult.SENT
    }

    override fun sendRetry(): Boolean {
        val result = CarConnectionService.forwardCommand(
            CarProtocol.retry(CarButtons.SOURCE, System.currentTimeMillis()),
        )
        record("📱 🔁 다시 하기" + result.note, result == ForwardResult.SENT)
        return result == ForwardResult.SENT
    }

    override fun emergencyStop(): Boolean {
        val json = CarProtocol.emergencyStop(CarButtons.SOURCE, System.currentTimeMillis())
        val sent = CarConnectionService.forwardEmergencyStop(json)
        PhoneCarCommands.stopBeacon(app) // 빛 신호도 끈다 (멈춤과 같게)
        record("📱 🛑 강제 정지" + if (sent) "" else " (로봇카 연결 안 됨)", sent)
        return sent
    }

    /** 🚗 최근 일에 남기고 보호자 활동 기록(#302)에도 남긴다 */
    private fun record(line: String, sent: Boolean) {
        CarHub.log(line)
        ActivityLog.record(app, ActivityOrigin.PHONE, line, sent)
    }

    override fun speakerOn(car: CarInfo): Boolean = SpeakerPrefs.isOn(app, car.id)

    override fun speakerVolume(car: CarInfo): Int = SpeakerPrefs.volume(app, car.id)

    override fun setSpeaker(on: Boolean, volume: Int): Boolean {
        val sent = CarConnectionService.setSpeaker(app, on, volume)
        val what = if (on) "🔊 로봇카 소리 켬 · $volume%" else "🔇 로봇카 소리 끔"
        CarHub.log(what + if (sent) "" else " (연결되면 보내요)")
        return sent
    }
}

// ── 화면 상태와 두뇌 ──

/**
 * 🕹 조이스틱 칸에 그릴 것 (#205).
 * @property unlock 열려 있나·왜 열렸나 ([DriveControl])
 * @property blocked 장애물에 막혀 지금 앞으로 못 가나 (빨간 알림)
 * @property message 안내 한 줄 (잠긴 까닭, 낙상 뒤 열림 등). 없으면 null
 */
data class DriveUiState(
    val unlock: DriveUnlock = DriveUnlock.LOCKED,
    val blocked: Boolean = false,
    val message: String? = null,
) {
    val unlocked: Boolean get() = unlock != DriveUnlock.LOCKED
}

/** 로봇카 화면이 그릴 내용 */
data class CarUiState(
    val scanning: Boolean = false,
    val cars: List<CarInfo> = emptyList(),
    /** 찾기 결과 안내 ("2대 찾았어요" 등). 아직 안 찾았으면 null */
    val scanMessage: String? = null,
    /** 폰 ↔ 로봇카 연결 */
    val link: CarLinkState = CarLinkState(),
    /** 최근 일 (워치 제스처 → 명령, 낙상 등) */
    val events: List<String> = emptyList(),
    /** 로봇카 명령 버튼(📣 이리 와 · ✋ 멈춰 #124, 🎮 다른 명령)을 누른 결과 안내. 누르기 전에는 null */
    val commandMessage: String? = null,
    /** [commandMessage]를 정할 때마다 1씩 는다. 같은 안내가 다시 와도 화면이 또 띄울 수 있게 (#254) */
    val commandSeq: Long = 0,
    /** 로봇카 비밀번호 팝업에서 [연결]을 눌렀는데 입력이 잘못됐을 때 (#189) */
    val loginError: String? = null,
    /** 로봇카 비밀번호 팝업을 [나중에]로 닫았나. 차가 다시 거절하면 다시 뜬다 */
    val loginDismissed: Boolean = false,
    /** 🕹 조이스틱 조종 (#205) */
    val drive: DriveUiState = DriveUiState(),
    /** 로봇카 소리 안내가 켜져 있나 (🔊/🔇) */
    val speakerOn: Boolean = true,
    /** 로봇카 소리 크기 (%, 5~100, #254) */
    val speakerVolume: Int = CarProtocol.SPEAKER_VOLUME_DEFAULT,
    /** 로봇카가 하던 일을 멈춘 까닭 + 🔁 다시 하기 카드 (#269). 없으면 null */
    val stopNotice: StopNotice? = null,
    /** 🛑 강제 정지 뒤 아직 안 풀렸다고 보나 (#301): 빨간 띠와 [🔓 풀기] */
    val estopped: Boolean = false,
) {
    /** 로봇카 비밀번호 팝업을 띄울까 (#189) */
    val showLogin: Boolean get() = link.loginPrompt != null && link.car != null && !loginDismissed

    /** 폰 버튼으로 로봇카에 명령을 보낼 수 있나 (연결됐을 때만) */
    val canCommand: Boolean get() = link.state == LinkState.CONNECTED
}

/**
 * 로봇카 화면의 "두뇌".
 * 폰이 Wi-Fi로 로봇카를 찾아 직접 연결한다. 워치는 폰을 통해 명령을 보내고, 연결 상태만 본다.
 */
class CarViewModel(
    private val finder: CarFinder,
    private val session: CarSession,
    private val clock: () -> Long = System::currentTimeMillis,
) : ViewModel() {

    private val _state = MutableStateFlow(CarUiState())
    val state: StateFlow<CarUiState> = _state.asStateFlow()

    // 🕹 조이스틱 조종 (#205). init에서 쓰므로 init보다 먼저 만든다
    private val drive = DriveControl(clock)

    /** 지금 손가락 입력 (화면이 바뀔 때마다 알려 준다) */
    private var driveInput = DriveInput()

    /** 손가락이 닿아 있는 동안 [DriveControl.SEND_EVERY_MS]마다 drive를 보내는 일 */
    private var sendJob: Job? = null

    /** 열려 있는 동안 1초마다 "오래 안 만졌나·막힘이 풀렸나"를 다시 보는 일 */
    private var watchJob: Job? = null

    /** drive를 보내고 있나 (손을 떼면 멈춤을 보낸다) */
    private var driving = false

    /** 멈춤 카드를 [CarProtocol.RETRY_VALID_MS] 뒤 닫는 일 (#269) */
    private var noticeJob: Job? = null

    init {
        session.link.onEach { l ->
            _state.update {
                // 차가 새로 거절했으면(다시 시도 뒤 등) 닫았던 팝업을 다시 띄운다
                val newPrompt = l.loginPrompt != null && it.link.loginPrompt == null
                val speaker = l.car?.let(session::speakerOn) ?: it.speakerOn
                val volume = l.car?.let(session::speakerVolume) ?: it.speakerVolume
                // 연결이 끊기면 멈춤 카드도 닫는다 (#269): 다시 붙으면 차가 지금 까닭을 다시 알려 준다
                val notice = it.stopNotice.takeIf { l.state == LinkState.CONNECTED }
                it.copy(link = l, loginDismissed = it.loginDismissed && !newPrompt, speakerOn = speaker, speakerVolume = volume, stopNotice = notice)
            }
            if (l.state != LinkState.CONNECTED && drive.unlock != DriveUnlock.LOCKED) {
                endDriving(LOCK_DISCONNECTED) // 연결이 끊기면 조이스틱도 잠근다 (#205)
            }
        }.launchIn(viewModelScope)
        session.events.onEach { e -> _state.update { it.copy(events = e) } }.launchIn(viewModelScope)
        session.estopped.onEach { e -> _state.update { it.copy(estopped = e) } }.launchIn(viewModelScope)
        session.carStatus.onEach { s ->
            if (drive.onCarState(s.state, driving)) refreshDrive()
            val before = _state.value.stopNotice
            _state.update { it.copy(stopNotice = StopNotice.next(it.stopNotice, s, clock())) } // #269
            val after = _state.value.stopNotice
            if (after != null && after !== before) expireStopNotice(after)
        }.launchIn(viewModelScope)
    }

    // ── 찾기·연결 ──

    fun scan() {
        if (_state.value.scanning) return
        _state.update { it.copy(scanning = true, scanMessage = "로봇카를 찾는 중… (4초)") }
        viewModelScope.launch {
            val found = try {
                finder.scan()
            } catch (ce: CancellationException) {
                throw ce
            } catch (e: Exception) {
                null
            }
            _state.update {
                it.copy(
                    scanning = false,
                    cars = found.orEmpty(),
                    scanMessage = when {
                        found == null -> "찾지 못했어요. Wi-Fi에 연결돼 있나요?"
                        found.isEmpty() -> "찾지 못했어요. 로봇카(데모 PC)가 켜져 있고 같은 Wi-Fi인가요?"
                        else -> "${found.size}대 찾았어요. 눌러서 연결해요"
                    },
                )
            }
        }
    }

    /** 폰이 이 로봇카에 연결한다 */
    fun connect(car: CarInfo) = session.connect(car)

    fun disconnect() = session.disconnect()

    /** 연결이 안 될 때 [다시 시도] (#138): 같은 로봇카로 연결을 새로 만든다. 연결돼 있으면 아무것도 안 한다 */
    fun retry() {
        val link = _state.value.link
        if (link.state == LinkState.CONNECTED) return
        link.car?.let(session::connect)
    }

    // ── 로봇카 비밀번호 (#189, 차 쪽 #135) ──

    /** 팝업에 미리 채울 아이디 (저장한 것). 비밀번호는 미리 채우지 않는다 */
    fun savedLoginUser(): String = _state.value.link.car?.let(session::savedLogin)?.user.orEmpty()

    /**
     * 팝업의 [연결]: 입력을 검사하고, 맞으면 이 로봇카에 저장한 뒤 바로 다시 연결한다.
     * @return 저장하고 연결을 시작했으면 true (팝업을 닫아도 됨)
     */
    fun submitLogin(user: String, password: String): Boolean {
        val car = _state.value.link.car ?: return false
        CarLogin.validate(user, password)?.let { error ->
            _state.update { it.copy(loginError = error) }
            return false
        }
        session.saveLogin(car, CarLogin(user.trim(), password))
        _state.update { it.copy(loginError = null, loginDismissed = false) }
        session.connect(car)
        return true
    }

    /** 팝업의 [나중에]: 닫기만 한다. [다시 시도]를 눌러 차가 또 거절하면 다시 뜬다 */
    fun dismissLogin() = _state.update { it.copy(loginDismissed = true, loginError = null) }

    // ── 명령 버튼 ──

    /** 명령 버튼 결과 안내를 정한다. 화면은 문제일 때만([isProblem]) 잠깐 띄운다 (#254) */
    private fun tell(message: String, closeStopNotice: Boolean = false) {
        _state.update {
            it.copy(
                commandMessage = message,
                commandSeq = it.commandSeq + 1,
                stopNotice = if (closeStopNotice) null else it.stopNotice,
            )
        }
    }

    /** 📣 이리 와 (#124): 로봇카가 사용자에게 온다. 워치가 연결돼 있으면 워치도 깜빡인다 (#125) */
    fun callCar() {
        if (!_state.value.canCommand) {
            tell(NOT_CONNECTED)
            return
        }
        val message = if (session.sendCommand(CarCommand.APPROACH)) {
            "📣 불렀어요. 워치를 로봇카 쪽으로 보여 주면 더 잘 찾아요"
        } else {
            failedMessage()
        }
        tell(message)
    }

    /**
     * 🛑 강제 정지: 무엇을 하든(집 가기·가져오기·팔·조이스틱) 멈춘다. 연결이 안 돼 있어도 일단 보내 본다.
     * 조이스틱도 잠근다.
     */
    fun emergencyStop() {
        if (drive.unlock != DriveUnlock.LOCKED) endDriving()
        val sent = session.emergencyStop()
        val message = if (sent) "🛑 강제 정지했어요 · 풀려면 [🔓 풀기]를 누르거나 버튼으로 새로 시켜 주세요" else ESTOP_FAILED
        // 사람이 멈췄으니 다시 하기 카드는 닫는다 (#269, 못 보냈어도: 멈추려는 사람에게 다시 하기를 내밀지 않음)
        tell(message, closeStopNotice = true)
    }

    /**
     * 🔓 강제 정지 풀기 (#301). 강제 정지 뒤 차는 사람이 새로 시킬 때까지 보호자 조종·팔 이동 부탁·자동 집 복귀를 받지 않는다.
     * 다른 명령을 보내도 풀리지만, 움직이지 않고 풀기만 하는 버튼이다. 풀리면 [CarHub.estopped]가 false가 돼 띠가 사라진다.
     */
    fun releaseEstop() {
        if (!_state.value.canCommand) {
            tell(NOT_CONNECTED)
            return
        }
        tell(if (session.releaseEstop()) "🔓 강제 정지를 풀었어요" else SEND_FAILED)
    }

    /** 🔊/🔇 로봇카 소리 안내 켜기·끄기 */
    fun toggleSpeaker() = setSpeakerOn(!_state.value.speakerOn)

    /** 소리 창의 켜기·끄기 스위치 (#254). 크기는 그대로 */
    fun setSpeakerOn(on: Boolean) {
        session.setSpeaker(on, _state.value.speakerVolume)
        _state.update { it.copy(speakerOn = on) }
    }

    /**
     * 소리 창의 크기 막대 (#254). 막대에서 손을 뗄 때 한 번 부른다(끄는 동안 메시지를 쏟아 내지 않게).
     * 꺼 둔 채 크기를 고르면 켠다: 크기를 고른 사람은 소리를 듣고 싶은 것이다.
     * 5% 단위, 5~100으로 맞춘다 ([CarProtocol.speakerVolumeStep]).
     */
    fun setSpeakerVolume(volume: Int) {
        val v = CarProtocol.speakerVolumeStep(volume)
        session.setSpeaker(true, v)
        _state.update { it.copy(speakerOn = true, speakerVolume = v) }
    }

    /**
     * 멈춤 카드의 [🔁 다시 하기] (#269). 차가 멈춘 일을 처음부터 다시 한다.
     * 차는 출발 전에 연결·강제 정지 풀림·앞 장애물·팔 멈춤을 다시 보고, 안 되면 status로 까닭을 알려 준다.
     * 보냈으면 카드를 닫는다 (차가 다시 멈추면 새 카드가 뜬다).
     */
    fun retryStopped() {
        val notice = _state.value.stopNotice ?: return
        if (!notice.retryable) return
        if (notice.expired(clock())) {
            tell(RETRY_EXPIRED, closeStopNotice = true)
            return
        }
        if (!_state.value.canCommand) {
            tell(NOT_CONNECTED)
            return
        }
        val sent = session.sendRetry()
        // 보냈으면 카드를 닫고, 못 보냈으면 다시 누를 수 있게 둔다
        tell(if (sent) "🔁 다시 하라고 했어요" else SEND_FAILED, closeStopNotice = sent)
    }

    /** 멈춤 카드 [닫기] (#269). 로봇카에는 아무것도 보내지 않는다 */
    fun dismissStopNotice() = _state.update { it.copy(stopNotice = null) }

    /** [CarProtocol.RETRY_VALID_MS] 뒤 이 카드가 아직 떠 있으면 닫는다 (#269) */
    private fun expireStopNotice(notice: StopNotice) {
        noticeJob?.cancel()
        noticeJob = viewModelScope.launch {
            delay(CarProtocol.RETRY_VALID_MS)
            _state.update { if (it.stopNotice === notice) it.copy(stopNotice = null) else it }
        }
    }

    /**
     * ✋ 멈춰 (#124). 멈춤은 가장 먼저(CLAUDE.md): 연결 상태를 따지기 전에 일단 보낸다.
     * 로봇카에 못 갔어도 워치 빛 신호는 끈다 ([PhoneCarCommands]).
     */
    /** 못 보냈을 때 안내: 폰이 일부러 막았으면 그 까닭, 아니면 연결 확인 (#325) */
    private fun failedMessage(): String = session.lastBlockReason()?.let { "⏳ $it" } ?: SEND_FAILED

    fun stopCar() {
        val sent = session.sendCommand(CarCommand.STOP)
        val message = when {
            sent -> "✋ 멈추라고 했어요"
            !_state.value.canCommand -> NOT_CONNECTED
            else -> SEND_FAILED
        }
        // 사람이 멈췄으니 다시 하기 카드는 닫는다 (#269)
        tell(message, closeStopNotice = true)
    }

    /**
     * 버튼 판의 아무 버튼 ([CarButtons], 🎮 다른 명령). 이리 와·멈춰는 위 두 함수로 보내서
     * 멈춤 우선·워치 빛 안내 문구가 버튼 위치와 상관없이 같다.
     */
    fun press(button: CarButton) {
        when (button.command) {
            CarCommand.STOP -> return stopCar()
            CarCommand.APPROACH -> return callCar()
            else -> Unit
        }
        if (!_state.value.canCommand) {
            tell(NOT_CONNECTED)
            return
        }
        val sent = if (button === CarButtons.FETCH_GAME) session.sendFetchGame() else session.sendCommand(button.command)
        val message = when {
            !sent -> failedMessage()
            button === CarButtons.FETCH_GAME -> FETCH_GAME_SENT
            else -> "${button.title} 보냈어요"
        }
        tell(message)
    }

    // ── 🕹 조이스틱 조종 (#205) ──

    /** 🎮 조종 시작: 조이스틱을 연다. 로봇카에 연결돼 있어야 한다 */
    fun startDriving() {
        if (!_state.value.canCommand) {
            _state.update { it.copy(drive = it.drive.copy(message = NOT_CONNECTED)) }
            return
        }
        val wasUnlocked = drive.isUnlocked()
        drive.startManual()
        if (!wasUnlocked) session.setDriveMode(true, DRIVE_STARTED_LOG)
        refreshDrive(MANUAL_UNLOCKED)
        watchDrive()
    }

    /** 조종 끝: 움직이는 중이면 멈추고 잠근다 */
    fun endDriving(message: String? = null) {
        stopSending()
        val wasUnlocked = drive.isUnlocked()
        drive.lock()
        if (wasUnlocked) session.setDriveMode(false, driveEndedLog(message))
        refreshDrive(message)
    }

    /**
     * 화면이 손가락 입력을 알려 준다 (조이스틱을 움직일 때·회전 버튼을 누르고 뗄 때).
     * 무언가 누르기 시작하면 보내기를 시작하고, 모두 떼면 멈춤을 보낸다.
     */
    fun setDriveInput(input: DriveInput) {
        driveInput = input
        if (input.idle) {
            stopSending()
            return
        }
        drive.touched()
        if (sendJob?.isActive == true) return
        if (!drive.isUnlocked()) {
            refreshDrive(LOCKED_HINT)
            return
        }
        sendJob = viewModelScope.launch {
            while (isActive) {
                val speed = drive.speedFor(driveInput) ?: break // 잠겼다 (오래 안 만짐 등)
                driving = session.sendDrive(speed) || driving
                refreshDrive()
                delay(DriveControl.SEND_EVERY_MS)
            }
            stopSending()
            refreshDrive()
        }
    }

    /** 보내기를 멈추고, 보내던 중이었으면 로봇카에 멈춤을 보낸다 (멈춤은 QoS 1로 확실히) */
    private fun stopSending() {
        sendJob?.cancel()
        sendJob = null
        if (driving) {
            driving = false
            session.sendDriveStop()
        }
    }

    /** 열려 있는 동안 1초마다 화면을 다시 그려 저절로 잠김·막힘 풀림을 보여 준다 */
    private fun watchDrive() {
        if (watchJob?.isActive == true) return
        watchJob = viewModelScope.launch {
            while (isActive) {
                delay(WATCH_EVERY_MS)
                val wasUnlocked = _state.value.drive.unlocked
                val unlocked = drive.isUnlocked()
                if (wasUnlocked && !unlocked) {
                    stopSending()
                    session.setDriveMode(false, driveEndedLog(AUTO_LOCKED))
                    refreshDrive(AUTO_LOCKED)
                    break
                }
                refreshDrive()
            }
        }
    }

    /** [DriveControl] 상태를 화면 상태로 옮긴다. [message]를 주면 안내 줄을 바꾼다 */
    private fun refreshDrive(message: String? = null) {
        val unlock = if (drive.isUnlocked()) drive.unlock else DriveUnlock.LOCKED
        _state.update {
            it.copy(
                drive = DriveUiState(
                    unlock = unlock,
                    blocked = unlock != DriveUnlock.LOCKED && drive.forwardBlocked(),
                    message = message ?: it.drive.message,
                ),
            )
        }
    }

    override fun onCleared() {
        stopSending() // 화면이 사라질 때 움직이던 로봇카를 세운다
        if (drive.isUnlocked()) session.setDriveMode(false, null) // 기록 빼기를 풀어 둔다
        super.onCleared()
    }

    companion object {
        // 🕹 조이스틱 안내 (#205)
        const val MANUAL_UNLOCKED = "조이스틱으로 움직여요. 1분 동안 안 만지면 다시 잠겨요"
        const val LOCKED_HINT = "🔒 잠겨 있어요. 🎮 조종 시작을 누른 뒤 움직여 주세요"
        const val AUTO_LOCKED = "🔒 한동안 안 만져서 조이스틱을 잠갔어요"
        const val LOCK_DISCONNECTED = "🔒 로봇카 연결이 끊겨 조이스틱을 잠갔어요"

        // 조종 기록 (#281): 조종 중에는 시작·끝·장애물만 남긴다
        const val DRIVE_STARTED_LOG = "🎮 조종 시작"
        const val DRIVE_ENDED_LOG = "🔒 조종 끝"

        /** 조종 끝 기록 한 줄: 저절로 잠겼거나 끊겼으면 까닭을 붙인다 */
        fun driveEndedLog(reason: String?): String = when (reason) {
            AUTO_LOCKED -> "$DRIVE_ENDED_LOG (1분 동안 안 만짐)"
            LOCK_DISCONNECTED -> "$DRIVE_ENDED_LOG (연결 끊김)"
            else -> DRIVE_ENDED_LOG
        }
        private const val WATCH_EVERY_MS = 1_000L

        /** 명령 버튼 안내: 연결 전에 눌렀을 때, 보내지 못했을 때 */
        const val FETCH_GAME_SENT = "🐶 물어와 보냈어요. 빛 신호로 주인을 찾은 뒤 인형을 가져와요"
        const val NOT_CONNECTED = "로봇카에 연결된 뒤에 눌러 주세요"
        const val SEND_FAILED = "보내지 못했어요. 로봇카 연결을 확인해 주세요"
        const val RETRY_EXPIRED = "멈춘 지 오래돼 다시 할 수 없어요. 버튼으로 새로 시켜 주세요"
        const val ESTOP_FAILED = "🛑 로봇카에 연결되지 않아 못 보냈어요 · 급하면 로봇카 전원 스위치를 꺼 주세요"

        /**
         * 화면에 띄워야 하는 명령 결과인가 (못 보냄·연결 안 됨·강제 정지 실패). "보냈어요" 같은 성공 안내는
         * 버튼 밑에 적지 않는다 (2026-12-11 사용자 결정, #254)
         */
        fun isProblem(message: String?): Boolean = message == NOT_CONNECTED || message == SEND_FAILED || message == ESTOP_FAILED

        fun factory(finder: CarFinder, session: CarSession): ViewModelProvider.Factory =
            viewModelFactory { initializer { CarViewModel(finder, session) } }
    }
}
