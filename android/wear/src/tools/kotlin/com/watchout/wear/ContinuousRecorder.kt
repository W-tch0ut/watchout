// 삼성 유니버설 제스처 수집용 연속 기록기 ("WatchOut 도구" 앱의 "삼성 제스처 수집", src/tools, #180).
// 화면이 켜져 있는 동안 가속도·자이로(200Hz 요청)와 심박 광센서(PPG)를 실제 시각과 함께 session__*.csv로 쓴다.
// 나중에 PC(tools/collect_samsung_gestures.ps1)가 삼성 인식 로그 시각에 맞춰 잘라 라벨을 붙인다.
// 데이터 모으기(#236, collect/CollectSession)도 이 기록기를 쓴다: kind를 주면 collect__<kind>__<시각>.csv에
// 가속도·자이로만 쓰고, 표시 줄(mark)을 끼워 넣을 수 있다.
package com.watchout.wear

import android.content.Context
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.os.Handler
import android.os.HandlerThread
import android.os.SystemClock
import com.watchout.gesture.ClockConverter
import com.watchout.gesture.CollectKind
import com.watchout.gesture.CollectProtocol
import com.watchout.gesture.Ppg
import com.watchout.gesture.SessionCsv
import com.watchout.gesture.WearingHand
import java.io.BufferedWriter
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.concurrent.atomic.AtomicInteger
import java.util.concurrent.atomic.AtomicIntegerArray

/**
 * 삼성 제스처 수집용 연속 기록기.
 *
 * 화면이 켜져 있는 동안 센서 값을 **실제 시각**과 함께 파일에 계속 쓴다.
 * 나중에 PC에서 삼성 유니버설 제스처 로그의 인식 시각에 맞춰 잘라낸다.
 *
 * - 가속도·자이로: 200Hz 요청 (특별한 권한 없이 받을 수 있는 최대 속도. 실제 워치는 약 100Hz)
 * - 심박 원시 신호(PPG, 삼성 "HR Raw Sensor"): 신체 센서 권한이 있을 때만
 *
 * 삼성 제스처 인식 로그는 워치 앱이 읽을 수 없다(안드로이드 13+ 로그 접근 제한).
 * 그래서 수집이 끝난 뒤 PC가 워치 로그 버퍼를 꺼낸다. (tools/collect_samsung_gestures.ps1)
 *
 * 센서 값이 많아서(초당 400줄 이상) 화면 스레드가 아닌 별도 스레드에서 받고 쓴다.
 * 파일은 워치 안에만 저장한다. 센서 원본은 서버로 보내지 않는다. (CLAUDE.md 보안 규칙)
 */
class ContinuousRecorder(context: Context) : SensorEventListener {

    // ── 센서·저장 위치 ──

    private val sensorManager = context.getSystemService(SensorManager::class.java)
    private val accelerometer: Sensor? = sensorManager.getDefaultSensor(Sensor.TYPE_ACCELEROMETER)
    private val gyroscope: Sensor? = sensorManager.getDefaultSensor(Sensor.TYPE_GYROSCOPE)

    /** 삼성 심박 원시 신호 센서. 기종에 따라 없을 수 있다. */
    val ppgSensor: Sensor? = sensorManager.getSensorList(Sensor.TYPE_ALL)
        .firstOrNull { it.stringType == Ppg.STRING_TYPE }

    val directory: File = (context.getExternalFilesDir(DIR_NAME) ?: File(context.filesDir, DIR_NAME))
        .apply { mkdirs() }

    // ── 화면에 보여줄 진행 상황 ──

    /** [acc, gyr, ppg] 받은 개수. 화면에서 기록이 잘 되는지 보여주는 용도 */
    val counts = AtomicIntegerArray(3)

    /** 화면에 보여줄 심박 광센서 값: 가장 최근 값과, 마지막으로 [takePpgRange]한 뒤의 최소·최대 */
    private val ppgLatest = AtomicInteger(NO_PPG)
    private val ppgMin = AtomicInteger(Int.MAX_VALUE)
    private val ppgMax = AtomicInteger(Int.MIN_VALUE)

    // ── 기록 상태 ──

    private var thread: HandlerThread? = null

    /** 기록 스레드에 일을 넘기는 손잡이 (표시 줄 쓰기). 기록 중일 때만 있다 */
    @Volatile private var handler: Handler? = null

    // 화면 스레드(start/stop)와 기록 스레드(onSensorChanged)가 같이 보므로 @Volatile
    @Volatile private var writer: BufferedWriter? = null

    @Volatile private var clock: ClockConverter? = null

    /** onSensorChanged 전용 (기록 스레드에서만 쓴다) */
    private val lineBuffer = StringBuilder(128)

    // ── 시작·멈춤 ──

