// 문자 보내기 (#50·#72·#194). SmsSender(약속)와 AndroidSmsSender(폰 유심으로 진짜 문자, 듀얼 심이면 다른 유심도 시도).
// 보호자 휴대폰 번호로만 보낸다. 119로는 절대 보내지 않는다.
package com.watchout.mobile.sms

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import android.telephony.SmsManager
import android.telephony.SubscriptionManager
import android.util.Log
import androidx.core.content.ContextCompat

/**
 * 문자 보내기의 "약속(인터페이스)" (#50).
 * 실제 구현은 [AndroidSmsSender], 테스트에서는 보낸 내용을 기억만 하는 가짜를 쓴다.
 *
 * ⚠️ 이 앱은 보호자 번호(환자가 등록한 번호)로만 문자를 보낸다. 119로는 절대 보내지 않는다.
 */
interface SmsSender {
    /** 문자 권한(SEND_SMS)이 있나 */
    fun canSend(): Boolean

    /** [phone](숫자만) 번호로 [text]를 보낸다. 실패하면 예외. */
    fun send(phone: String, text: String)
}

/**
 * 폰의 문자 기능(SmsManager)으로 진짜 문자를 보낸다. 폰 요금제 문자를 쓴다.
 * - 유심이 없는 폰이나 에뮬레이터에서는 보내는 척만 하거나 실패한다.
 * - 번호와 내용은 로그(Logcat)에 찍지 않는다.
 */
class AndroidSmsSender(context: Context) : SmsSender {
    private val appContext = context.applicationContext

    override fun canSend(): Boolean =
        ContextCompat.checkSelfPermission(appContext, Manifest.permission.SEND_SMS) ==
            PackageManager.PERMISSION_GRANTED

    override fun send(phone: String, text: String) {
        // 119 같은 긴급 번호는 문자 대상이 될 수 없게 한 번 더 막는다 (휴대폰 번호만)
        require(SmsMessages.isMobileNumber(phone)) { "휴대폰 번호가 아니에요" }
        if (ContextCompat.checkSelfPermission(appContext, Manifest.permission.SEND_SMS) !=
            PackageManager.PERMISSION_GRANTED
        ) {
            throw SecurityException("SEND_SMS 권한이 없어요")
        }
        // 듀얼 심 폰은 "기본 문자 유심"이 빈 슬롯으로 잡혀 있으면 보내기가 실패한다 (S24+에서 실제로 생긴 문제).
        // 그래서 기본 문자 유심 → 기본 통화 유심 → 기본 데이터 유심 순서로, 처음 성공하는 것으로 보낸다.
        // (유심 목록을 직접 보려면 전화 상태 권한이 더 필요해서, 권한 없이 알 수 있는 기본값들만 쓴다)
        var last: Exception? = null
        for (manager in candidateManagers()) {
            try {
                sendWith(manager, phone, text)
                return
            } catch (e: Exception) {
                last = e
                // 번호·내용은 남기지 않고 오류 종류만 남긴다
                Log.w(TAG, "문자 보내기 실패 (${e.javaClass.simpleName}), 다른 유심으로 다시 시도")
            }
        }
        throw last ?: IllegalStateException("문자를 보낼 유심이 없어요")
    }

    private fun sendWith(manager: SmsManager, phone: String, text: String) {
        // 한글 문자는 70자가 넘으면 여러 개로 나눠 보낸다 (받는 폰에서는 하나로 합쳐 보인다).
        // 어떤 폰(S24)에서는 divideMessage가 전화 상태 권한이 없다며 실패한다 → 앱이 직접 나눈다 (#194)
        val parts = try {
            manager.divideMessage(text)
        } catch (e: SecurityException) {
            SmsParts.split(text)
        }
        if (parts.size == 1) {
            manager.sendTextMessage(phone, null, text, null, null)
        } else {
            manager.sendMultipartTextMessage(phone, null, parts, null, null)
        }
    }

    /** 보내 볼 유심 순서: 기본(문자) → 기본 통화 → 기본 데이터. 같은 유심은 한 번만 */
    private fun candidateManagers(): List<SmsManager> {
        val default: SmsManager = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            appContext.getSystemService(SmsManager::class.java)
        } else {
            @Suppress("DEPRECATION")
            SmsManager.getDefault()
        }
        val subIds = listOf(
            SubscriptionManager.getDefaultVoiceSubscriptionId(),
            SubscriptionManager.getDefaultDataSubscriptionId(),
            SubscriptionManager.getDefaultSubscriptionId(),
        ).filter { it != SubscriptionManager.INVALID_SUBSCRIPTION_ID && it != SubscriptionManager.getDefaultSmsSubscriptionId() }
            .distinct()
        val others = subIds.map { id ->
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                appContext.getSystemService(SmsManager::class.java).createForSubscriptionId(id)
            } else {
                @Suppress("DEPRECATION")
                SmsManager.getSmsManagerForSubscriptionId(id)
            }
        }
        return listOf(default) + others
    }

    private companion object {
        const val TAG = "SmsSender"
    }
}
