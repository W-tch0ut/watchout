// 👪 보호자 탭의 갤럭시 워치 낙상 감지(SOS) 안내 카드 (#45). 닫으면 SamsungGuidePrefs에 기억한다.
package com.watchout.mobile.ui

import android.content.Context
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp

/**
 * 👪 보호자 탭에 넣는 안내: 갤럭시 워치 기본 낙상 감지(SOS) 소개와 켜는 방법 (#45).
 *
 * 넘어졌을 때 연락이 가는 길은 두 가지다.
 * - 삼성 SOS: 삼성 앱에 등록한 **긴급 연락처**로 삼성이 직접 문자·위치를 보낸다 (이 앱의 보호자 목록과 따로)
 * - WatchOut: 삼성 화면에 응답이 없으면 로봇카가 가서 사진을 찍고, **이 탭의 보호자**에게 앱 알림(사진)·문자를 보낸다
 */
@Composable
fun SamsungFallGuideCard(modifier: Modifier = Modifier) {
    val context = LocalContext.current
    var open by rememberSaveable { mutableStateOf(false) }
    // [닫기]를 누르면 다음에도 보이지 않는다. ⚙️ 설정 → 튜토리얼 카드에서 다시 볼 수 있다
    var hidden by remember { mutableStateOf(SamsungGuidePrefs.isHidden(context)) }
    if (hidden) return
    Card(
        modifier = modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.secondaryContainer),
    ) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("⌚ 갤럭시 워치 낙상 감지(SOS)도 켜 두세요", style = MaterialTheme.typography.titleSmall, modifier = Modifier.weight(1f))
                TextButton(onClick = {
                    SamsungGuidePrefs.setHidden(context, true)
                    hidden = true
                }) { Text("닫기 ✕") }
            }
            Text(
                "넘어진 뒤 30초쯤 움직임이 없으면 워치가 \"넘어지셨나요?\"를 묻고, 응답이 없으면 " +
                    "삼성 긴급 연락처로 SOS를 보내요. WatchOut은 이때 로봇카를 보내 사진을 찍고 " +
                    "이 탭의 보호자에게도 알려요.",
                style = MaterialTheme.typography.bodySmall,
            )
            if (open) {
                GuideSection(
                    "1. 워치에서 낙상 감지 켜기",
                    "워치 설정 → 안전 및 응급 → 낙상 감지 → 켜기\n" +
                        "  · 감지 범위는 \"항상\"을 고르세요 (운동 중에만 고르면 평소에는 감지하지 않아요)\n" +
                        "  · 폰의 Galaxy Wearable 앱 → 워치 설정 → 안전 및 응급에서도 켤 수 있어요",
                )
                GuideSection(
                    "2. 삼성 긴급 연락처 등록",
                    "Galaxy Wearable 앱 → 워치 설정 → 안전 및 응급 → 긴급 연락처\n" +
                        "  · 삼성 SOS는 여기 등록한 사람에게 가요. 이 탭의 보호자와 같은 분으로 맞춰 두세요",
                )
                GuideSection(
                    "3. WatchOut과 연결하기 (처음 한 번)",
                    "워치의 WatchOut 앱이 삼성 \"넘어지셨나요?\" 알림을 볼 수 있게 '알림 접근'을 허용해요.\n" +
                        "  · 워치에는 이 설정 화면이 없어서, 설치할 때 PC에서 한 번 켜요 (docs/demo.md)\n" +
                        "  · 켜졌는지는 워치 WatchOut → 개발자 모드 → 낙상 감지 데모에서 볼 수 있어요",
                )
                GuideSection(
                    "넘어졌을 때 순서",
                    "넘어짐 → 약 30초 뒤 워치 \"넘어지셨나요?\"\n" +
                        "  · 30초 안에 \"괜찮아요\" → 아무에게도 알리지 않아요\n" +
                        "  · 응답 없음 → 삼성 SOS + 로봇카가 가서 카메라로 확인 → 이 탭의 보호자에게 사진·문자\n" +
                        "  · 119에는 실제로 연락하지 않아요 (데모는 시뮬레이션)",
                )
                Text(
                    "⚠ 시험할 때는 삼성 SOS가 실제로 가니 긴급 연락처를 본인 번호로만 두고, " +
                        "119 자동 신고가 꺼져 있는지 확인하세요.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.error,
                )
            }
            TextButton(onClick = { open = !open }) { Text(if (open) "접기" else "켜는 방법 보기") }
        }
    }
}

@Composable
private fun GuideSection(title: String, body: String) {
    Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
        Text(title, style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.SemiBold)
        Text(body, style = MaterialTheme.typography.bodySmall)
    }
}

// ── 닫았는지 기억 ──

/** 갤럭시 낙상 감지 안내 카드를 닫았는지 (폰 안에 기억) */
object SamsungGuidePrefs {
    private const val PREFS = "ui_prefs"
    private const val KEY = "samsung_guide_hidden"

    fun isHidden(context: Context) = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getBoolean(KEY, false)

    fun setHidden(context: Context, hidden: Boolean) =
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().putBoolean(KEY, hidden).apply()
}
