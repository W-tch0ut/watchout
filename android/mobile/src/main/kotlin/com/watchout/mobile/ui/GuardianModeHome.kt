// 보호자 모드의 아래 탭 틀 (#113): 🔔 알림 / 💬 채팅 / ⚙️ 설정.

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

/** 보호자 모드의 탭 (#113). 피보호자 모드처럼 계정·모드 바꾸기·로그아웃은 ⚙️ 설정에 모은다 */
enum class GuardianTab(val icon: String, val label: String) {
    FAMILY("🔔", "알림"),
    CHAT("💬", "채팅"),
    SETTINGS("⚙️", "설정"),
}

/** 보호자 모드 첫 화면: 아래 탭으로 알림 / 채팅 / 설정(연결된 가족 포함)을 오간다 */
@Composable
fun GuardianModeHome(content: @Composable (GuardianTab) -> Unit) {
    var tab by rememberSaveable { mutableStateOf(GuardianTab.FAMILY) }
    Scaffold(
        bottomBar = {
            NavigationBar {
                GuardianTab.entries.forEach { t ->
                    NavigationBarItem(
                        selected = t == tab,
                        onClick = { tab = t },
                        icon = { Text(t.icon) },
                        label = { Text(t.label) },
                    )
                }
            }
        },
    ) { inner ->
        Box(Modifier.padding(inner).consumeWindowInsets(inner)) { content(tab) }
    }
}
