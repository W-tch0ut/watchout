// Wear OS 워치 앱. 같은 코드에서 앱 두 개를 만든다 (product flavor, #180):
// - app   (com.watchout.mobile):       실제로 쓰는 앱. 감지 서비스·낙상·로봇카·내 제스처·채팅·음성 + 폰이 필요한 개발자 모드
// - tools (com.watchout.mobile.tools): "WatchOut 도구". 폰·Firebase 없이 도는 개발 도구
//   (실시간 인식·데이터 모으기·삼성 제스처 수집·빛 신호 테스트). 두 앱을 한 워치에 같이 설치할 수 있다.
// 공용 코드는 src/main, 도구 전용 코드는 src/tools, 실제 앱의 매니페스트(서비스·권한·화면)는 src/app에 있다.
// 실제 앱 기능: 데모(#42): 백그라운드 제스처·낙상 감지 (로봇카 연결·제스처 등록 조작은 폰 앱, Data Layer로 주고받는다)
// + 음성 명령(#69): 누른 채로 말하면 기기 안에서 알아듣고 명령 JSON을 만든다 → 폰을 거쳐 로봇카로
plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.compose)
}

android {
    namespace = "com.watchout.wear"
    // Wear Compose 1.7 / Compose 1.13이 Android 37.2 이상으로 컴파일하기를 요구한다.
    // (워치에 설치할 수 있는 최소 버전은 아래 minSdk가 정한다)
    compileSdk {
        version = release(37) { minorApiLevel = 2 }
    }

    defaultConfig {
        // 폰 앱(:mobile)과 같은 applicationId여야 Wear OS Data Layer로 서로 보인다 (서명도 같아야 한다).
        // 코드 패키지(namespace)는 com.watchout.wear 그대로다. 폰 앱은 Firebase에 com.watchout.mobile로 등록돼 있어서 워치를 맞춘다.
        applicationId = "com.watchout.mobile"
        minSdk = 30 // Wear OS 3 이상 (Galaxy Watch4 이후)
        targetSdk = 36
        versionCode = 1
        versionName = "0.1.0"
    }

    // 실제 앱(app)과 개발 도구 앱(tools). 빌드: :wear:assembleAppDebug / :wear:assembleToolsDebug
    flavorDimensions += "app"
    productFlavors {
        create("app") {
            dimension = "app"
        }
        create("tools") {
            dimension = "app"
            // 다른 앱으로 설치된다. 폰 앱과 이름이 달라 Data Layer로는 서로 보이지 않는다 (도구 앱은 폰이 필요 없다)
            applicationIdSuffix = ".tools"
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    buildFeatures {
        compose = true
    }

    testOptions {
        // 안드로이드 클래스를 부르면 예외 대신 기본값(0, null)을 돌려준다 (:mobile과 같음)
        unitTests.isReturnDefaultValues = true
    }
}

// 단위 테스트는 JUnit 5(Jupiter)로 실행한다 (:mobile·:gesture와 같은 방식, #325에서 처음 넣음)
tasks.withType<Test>().configureEach {
    useJUnitPlatform()
    testLogging { events("passed", "failed", "skipped") }
}

dependencies {
    implementation(project(":gesture"))
    implementation(project(":command")) // 명령 메시지 + 음성 명령 해석기 (#69)

    implementation(libs.androidx.core.ktx)
    implementation(libs.androidx.activity.compose)
    implementation(platform(libs.androidx.compose.bom))
    implementation(libs.androidx.compose.ui)
    implementation(libs.androidx.compose.ui.tooling.preview)
    implementation(libs.wear.compose.material)
    implementation(libs.wear.compose.foundation)
    implementation(libs.wear.compose.navigation)
    implementation(libs.androidx.lifecycle.viewmodel.compose)
    implementation(libs.androidx.lifecycle.runtime.compose)

    // 폰 앱과 설정·상태를 주고받는다 (Wear OS Data Layer)
    implementation(libs.play.services.wearable)

    testImplementation(libs.junit.jupiter)
    testRuntimeOnly(libs.junit.platform.launcher)
}
