// 워치 센서 읽기: 가속도·자이로 50Hz를 SensorSample로 묶고, 기압·착용 여부·심박 광센서(PPG)도 같이 넘긴다.
// 감지 서비스(DetectionPipeline), 제스처 등록(GestureCapture), 개발 도구가 함께 쓴다 (#41, #45, #141).
package com.watchout.wear

import android.content.Context
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.os.Handler
import com.watchout.gesture.Ppg
import com.watchout.gesture.SampleRateLimiter
import com.watchout.gesture.SensorSample

/**
 * 워치의 가속도·자이로를 50Hz로 읽어서 [SensorSample]로 묶어 준다.
 *
 * 가속도와 자이로는 따로따로 도착한다. 그래서 가장 최근 자이로 값을 기억해 두었다가
 * 가속도가 들어올 때 같이 묶는다. 가속도 이벤트가 50Hz보다 자주 오면(기기마다 다름)
 * 18ms보다 가까운 샘플은 건너뛰어 대략 50Hz로 맞춘다.
 *
 * 기압계가 있으면 기압(hPa)도 따로 넘겨준다 (손목 높이 보기, [com.watchout.gesture.HeightTracker]).
 * 착용 감지 센서가 있으면 찼는지/벗었는지도 넘겨준다 ("보러 오기"는 벗어 놓은 워치로 부르지 않는다, #141).
 *
 * 삼성 심박 광센서(PPG)가 있고 심박 권한이 있으면, 가장 최근 PPG 값을 샘플에 같이 붙인다 (제스처 인식용).
 * 권한이 없으면 등록이 조용히 실패하고 [SensorSample.ppg]는 NaN이 된다. 이때 제스처는 6축만으로 비교된다.
 */
class SensorStreamer(context: Context) : SensorEventListener {

    private val sensorManager = context.getSystemService(SensorManager::class.java)
    private val accelerometer: Sensor? = sensorManager.getDefaultSensor(Sensor.TYPE_ACCELEROMETER)
    private val gyroscope: Sensor? = sensorManager.getDefaultSensor(Sensor.TYPE_GYROSCOPE)
    private val barometer: Sensor? = sensorManager.getDefaultSensor(Sensor.TYPE_PRESSURE)
    private val offBody: Sensor? = sensorManager.getDefaultSensor(Sensor.TYPE_LOW_LATENCY_OFFBODY_DETECT)
    private val ppgSensor: Sensor? = sensorManager.getSensorList(Sensor.TYPE_ALL).firstOrNull { it.stringType == Ppg.STRING_TYPE }

    private val latestGyro = FloatArray(3)
    private val rateLimiter = SampleRateLimiter(MIN_INTERVAL_MS)

    // start/stop(메인 스레드)이 쓰고 센서 스레드가 읽으므로 @Volatile
    @Volatile private var latestPpg = Float.NaN
    @Volatile private var listener: ((SensorSample) -> Unit)? = null
    @Volatile private var pressureListener: ((Long, Float) -> Unit)? = null
    @Volatile private var wornListener: ((Boolean) -> Unit)? = null
    private var handler: Handler? = null

    /** 심박 광센서를 켜 두었는가 ([setPpg]) */
    @Volatile var ppgOn = false
        private set

    val isAvailable: Boolean get() = accelerometer != null && gyroscope != null

