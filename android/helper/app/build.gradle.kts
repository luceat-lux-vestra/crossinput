import org.jetbrains.kotlin.gradle.dsl.JvmTarget

plugins {
    id("com.android.application")
}

// Intermediate JVM target follows the selected build LTS. Android consumer
// compatibility remains governed by the existing minSdk/targetSdk contract.
val helperJavaTarget = JavaVersion.current()

android {
    namespace = "com.crossinput.helper"
    compileSdk = 37
    buildToolsVersion = "37.0.0"

    defaultConfig {
        applicationId = "com.crossinput.helper"
        minSdk = 24
        targetSdk = 37
        versionCode = 4
        versionName = "0.1.3"
    }

    compileOptions {
        sourceCompatibility = helperJavaTarget
        targetCompatibility = helperJavaTarget
    }

    buildTypes {
        debug {
            // debug build for app_process execution (release avoids path hardcoding issues)
        }
    }

    testOptions {
        unitTests.isReturnDefaultValues = true
    }
}

kotlin {
    compilerOptions {
        jvmTarget = JvmTarget.fromTarget(helperJavaTarget.majorVersion)
    }
}

dependencies {
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.mockito:mockito-core:5.24.0")
    testImplementation("org.mockito.kotlin:mockito-kotlin:6.4.0")
}
