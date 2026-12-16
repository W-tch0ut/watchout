// 보호자 모드 화면 (#50, #113): 🔔 알림 탭(받은 응급 알림 카드·사진)과
// ⚙️ 설정의 "연결된 가족"([FamilySection], 초대 코드 입력·연결 끊기).

package com.watchout.mobile.ui

import com.watchout.mobile.activity.ActivityFormat
import com.watchout.mobile.activity.CarActivity
import android.Manifest
import android.graphics.BitmapFactory
import android.os.Build
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.foundation.clickable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.watchout.mobile.alert.AlertFormat
import com.watchout.mobile.alert.AlertPhoto
import com.watchout.mobile.alert.CloseReason
import com.watchout.mobile.family.FamilyAlert
import com.watchout.mobile.family.GuardianHomeUiState
import com.watchout.mobile.family.GuardianHomeViewModel
import com.watchout.mobile.link.InviteCode
import com.watchout.mobile.link.LinkedPatient

// ── 🔔 알림 탭 ──

/**
 * 보호자 모드 🔔 알림 탭 (#50, #113): 받은 알림 (사진·움직임·119 시뮬레이션. 화면에 보이면 자동으로 확인).
 * 앱이 켜져 있는 동안 실시간으로 새 알림이 위에 붙는다. 연결된 가족은 ⚙️ 설정의 [FamilySection]에 있다.
 */
@Composable
fun GuardianHomeScreen(
    vm: GuardianHomeViewModel,
    nameOf: @Composable (uid: String, fallback: String) -> String = { _, fallback -> fallback },
) {
    val s by vm.state.collectAsStateWithLifecycle()
    // 사진을 눌러 크게 보는 중인 알림 (#198). 목록이 바뀌어도 같은 알림을 찾아 보여 준다
    var viewingKey by remember { mutableStateOf<String?>(null) }
    // 실시간 영상을 보는 중인 알림 (#200). 닫으면 사진 화면으로 돌아간다
    var liveKey by remember { mutableStateOf<String?>(null) }
    // 받은 알림은 이 화면에 보이면 확인한 것으로 한다 ([확인했어요]를 누르지 않아도, #113)
    LaunchedEffect(s.alerts) {
        s.alerts.filter { !it.alert.isAcknowledged && it.alert.id !in s.acking }.forEach(vm::acknowledge)
    }
    // 앱이 꺼져 있어도 오는 가족 응급 푸시(#77)를 띄우려면 알림 권한이 필요하다 (안드로이드 13+).
    // 보호자 화면을 처음 열 때 한 번 묻는다. 거절해도 이 화면의 알림 목록은 그대로 보인다.
    val notifyPermission = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { }
    LaunchedEffect(Unit) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            notifyPermission.launch(Manifest.permission.POST_NOTIFICATIONS)
        }
    }
    s.alerts.firstOrNull { it.key == liveKey }?.let { item ->
        LiveViewScreen(
            item,
            name = nameOf(item.alert.patientUid, item.patientName),
            onClose = { liveKey = null },
            closing = item.alert.id in s.closing,
            onCloseSituation = { reason -> vm.closeSituation(item, reason) },
        )
        return
    }
    s.alerts.firstOrNull { it.key == viewingKey }?.let { item ->
        AlertPhotoScreen(
            item,
            name = nameOf(item.alert.patientUid, item.patientName),
            onClose = { viewingKey = null },
            onLiveView = { liveKey = item.key },
        )
        return
    }
    Column(
        modifier = Modifier
            .fillMaxSize()
            .safeDrawingPadding()
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        AppTitle()

        (s.errorMessage ?: s.message)?.let { text ->
            Row(verticalAlignment = Alignment.CenterVertically) {
                val color = if (s.errorMessage != null) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.primary
                Text(text, color = color, modifier = Modifier.weight(1f))
                TextButton(onClick = vm::dismissMessage) { Text("닫기") }
            }
        }

        // 목록 전체를 한 번에 스크롤한다: 가족 카드 → 알림 제목 → 알림들
        LazyColumn(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            // 연결된 가족·연결하기는 ⚙️ 설정에 있다 (#113). 아직 연결 전이면 안내만
            if (!s.isLoading && s.patients.isEmpty()) {
                item {
                    Text(
                        "아직 연결된 가족이 없어요. ⚙️ 설정 → 연결된 가족에서 가족이 보낸 초대 코드를 입력해 주세요.",
                        style = MaterialTheme.typography.bodyMedium,
                    )
                }
            }
            item {
                val badge = if (s.unacknowledgedCount > 0) "  (확인 안 함 ${s.unacknowledgedCount})" else ""
                Text("받은 알림$badge", style = MaterialTheme.typography.titleMedium, modifier = Modifier.padding(top = 8.dp))
            }
            if (!s.isLoading && s.alerts.isEmpty()) {
                item { Text("아직 받은 알림이 없어요. 응급 상황이 확정되면 여기에 사진과 상태가 표시돼요.") }
            }
            items(s.alerts, key = { it.key }) { item ->
                AlertCard(
                    item,
                    name = nameOf(item.alert.patientUid, item.patientName),
                    onPhoto = { viewingKey = item.key },
                    closing = item.alert.id in s.closing,
                    onCloseSituation = { reason -> vm.closeSituation(item, reason) },
                )
            }
            // 로봇카 최근 활동 (#302): 누가(워치 손짓·버튼·음성, 폰 버튼, 채팅) 어떤 명령을 보냈고 갔는지.
            // 보호자는 한 가족만 돌본다 (#113)
            s.patients.firstOrNull()?.let { p ->
                item(key = "activity") { ActivityCard(s.activity[p.uid].orEmpty()) }
            }
        }
    }
}

