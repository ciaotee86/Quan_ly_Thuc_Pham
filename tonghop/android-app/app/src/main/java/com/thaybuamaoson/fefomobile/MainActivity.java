package com.thaybuamaoson.fefomobile;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.AlarmManager;
import android.app.AlertDialog;
import android.app.PendingIntent;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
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
import java.net.URLEncoder;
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

    public static final String PREFS_NAME = "fefo_mobile_prefs";
    public static final String KEY_HOST = "server_host";
    public static final String KEY_PORT = "server_port";
    public static final String KEY_SCHEME = "server_scheme";
    public static final String KEY_MEMBER_NAME = "family_member_name";

    public static final String DEFAULT_CLOUD_HOST = "fefo-quan-ly-thuc-pham.onrender.com";
    public static final int DEFAULT_CLOUD_PORT = 443;
    public static final String DEFAULT_CLOUD_SCHEME = "https";
    private static final int DEFAULT_LAN_PORT = 8080;

    private WebView webView;
    private ProgressBar progressBar;
    private ScrollView setupOverlay;
    private TextView statusBanner;
    private EditText inputMemberName;
    private EditText inputHost;
    private EditText inputPort;
    private Button btnUseCloud;
    private Button btnScanLan;
    private Button btnConnect;
    private Button btnBackToApp;

    private final Handler mainHandler = new Handler(Looper.getMainLooper());
    private final ExecutorService bgExecutor = Executors.newCachedThreadPool();
    private final AtomicBoolean isScanning = new AtomicBoolean(false);

    private String currentHost = DEFAULT_CLOUD_HOST;
    private int currentPort = DEFAULT_CLOUD_PORT;
    private String currentScheme = DEFAULT_CLOUD_SCHEME;
    private String currentMemberName = "";
    private boolean hasLoadedAppOnce = false;

    private ValueCallback<Uri[]> filePathCallback;
    private Uri pendingCameraPhotoUri;
    private ActivityResultLauncher<Intent> fileChooserLauncher;
    private ActivityResultLauncher<Uri> takePictureLauncher;
    private ActivityResultLauncher<String> cameraPermissionLauncher;
    private ActivityResultLauncher<String> notificationPermissionLauncher;

    public static String buildBaseUrl(String host, int port, String scheme) {
        String s = ("https".equalsIgnoreCase(scheme) || port == 443 || (host != null && host.endsWith(".onrender.com")))
                ? "https" : "http";
        if (("https".equals(s) && port == 443) || ("http".equals(s) && port == 80)) {
            return s + "://" + host;
        }
        return s + "://" + host + ":" + port;
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_main);

        webView = findViewById(R.id.webView);
        progressBar = findViewById(R.id.progressBar);
        setupOverlay = findViewById(R.id.setupOverlay);
        statusBanner = findViewById(R.id.statusBanner);
        inputMemberName = findViewById(R.id.inputMemberName);
        inputHost = findViewById(R.id.inputHost);
        inputPort = findViewById(R.id.inputPort);
        btnUseCloud = findViewById(R.id.btnUseCloud);
        btnScanLan = findViewById(R.id.btnScanLan);
        btnConnect = findViewById(R.id.btnConnect);
        btnBackToApp = findViewById(R.id.btnBackToApp);

        SharedPreferences prefs = getSharedPreferences(PREFS_NAME, MODE_PRIVATE);
        currentHost = prefs.getString(KEY_HOST, DEFAULT_CLOUD_HOST);
        currentPort = prefs.getInt(KEY_PORT, DEFAULT_CLOUD_PORT);
        currentScheme = prefs.getString(KEY_SCHEME, currentHost.endsWith(".onrender.com") ? "https" : DEFAULT_CLOUD_SCHEME);
        currentMemberName = prefs.getString(KEY_MEMBER_NAME, "");

        inputMemberName.setText(currentMemberName);
        inputHost.setText("https".equalsIgnoreCase(currentScheme)
                ? buildBaseUrl(currentHost, currentPort, currentScheme) : currentHost);
        inputPort.setText(String.valueOf(currentPort));

        setupPermissionAndFileLaunchers();
        setupWebView();
        setupOverlayActions();
        setupBackNavigation();

        ExpiryCheckReceiver.ensureNotificationChannel(this);
        requestNotificationPermissionIfNeeded();
        schedulePeriodicExpiryAlerts();

        // Auto-connect directly to saved/default Cloud Gia đình on startup (zero config for family!)
        probeAndOpenServer(currentHost, currentPort, currentScheme, "http".equalsIgnoreCase(currentScheme));
    }

    private void setupPermissionAndFileLaunchers() {
        notificationPermissionLauncher = registerForActivityResult(
                new ActivityResultContracts.RequestPermission(),
                granted -> {
                    if (granted) {
                        schedulePeriodicExpiryAlerts();
                    }
                }
        );

        cameraPermissionLauncher = registerForActivityResult(
                new ActivityResultContracts.RequestPermission(),
                granted -> {
                    if (granted) {
                        launchNativeCameraCapture();
                    } else {
                        Toast.makeText(
                                this,
                                "Bạn cần cấp quyền Camera để chụp ảnh thực phẩm/hóa đơn.",
                                Toast.LENGTH_LONG
                        ).show();
                        cancelPendingFileChooser();
                    }
                }
        );

        takePictureLauncher = registerForActivityResult(
                new ActivityResultContracts.TakePicture(),
                saved -> {
                    if (filePathCallback == null) return;
                    Uri[] results = (Boolean.TRUE.equals(saved) && pendingCameraPhotoUri != null)
                            ? new Uri[]{pendingCameraPhotoUri}
                            : null;
                    filePathCallback.onReceiveValue(results);
                    filePathCallback = null;
                    pendingCameraPhotoUri = null;
                }
        );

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

    private void cancelPendingFileChooser() {
        if (filePathCallback != null) {
            filePathCallback.onReceiveValue(null);
            filePathCallback = null;
        }
        pendingCameraPhotoUri = null;
    }

    private void startCameraWithPermissionCheck() {
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA)
                == PackageManager.PERMISSION_GRANTED) {
            launchNativeCameraCapture();
        } else {
            cameraPermissionLauncher.launch(Manifest.permission.CAMERA);
        }
    }

    private void launchNativeCameraCapture() {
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
            takePictureLauncher.launch(pendingCameraPhotoUri);
        } catch (Exception e) {
            Toast.makeText(
                    this,
                    "Không mở được Camera (" + e.getMessage() + "). Hãy thử chọn ảnh từ Thư viện.",
                    Toast.LENGTH_LONG
            ).show();
            cancelPendingFileChooser();
        }
    }

    private void launchGalleryPicker() {
        try {
            Intent contentIntent = new Intent(Intent.ACTION_GET_CONTENT);
            contentIntent.addCategory(Intent.CATEGORY_OPENABLE);
            contentIntent.setType("image/*");
            fileChooserLauncher.launch(Intent.createChooser(contentIntent, "Chọn ảnh thực phẩm / hóa đơn"));
        } catch (Exception e) {
            cancelPendingFileChooser();
        }
    }

    private void requestNotificationPermissionIfNeeded() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            if (ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS)
                    != PackageManager.PERMISSION_GRANTED) {
                notificationPermissionLauncher.launch(Manifest.permission.POST_NOTIFICATIONS);
            }
        }
    }

    private void schedulePeriodicExpiryAlerts() {
        try {
            AlarmManager alarmManager = (AlarmManager) getSystemService(ALARM_SERVICE);
            if (alarmManager == null) return;
            Intent intent = new Intent(this, ExpiryCheckReceiver.class);
            PendingIntent pi = PendingIntent.getBroadcast(
                    this,
                    8080,
                    intent,
                    PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE
            );
            long intervalMs = AlarmManager.INTERVAL_HALF_DAY; // ~2x/day (morning & evening)
            long firstTrigger = System.currentTimeMillis() + 60_000L * 30L;
            alarmManager.setInexactRepeating(AlarmManager.RTC_WAKEUP, firstTrigger, intervalMs, pi);
        } catch (Exception ignored) {
        }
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
        settings.setUserAgentString(settings.getUserAgentString() + " FEFOMobileAPK/1.1");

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
                    String cur = buildBaseUrl(currentHost, currentPort, currentScheme);
                    showSetupOverlay(
                            "Không tải được giao diện từ " + cur + " (" + desc + ").\n"
                                    + "Hãy bấm Cloud Gia đình hoặc Tìm LAN Wi-Fi để thử lại.",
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
                cancelPendingFileChooser();
                filePathCallback = callback;

                boolean wantsDirectCamera = fileChooserParams != null && fileChooserParams.isCaptureEnabled();
                if (wantsDirectCamera) {
                    startCameraWithPermissionCheck();
                    return true;
                }

                String[] options = new String[]{
                        "Chụp ảnh bằng Camera",
                        "Chọn ảnh từ Thư viện"
                };
                new AlertDialog.Builder(MainActivity.this)
                        .setTitle("Chọn nguồn ảnh")
                        .setItems(options, (dialog, which) -> {
                            if (which == 0) {
                                startCameraWithPermissionCheck();
                            } else {
                                launchGalleryPicker();
                            }
                        })
                        .setOnCancelListener(dialog -> cancelPendingFileChooser())
                        .setNegativeButton("Hủy", (dialog, which) -> cancelPendingFileChooser())
                        .show();
                return true;
            }
        });
    }

    private void setupOverlayActions() {
        btnUseCloud.setOnClickListener(v -> {
            saveMemberName(inputMemberName.getText().toString().trim());
            inputHost.setText(buildBaseUrl(DEFAULT_CLOUD_HOST, DEFAULT_CLOUD_PORT, DEFAULT_CLOUD_SCHEME));
            inputPort.setText(String.valueOf(DEFAULT_CLOUD_PORT));
            probeAndOpenServer(DEFAULT_CLOUD_HOST, DEFAULT_CLOUD_PORT, DEFAULT_CLOUD_SCHEME, false);
        });

        btnConnect.setOnClickListener(v -> {
            saveMemberName(inputMemberName.getText().toString().trim());
            String rawHost = inputHost.getText().toString().trim();
            String rawPort = inputPort.getText().toString().trim();
            ParsedEndpoint parsed = parseUserEndpoint(rawHost, rawPort);
            if (parsed == null) {
                setBanner("Vui lòng nhập địa chỉ Cloud HTTPS hoặc IP LAN hợp lệ.", true);
                return;
            }
            inputHost.setText("https".equalsIgnoreCase(parsed.scheme)
                    ? buildBaseUrl(parsed.host, parsed.port, parsed.scheme) : parsed.host);
            inputPort.setText(String.valueOf(parsed.port));
            probeAndOpenServer(parsed.host, parsed.port, parsed.scheme, false);
        });

        btnScanLan.setOnClickListener(v -> {
            saveMemberName(inputMemberName.getText().toString().trim());
            startLanAutoDiscovery(DEFAULT_LAN_PORT, false);
        });

        btnBackToApp.setOnClickListener(v -> {
            String newName = inputMemberName.getText().toString().trim();
            boolean nameChanged = !newName.equals(currentMemberName);
            saveMemberName(newName);
            setupOverlay.setVisibility(View.GONE);
            if (nameChanged) {
                webView.loadUrl(buildMobileAppUrl(currentHost, currentPort, currentScheme));
            }
        });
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
                String curUrl = buildBaseUrl(currentHost, currentPort, currentScheme);
                String who = TextUtils.isEmpty(currentMemberName) ? buildDeviceLabel() : currentMemberName;
                String[] actions = new String[]{
                        "Đổi Tên thành viên / Đổi Cloud ↔ LAN",
                        "Kiểm tra & hiện thông báo nhắc hạn FEFO ngay",
                        "Tải lại dữ liệu tủ lạnh",
                        "Thoát ứng dụng"
                };
                new AlertDialog.Builder(MainActivity.this)
                        .setTitle("Thực Phẩm FEFO · " + who)
                        .setItems(actions, (d, which) -> {
                            if (which == 0) {
                                showSetupOverlay("Đang kết nối: " + curUrl + "\nBạn có thể đổi Tên thành viên hoặc chuyển giữa Cloud ↔ LAN.", false);
                            } else if (which == 1) {
                                Toast.makeText(MainActivity.this, "Đang kiểm tra thực phẩm sắp hết hạn...", Toast.LENGTH_SHORT).show();
                                bgExecutor.execute(() -> {
                                    String msg = ExpiryCheckReceiver.checkAndNotify(MainActivity.this, true);
                                    mainHandler.post(() -> Toast.makeText(MainActivity.this, msg, Toast.LENGTH_LONG).show());
                                });
                            } else if (which == 2) {
                                webView.reload();
                            } else if (which == 3) {
                                finish();
                            }
                        })
                        .show();
            }
        });
    }

    private void setBanner(String text, boolean isError) {
        statusBanner.setText(text);
        statusBanner.setBackgroundColor(ContextCompat.getColor(this, isError ? R.color.danger_bg : R.color.brand_teal_light));
        statusBanner.setTextColor(ContextCompat.getColor(this, isError ? R.color.danger_text : R.color.brand_teal_dark));
    }

    private void showSetupOverlay(String message, boolean isError) {
        inputMemberName.setText(currentMemberName);
        inputHost.setText("https".equalsIgnoreCase(currentScheme)
                ? buildBaseUrl(currentHost, currentPort, currentScheme) : currentHost);
        inputPort.setText(String.valueOf(currentPort));
        btnBackToApp.setVisibility(hasLoadedAppOnce ? View.VISIBLE : View.GONE);
        setBanner(message, isError);
        setupOverlay.setVisibility(View.VISIBLE);
    }

    private void saveMemberName(String name) {
        currentMemberName = name != null ? name.trim() : "";
        getSharedPreferences(PREFS_NAME, MODE_PRIVATE)
                .edit()
                .putString(KEY_MEMBER_NAME, currentMemberName)
                .apply();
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

    private String buildMobileAppUrl(String host, int port, String scheme) {
        String base = buildBaseUrl(host, port, scheme);
        try {
            String encoded = URLEncoder.encode(buildDeviceLabel(), "UTF-8");
            return base + "/mobile/?device=" + encoded;
        } catch (Exception e) {
            return base + "/mobile/";
        }
    }

    private void probeAndOpenServer(String host, int port, String scheme, boolean autoScanOnFail) {
        btnConnect.setEnabled(false);
        String baseUrl = buildBaseUrl(host, port, scheme);
        boolean isHttps = baseUrl.startsWith("https://");
        setBanner(isHttps
                ? "Đang kết nối Cloud Gia đình (" + baseUrl + ")...\n(Nếu server vừa ngủ, có thể mất 10–25 giây để thức dậy)"
                : "Đang kết nối LAN (" + baseUrl + ")...", false);

        bgExecutor.execute(() -> {
            ServerProbeResult probe = probeFefoServer(host, port, scheme, isHttps ? 25000 : 1800);
            mainHandler.post(() -> {
                btnConnect.setEnabled(true);
                if (probe.ok) {
                    saveEndpoint(host, port, scheme);
                    setBanner("Đã kết nối (" + baseUrl + ")! Đang mở Tủ lạnh Gia đình...", false);
                    webView.loadUrl(buildMobileAppUrl(host, port, scheme));
                    setupOverlay.setVisibility(View.GONE);
                    // Trigger a silent check for expiring items right after connecting
                    bgExecutor.execute(() -> ExpiryCheckReceiver.checkAndNotify(MainActivity.this, false));
                } else {
                    String extra = isHttps
                            ? " Hãy kiểm tra 4G/Wi-Fi hoặc đợi vài giây rồi bấm Cloud Gia đình lại."
                            : " Đảm bảo máy tính đã chạy FEFO-Server.exe và chung mạng Wi-Fi.";
                    showSetupOverlay("Chưa kết nối được tới " + baseUrl + "." + extra, true);
                    if (autoScanOnFail && !isHttps) {
                        startLanAutoDiscovery(DEFAULT_LAN_PORT, true);
                    }
                }
            });
        });
    }

    private void startLanAutoDiscovery(int port, boolean autoConnectIfFound) {
        if (!isScanning.compareAndSet(false, true)) return;
        btnScanLan.setEnabled(false);
        btnScanLan.setText("Đang quét...");
        setBanner("Đang quét toàn bộ mạng Wi-Fi để tìm Máy chủ LAN cổng " + port + "...", false);

        bgExecutor.execute(() -> {
            List<String> candidates = new ArrayList<>();
            candidates.add("10.0.2.2");
            if (!TextUtils.isEmpty(currentHost) && "http".equalsIgnoreCase(currentScheme) && !candidates.contains(currentHost)) {
                candidates.add(currentHost);
            }
            for (String prefix : getLocalIpv4Prefixes()) {
                for (int i = 1; i <= 254; i++) {
                    String ip = prefix + i;
                    if (!candidates.contains(ip)) candidates.add(ip);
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
                        if (res.ok) found.compareAndSet(null, res);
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
                btnScanLan.setText("Tìm LAN Wi-Fi");

                if (discovered != null) {
                    inputHost.setText(discovered.host);
                    inputPort.setText(String.valueOf(discovered.port));
                    String wifiInfo = !TextUtils.isEmpty(discovered.wifiSsid) ? " (Wi-Fi: " + discovered.wifiSsid + ")" : "";
                    setBanner("Tìm thấy Máy chủ LAN tại " + discovered.host + ":" + discovered.port + wifiInfo + "!", false);
                    if (autoConnectIfFound) {
                        saveEndpoint(discovered.host, discovered.port, "http");
                        webView.loadUrl(buildMobileAppUrl(discovered.host, discovered.port, "http"));
                        setupOverlay.setVisibility(View.GONE);
                    } else {
                        Toast.makeText(MainActivity.this, "Đã tìm thấy Server LAN: " + discovered.host, Toast.LENGTH_SHORT).show();
                    }
                } else {
                    setBanner("Không thấy Server LAN trong Wi-Fi hiện tại. Bạn có thể bấm \"Cloud Gia đình\" để dùng qua Internet!", true);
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
            URL url = new URL(buildBaseUrl(host, port, scheme) + "/api/status");
            conn = (HttpURLConnection) url.openConnection();
            conn.setRequestMethod("GET");
            conn.setConnectTimeout(timeoutMs);
            conn.setReadTimeout(timeoutMs);
            conn.setRequestProperty("Accept", "application/json");
            if (conn.getResponseCode() == 200) {
                StringBuilder sb = new StringBuilder();
                try (BufferedReader reader = new BufferedReader(
                        new InputStreamReader(conn.getInputStream(), StandardCharsets.UTF_8))) {
                    String line;
                    while ((line = reader.readLine()) != null) sb.append(line);
                }
                JSONObject json = new JSONObject(sb.toString());
                if (json.optBoolean("ok", false) || json.has("simulation_date")) {
                    return new ServerProbeResult(true, host, port, json.optString("wifi_ssid", ""));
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
                            String prefix = ip.substring(0, ip.lastIndexOf('.') + 1);
                            if (!prefixes.contains(prefix)) prefixes.add(prefix);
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
            return (p > 0 && p <= 65535) ? p : DEFAULT_LAN_PORT;
        } catch (Exception e) {
            return DEFAULT_LAN_PORT;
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

        int slashIdx = clean.indexOf('/');
        if (slashIdx >= 0) clean = clean.substring(0, slashIdx);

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
        if (!TextUtils.isEmpty(currentMemberName)) {
            return currentMemberName + " (Android APK)";
        }
        String brand = Build.MANUFACTURER != null ? Build.MANUFACTURER.trim() : "";
        String model = Build.MODEL != null ? Build.MODEL.trim() : "";
        String combined = model.toLowerCase(Locale.ROOT).startsWith(brand.toLowerCase(Locale.ROOT))
                ? model
                : (brand + " " + model).trim();
        if (TextUtils.isEmpty(combined)) return "Android App (APK)";
        return combined.substring(0, 1).toUpperCase(Locale.ROOT) + combined.substring(1) + " (APK)";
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
                    "Đang kết nối: " + buildBaseUrl(currentHost, currentPort, currentScheme)
                            + "\nBạn có thể đổi Tên thành viên hoặc chuyển giữa Cloud ↔ LAN:",
                    false
            ));
        }

        @JavascriptInterface
        public void connectToServer(String host, int port) {
            mainHandler.post(() -> {
                if (TextUtils.isEmpty(host)) return;
                ParsedEndpoint parsed = parseUserEndpoint(host, String.valueOf(port));
                if (parsed == null) return;
                inputHost.setText("https".equalsIgnoreCase(parsed.scheme)
                        ? buildBaseUrl(parsed.host, parsed.port, parsed.scheme) : parsed.host);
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
    protected void onResume() {
        super.onResume();
        if (webView != null && webView.getVisibility() == View.VISIBLE) {
            try {
                webView.evaluateJavascript("window.dispatchEvent(new Event('fefo:resume'));", null);
            } catch (Exception ignored) {
            }
        }
    }

    @Override
    protected void onDestroy() {
        super.onDestroy();
        bgExecutor.shutdownNow();
        if (webView != null) {
            try {
                webView.evaluateJavascript("window.dispatchEvent(new Event('pagehide'));", null);
            } catch (Exception ignored) {
            }
            webView.destroy();
        }
    }
}
