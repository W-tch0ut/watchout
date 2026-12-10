// 환자 폰 "👀 ○○님이 로봇카 카메라로 보고 있어요" 띠 (#200): 보호자가 실시간 영상을 보는 동안만 화면 맨 위에 띄운다.
package com.watchout.mobile.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.consumeWindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.statusBars
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.watchout.mobile.video.LiveWatch
import com.watchout.mobile.video.LiveWatchObserver
import kotlinx.coroutines.delay

/**
 * 보호자가 로봇카 카메라로 보는 동안 [content] 위에 알림 띠를 붙인다 (#200).
 * 서버의 live/{환자}/request를 듣고, 끝 시각(until)이 지나면 저절로 숨긴다.
 */
@Composable
fun LiveWatchFrame(patientUid: String, observer: LiveWatchObserver, content: @Composable () -> Unit) {
    val flow = remember(patientUid) { observer.observe(patientUid) }
    val request by flow.collectAsStateWithLifecycle(initialValue = null)
    var now by remember { mutableLongStateOf(System.currentTimeMillis()) }
    // 보는 중이면 1초마다 시계를 다시 봐서 끝 시각에 띠를 숨긴다
    LaunchedEffect(request) {
        now = System.currentTimeMillis()
        while (LiveWatch.banner(request, now) != null) {
            delay(1_000)
            now = System.currentTimeMillis()
        }
    }
    val text = LiveWatch.banner(request, now)
    // 띠가 있든 없든 같은 모양으로 그린다 → 띠가 나타나도 아래 화면(탭 등)의 상태가 지워지지 않는다
    Column(Modifier.fillMaxSize()) {
        if (text != null) {
            Text(
                text,
                color = MaterialTheme.colorScheme.onTertiaryContainer,
                style = MaterialTheme.typography.bodyMedium,
                modifier = Modifier
                    .fillMaxWidth()
                    .background(MaterialTheme.colorScheme.tertiaryContainer)
                    .statusBarsPadding()
                    .padding(horizontal = 16.dp, vertical = 8.dp),
            )
        }
        // 띠가 상태 표시줄 여백을 이미 썼으면 아래 화면에 알려 준다
        val used = if (text != null) WindowInsets.statusBars else WindowInsets(0, 0, 0, 0)
        Box(Modifier.weight(1f).consumeWindowInsets(used)) { content() }
    }
}