/** 알림 한 장: 누가 · 언제 · 움직임 · 사진 · 119 시뮬레이션 · 확인한 사람 · 마무리(상황 종료·직접 신고, #275) */
@Composable
private fun AlertCard(
    item: FamilyAlert,
    name: String,
    onPhoto: () -> Unit,
    closing: Boolean,
    onCloseSituation: (CloseReason) -> Unit,
) {
    val a = item.alert
    // 확인 안 한 알림은 눈에 띄게 빨간 계열 바탕
    val colors = if (a.isAcknowledged) {
        CardDefaults.cardColors()
    } else {
        CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.errorContainer)
    }
    Card(Modifier.fillMaxWidth(), colors = colors) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Text(AlertFormat.title(name, a.source), style = MaterialTheme.typography.titleMedium)
            Text(AlertFormat.detail(a))
            a.photo?.let { AlertPhotoView(it, onClick = onPhoto) }
            Text("🚑 119 연락: 시뮬레이션 (실제로 전화하지 않았어요)", style = MaterialTheme.typography.bodySmall)
            if (a.isAcknowledged) {
                Text("✅ ${a.ackedByName}님이 확인했어요", style = MaterialTheme.typography.bodySmall)
            }
            AlertFormat.closed(a)?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
            if (a.canClose(System.currentTimeMillis())) {
                SituationButtons(name = name, busy = closing, onConfirm = onCloseSituation, modifier = Modifier.fillMaxWidth())
            }
        }
    }
}

/**
 * 🚗 로봇카 최근 활동 (#302). 처음엔 [ACTIVITY_SHORT]줄, [더 보기]로 전부(최대 30줄).
 * 글은 환자 폰 🚗 최근 일과 같다. 받아쓴 말·센서 값은 없다.
 */
@Composable
private fun ActivityCard(lines: List<CarActivity>) {
    var expanded by remember { mutableStateOf(false) }
    Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text("🚗 로봇카 최근 활동", style = MaterialTheme.typography.titleMedium)
            if (lines.isEmpty()) {
                Text("아직 기록이 없어요. 가족이 워치·폰으로 로봇카에 시키면 여기에 남아요.", style = MaterialTheme.typography.bodySmall)
                return@Column
            }
            val now = System.currentTimeMillis()
            val shown = if (expanded) lines else lines.take(ACTIVITY_SHORT)
            shown.forEach { a ->
                val color = if (a.ok) MaterialTheme.colorScheme.onSurface else MaterialTheme.colorScheme.error
                Text(ActivityFormat.line(a, now), style = MaterialTheme.typography.bodySmall, color = color)
            }
            if (lines.size > ACTIVITY_SHORT) {
                TextButton(onClick = { expanded = !expanded }) { Text(if (expanded) "접기" else "더 보기 (${lines.size}개)") }
            }
        }
    }
}

private const val ACTIVITY_SHORT = 5

