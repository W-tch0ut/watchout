// 백업 데이터와 순서 (#110, #113): 백업 내용([BackupData])과 JSON 변환([BackupCodec]),
// 워치 제스처 주고받기 약속([GestureTransfer]), 백업 만들기·불러오기·계정 초기화([BackupManager]).

package com.watchout.mobile.backup

import com.watchout.mobile.guardian.Guardian
import com.watchout.mobile.guardian.GuardianRepository
import com.watchout.mobile.guardian.GuardianValidation
import com.watchout.mobile.guardian.GuardianValidator
import com.watchout.mobile.profile.NameStore
import com.watchout.mobile.sms.SmsSettings
import com.watchout.mobile.sms.SmsSettingsStore
import kotlinx.coroutines.flow.first
import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject

// ── 백업 내용과 JSON ──

/**
 * 백업에 담는 것 (#110). 폰·워치를 바꿔도 옮길 수 있게.
 *
 * - 응급 문자 내용: 폰 안에만 저장돼서 폰을 바꾸면 사라진다
 * - 내 제스처: 워치 안에만 저장돼서 워치를 바꾸면 사라진다 ([gesturesJson]은 워치가 준 그대로 담는다)
 * - 보호자 연락처: Firestore에 있어 다시 로그인하면 돌아오지만, 계정을 바꾸거나 초기화했을 때를 위해 같이 담는다
 *
 * 역할(본인/보호자)·로그인 정보·초대 연결은 담지 않는다 (계정에 붙은 것이라).
 */
data class BackupData(
    val createdAtMs: Long,
    val sms: SmsSettings,
    val guardians: List<Guardian>,
    /** 워치 제스처 파일 내용. 워치가 연결돼 있지 않아 못 받았으면 null */
    val gesturesJson: String?,
    /** 앱에서 정한 내 이름 (#113). 없으면 null */
    val name: String? = null,
)

/** [BackupData] ↔ JSON 글자 */
object BackupCodec {
    private const val KIND = "watchout-backup-data"

    fun encode(d: BackupData): String = JSONObject()
        .put("kind", KIND)
        .put("createdAt", d.createdAtMs)
        .put(
            "sms",
            JSONObject().put("name", d.sms.name).put("address", d.sms.address).put("note", d.sms.note),
        )
        .put(
            "guardians",
            JSONArray().apply {
                d.guardians.forEach { put(JSONObject().put("name", it.name).put("relation", it.relation).put("phone", it.phone)) }
            },
        )
        .put("gestures", d.gesturesJson ?: JSONObject.NULL)
        .put("name", d.name ?: JSONObject.NULL)
        .toString()

    /** @throws BackupCrypto.BadBackupException 모양이 맞지 않으면 */
    fun decode(text: String): BackupData = try {
        val o = JSONObject(text)
        if (o.optString("kind") != KIND) throw BackupCrypto.BadBackupException(BackupCrypto.Reason.NOT_BACKUP)
        val sms = o.optJSONObject("sms")
        val g = o.optJSONArray("guardians") ?: JSONArray()
        BackupData(
            createdAtMs = o.optLong("createdAt"),
            sms = SmsSettings(
                name = sms?.optString("name").orEmpty(),
                address = sms?.optString("address").orEmpty(),
                note = sms?.optString("note").orEmpty(),
            ),
            guardians = (0 until g.length()).map { i ->
                val x = g.getJSONObject(i)
                Guardian(id = null, name = x.optString("name"), relation = x.optString("relation"), phone = x.optString("phone"))
            },
            gesturesJson = if (o.isNull("gestures")) null else o.optString("gestures"),
            name = if (o.isNull("name")) null else o.optString("name").takeIf { it.isNotBlank() },
        )
    } catch (_: JSONException) {
        throw BackupCrypto.BadBackupException(BackupCrypto.Reason.NOT_BACKUP)
    }
}

// ── 워치 제스처 주고받기 ──

/** 워치의 제스처를 통째로 받아 오고 넣는 길 (실제: Data Layer 메시지, 테스트: 가짜) */
interface GestureTransfer {
    /** 워치의 제스처 파일 내용. 워치가 없거나 답이 없으면 null */
    suspend fun exportFromWatch(): String?

    /** 워치의 제스처를 이것으로 바꾼다. "[]"이면 모두 지운다. 워치에 보냈으면 true */
    suspend fun importToWatch(json: String): Boolean
}

