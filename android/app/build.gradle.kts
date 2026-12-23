plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

// BuildConfig icine gomulecek metinleri Java/Kotlin String kurallarina gore guvenle kacislar.
fun buildConfigMetni(ham: String?): String {
    val temiz = (ham ?: "")
        .trim()
        .replace("\\", "\\\\")
        .replace("\"", "\\\"")
        .replace("\n", "")
        .replace("\r", "")
    return "\"$temiz\""
}

val supabaseUrlDegeri: String =
    (findProperty("heatmapSupabaseUrl") as? String)?.takeIf { it.isNotBlank() }
        ?: System.getenv("HEATMAP_SUPABASE_URL")?.takeIf { it.isNotBlank() }
        ?: ""

val supabaseAnonKeyDegeri: String =
    (findProperty("heatmapSupabaseAnonKey") as? String)?.takeIf { it.isNotBlank() }
        ?: System.getenv("HEATMAP_SUPABASE_ANON_KEY")?.takeIf { it.isNotBlank() }
        ?: ""

android {
    namespace = "io.github.mswindlermert.heatmap"
    compileSdk = 35

    defaultConfig {
        applicationId = "io.github.mswindlermert.heatmap"
        minSdk = 28
        targetSdk = 35
        versionCode = 1
        versionName = "0.1.0"

        buildConfigField("String", "SUPABASE_URL", buildConfigMetni(supabaseUrlDegeri))
        buildConfigField("String", "SUPABASE_ANON_KEY", buildConfigMetni(supabaseAnonKeyDegeri))
    }

    buildFeatures {
        buildConfig = true
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro"
            )
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    kotlinOptions {
        jvmTarget = "17"
    }

    lint {
        abortOnError = true
        warningsAsErrors = false
    }

    testOptions {
        unitTests.isReturnDefaultValues = true
    }
}

dependencies {
    // Arka planda ag baglantisi varken 15 dakikada bir pil dostu esitleme icin tek ek kutuphane
    implementation("androidx.work:work-runtime-ktx:2.10.0")

    // Saf JVM birim testleri (Android cihaz/emulator gerektirmez)
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20240303")
}
