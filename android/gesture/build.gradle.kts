// 워치 센서 판단(제스처·낙상·보러 오기)과 폰 ↔ 워치 ↔ 로봇카 메시지 규약을 담은 순수 Kotlin 모듈.
// 안드로이드에 의존하지 않아서 PC(JVM)에서 바로 단위 테스트할 수 있다.
// 워치 앱(:wear)과 폰 앱(:mobile)이 이 모듈을 가져다 쓴다.
import org.jetbrains.kotlin.gradle.dsl.JvmTarget

plugins {
    alias(libs.plugins.kotlin.jvm)
    // Android Lint를 순수 Kotlin 모듈에도 돌린다 (CI :gesture:lint·:command:lint, #261)
    alias(libs.plugins.android.lint)
}

java {
    sourceCompatibility = JavaVersion.VERSION_17
    targetCompatibility = JavaVersion.VERSION_17
}

kotlin {
    compilerOptions { jvmTarget.set(JvmTarget.JVM_17) }
}

dependencies {
    // 로봇카 명령 한 가지 모양(RobotCommand·GrabTarget)과 채팅 한 줄(ChatMessage)은 :command에 있다 (#215).
    // CarCommand(제스처·버튼 이름표)가 RobotCommand를 들고, WatchLink가 채팅 줄을 주고받으므로 api로 같이 넘겨 준다
    api(project(":command"))
    testImplementation(libs.junit.jupiter)
    testRuntimeOnly(libs.junit.platform.launcher)
}

tasks.test {
    useJUnitPlatform()
    testLogging { events("passed", "failed", "skipped") }
}

// 제스처 문지기 학습 표 만들기 (#44, PC 전용): .\gradlew :gesture:gateData -Pin=<녹화 폴더> -Pout=<표 파일>
// 경로는 리포 맨 위 기준. 기본은 data/gesture_gate/raw → data/gesture_gate/gate_table.csv (data/는 Git 밖)
tasks.register<JavaExec>("gateData") {
    group = "watchout"
    description = "워치 녹화 → 제스처 문지기 특징 표 (tools/gesture_gate/train_gate.py가 학습)"
    classpath = sourceSets["test"].runtimeClasspath
    mainClass.set("com.watchout.gesture.tools.GateDataDump")
    workingDir = rootProject.projectDir.parentFile
    args(
        providers.gradleProperty("in").orElse("data/gesture_gate/raw").get(),
        providers.gradleProperty("out").orElse("data/gesture_gate/gate_table.csv").get(),
    )
}
