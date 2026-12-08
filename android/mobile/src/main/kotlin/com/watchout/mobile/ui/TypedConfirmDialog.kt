// 문장을 똑같이 따라 써야 눌리는 확인 창 (#113): 보호자 삭제·로봇카 끊기·계정 초기화에 쓴다.

package com.watchout.mobile.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.unit.dp
import com.watchout.mobile.safety.SafetyPhrase

/**
 * 문장을 똑같이 따라 써야 [confirmLabel]이 눌리는 확인 창 (#113, 보호자 삭제·로봇카 끊기·계정 초기화).
 * 문장은 [SafetyPhrase]에서 만든다. [onConfirm]·[onDismiss]를 부른 뒤 창을 닫는 것은 부르는 쪽이 한다.
 *
 * @param message 무엇이 일어나는지. 뒤에 "계속하려면 아래 문장을 똑같이 적어 주세요."가 붙는다
 */
@Composable
fun TypedConfirmDialog(
    title: String,
    message: String,
    phrase: String,
    confirmLabel: String,
    onConfirm: () -> Unit,
    onDismiss: () -> Unit,
) {
    var typed by remember(phrase) { mutableStateOf("") }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(title) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("$message\n계속하려면 아래 문장을 똑같이 적어 주세요.")
                Text(phrase, style = MaterialTheme.typography.titleSmall, color = MaterialTheme.colorScheme.error)
                OutlinedTextField(value = typed, onValueChange = { typed = it }, label = { Text("여기에 똑같이 적기") })
            }
        },
        confirmButton = {
            TextButton(onClick = onConfirm, enabled = SafetyPhrase.matches(typed, phrase)) {
                Text(confirmLabel, color = MaterialTheme.colorScheme.error)
            }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("취소") } },
    )
}
