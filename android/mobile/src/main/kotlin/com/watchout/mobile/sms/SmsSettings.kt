// 응급 문자에 들어갈 내 정보와 문자 본문 만들기 (#78).
// SmsSettings(이름·주소·참고), SmsTemplate(본문, demo/alert.py와 같은 모양), SmsSettingsStore·PrefsSmsSettingsStore(폰 안 저장).
package com.watchout.mobile.sms

import android.content.Context
import androidx.core.content.edit
import java.time.LocalDateTime
import java.time.format.DateTimeFormatter
import java.util.Locale

/**
 * 응급 문자에 들어갈 내 정보. 지금은 폰 안에만 저장한다 (나중에 Firestore로 옮겨 로봇카·서버가 읽게 한다).
 *
 * @property name 이름 (문자의 "대상")
 * @property address 주소 (119·보호자가 찾아올 곳)
 * @property note 참고 사항 (복용 약, 지병 등. 비워도 된다)
 */
data class SmsSettings(
    val name: String = "",
    val address: String = "",
    val note: String = "",
)

/**
 * 응급 문자 본문 만들기. 로봇카가 쓰러짐을 확정하면 폰이 이 문자를 보호자에게 보낸다 (#78).
 * 데모 로봇카의 119 시뮬레이션 기록(demo/alert.py의 compose_message)과 같은 모양이다.
 * 한쪽을 바꾸면 다른 쪽도 맞춘다. 사진은 문자로 보내지 않고 보호자 앱에서만 본다.
 */
object SmsTemplate {
    const val MAX_NAME = 20
    const val MAX_ADDRESS = 100
    const val MAX_NOTE = 100
    private const val MAX_TEXT = 1000 // 문자 본문 제한
    const val PHOTO_LINE = "사진은 WatchOut 앱 보호자 모드에서 확인하세요."
    private val TIME = DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss")

    /** 갤럭시 워치 기본 낙상 감지로 시작됐을 때 "상황" 줄 앞부분 (#45. 충격값이 없다) */
    const val SAMSUNG_TRIGGER = "갤럭시 워치 낙상 감지, 30초간 응답 없음"

    /** 워치 "쿵!" 뒤 로봇카가 보러 가서 쓰러짐을 확인했을 때 (#45) */
    const val CHECK_TRIGGER = "워치에 큰 충격(쿵)이 있어 로봇카가 보러 감"

    /** 첫 줄: 로봇카 카메라로 쓰러짐을 확인했을 때 */
    const val CONFIRMED_HEADER = "[WatchOut] 낙상사고가 일어났습니다."

    /** 첫 줄: 로봇카가 확인하러 가지 못한 낙상 의심 (#224) */
    const val UNCHECKED_HEADER = "[WatchOut] 낙상이 의심됩니다. 로봇카가 확인하지 못했어요."

    /** "상황" 줄 끝: 로봇카가 확인하러 가지 못함 (#224) */
    const val UNCHECKED_BY = "로봇카에 연결되지 않아 카메라로 확인하지 못함"

    /**
     * @param trigger "상황" 줄 앞부분. null이면 "워치 충격 Xg, 10초간 응답 없음"
     * @param header 첫 줄 ([CONFIRMED_HEADER] 또는 [UNCHECKED_HEADER])
     */
    fun compose(
        s: SmsSettings,
        time: LocalDateTime,
        impactG: Float,
        confirmedBy: String,
        moving: Boolean?,
        trigger: String? = null,
        header: String = CONFIRMED_HEADER,
    ): String {
        val lines = mutableListOf(
            header,
            "- 대상: ${s.name.ifBlank { "(이름 없음)" }}",
            "- 시각: ${time.format(TIME)}",
            "- 장소: ${s.address.ifBlank { "(주소 없음)" }}",
            "- 상황: ${trigger ?: "워치 충격 ${String.format(Locale.ROOT, "%.1f", impactG)}g, 10초간 응답 없음"}, $confirmedBy",
        )
        if (moving != null) lines += "- 움직임: ${if (moving) "있음" else "없음"}"
        if (s.note.isNotBlank()) lines += "- 참고: ${s.note}"
        lines += PHOTO_LINE
        return lines.joinToString("\n").take(MAX_TEXT)
    }

    /** 화면 미리보기용 예시 문자 */
    fun preview(s: SmsSettings, now: LocalDateTime): String =
        compose(s, now, impactG = 3.2f, confirmedBy = "로봇카 카메라로 쓰러짐 확인", moving = false)
}

/** 문자 설정 저장소의 "약속". 테스트에서는 메모리에 저장하는 가짜를 쓴다 */
interface SmsSettingsStore {
    fun load(): SmsSettings
    fun save(settings: SmsSettings)
}

/** 폰 안(앱 전용 저장소)에 저장한다. 앱 백업에서는 빠진다(data_extraction_rules.xml) */
class PrefsSmsSettingsStore(context: Context) : SmsSettingsStore {
    private val prefs = context.getSharedPreferences("sms_settings", Context.MODE_PRIVATE)

    override fun load() = SmsSettings(
        name = prefs.getString("name", "").orEmpty(),
        address = prefs.getString("address", "").orEmpty(),
        note = prefs.getString("note", "").orEmpty(),
    )

    override fun save(settings: SmsSettings) = prefs.edit {
        putString("name", settings.name)
        putString("address", settings.address)
        putString("note", settings.note)
    }
}
