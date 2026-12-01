package com.thaybuamaoson.fefomobile;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Bitmap;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.provider.MediaStore;
import android.text.TextUtils;
import android.view.View;
import android.webkit.CookieManager;
import android.webkit.JavascriptInterface;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.ProgressBar;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

import androidx.activity.OnBackPressedCallback;
import androidx.activity.result.ActivityResultLauncher;
import androidx.activity.result.contract.ActivityResultContracts;
import androidx.appcompat.app.AppCompatActivity;
import androidx.core.content.ContextCompat;
import androidx.core.content.FileProvider;

import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.File;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.NetworkInterface;
import java.net.Socket;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Date;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicReference;

public class MainActivity extends AppCompatActivity {

    private static final String PREFS_NAME = "fefo_mobile_prefs";
    private static final String KEY_HOST = "server_host";
    private static final String KEY_PORT = "server_port";
    private static final String KEY_SCHEME = "server_scheme";
    private static final String DEFAULT_HOST = "192.168.1.16";
    private static final int DEFAULT_PORT = 8080;
    private static final String DEFAULT_SCHEME = "http";

    private WebView webView;
    private ProgressBar progressBar;
    private ScrollView setupOverlay;
    private TextView statusBanner;
    private EditText inputHost;
    private EditText inputPort;
    private Button btnScanLan;
    private Button btnConnect;
    private Button btnBackToApp;

    private final Handler mainHandler = new Handler(Looper.getMainLooper());
    private final ExecutorService bgExecutor = Executors.newCachedThreadPool();
    private final AtomicBoolean isScanning = new AtomicBoolean(false);

    private String currentHost = DEFAULT_HOST;
    private int currentPort = DEFAULT_PORT;
    private String currentScheme = DEFAULT_SCHEME;
    private boolean hasLoadedAppOnce = false;

