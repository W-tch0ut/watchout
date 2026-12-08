// 튜토리얼 "보호자 앱 연결" 단계 화면 (#113, #114): 보호자마다 초대 코드 만들기와 연결 상태.

package com.watchout.mobile.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.watchout.mobile.guardian.Guardian
import com.watchout.mobile.guardian.GuardianValidator
import com.watchout.mobile.patient.PatientViewModel

/**
 * 튜토리얼 "보호자 앱 연결" 단계 (#113). 보호자를 등록한 바로 다음에 초대 코드를 보내 보호자 앱과 연결한다.
 * 나중에 설정에서 찾아 하지 않아도 되게, 처음 설정할 때 같이 한다.
 *
 * 순서: [초대 코드 만들기] → 6자리 코드를 만들어 서버에 저장(10분 유효, 한 번 쓰면 지움) → 화면에 크게 보여 줌(#114, 문자는 안 보냄)
 *       → 보호자가 WatchOut을 깔고 **보호자 모드**로 로그인해 코드를 넣으면 연결된다 (✅로 바뀐다).
 */
@Composable
fun InviteStep(
    guardians: List<Guardian>,
    patientVm: PatientViewModel,
    nameOf: @Composable (uid: String, fallback: String) -> String = { _, fallback -> fallback },
) {
    val state by patientVm.state.collectAsStateWithLifecycle()

    Column(
        Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Card(Modifier.fillMaxWidth()) {
            Text(
                "1. 아래에서 [초대 코드 만들기]를 눌러요. 화면에 6자리 코드가 크게 떠요. 보호자에게 말이나 메신저로 알려 주세요.\n" +
                    "2. 보호자 폰에 WatchOut을 설치하고 '보호자' 모드로 로그인해요.\n" +
                    "3. 받은 코드를 10분 안에 입력하면 연결돼요. 연결되면 ✅로 바뀌어요.\n\n" +
                    "연결하면 넘어졌을 때 보호자 앱으로 사진과 알림이 가요. 연결하지 않아도 문자는 가요.",
                style = MaterialTheme.typography.bodyMedium,
                modifier = Modifier.padding(16.dp),
            )
        }
        guardians.forEach { g ->
            Card(Modifier.fillMaxWidth()) {
                Row(Modifier.padding(16.dp), verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text("${g.name} (${g.relation})", style = MaterialTheme.typography.titleMedium)
                        Text(GuardianValidator.formatPhone(g.phone), style = MaterialTheme.typography.bodySmall)
                    }
                    val link = state.linkedGuardians.firstOrNull { it.guardianId == g.id }
                    if (link != null) {
                        // 보호자가 앱에서 정한 이름으로 보여준다 (#113)
                        Text("✅ ${nameOf(link.guardianUid, link.guardianName)}님 연결됨", color = MaterialTheme.colorScheme.primary)
                    } else {
                        Button(
                            onClick = { patientVm.createInvite(g) }, // 문자를 보내지 않아서 문자 권한이 필요 없다 (#114)
                            enabled = state.invitingId == null,
                        ) { Text(if (state.invitingId == g.id) "만드는 중…" else "초대 코드 만들기") }
                    }
                }
            }
        }
        state.errorMessage?.let { Text(it, color = MaterialTheme.colorScheme.error) }
    }
    state.invite?.let { InviteResultDialog(it, onClose = patientVm::dismissInvite) }
}
