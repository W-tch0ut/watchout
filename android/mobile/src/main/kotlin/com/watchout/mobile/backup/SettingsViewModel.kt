// ⚙️ 설정 탭의 두뇌 (#110): 백업 내보내기·열어 보기·불러오기, 계정 초기화와 결과 안내 글.

package com.watchout.mobile.backup

import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.viewModelScope
import androidx.lifecycle.viewmodel.initializer
import androidx.lifecycle.viewmodel.viewModelFactory
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/** 설정 화면이 그릴 내용 */
data class SettingsUiState(
    /** 진행 중인 일 ("백업 만드는 중…"). 없으면 null */
    val busy: String? = null,
    /** 끝난 뒤 보여줄 안내 (성공·실패) */
    val message: String? = null,
    /** 열어 본 백업. 불러오기 전에 무엇이 들었는지 보여주고 확인을 받는다 */
    val opened: BackupData? = null,
)

/**
 * 설정 탭의 "두뇌" (#110): 백업 내보내기·불러오기, 계정 초기화.
 * 파일을 읽고 쓰는 일은 화면(안드로이드 파일 선택 창)이 하고, 여기는 글자만 주고받는다.
 * 비밀번호로 열쇠를 만드는 계산이 무거워서(0.3초쯤) [work] 스레드에서 한다.
 */
class SettingsViewModel(
    private val uid: String,
    private val manager: BackupManager,
    private val work: CoroutineDispatcher = Dispatchers.Default,
) : ViewModel() {

    private val _state = MutableStateFlow(SettingsUiState())
    val state: StateFlow<SettingsUiState> = _state.asStateFlow()

    // ── 백업 ──

    /**
     * 백업을 만들어 [write]로 파일에 쓴다.
     * @param write 화면이 고른 파일에 글자를 쓰는 함수 (실패하면 예외)
     */
    fun export(password: CharArray, write: suspend (String) -> Unit) = run("백업 만드는 중…") {
        try {
            val text = withContext(work) { manager.export(uid, password) }
            write(text)
            val withGestures = withContext(work) { manager.open(text, password) }.gesturesJson != null
            if (withGestures) "백업을 저장했어요 ✅" else "백업을 저장했어요 ✅\n(워치가 연결돼 있지 않아 제스처는 빠졌어요)"
        } finally {
            password.fill(' ') // 다 쓴 비밀번호는 메모리에서 지운다
        }
    }

    /** 백업 파일을 열어 내용 요약을 보여준다 (아직 넣지 않는다) */
    fun open(file: String, password: CharArray) = run("백업 여는 중…") {
        try {
            val data = withContext(work) { manager.open(file, password) }
            _state.update { it.copy(opened = data) }
            null
        } finally {
            password.fill(' ')
        }
    }

    /** 열어 본 백업을 지금 계정에 넣는다 */
    fun restoreOpened(onDone: () -> Unit = {}) {
        val data = _state.value.opened ?: return
        _state.update { it.copy(opened = null) }
        run("불러오는 중…") {
            val r = manager.restore(uid, data)
            onDone()
            describe(r)
        }
    }

    fun cancelOpened() = _state.update { it.copy(opened = null) }

    // ── 계정 초기화 · 안내 ──

    /** 계정 초기화 */
    fun reset(onDone: () -> Unit) = run("초기화하는 중…") {
        val r = manager.reset(uid)
        onDone()
        buildString {
            append("초기화했어요. 보호자 ${r.guardiansDeleted}명과 응급 문자를 지웠어요.")
            append(if (r.gesturesCleared) "\n워치 제스처도 지웠어요." else "\n워치가 연결돼 있지 않아 워치 제스처는 그대로예요.")
        }
    }

    fun dismissMessage() = _state.update { it.copy(message = null) }

    // ── 내부 도움 함수 ──

    /** [block]이 돌려준 글자를 안내로 보여준다. 실패하면 이유를 보여준다 */
    private fun run(busy: String, block: suspend () -> String?) {
        if (_state.value.busy != null) return
        _state.update { it.copy(busy = busy, message = null) }
        viewModelScope.launch {
            val message = try {
                block()
            } catch (e: BackupCrypto.BadBackupException) {
                e.reason.message
            } catch (e: Exception) {
                if (isNetwork(e)) "인터넷 연결을 확인해 주세요." else "실패했어요: ${e.message ?: e.javaClass.simpleName}"
            }
            _state.update { it.copy(busy = null, message = message) }
        }
    }

    companion object {
        /** 인터넷 문제로 실패했나 (Firebase·소켓 오류) */
        fun isNetwork(e: Throwable): Boolean = generateSequence(e) { it.cause }.any {
            it is java.io.IOException || it.javaClass.simpleName in setOf("FirebaseNetworkException", "UnknownHostException") ||
                (it.message?.contains("UNAVAILABLE") == true)
        }

        /** 불러오기 결과 안내 글 */
        fun describe(r: RestoreResult): String = buildString {
            append("불러왔어요 ✅\n")
            if (r.nameRestored) append("• 이름: 불러옴\n")
            append("• 응급 문자: ${if (r.smsRestored) "불러옴" else "백업에 없음"}\n")
            append("• 보호자: ${r.guardiansAdded}명 추가")
            if (r.guardiansSkipped > 0) append(" (이미 있거나 넘쳐서 ${r.guardiansSkipped}명 건너뜀)")
            append("\n• 제스처: ")
            append(
                when (r.gesturesRestored) {
                    null -> "백업에 없음"
                    true -> "워치에 넣음"
                    false -> "워치가 연결돼 있지 않아 못 넣음 (워치를 연결하고 다시 불러오세요)"
                },
            )
        }

        /** 불러오기 전 확인 창에 보일 백업 내용 요약 */
        fun summary(d: BackupData): String = buildString {
            append("만든 날: ${SimpleDateFormat("yyyy-MM-dd HH:mm", Locale.KOREA).format(Date(d.createdAtMs))}\n")
            d.name?.let { append("• 이름: $it\n") }
            append("• 응급 문자: ${d.sms.name.ifBlank { "(비어 있음)" }}\n")
            append("• 보호자: ${d.guardians.size}명\n")
            append("• 제스처: ${if (d.gesturesJson == null) "없음" else "있음"}")
        }

        fun factory(uid: String, manager: BackupManager): ViewModelProvider.Factory = viewModelFactory {
            initializer { SettingsViewModel(uid, manager) }
        }
    }
}
