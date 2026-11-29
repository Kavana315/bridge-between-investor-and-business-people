plugins {
    id("com.android.application")
}

val bridgeBaseUrl = providers.gradleProperty("bridgeBaseUrl").orElse("").get()

android {
    namespace = "com.bridge.app"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.bridge.app"
        minSdk = 24
        targetSdk = 35
        versionCode = 1
        versionName = "1.0"
        buildConfigField(
            "String",
            "BRIDGE_BASE_URL",
            "\"${bridgeBaseUrl.replace("\\", "\\\\").replace("\"", "\\\"")}\"",
        )
    }

    buildFeatures {
        buildConfig = true
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}
