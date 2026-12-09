// 📷 보호자 모드 응급 사진 크게 보기 (#198): 알림 카드의 사진을 누르면 화면 전체로 본다.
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
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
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
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.dp
import com.watchout.mobile.alert.AlertFormat
import com.watchout.mobile.alert.AlertSource
import com.watchout.mobile.family.FamilyAlert

/**
 * 응급 사진 크게 보기 (#198). 검은 바탕에 사진을 화면에 맞춰 보여 주고,
 * 두 손가락으로 확대·끌기, 두 번 누르면 확대/원래대로. [← 알림으로]나 뒤로 가기로 닫는다.
 * 사진은 이미 받은 알림 안의 것만 쓴다 (새로 받아 오거나 저장하지 않는다).
 */
@Composable
fun AlertPhotoScreen(item: FamilyAlert, name: String, onClose: () -> Unit) {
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
            val test = if (a.source == AlertSource.TEST) " [테스트]" else "" // 카드와 같게
            Text("🚨 ${name}님 쓰러짐 확인$test", color = Color.White, style = MaterialTheme.typography.titleMedium)
            Text(
                "${AlertFormat.time(a.createdAtMillis)} · ${AlertFormat.moving(a.moving)}",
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
        Text(
            "두 손가락으로 확대 · 두 번 누르면 확대/원래대로",
            color = Color.White.copy(alpha = 0.6f),
            style = MaterialTheme.typography.bodySmall,
            modifier = Modifier.padding(16.dp),
        )
    }
}
