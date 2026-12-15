// 공통 작은 화면: 불러오는 중, 모드 고르기 화면, 탭 맨 위 앱 이름 줄([AppTitle], 개발자용 빌드의 모드 바꾸기 #139·#254).

package com.watchout.mobile.ui

import android.widget.Toast
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.material3.Card
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.watchout.mobile.dev.DevMode
import com.watchout.mobile.profile.ProfileError
import com.watchout.mobile.profile.UserRole

/** 서버에서 모드를 받아오는 동안 보여주는 빙글빙글 */
@Composable
fun LoadingScreen() {
    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) { CircularProgressIndicator() }
}

/**
 * 모드 선택 화면. 처음 로그인했을 때와 "모드 바꾸기"를 눌렀을 때 나온다.
 * 카드 두 장(본인 / 보호자) 중 하나를 누르면 저장한다.
 */
@Composable
fun RoleSelectScreen(
    current: UserRole?,
    isSaving: Boolean,
    error: ProfileError?,
    canCancel: Boolean,
    onChoose: (UserRole) -> Unit,
    onCancel: () -> Unit,
    onSignOut: () -> Unit,
) {
    Column(
        modifier = Modifier
            .fillMaxSize()
            .safeDrawingPadding()
            .padding(24.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp),
    ) {
        Spacer(Modifier.height(24.dp))
        Text("누가 쓰시나요?", style = MaterialTheme.typography.headlineSmall)
        Text("나중에 화면 위 \"모드 바꾸기\"로 언제든 바꿀 수 있어요.", style = MaterialTheme.typography.bodyMedium)

        UserRole.entries.forEach { role ->
            Card(
                onClick = { onChoose(role) },
                enabled = !isSaving,
                modifier = Modifier.fillMaxWidth(),
            ) {
                Column(Modifier.padding(20.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    val mark = if (role == current) "  (지금 모드)" else ""
                    Text(role.label + mark, style = MaterialTheme.typography.titleMedium)
                    Text(role.description, style = MaterialTheme.typography.bodyMedium)
                }
            }
        }

        if (isSaving) CircularProgressIndicator(Modifier.align(Alignment.CenterHorizontally))
        error?.let { Text(it.message, color = MaterialTheme.colorScheme.error) }

        Row {
            if (canCancel) TextButton(onClick = onCancel, enabled = !isSaving) { Text("취소") }
            Spacer(Modifier.weight(1f))
            TextButton(onClick = onSignOut, enabled = !isSaving) { Text("로그아웃") }
        }
    }
}

// ── 탭 맨 위 앱 이름 ──

/**
 * 탭 화면 맨 위 줄: 앱 이름 (#113). 계정·[모드 바꾸기]·[로그아웃]은 두 모드 모두 ⚙️ 설정 탭에만 있다.
 * 개발자용 빌드(#254)에서 이름을 [DevMode.TAPS]번 연달아 누르면 개발자 모드 ↔ 일반 모드를 바꾼다 (#139).
 * 개발자 모드면 옆에 "🛠 개발자 모드"가 보인다. 사용자용 빌드에서는 눌러도 아무 일이 없다.
 */
@Composable
fun AppTitle() {
    val context = LocalContext.current
    val dev by DevMode.on.collectAsStateWithLifecycle()
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        // 개발자용 빌드에서 7번 누르면 개발자 모드 ↔ 일반 모드 (#139·#254). 눌린 표시(물결)는 없앤다 — 숨은 기능이라
        Text(
            "Watch-out",
            style = MaterialTheme.typography.titleLarge,
            color = MaterialTheme.colorScheme.primary,
            modifier = Modifier.clickable(interactionSource = remember { MutableInteractionSource() }, indication = null) {
                DevMode.onTitleTap(context, System.currentTimeMillis())?.let {
                    Toast.makeText(context, it, Toast.LENGTH_SHORT).show()
                }
            },
        )
        if (dev) Text("🛠 개발자 모드", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.tertiary)
    }
}
