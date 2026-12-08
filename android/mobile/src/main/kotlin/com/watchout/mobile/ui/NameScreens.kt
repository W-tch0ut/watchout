// 앱 이름 화면 (#113): 처음 로그인 뒤 이름 정하기([NameSetupScreen])와 설정의 이름 수정 창.

package com.watchout.mobile.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import com.watchout.mobile.profile.NameStore

/**
 * 처음 로그인한 뒤 이름 정하기 (#113). 구글 계정 이름 대신 가족이 알아볼 이름을 쓴다.
 * 이 이름은 초대 코드·응급 알림·보호자 화면에 보인다. ⚙️ 설정에서 바꿀 수 있다.
 */
@Composable
fun NameSetupScreen(suggestion: String?, onSave: (String) -> Unit, importContent: @Composable () -> Unit = {}) {
    var name by remember { mutableStateOf("") }
    val valid = NameStore.clean(name) != null
    Column(
        Modifier.fillMaxSize().safeDrawingPadding().padding(24.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp),
    ) {
        Text("Watch-out", style = MaterialTheme.typography.titleLarge, color = MaterialTheme.colorScheme.primary)
        Text("이름을 알려 주세요", style = MaterialTheme.typography.headlineSmall)
        Text(
            "가족이 알아볼 수 있는 이름을 적어 주세요. 보호자 화면과 응급 알림에 이 이름이 보여요.",
            style = MaterialTheme.typography.bodyMedium,
        )
        OutlinedTextField(
            value = name,
            onValueChange = { name = it.take(NameStore.MAX_LENGTH) },
            label = { Text("이름") },
            placeholder = { suggestion?.let { Text("예: $it") } },
            singleLine = true,
            modifier = Modifier.fillMaxWidth(),
        )
        Button(onClick = { NameStore.clean(name)?.let(onSave) }, enabled = valid, modifier = Modifier.fillMaxWidth()) {
            Text("다음")
        }
        // 폰을 바꿨다면: 이름·보호자·응급 문자·제스처를 백업 파일에서 한 번에 (#113)
        Text("📱 폰이나 워치를 바꾸셨나요?", style = MaterialTheme.typography.titleMedium, modifier = Modifier.padding(top = 24.dp))
        Text("예전에 만든 백업 파일을 불러오면 이름과 설정이 그대로 돌아와요.", style = MaterialTheme.typography.bodyMedium)
        importContent()
    }
}

/** 설정에서 이름 바꾸기 */
@Composable
fun NameEditDialog(initial: String, onSave: (String) -> Unit, onCancel: () -> Unit) {
    var name by remember { mutableStateOf(initial) }
    AlertDialog(
        onDismissRequest = onCancel,
        title = { Text("이름 수정") },
        text = {
            OutlinedTextField(
                value = name,
                onValueChange = { name = it.take(NameStore.MAX_LENGTH) },
                label = { Text("이름") },
                singleLine = true,
            )
        },
        confirmButton = {
            TextButton(onClick = { NameStore.clean(name)?.let(onSave) }, enabled = NameStore.clean(name) != null) { Text("저장") }
        },
        dismissButton = { TextButton(onClick = onCancel) { Text("취소") } },
    )
}
