// 📷 보호자 모드 응급 사진 크게 보기 (#198): 알림 카드의 사진을 누르면 화면 전체로 본다.
// 사진 아래 [📹 실시간 영상 보기]·[⬇ 출동 영상 다운로드] (#200, 로봇카가 확정한 알림만).
package com.watchout.mobile.ui

import android.graphics.BitmapFactory
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.gestures.detectTransformGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.dp
import com.watchout.mobile.alert.AlertFormat
import com.watchout.mobile.family.FamilyAlert
import com.watchout.mobile.video.DispatchDownload
import com.watchout.mobile.video.VideoButtons
import kotlinx.coroutines.launch

/**
 * 응급 사진 크게 보기 (#198). 검은 바탕에 사진을 화면에 맞춰 보여 주고,
 * 두 손가락으로 확대·끌기, 두 번 누르면 확대/원래대로. [← 알림으로]나 뒤로 가기로 닫는다.
 * 사진은 이미 받은 알림 안의 것만 쓴다 (새로 받아 오거나 저장하지 않는다).
 * 로봇카가 확정한 알림이면 사진 아래에 영상 버튼 ([VideoButtons]: 실시간 24시간, 출동 영상 7일, #200).
 */
@Composable
fun AlertPhotoScreen(item: FamilyAlert, name: String, onClose: () -> Unit, onLiveView: () -> Unit = {}) {
    BackHandler(onBack = onClose)
    val a = item.alert
    val photo = a.photo
    val bitmap = remember(photo) { photo?.let { BitmapFactory.decodeByteArray(it.jpeg, 0, it.jpeg.size)?.asImageBitmap() } }
    var zoom by remember(a.id) { mutableStateOf(Zoom()) }
    var size by remember { mutableStateOf(IntSize.Zero) }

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
            TextButton(onClick = onClose) { Text("← 알림으로", color = Color.White) }
        }
        Column(Modifier.padding(horizontal = 16.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
            // 제목·한 줄은 알림 카드와 같은 글 (AlertFormat, [테스트]·확인 못 한 낙상 의심 #224 포함)
            Text(AlertFormat.title(name, a.source), color = Color.White, style = MaterialTheme.typography.titleMedium)
            Text(
                AlertFormat.detail(a),
                color = Color.White.copy(alpha = 0.8f),
                style = MaterialTheme.typography.bodySmall,
            )
        }
        Box(
            modifier = Modifier
                .weight(1f)
                .fillMaxWidth()
                .clipToBounds() // 확대한 사진이 위 제목·아래 안내를 덮지 않게
                .onSizeChanged { size = it }
                .pointerInput(a.id) {
                    detectTransformGestures { _, pan, zoomChange, _ ->
                        zoom = PhotoZoom.transform(
                            zoom, zoomChange, pan.x, pan.y, size.width.toFloat(), size.height.toFloat(),
                        )
                    }
                }
                .pointerInput(a.id) { detectTapGestures(onDoubleTap = { zoom = PhotoZoom.toggle(zoom) }) },
            contentAlignment = Alignment.Center,
        ) {
            if (bitmap == null) {
                Text("사진을 열 수 없어요.", color = Color.White)
            } else {
                Image(
                    bitmap = bitmap,
                    contentDescription = "응급 상황 사진 (크게)",
                    contentScale = ContentScale.Fit,
                    modifier = Modifier
                        .fillMaxSize()
                        .graphicsLayer {
                            scaleX = zoom.scale
                            scaleY = zoom.scale
                            translationX = zoom.offsetX
                            translationY = zoom.offsetY
                        },
                )
            }
        }
        VideoButtonsRow(item, onLiveView)
        Text(
            "두 손가락으로 확대 · 두 번 누르면 확대/원래대로",
            color = Color.White.copy(alpha = 0.6f),
            style = MaterialTheme.typography.bodySmall,
            modifier = Modifier.padding(16.dp),
        )
    }
}

/** 사진 아래 영상 버튼 (#200). 다운로드는 먼저 "이 폰에 남아요"를 묻는다 */
@Composable
private fun VideoButtonsRow(item: FamilyAlert, onLiveView: () -> Unit) {
    val a = item.alert
    val shown = remember(a.id, a.createdAtMillis) { VideoButtons.visible(a, System.currentTimeMillis()) }
    if (!shown.live && !shown.download) return
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var asking by remember { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var message by remember { mutableStateOf<String?>(null) }
    Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        if (shown.live) {
            Button(onClick = onLiveView, modifier = Modifier.fillMaxWidth()) { Text("📹 실시간 영상 보기") }
        }
        if (shown.download) {
            OutlinedButton(onClick = { asking = true }, enabled = !busy, modifier = Modifier.fillMaxWidth()) {
                Text(if (busy) "영상 찾는 중…" else "⬇ 출동 영상 다운로드", color = Color.White)
            }
        }
        message?.let { Text(it, color = Color.White, style = MaterialTheme.typography.bodySmall) }
    }
    if (asking) {
        AlertDialog(
            onDismissRequest = { asking = false },
            title = { Text("출동 영상 받기") },
            text = { Text("다운로드한 영상은 이 폰에 남아요. 받을까요?") },
            confirmButton = {
                TextButton(onClick = {
                    asking = false
                    busy = true
                    scope.launch {
                        message = DispatchDownload.start(context, a.patientUid, a.id, a.createdAtMillis).message
                        busy = false
                    }
                }) { Text("받기") }
            },
            dismissButton = { TextButton(onClick = { asking = false }) { Text("취소") } },
        )
    }
}
