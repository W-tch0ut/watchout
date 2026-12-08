// 백업 파일을 사용자 비밀번호로 잠그고 여는 암호화 (#110, PBKDF2 + AES-256-GCM).

package com.watchout.mobile.backup

import org.json.JSONException
import org.json.JSONObject
import java.security.SecureRandom
import java.util.Base64
import javax.crypto.AEADBadTagException
import javax.crypto.Cipher
import javax.crypto.SecretKeyFactory
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.PBEKeySpec
import javax.crypto.spec.SecretKeySpec

/**
 * 백업 파일 암호화 (#110). 백업에는 보호자 전화번호·주소·복용 약 같은 민감한 정보가 들어가서,
 * 사용자가 정한 비밀번호로 잠근다. 파일이 다른 곳으로 새어 나가도 비밀번호 없이는 읽을 수 없다.
 *
 * - 비밀번호 → 열쇠: PBKDF2-HMAC-SHA256, [ITERATIONS]번 반복 (짧은 비밀번호도 하나씩 맞혀 보기 어렵게)
 * - 잠그기: AES-256-GCM. 내용이 한 글자라도 바뀌면(파일 손상·조작) 열 때 알아챈다
 * - 소금(salt)·IV는 파일마다 새로 뽑아 파일에 같이 적는다 (비밀이 아니다)
 *
 * 파일 모양 (JSON 한 줄):
 * `{"format":"watchout-backup","v":1,"kdf":"PBKDF2WithHmacSHA256","iter":120000,"salt":"…","iv":"…","data":"…"}`
 *
 * 비밀번호를 잊으면 아무도(우리도) 열 수 없다. 화면에서 이것을 알려 준다.
 */
object BackupCrypto {
    const val FORMAT = "watchout-backup"
    const val VERSION = 1
    const val MIN_PASSWORD = 4
    private const val KDF = "PBKDF2WithHmacSHA256"
    private const val ITERATIONS = 120_000
    private const val KEY_BITS = 256
    private const val SALT_BYTES = 16
    private const val IV_BYTES = 12
    private const val TAG_BITS = 128

    /** 열 수 없는 이유 */
    class BadBackupException(val reason: Reason) : Exception(reason.message)

    enum class Reason(val message: String) {
        NOT_BACKUP("WatchOut 백업 파일이 아니에요"),
        NEWER_VERSION("더 새 버전 앱에서 만든 백업이에요. 앱을 업데이트해 주세요"),
        WRONG_PASSWORD("비밀번호가 맞지 않거나 파일이 손상됐어요"),
    }

    fun encrypt(plain: String, password: CharArray, random: SecureRandom = SecureRandom()): String {
        require(password.size >= MIN_PASSWORD) { "비밀번호는 ${MIN_PASSWORD}자 이상" }
        val salt = ByteArray(SALT_BYTES).also(random::nextBytes)
        val iv = ByteArray(IV_BYTES).also(random::nextBytes)
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, key(password, salt, ITERATIONS), GCMParameterSpec(TAG_BITS, iv))
        val data = cipher.doFinal(plain.toByteArray(Charsets.UTF_8))
        return JSONObject()
            .put("format", FORMAT)
            .put("v", VERSION)
            .put("kdf", KDF)
            .put("iter", ITERATIONS)
            .put("salt", b64(salt))
            .put("iv", b64(iv))
            .put("data", b64(data))
            .toString()
    }

    /** @throws BadBackupException 백업 파일이 아니거나, 비밀번호가 틀리거나, 손상됐을 때 */
    fun decrypt(file: String, password: CharArray): String {
        val o = try {
            JSONObject(file.trim())
        } catch (_: JSONException) {
            throw BadBackupException(Reason.NOT_BACKUP)
        }
        if (o.optString("format") != FORMAT || o.optString("kdf") != KDF) throw BadBackupException(Reason.NOT_BACKUP)
        if (o.optInt("v", 0) > VERSION) throw BadBackupException(Reason.NEWER_VERSION)
        return try {
            val salt = unb64(o.getString("salt"))
            val iv = unb64(o.getString("iv"))
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.DECRYPT_MODE, key(password, salt, o.getInt("iter")), GCMParameterSpec(TAG_BITS, iv))
            String(cipher.doFinal(unb64(o.getString("data"))), Charsets.UTF_8)
        } catch (_: AEADBadTagException) {
            throw BadBackupException(Reason.WRONG_PASSWORD)
        } catch (_: JSONException) {
            throw BadBackupException(Reason.NOT_BACKUP)
        } catch (_: IllegalArgumentException) { // base64가 깨짐
            throw BadBackupException(Reason.NOT_BACKUP)
        }
    }

    private fun key(password: CharArray, salt: ByteArray, iterations: Int): SecretKeySpec {
        val spec = PBEKeySpec(password, salt, iterations, KEY_BITS)
        try {
            val bytes = SecretKeyFactory.getInstance(KDF).generateSecret(spec).encoded
            return SecretKeySpec(bytes, "AES")
        } finally {
            spec.clearPassword()
        }
    }

    private fun b64(b: ByteArray) = Base64.getEncoder().encodeToString(b)

    private fun unb64(s: String) = Base64.getDecoder().decode(s)
}