    private ValueCallback<Uri[]> filePathCallback;
    private Uri pendingCameraPhotoUri;
    private ActivityResultLauncher<Intent> fileChooserLauncher;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_main);

        webView = findViewById(R.id.webView);
        progressBar = findViewById(R.id.progressBar);
        setupOverlay = findViewById(R.id.setupOverlay);
        statusBanner = findViewById(R.id.statusBanner);
        inputHost = findViewById(R.id.inputHost);
        inputPort = findViewById(R.id.inputPort);
        btnScanLan = findViewById(R.id.btnScanLan);
        btnConnect = findViewById(R.id.btnConnect);
        btnBackToApp = findViewById(R.id.btnBackToApp);

        SharedPreferences prefs = getSharedPreferences(PREFS_NAME, MODE_PRIVATE);
        currentHost = prefs.getString(KEY_HOST, DEFAULT_HOST);
        currentPort = prefs.getInt(KEY_PORT, DEFAULT_PORT);
        currentScheme = prefs.getString(KEY_SCHEME, currentHost.endsWith(".onrender.com") ? "https" : DEFAULT_SCHEME);
        inputHost.setText("https".equalsIgnoreCase(currentScheme) ? formatBaseUrl(currentHost, currentPort, currentScheme) : currentHost);
        inputPort.setText(String.valueOf(currentPort));

        setupFileChooserLauncher();
        setupWebView();
        setupOverlayActions();
        setupBackNavigation();

        // Try immediate connection to saved LAN/Cloud server; fallback to auto-discovery overlay if unreachable
        probeAndOpenServer(currentHost, currentPort, currentScheme, "http".equalsIgnoreCase(currentScheme));
    }

    private void setupFileChooserLauncher() {
        fileChooserLauncher = registerForActivityResult(
                new ActivityResultContracts.StartActivityForResult(),
                result -> {
                    if (filePathCallback == null) return;
                    Uri[] results = null;
                    if (result.getResultCode() == Activity.RESULT_OK) {
                        Intent data = result.getData();
                        if (data == null || (data.getData() == null && data.getClipData() == null)) {
                            if (pendingCameraPhotoUri != null) {
                                results = new Uri[]{pendingCameraPhotoUri};
                            }
                        } else if (data.getClipData() != null) {
                            int count = data.getClipData().getItemCount();
                            results = new Uri[count];
                            for (int i = 0; i < count; i++) {
                                results[i] = data.getClipData().getItemAt(i).getUri();
                            }
                        } else if (data.getData() != null) {
                            results = new Uri[]{data.getData()};
                        }
                    }
                    filePathCallback.onReceiveValue(results);
                    filePathCallback = null;
                    pendingCameraPhotoUri = null;
                }
        );
    }

    @SuppressLint("SetJavaScriptEnabled")
    private void setupWebView() {
        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setDatabaseEnabled(true);
        settings.setAllowFileAccess(true);
        settings.setAllowContentAccess(true);
        settings.setLoadWithOverviewMode(true);
        settings.setUseWideViewPort(true);
        settings.setMediaPlaybackRequiresUserGesture(false);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_ALWAYS_ALLOW);
        settings.setCacheMode(WebSettings.LOAD_DEFAULT);
        settings.setUserAgentString(settings.getUserAgentString() + " FEFOMobileAPK/1.0");

        CookieManager.getInstance().setAcceptCookie(true);
        CookieManager.getInstance().setAcceptThirdPartyCookies(webView, true);

        webView.addJavascriptInterface(new AndroidBridge(), "AndroidBridge");

        webView.setWebViewClient(new WebViewClient() {
            @Override
            public void onPageStarted(WebView view, String url, Bitmap favicon) {
                progressBar.setVisibility(View.VISIBLE);
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                progressBar.setVisibility(View.GONE);
                if (url != null && url.contains("/mobile")) {
                    hasLoadedAppOnce = true;
                    setupOverlay.setVisibility(View.GONE);
                }
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request != null && request.isForMainFrame()) {
                    progressBar.setVisibility(View.GONE);
                    String desc = error != null && error.getDescription() != null
                            ? error.getDescription().toString()
                            : "Không kết nối được tới máy chủ";
                    showSetupOverlay(
                            "Không tải được giao diện từ " + currentHost + ":" + currentPort + " (" + desc + ").\n"
                                    + "Hãy bấm \"Tự động tìm Server\" hoặc kiểm tra IP LAN trên máy tính.",
                            true
                    );
                }
            }
        });

        webView.setWebChromeClient(new WebChromeClient() {
            @Override
            public void onProgressChanged(WebView view, int newProgress) {
                progressBar.setProgress(newProgress);
                progressBar.setVisibility(newProgress >= 100 ? View.GONE : View.VISIBLE);
            }

            @Override
            public boolean onShowFileChooser(
                    WebView webView,
                    ValueCallback<Uri[]> callback,
                    FileChooserParams fileChooserParams
            ) {
                if (filePathCallback != null) {
                    filePathCallback.onReceiveValue(null);
                }
                filePathCallback = callback;

                List<Intent> cameraIntents = new ArrayList<>();
                try {
                    File cameraDir = new File(getCacheDir(), "camera");
                    if (!cameraDir.exists()) {
                        //noinspection ResultOfMethodCallIgnored
                        cameraDir.mkdirs();
                    }
                    String stamp = new SimpleDateFormat("yyyyMMdd_HHmmss", Locale.US).format(new Date());
                    File photoFile = File.createTempFile("fefo_scan_" + stamp + "_", ".jpg", cameraDir);
                    pendingCameraPhotoUri = FileProvider.getUriForFile(
                            MainActivity.this,
                            getPackageName() + ".fileprovider",
                            photoFile
                    );
                    Intent captureIntent = new Intent(MediaStore.ACTION_IMAGE_CAPTURE);
                    captureIntent.putExtra(MediaStore.EXTRA_OUTPUT, pendingCameraPhotoUri);
                    captureIntent.addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION | Intent.FLAG_GRANT_READ_URI_PERMISSION);
                    cameraIntents.add(captureIntent);
                } catch (Exception ignored) {
                    pendingCameraPhotoUri = null;
                }

                Intent contentIntent = new Intent(Intent.ACTION_GET_CONTENT);
                contentIntent.addCategory(Intent.CATEGORY_OPENABLE);
                contentIntent.setType("image/*");

                Intent chooserIntent = Intent.createChooser(contentIntent, "Chụp ảnh hoặc chọn ảnh thực phẩm / hóa đơn");
                if (!cameraIntents.isEmpty()) {
                    chooserIntent.putExtra(Intent.EXTRA_INITIAL_INTENTS, cameraIntents.toArray(new Intent[0]));
                }

                try {
                    fileChooserLauncher.launch(chooserIntent);
                    return true;
                } catch (Exception e) {
                    filePathCallback = null;
                    return false;
                }
            }
        });
    }

    private void setupOverlayActions() {
        btnConnect.setOnClickListener(v -> {
            String rawHost = inputHost.getText().toString().trim();
            String rawPort = inputPort.getText().toString().trim();
            ParsedEndpoint parsed = parseUserEndpoint(rawHost, rawPort);
            if (parsed == null) {
                setBanner("Vui lòng nhập địa chỉ IP máy chủ hợp lệ (ví dụ: 192.168.1.16).", true);
                return;
            }
            inputHost.setText(parsed.host);
            inputHost.setText("https".equalsIgnoreCase(parsed.scheme) ? formatBaseUrl(parsed.host, parsed.port, parsed.scheme) : parsed.host);
            inputPort.setText(String.valueOf(parsed.port));
            probeAndOpenServer(parsed.host, parsed.port, parsed.scheme, false);
        });

        btnScanLan.setOnClickListener(v -> {
            int port = parsePortSafe(inputPort.getText().toString().trim());
            startLanAutoDiscovery(port, false);
        });

        btnBackToApp.setOnClickListener(v -> setupOverlay.setVisibility(View.GONE));
    }

    private void setupBackNavigation() {
        getOnBackPressedDispatcher().addCallback(this, new OnBackPressedCallback(true) {
            @Override
            public void handleOnBackPressed() {
                if (setupOverlay.getVisibility() == View.VISIBLE && hasLoadedAppOnce) {
                    setupOverlay.setVisibility(View.GONE);
                    return;
                }
                if (webView.canGoBack()) {
                    webView.goBack();
                    return;
                }
                new AlertDialog.Builder(MainActivity.this)
                        .setTitle("Quản lý Thực phẩm FEFO")
                        .setMessage("Đang kết nối: " + currentHost + ":" + currentPort)
                        .setPositiveButton("Đổi IP Server", (d, w) ->
                                showSetupOverlay("Đang kết nối tới " + currentHost + ":" + currentPort + ". Bạn có thể quét Wi-Fi hoặc nhập IP mới.", false))
                        .setNeutralButton("Tải lại", (d, w) -> webView.reload())
                        .setNegativeButton("Thoát app", (d, w) -> finish())
                        .show();
            }
        });
    }

    private void setBanner(String text, boolean isError) {
        statusBanner.setText(text);
        statusBanner.setBackgroundColor(ContextCompat.getColor(this, isError ? R.color.danger_bg : R.color.brand_teal_light));
        statusBanner.setTextColor(ContextCompat.getColor(this, isError ? R.color.danger_text : R.color.brand_teal_dark));
    }

    private String formatBaseUrl(String host, int port, String scheme) {
        String s = ("https".equalsIgnoreCase(scheme) || port == 443 || (host != null && host.endsWith(".onrender.com")))
                ? "https" : "http";
        if (("https".equals(s) && port == 443) || ("http".equals(s) && port == 80)) {
            return s + "://" + host;
        }
        return s + "://" + host + ":" + port;
    }

    private void showSetupOverlay(String message, boolean isError) {
        inputHost.setText("https".equalsIgnoreCase(currentScheme) ? formatBaseUrl(currentHost, currentPort, currentScheme) : currentHost);
        inputPort.setText(String.valueOf(currentPort));
        btnBackToApp.setVisibility(hasLoadedAppOnce ? View.VISIBLE : View.GONE);
        setBanner(message, isError);
        setupOverlay.setVisibility(View.VISIBLE);
    }

    private void saveEndpoint(String host, int port, String scheme) {
        currentHost = host;
        currentPort = port;
        currentScheme = ("https".equalsIgnoreCase(scheme) || port == 443 || host.endsWith(".onrender.com")) ? "https" : "http";
        getSharedPreferences(PREFS_NAME, MODE_PRIVATE)
                .edit()
                .putString(KEY_HOST, host)
                .putInt(KEY_PORT, port)
                .putString(KEY_SCHEME, currentScheme)
                .apply();
    }

    private void probeAndOpenServer(String host, int port, String scheme, boolean autoScanOnFail) {
        btnConnect.setEnabled(false);
        String baseUrl = formatBaseUrl(host, port, scheme);
        boolean isHttps = baseUrl.startsWith("https://");
        setBanner("Đang kết nối tới " + baseUrl + "...", false);

        bgExecutor.execute(() -> {
            ServerProbeResult probe = probeFefoServer(host, port, scheme, isHttps ? 12000 : 1800);
            mainHandler.post(() -> {
                btnConnect.setEnabled(true);
                if (probe.ok) {
                    saveEndpoint(host, port, scheme);
                    String targetUrl = baseUrl + "/mobile/";
                    setBanner("Đã kết nối Server (" + baseUrl + ")! Đang mở ứng dụng...", false);
                    webView.loadUrl(targetUrl);
                    setupOverlay.setVisibility(View.GONE);
                } else {
                    String extra = isHttps
                            ? " Nếu dùng Render Free lần đầu, đợi 15–30s để Server thức dậy rồi bấm Kết nối lại!"
                            : " Đảm bảo máy tính đã chạy Server và chung mạng Wi-Fi.";
                    showSetupOverlay(
                            "Chưa kết nối được tới " + baseUrl + "." + extra,
                            true
                    );
                    if (autoScanOnFail && !isHttps) {
                        startLanAutoDiscovery(port, true);
                    }
                }
            });
        });
    }

    private void startLanAutoDiscovery(int port, boolean autoConnectIfFound) {
        if (!isScanning.compareAndSet(false, true)) return;
        btnScanLan.setEnabled(false);
        btnScanLan.setText("Đang quét mạng Wi-Fi LAN...");
        setBanner("Đang quét toàn bộ mạng Wi-Fi hiện tại để tìm Máy chủ TCP cổng " + port + "...", false);

        bgExecutor.execute(() -> {
            List<String> candidates = new ArrayList<>();
            // 1. Emulator host loopback + saved IP first
            candidates.add("10.0.2.2");
            if (!TextUtils.isEmpty(currentHost) && !candidates.contains(currentHost)) {
                candidates.add(currentHost);
            }
            // 2. Discover local phone IPv4 subnet(s)
            List<String> prefixes = getLocalIpv4Prefixes();
            for (String prefix : prefixes) {
                for (int i = 1; i <= 254; i++) {
                    String ip = prefix + i;
                    if (!candidates.contains(ip)) {
                        candidates.add(ip);
                    }
                }
            }

            ExecutorService pool = Executors.newFixedThreadPool(36);
            AtomicReference<ServerProbeResult> found = new AtomicReference<>(null);
            List<Future<?>> futures = new ArrayList<>();

            for (String ip : candidates) {
                futures.add(pool.submit(() -> {
                    if (found.get() != null) return;
                    if (isTcpPortOpen(ip, port, 320)) {
                        ServerProbeResult res = probeFefoServer(ip, port, "http", 900);
                        if (res.ok) {
                            found.compareAndSet(null, res);
                        }
                    }
                }));
            }

            for (Future<?> f : futures) {
                try {
                    f.get();
                } catch (Exception ignored) {
                }
                if (found.get() != null) break;
            }
            pool.shutdownNow();

            ServerProbeResult discovered = found.get();
            mainHandler.post(() -> {
                isScanning.set(false);
                btnScanLan.setEnabled(true);
                btnScanLan.setText("Tự động tìm Server trong mạng Wi-Fi");

                if (discovered != null) {
                    inputHost.setText(discovered.host);
                    inputPort.setText(String.valueOf(discovered.port));
                    String wifiInfo = !TextUtils.isEmpty(discovered.wifiSsid)
                            ? " (Wi-Fi: " + discovered.wifiSsid + ")"
                            : "";
                    setBanner("Tìm thấy Máy chủ FEFO tại " + discovered.host + ":" + discovered.port + wifiInfo + "!", false);
                    if (autoConnectIfFound) {
                        saveEndpoint(discovered.host, discovered.port, "http");
                        webView.loadUrl("http://" + discovered.host + ":" + discovered.port + "/mobile/");
                        setupOverlay.setVisibility(View.GONE);
                    } else {
                        Toast.makeText(MainActivity.this, "Đã tìm thấy Server: " + discovered.host, Toast.LENGTH_SHORT).show();
                    }
                } else {
                    setBanner(
                            "Không tìm thấy Máy chủ FEFO trong mạng Wi-Fi hiện tại (cổng " + port + ").\n"
                                    + "Hãy bật 0_MO_DEMO_BAO_CAO.bat & MO_FIREWALL_LAN_8080.bat trên máy tính rồi thử lại.",
                            true
                    );
                }
            });
        });
    }

    private boolean isTcpPortOpen(String host, int port, int timeoutMs) {
        try (Socket socket = new Socket()) {
            socket.connect(new InetSocketAddress(host, port), timeoutMs);
            return true;
        } catch (Exception e) {
            return false;
        }
    }

    private ServerProbeResult probeFefoServer(String host, int port, String scheme, int timeoutMs) {
        HttpURLConnection conn = null;
        try {
            URL url = new URL(formatBaseUrl(host, port, scheme) + "/api/status");
            conn = (HttpURLConnection) url.openConnection();
            conn.setRequestMethod("GET");
            conn.setConnectTimeout(timeoutMs);
            conn.setReadTimeout(timeoutMs);
            conn.setRequestProperty("Accept", "application/json");
            int code = conn.getResponseCode();
            if (code == 200) {
                StringBuilder sb = new StringBuilder();
                try (BufferedReader reader = new BufferedReader(
                        new InputStreamReader(conn.getInputStream(), StandardCharsets.UTF_8))) {
                    String line;
                    while ((line = reader.readLine()) != null) {
                        sb.append(line);
                    }
                }
                JSONObject json = new JSONObject(sb.toString());
                if (json.optBoolean("ok", false) || json.has("simulation_date")) {
                    String ssid = json.optString("wifi_ssid", "");
                    return new ServerProbeResult(true, host, port, ssid);
                }
            }
        } catch (Exception ignored) {
        } finally {
            if (conn != null) conn.disconnect();
        }
        return new ServerProbeResult(false, host, port, "");
    }

    private List<String> getLocalIpv4Prefixes() {
        List<String> prefixes = new ArrayList<>();
        try {
            for (NetworkInterface nif : Collections.list(NetworkInterface.getNetworkInterfaces())) {
                if (!nif.isUp() || nif.isLoopback()) continue;
                for (InetAddress addr : Collections.list(nif.getInetAddresses())) {
                    if (addr instanceof Inet4Address && !addr.isLoopbackAddress()) {
                        String ip = addr.getHostAddress();
                        if (ip != null && ip.contains(".")) {
                            int lastDot = ip.lastIndexOf('.');
                            String prefix = ip.substring(0, lastDot + 1);
                            if (!prefixes.contains(prefix)) {
                                prefixes.add(prefix);
                            }
                        }
                    }
                }
            }
        } catch (Exception ignored) {
        }
        return prefixes;
    }

    private int parsePortSafe(String rawPort) {
        try {
            int p = Integer.parseInt(rawPort);
            return (p > 0 && p <= 65535) ? p : DEFAULT_PORT;
        } catch (Exception e) {
            return DEFAULT_PORT;
        }
    }

    private ParsedEndpoint parseUserEndpoint(String rawHost, String rawPort) {
        if (TextUtils.isEmpty(rawHost)) return null;
        String clean = rawHost.trim();
        int port = parsePortSafe(rawPort);
        String scheme = "http";

        if (clean.startsWith("http://") || clean.startsWith("https://")) {
            try {
                URL u = new URL(clean);
                String h = u.getHost();
                if (TextUtils.isEmpty(h)) return null;
                scheme = u.getProtocol().toLowerCase(Locale.ROOT);
                int p = u.getPort() > 0 ? u.getPort() : ("https".equals(scheme) ? 443 : 80);
                return new ParsedEndpoint(h, p, scheme);
            } catch (Exception e) {
                return null;
            }
        }

        // Strip trailing path if user pasted 192.168.1.16:8080/mobile/
        int slashIdx = clean.indexOf('/');
        if (slashIdx >= 0) {
            clean = clean.substring(0, slashIdx);
        }

        if (clean.contains(":")) {
            String[] parts = clean.split(":", 2);
            clean = parts[0].trim();
            port = parsePortSafe(parts[1].trim());
        }

        if (TextUtils.isEmpty(clean)) return null;
        if (clean.endsWith(".onrender.com") || port == 443) {
            scheme = "https";
            port = 443;
        }
        return new ParsedEndpoint(clean, port, scheme);
    }

    private String buildDeviceLabel() {
        String brand = Build.MANUFACTURER != null ? Build.MANUFACTURER.trim() : "";
        String model = Build.MODEL != null ? Build.MODEL.trim() : "";
        String combined;
        if (model.toLowerCase(Locale.ROOT).startsWith(brand.toLowerCase(Locale.ROOT))) {
            combined = model;
        } else {
            combined = (brand + " " + model).trim();
        }
        if (TextUtils.isEmpty(combined)) {
            return "Android App (APK)";
        }
        String capitalized = combined.substring(0, 1).toUpperCase(Locale.ROOT) + combined.substring(1);
        return capitalized + " (APK)";
    }

    private final class AndroidBridge {
        @JavascriptInterface
        public String getDeviceLabel() {
            return buildDeviceLabel();
        }

        @JavascriptInterface
        public String getCurrentServerHost() {
            return currentHost;
        }

        @JavascriptInterface
        public int getCurrentServerPort() {
            return currentPort;
        }

        @JavascriptInterface
        public void openServerSetup() {
            mainHandler.post(() -> showSetupOverlay(
                    "Đang kết nối tới " + currentHost + ":" + currentPort + ". Chọn Tự tìm Server hoặc nhập IP mới:",
                    false
            ));
        }

        @JavascriptInterface
        public void connectToServer(String host, int port) {
            mainHandler.post(() -> {
                if (TextUtils.isEmpty(host)) return;
                ParsedEndpoint parsed = parseUserEndpoint(host, String.valueOf(port));
                if (parsed == null) return;
                inputHost.setText("https".equalsIgnoreCase(parsed.scheme) ? formatBaseUrl(parsed.host, parsed.port, parsed.scheme) : parsed.host);
                inputPort.setText(String.valueOf(parsed.port));
                probeAndOpenServer(parsed.host, parsed.port, parsed.scheme, false);
            });
        }
    }

    private static final class ParsedEndpoint {
        final String host;
        final int port;
        final String scheme;

        ParsedEndpoint(String host, int port, String scheme) {
            this.host = host;
            this.port = port;
            this.scheme = scheme;
        }
    }

    private static final class ServerProbeResult {
        final boolean ok;
        final String host;
        final int port;
        final String wifiSsid;

        ServerProbeResult(boolean ok, String host, int port, String wifiSsid) {
            this.ok = ok;
            this.host = host;
            this.port = port;
            this.wifiSsid = wifiSsid;
        }
    }

    @Override
    protected void onDestroy() {
        super.onDestroy();
        bgExecutor.shutdownNow();
        if (webView != null) {
            webView.destroy();
        }
    }
}
