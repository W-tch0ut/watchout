// 📹 보호자 실시간 영상 화면 (#200): 로봇팔 손목 카메라를 지금 본다. 최대 3분, 녹화·저장 없음.
// 보는 동안 영상 위에 반투명 🕹 조이스틱이 떠서 로봇카를 움직여 살펴볼 수 있다 (#205, GuardianDrive).
// 아래 [✅ 상황 종료]·[🚑 직접 신고]를 누르면 영상을 끄고 로봇카는 팔을 접고 집으로 간다 (#275).
package com.watchout.mobile.ui

import android.graphics.BitmapFactory
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.watchout.mobile.alert.CloseReason
import com.watchout.mobile.car.DriveUiState
import com.watchout.mobile.car.DriveUnlock
import com.watchout.mobile.family.FamilyAlert
import com.watchout.mobile.video.FirebaseGuardianDriveApi
import com.watchout.mobile.video.GuardianDrive
import com.watchout.mobile.video.GuardianDriveApi
import com.watchout.mobile.video.FirebaseLiveViewApi
import com.watchout.mobile.video.LiveViewApi
import com.watchout.mobile.video.LiveViewSession
import com.watchout.mobile.video.ServerClock
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob

/** 화면이 닫힌 뒤에도 stopLiveView를 마치게 하는 범위 (앱 전체에 하나) */
private val liveStopScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

/**
 * 실시간 영상 보기 (#200). 열리면 startLiveView, 차가 보내는 장면을 바꿔 보여 주고 남은 시간을 센다.
 * 시간이 다 되거나 [끄기]·뒤로 가기·화면을 떠나면 stopLiveView를 부르고 닫는다.
 * 장면은 화면에만 보여 주고 저장하지 않는다.
 *
 * 영상이 켜지면(서버가 보는 사람으로 적은 뒤) 영상 위에 반투명 조종 층([DriveOverlay])이 뜬다 (#205).
 * 환자 폰 조이스틱과 같은 모양·속도이고, 값은 [GuardianDrive]가 로봇카에 전한다. 🔒 조종 끝으로 숨기고 🎮 조종으로 다시 연다.
 */
@Composable
fun LiveViewScreen(
    item: FamilyAlert,
    name: String,
    onClose: () -> Unit,
    closing: Boolean = false,
    onCloseSituation: (CloseReason) -> Unit = {},
    api: LiveViewApi = FirebaseLiveViewApi,
    driveApi: GuardianDriveApi = FirebaseGuardianDriveApi,
) {
    val a = item.alert
    val scope = rememberCoroutineScope()
    val session = remember(item.key) {
        LiveViewSession(a.patientUid, a.id, api, CoroutineScope(scope.coroutineContext + SupervisorJob()), liveStopScope)
    }
    val drive = remember(item.key) {
        GuardianDrive(
            a.patientUid, driveApi, CoroutineScope(scope.coroutineContext + SupervisorJob()), liveStopScope,
            stamp = ServerClock::now,
        )
    }
    DisposableEffect(session) {
        session.start()
        onDispose {
            drive.release() // 움직이던 중이면 0 속도 (로봇카는 어차피 1초 뒤 선다)
            session.leave() // 화면을 떠나면 꼭 서버에 알린다
        }
    }
    val s by session.state.collectAsStateWithLifecycle()
    val driveFailed by drive.failed.collectAsStateWithLifecycle()
    var showStick by rememberSaveable(item.key) { mutableStateOf(true) }
    LaunchedEffect(s.closed) {
        if (s.closed) {
            drive.release()
            onClose()
        }
    }
    // 이 알림이 마무리되면(이 화면이든 다른 보호자든) 영상과 조종을 끈다 (#275)
    LaunchedEffect(a.isClosed) {
        if (a.isClosed) {
            drive.release()
            session.close()
        }
    }
    BackHandler { session.close() }
    // 서버가 보는 사람으로 적은 뒤에만 쓸 수 있다 (규칙: viewers/{나} > 지금)
    val canDrive = s.until != null && s.error == null && !s.closed

    val frame = s.frame
    val bitmap = remember(frame) { frame?.let { BitmapFactory.decodeByteArray(it.jpeg, 0, it.jpeg.size)?.asImageBitmap() } }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(Color.Black)
            .safeDrawingPadding(),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth().padding(horizontal = 8.dp, vertical = 4.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            TextButton(onClick = session::close) { Text("← 알림으로", color = Color.White) }
        }
        Column(Modifier.padding(horizontal = 16.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
            Text("📹 ${name}님 곁 로봇카 카메라", color = Color.White, style = MaterialTheme.typography.titleMedium)
            Text(
                s.remaining?.let { "남은 시간 $it · 녹화하지 않아요" } ?: "연결하는 중…",
                color = Color.White.copy(alpha = 0.8f),
                style = MaterialTheme.typography.bodySmall,
            )
        }
        Box(
            modifier = Modifier.weight(1f).fillMaxWidth(),
            contentAlignment = Alignment.Center,
        ) {
            if (bitmap != null) {
                Image(
                    bitmap = bitmap,
                    contentDescription = "로봇카 카메라 실시간 영상",
                    contentScale = ContentScale.Fit,
                    modifier = Modifier.fillMaxSize(),
                )
            }
            val notice = s.error ?: s.notice ?: if (bitmap == null && s.until == null) "연결하는 중…" else null
            notice?.let {
                Text(
                    it,
                    color = Color.White,
                    style = MaterialTheme.typography.bodyLarge,
                    modifier = Modifier.background(Color.Black.copy(alpha = 0.6f)).padding(12.dp),
                )
            }
            if (canDrive && showStick) {
                DriveOverlay(
                    drive = DriveUiState(unlock = DriveUnlock.MANUAL),
                    onEnd = {
                        drive.release()
                        showStick = false
                    },
                    onInput = drive::setInput,
                    modifier = Modifier.fillMaxSize(),
                )
            } else if (canDrive) {
                Button(
                    onClick = { showStick = true },
                    modifier = Modifier.align(Alignment.BottomStart).padding(12.dp),
                ) { Text("🎮 조종") }
            }
            if (canDrive && showStick && driveFailed) {
                Text(
                    "로봇카에 조종을 전하지 못했어요",
                    color = Color.White,
                    style = MaterialTheme.typography.bodySmall,
                    modifier = Modifier.align(Alignment.TopStart).background(Color.Black.copy(alpha = 0.6f)).padding(8.dp),
                )
            }
        }
        if (a.canClose(System.currentTimeMillis())) {
            SituationButtons(
                name = name,
                busy = closing,
                onConfirm = onCloseSituation,
                modifier = Modifier.fillMaxWidth().padding(start = 16.dp, end = 16.dp, top = 12.dp),
                dark = true,
            )
        }
        Button(onClick = session::close, modifier = Modifier.fillMaxWidth().padding(16.dp)) { Text("끄기") }
    }
}