/** Firestore에 담긴 JPEG을 그림으로 바꿔 보여준다. 깨진 데이터면 안내 글만. 누르면 크게 보기 (#198) */
@Composable
private fun AlertPhotoView(photo: AlertPhoto, onClick: () -> Unit) {
    val bitmap = remember(photo) { BitmapFactory.decodeByteArray(photo.jpeg, 0, photo.jpeg.size)?.asImageBitmap() }
    if (bitmap == null) {
        Text("사진을 열 수 없어요.", style = MaterialTheme.typography.bodySmall)
    } else {
        Image(
            bitmap = bitmap,
            contentDescription = "응급 상황 사진",
            contentScale = ContentScale.Fit,
            modifier = Modifier
                .fillMaxWidth()
                .heightIn(max = 240.dp)
                .clickable(onClickLabel = "사진 크게 보기", onClick = onClick),
        )
        Text("🔍 사진을 누르면 크게 볼 수 있어요", style = MaterialTheme.typography.bodySmall)
    }
}

// ── ⚙️ 설정의 연결된 가족 ──

/**
 * ⚙️ 설정의 "연결된 가족" (#113). 보호자는 한 번에 **한 가족만** 돌본다:
 * 연결 전이면 [가족 연결](초대 코드 입력), 연결돼 있으면 이름과 [연결 끊기]만.
 */
@Composable
fun FamilySection(vm: GuardianHomeViewModel, nameOf: @Composable (String, String) -> String) {
    val s by vm.state.collectAsStateWithLifecycle()
    var leaving by remember { mutableStateOf<LinkedPatient?>(null) }
    Column(Modifier.fillMaxWidth().padding(vertical = 12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        Text("연결된 가족", style = MaterialTheme.typography.titleMedium)
        val p = s.patients.firstOrNull()
        when {
            s.isLoading -> Text("불러오는 중…", style = MaterialTheme.typography.bodySmall)
            p == null -> {
                Text("가족(환자) 폰에 뜬 ${InviteCode.LENGTH}자리 초대 코드로 연결해요.", style = MaterialTheme.typography.bodySmall)
                OutlinedButton(onClick = vm::openCodeDialog, modifier = Modifier.fillMaxWidth()) { Text("가족 연결") }
            }
            else -> Row(verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text(nameOf(p.uid, p.name), style = MaterialTheme.typography.bodyLarge)
                    if (p.uid in s.disconnected) {
                        Text("가족이 연결을 끊었어요. 알림을 볼 수 없어요.", color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
                    }
                }
                TextButton(onClick = { leaving = p }) { Text("연결 끊기") }
            }
        }
    }
    if (s.showCodeDialog) {
        CodeDialog(s, onChange = vm::onCodeChange, onSubmit = vm::submitCode, onCancel = vm::closeCodeDialog)
    }
    leaving?.let { p ->
        AlertDialog(
            onDismissRequest = { leaving = null },
            title = { Text("연결을 끊을까요?") },
            text = { Text("${p.name}님의 응급 알림을 더 받지 않아요. 다시 연결하려면 새 초대 코드가 필요해요.") },
            confirmButton = {
                TextButton(onClick = {
                    vm.leave(p)
                    leaving = null
                }) { Text("연결 끊기") }
            },
            dismissButton = { TextButton(onClick = { leaving = null }) { Text("취소") } },
        )
    }
}

/** 초대 코드 입력 창 */
@Composable
private fun CodeDialog(s: GuardianHomeUiState, onChange: (String) -> Unit, onSubmit: () -> Unit, onCancel: () -> Unit) {
    AlertDialog(
        onDismissRequest = onCancel,
        title = { Text("가족 연결") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("가족(환자) 폰의 [초대 코드]에 뜬 숫자 ${InviteCode.LENGTH}자리를 입력해 주세요.")
                OutlinedTextField(
                    value = s.codeInput,
                    onValueChange = onChange,
                    label = { Text("코드") },
                    singleLine = true,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.NumberPassword),
                )
                s.codeError?.let { Text(it.message, color = MaterialTheme.colorScheme.error) }
            }
        },
        confirmButton = {
            TextButton(onClick = onSubmit, enabled = !s.isLinking) { Text(if (s.isLinking) "연결 중…" else "연결") }
        },
        dismissButton = { TextButton(onClick = onCancel, enabled = !s.isLinking) { Text("취소") } },
    )
}