// ── 백업 만들기 · 불러오기 · 초기화 ──

/** 불러오기 결과 (화면에 보여줄 요약) */
data class RestoreResult(
    val smsRestored: Boolean,
    val guardiansAdded: Int,
    /** 이미 같은 번호가 있거나 인원이 꽉 차서 건너뛴 수 */
    val guardiansSkipped: Int,
    /** null: 백업에 제스처가 없었음, true: 워치에 넣음, false: 워치에 못 넣음(연결 안 됨) */
    val gesturesRestored: Boolean?,
    val nameRestored: Boolean = false,
)

/** 초기화 결과 */
data class ResetResult(val guardiansDeleted: Int, val gesturesCleared: Boolean)

/**
 * 백업 만들기·불러오기·계정 초기화 순서 (#110). 저장소는 모두 바꿔 끼울 수 있어 PC에서 테스트한다.
 * 연락처 값은 로그에 남기지 않는다.
 */
class BackupManager(
    private val guardians: GuardianRepository,
    private val sms: SmsSettingsStore,
    private val gestures: GestureTransfer,
    private val now: () -> Long = System::currentTimeMillis,
    /** 내 이름 저장소 (#113). 백업에 이름도 담고 되살린다 */
    private val names: NameStore? = null,
) {

    /** 지금 데이터를 모아 비밀번호로 잠근 백업 파일 내용을 만든다 */
    suspend fun export(uid: String, password: CharArray): String {
        val data = BackupData(
            createdAtMs = now(),
            sms = sms.load(),
            guardians = guardians.observe(uid).first(),
            gesturesJson = gestures.exportFromWatch(),
            name = names?.get(uid),
        )
        return BackupCrypto.encrypt(BackupCodec.encode(data), password)
    }

    /** 백업 파일을 열어 보기만 한다 (불러오기 전에 무엇이 들었는지 보여주려고) */
    fun open(file: String, password: CharArray): BackupData = BackupCodec.decode(BackupCrypto.decrypt(file, password))

    /**
     * 백업을 지금 계정에 넣는다.
     * - 응급 문자: 백업에 내용이 있으면 바꾼다
     * - 보호자: 지금 목록에 없는 번호만 더한다 (지우지 않는다). 최대 인원을 넘으면 건너뛴다
     * - 제스처: 워치에 통째로 넣는다
     */
    suspend fun restore(uid: String, data: BackupData): RestoreResult {
        val hasSms = data.sms.name.isNotBlank() || data.sms.address.isNotBlank() || data.sms.note.isNotBlank()
        if (hasSms) sms.save(data.sms)

        val (added, skipped) = restoreGuardians(uid, data.guardians)

        val gestureResult = data.gesturesJson?.let { gestures.importToWatch(it) }
        val name = data.name?.let { NameStore.clean(it) }
        if (name != null) names?.set(uid, name)
        return RestoreResult(hasSms, added, skipped, gestureResult, nameRestored = name != null && names != null)
    }

    /** 지금 목록에 없는 번호만 더한다. (더한 수, 건너뛴 수) */
    private suspend fun restoreGuardians(uid: String, backup: List<Guardian>): Pair<Int, Int> {
        val existing = guardians.observe(uid).first()
        val phones = existing.map { it.phone }.toMutableSet()
        var count = existing.size
        var added = 0
        var skipped = 0
        for (g in backup) {
            if (g.phone in phones || count >= GuardianValidator.MAX_GUARDIANS) {
                skipped++
                continue
            }
            // 앱 검사 규칙에 맞지 않는 값(손으로 고친 파일 등)이나 저장 실패는 건너뛴다
            val valid = GuardianValidator.validate(g.copy(id = null), count) as? GuardianValidation.Valid
            val ok = valid != null && runCatching { guardians.save(uid, valid.guardian) }.isSuccess
            if (!ok) {
                skipped++
                continue
            }
            phones += g.phone
            count++
            added++
        }
        return added to skipped
    }

    /** 계정 초기화: 보호자 연락처·응급 문자·워치 제스처를 지운다 (로그인·역할은 그대로) */
    suspend fun reset(uid: String): ResetResult {
        val list = guardians.observe(uid).first()
        list.mapNotNull { it.id }.forEach { guardians.delete(uid, it) }
        sms.save(SmsSettings())
        return ResetResult(list.size, gestures.importToWatch(EMPTY_GESTURES))
    }

    companion object {
        const val EMPTY_GESTURES = "[]"
    }
}