    /**
     * @param onPressure (시각 ms, 기압 hPa). 기압계가 없으면 불리지 않는다
     * @param onWorn 찼으면 true, 벗었으면 false. 바뀔 때마다 (등록하면 지금 상태가 한 번 온다). 센서가 없으면 불리지 않는다
     * @param ppg 심박 광센서를 켤지. 끄면 [SensorSample.ppg]는 NaN (나중에 [setPpg]로 바꿀 수 있다)
     * @param handler 센서 값을 받을 스레드. null이면 화면(메인) 스레드. 감지 서비스는 전용 스레드를 넘겨 화면이 버벅이지 않게 한다 (#113)
     * @return 센서가 없으면 false
     */
    fun start(
        onPressure: ((Long, Float) -> Unit)? = null,
        onWorn: ((Boolean) -> Unit)? = null,
        ppg: Boolean = true,
        handler: Handler? = null,
        onSample: (SensorSample) -> Unit,
    ): Boolean {
        if (!isAvailable) return false
        stop()
        listener = onSample
        pressureListener = onPressure
        wornListener = onWorn
        this.handler = handler
        rateLimiter.reset()
        latestPpg = Float.NaN
        // 가속도·자이로는 서로 짝을 맞춰야 해서 바로바로 받는다
        sensorManager.registerListener(this, gyroscope, SAMPLING_PERIOD_US, handler)
        sensorManager.registerListener(this, accelerometer, SAMPLING_PERIOD_US, handler)
        // 기압계는 0.5초씩 모아서 받는다 (CPU를 덜 깨워 배터리 절약, 높이에는 충분).
        // 심박 광센서는 제스처 모양에 쓰여 움직임과 시각이 맞아야 해서 바로바로 받는다
        if (onPressure != null && barometer != null) {
            sensorManager.registerListener(this, barometer, SensorManager.SENSOR_DELAY_GAME, BATCH_US, handler)
        }
        // 착용 감지는 바뀔 때만 온다 (배터리 부담 거의 없음)
        if (onWorn != null && offBody != null) {
            sensorManager.registerListener(this, offBody, SensorManager.SENSOR_DELAY_NORMAL, handler)
        }
        setPpg(ppg)
        return true
    }

    /**
     * 심박 광센서를 켜거나 끈다. 늘 켜 두면 LED와 CPU를 계속 써서, 감지 서비스는 화면이 켜져 있을 때만 켠다 (#179).
     * 권한이 없으면 등록이 실패할 뿐 다른 센서에는 영향이 없다
     */
    fun setPpg(on: Boolean) {
        if (ppgSensor == null || on == ppgOn) return
        ppgOn = on
        if (on) {
            runCatching { sensorManager.registerListener(this, ppgSensor, SensorManager.SENSOR_DELAY_FASTEST, handler) }
        } else {
            sensorManager.unregisterListener(this, ppgSensor)
            latestPpg = Float.NaN
        }
    }

    fun stop() {
        sensorManager.unregisterListener(this)
        ppgOn = false
        latestPpg = Float.NaN
        listener = null
        pressureListener = null
        wornListener = null
    }

    override fun onSensorChanged(event: SensorEvent) {
        when (event.sensor.type) {
            Sensor.TYPE_GYROSCOPE -> event.values.copyInto(latestGyro, endIndex = 3)
            Sensor.TYPE_PRESSURE -> pressureListener?.invoke(event.timestamp / 1_000_000, event.values[0])
            Sensor.TYPE_LOW_LATENCY_OFFBODY_DETECT -> wornListener?.invoke(event.values[0] > 0.5f) // 1 = 찼음, 0 = 벗음
            ppgSensor?.type -> Ppg.decode(event.values)?.let { latestPpg = it }
            Sensor.TYPE_ACCELEROMETER -> {
                val timestampMs = event.timestamp / 1_000_000 // ns → ms
                if (!rateLimiter.accept(timestampMs)) return
                listener?.invoke(
                    SensorSample(
                        timestampMs = timestampMs,
                        ax = event.values[0], ay = event.values[1], az = event.values[2],
                        gx = latestGyro[0], gy = latestGyro[1], gz = latestGyro[2],
                        ppg = latestPpg,
                    ),
                )
            }
        }
    }

    override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) = Unit

    companion object {
        /** 가속도·자이로가 있는가. 화면에서 버튼을 켤지 정할 때 쓴다 (센서를 켜지 않는다) */
        fun hasMotionSensors(context: Context): Boolean {
            val sm = context.getSystemService(SensorManager::class.java)
            return sm.getDefaultSensor(Sensor.TYPE_ACCELEROMETER) != null && sm.getDefaultSensor(Sensor.TYPE_GYROSCOPE) != null
        }

        const val SAMPLING_PERIOD_US = 20_000 // 50Hz
        private const val BATCH_US = 500_000
        private const val MIN_INTERVAL_MS = 18L
    }
}
