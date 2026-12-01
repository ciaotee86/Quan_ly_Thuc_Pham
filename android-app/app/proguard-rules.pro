# Keep AndroidBridge JS interface methods
-keepclassmembers class com.thaybuamaoson.fefomobile.MainActivity$AndroidBridge {
    @android.webkit.JavascriptInterface <methods>;
}