    /**
     * 기록을 시작한다.
     * @param withPpg 심박 원시 신호도 기록할지 (권한이 있을 때만 true로 부른다)
     * @param kind 데이터 모으기(#236) 기록이면 그 종류. 주면 파일 이름이 `collect__<kind>__<시각>.csv`,
     *   정보 줄이 `hand, imu_period_us, kind`가 된다(심박은 쓰지 않으므로 [withPpg]는 false로 부른다).
     *   null이면 예전처럼 삼성 제스처 수집 `session__<시각>.csv`
     * @return 기록 중인 파일. 가속도·자이로가 없으면 null
     */
    fun start(hand: WearingHand, withPpg: Boolean, kind: CollectKind? = null): File? {
        if (accelerometer == null || gyroscope == null) return null
        stop()
        for (i in 0 until counts.length()) counts.set(i, 0)
        ppgLatest.set(NO_PPG)

        val stamp = SimpleDateFormat(CollectProtocol.STAMP_PATTERN, Locale.ROOT).format(Date())
        val file = File(directory, if (kind == null) "session__$stamp.csv" else CollectProtocol.fileName(kind, stamp))
        val ppg = ppgSensor.takeIf { withPpg }
        val info = linkedMapOf("hand" to hand.name, "imu_period_us" to IMU_PERIOD_US.toString())
        if (kind == null) info["ppg"] = ppg?.name ?: "none" else info["kind"] = kind.id
        // 1초에 200줄 넘게 쓰므로 버퍼를 크게 잡아 실제 쓰기 횟수를 줄인다.
        val out = file.bufferedWriter(bufferSize = WRITE_BUFFER_CHARS)
        out.write(SessionCsv.infoLine(info))
        out.newLine()
        out.write(SessionCsv.HEADER)
        out.newLine()

        clock = ClockConverter(System.currentTimeMillis(), SystemClock.elapsedRealtimeNanos())
        writer = out
        val handlerThread = HandlerThread("session-recorder").apply { start() }
        thread = handlerThread
        val h = Handler(handlerThread.looper)
        handler = h
        sensorManager.registerListener(this, accelerometer, IMU_PERIOD_US, h)
        sensorManager.registerListener(this, gyroscope, IMU_PERIOD_US, h)
        if (ppg != null) sensorManager.registerListener(this, ppg, SensorManager.SENSOR_DELAY_FASTEST, h)
        return file
    }

    /**
     * 표시 줄 `<epochMs>,mark,<글>`을 끼워 넣는다 (#236). 센서 줄과 섞여 깨지지 않게 기록 스레드에서 쓴다.
     * 시각은 받은 순간([epochMs])이라 바로 앞뒤 센서 줄보다 조금 이르거나 늦을 수 있다(PC는 시각으로 맞춘다).
     * 표시는 드물고 중요해서 쓰자마자 파일에 내려 둔다(앱이 갑자기 죽어도 남게).
     * @return 기록 중이 아니면 false
     */
    fun mark(epochMs: Long, text: String): Boolean {
        val out = writer ?: return false
        val h = handler ?: return false
        val line = SessionCsv.markLine(epochMs, text)
        return h.post {
            runCatching {
                out.write(line)
                out.newLine()
                out.flush()
            }
        }
    }

    fun stop() {
        sensorManager.unregisterListener(this)
        val t = thread ?: return
        // 닫을 파일을 지금 붙잡아 둔다. 곧바로 start()가 불려 새 파일이 생겨도 그 파일은 건드리지 않는다.
        val closing = writer
        writer = null
        clock = null
        thread = null
        handler = null
        // 기록 스레드에 이미 쌓인 값을 다 처리한 뒤 파일을 닫고 스레드를 끝낸다.
        Handler(t.looper).post {
            runCatching { closing?.flush(); closing?.close() }
            t.quitSafely()
        }
    }

    /**
     * 최근 심박 광센서 값(풀어낸 정수)과, 지난번 부른 뒤 얼마나 변했는지(최대-최소). 값이 없으면 null.
     * 부를 때마다 변화폭을 새로 센다. 손가락을 움직이면 변화폭이 확 커지는지 화면에서 보려고 쓴다.
     */
    fun takePpgRange(): Pair<Int, Int>? {
        val latest = ppgLatest.get()
        val lo = ppgMin.getAndSet(Int.MAX_VALUE)
        val hi = ppgMax.getAndSet(Int.MIN_VALUE)
        if (latest == NO_PPG) return null
        return latest to if (hi >= lo) hi - lo else 0
    }

    // ── 센서 값 받기 (기록 스레드) ──

    override fun onSensorChanged(event: SensorEvent) {
        val out = writer ?: return
        val c = clock ?: return
        val (name, index) = when (event.sensor) {
            accelerometer -> SessionCsv.ACC to 0
            gyroscope -> SessionCsv.GYRO to 1
            else -> SessionCsv.PPG to 2
        }
        // 기록 스레드 하나에서만 불리므로 StringBuilder 하나를 재사용한다. (쓰레기·GC 감소)
        lineBuffer.setLength(0)
        SessionCsv.appendLine(lineBuffer, c.toEpochMs(event.timestamp), name, event.values).append('\n')
        out.append(lineBuffer)
        counts.incrementAndGet(index)
        if (index == 2) {
            Ppg.decode(event.values)?.toInt()?.let { v ->
                ppgLatest.set(v)
                ppgMin.accumulateAndGet(v, ::minOf)
                ppgMax.accumulateAndGet(v, ::maxOf)
            }
        }
    }

    override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) = Unit

    companion object {
        const val DIR_NAME = "sessions"
        const val IMU_PERIOD_US = 5_000 // 200Hz
        private const val WRITE_BUFFER_CHARS = 64 * 1024
        private const val NO_PPG = Int.MIN_VALUE
    }
}
