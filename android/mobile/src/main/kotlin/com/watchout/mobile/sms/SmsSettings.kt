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

    /** "상황" 줄 끝: 로봇카가 갔지만 카메라로 판단하지 못함 (`checked:false`, #257) */
    const val UNJUDGED_BY = "로봇카가 카메라로 판단하지 못함"

    /** 첫 줄: 시험 버튼으로 시작한 낙상이 확정됐을 때 (#257). 보호자가 진짜 응급으로 알지 않게 */
    const val TEST_HEADER = "[WatchOut 테스트] 낙상 테스트입니다. 실제 상황이 아니에요."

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

/**
 * 폰 안(앱 전용 저장소)에 **계정마다 따로** 저장한다 (#257). 앱 백업에서는 빠진다(data_extraction_rules.xml).
 * 전에는 폰에 하나라서 다른 환자로 로그인하면 앞사람 이름·주소·참고(약)가 응급 문자에 들어갔다.
 * 옛 값(계정 구분 없음)은 처음 읽는 계정으로 한 번 옮기고 지운다 (업데이트 뒤 처음 쓰는 사람은 대개 같은 사람).
 *
 * @param currentUid 로그인한 계정. 로그인하지 않았으면 null (그때는 빈 값을 읽고, 저장하지 않는다)
 */
class PrefsSmsSettingsStore(context: Context, private val currentUid: () -> String?) : SmsSettingsStore {
    private val prefs = context.getSharedPreferences("sms_settings", Context.MODE_PRIVATE)

    override fun load(): SmsSettings {
        val uid = currentUid() ?: return SmsSettings()
        migrateLegacy(uid)
        return SmsSettings(
            name = prefs.getString(key(uid, NAME), "").orEmpty(),
            address = prefs.getString(key(uid, ADDRESS), "").orEmpty(),
            note = prefs.getString(key(uid, NOTE), "").orEmpty(),
        )
    }

    override fun save(settings: SmsSettings) {
        val uid = currentUid() ?: return
        prefs.edit {
            putString(key(uid, NAME), settings.name)
            putString(key(uid, ADDRESS), settings.address)
            putString(key(uid, NOTE), settings.note)
        }
    }

    private fun migrateLegacy(uid: String) {
        if (LEGACY.none(prefs::contains)) return
        prefs.edit {
            if (!prefs.contains(key(uid, NAME))) {
                putString(key(uid, NAME), prefs.getString(NAME, "").orEmpty())
                putString(key(uid, ADDRESS), prefs.getString(ADDRESS, "").orEmpty())
                putString(key(uid, NOTE), prefs.getString(NOTE, "").orEmpty())
            }
            LEGACY.forEach(::remove)
        }
    }

    private companion object {
        const val NAME = "name"
        const val ADDRESS = "address"
        const val NOTE = "note"
        val LEGACY = listOf(NAME, ADDRESS, NOTE)

        fun key(uid: String, field: String) = "$uid/$field"
    }
}
