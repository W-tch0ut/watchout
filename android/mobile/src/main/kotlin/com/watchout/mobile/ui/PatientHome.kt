// 본인(환자) 모드의 탭 목록([PatientTab])과 아래 탭 틀([PatientHome]).

package com.watchout.mobile.ui

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.consumeWindowInsets
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier

/** 본인(환자) 모드의 탭. 보호자·문자는 아래 탭에 없고 ⚙️ 설정과 튜토리얼에서 연다 (#113) */
enum class PatientTab(val icon: String, val label: String) {
    CAR("🚗", "로봇카"),
    CHAT("💬", "채팅"),
    GESTURES("✋", "제스처"),
    GUARDIANS("👪", "보호자"),
    SMS("✉️", "문자"),
    SETTINGS("⚙️", "설정"),
}

/**
 * 본인(환자) 모드 첫 화면: 아래 탭([tabs])으로 오간다.
 * 각 탭의 내용은 [content]가 그린다 (ViewModel을 PatientMode에서 만들어 넘기려고).
 */
@Composable
fun PatientHome(tabs: List<PatientTab> = PatientTab.entries, content: @Composable (PatientTab) -> Unit) {
    var saved by rememberSaveable { mutableStateOf(PatientTab.CAR) }
    val tab = saved.takeIf { it in tabs } ?: tabs.first() // 워치를 안 쓰면 제스처 탭이 빠진다 (#113)
    Scaffold(
        bottomBar = {
            NavigationBar {
                tabs.forEach { t ->
                    NavigationBarItem(
                        selected = t == tab,
                        onClick = { saved = t },
                        icon = { Text(t.icon) },
                        label = { Text(t.label) },
                    )
                }
            }
        },
    ) { inner ->
        // 각 화면이 화면 가장자리(상태 표시줄 등) 여백을 스스로 넣으므로, 아래 탭 높이만큼은 이미 썼다고 알려 준다
        Box(Modifier.padding(inner).consumeWindowInsets(inner)) { content(tab) }
    }
}
