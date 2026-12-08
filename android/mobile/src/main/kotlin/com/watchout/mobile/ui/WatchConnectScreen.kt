// ✋ 제스처 탭을 덮는 "워치 연결하기" 안내 화면 (#139). Galaxy Wearable 열기·다시 확인·탭 숨기기.
package com.watchout.mobile.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp

/** Galaxy Wearable 앱 (워치 연결). 설치돼 있으면 [열기] 버튼으로 바로 연다 */
private const val WEARABLE_PKG = "com.samsung.android.app.watchmanager"

/**
 * ✋ 제스처 탭을 덮는 "워치 연결하기" 화면 (#139). 워치가 연결돼 있지 않을 때 보인다 ([TabGate.CONNECT_WATCH]).
 * 연결되면 저절로 사라진다 (폰이 5초마다 워치를 확인한다).
 *
 * 워치를 쓰지 않을 사람도 있으니 맨 아래에 [제스처 탭 숨기기]를 둔다. 숨긴 탭은 ⚙️ 설정 → ⌚ 워치에서 다시 켠다.
 *
 * @param onCheck 지금 바로 워치를 다시 확인한다
 * @param onHideTab 제스처 탭을 숨긴다 (워치 안 씀)
 */
@Composable
fun WatchConnectScreen(onCheck: () -> Unit, onHideTab: () -> Unit) {
    val context = LocalContext.current
    val openWearable = remember(context) { context.packageManager.getLaunchIntentForPackage(WEARABLE_PKG) }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .safeDrawingPadding()
            .padding(16.dp)
            .verticalScroll(rememberScrollState()),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        AppTitle()
        Text("⌚ 워치 연결하기", style = MaterialTheme.typography.titleLarge)
        Text(
            "손짓(제스처)으로 로봇카를 부르려면 갤럭시 워치가 이 폰과 연결돼 있어야 해요.",
            style = MaterialTheme.typography.bodyMedium,
        )
        Card(Modifier.fillMaxWidth()) {
            Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("1. 워치를 켜고 폰의 Galaxy Wearable 앱에서 연결해요", style = MaterialTheme.typography.bodyMedium)
                Text("2. 워치에 WatchOut 앱을 설치하고 한 번 열어요", style = MaterialTheme.typography.bodyMedium)
                Text("3. 연결되면 이 화면은 저절로 사라져요", style = MaterialTheme.typography.bodyMedium)
            }
        }
        if (openWearable != null) {
            Button(onClick = { runCatching { context.startActivity(openWearable) } }, modifier = Modifier.fillMaxWidth()) {
                Text("Galaxy Wearable 열기")
            }
        }
        OutlinedButton(onClick = onCheck, modifier = Modifier.fillMaxWidth()) { Text("연결 다시 확인") }

        Spacer(Modifier.height(24.dp))
        OutlinedButton(onClick = onHideTab, modifier = Modifier.fillMaxWidth()) { Text("워치를 안 써요 · 제스처 탭 숨기기") }
        Text(
            "숨긴 제스처 탭은 ⚙️ 설정 → ⌚ 워치에서 다시 켤 수 있어요.",
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
    }
}
