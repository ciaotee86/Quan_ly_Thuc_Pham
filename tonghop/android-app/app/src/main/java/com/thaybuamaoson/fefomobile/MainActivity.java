package com.thaybuamaoson.fefomobile;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.AlarmManager;
import android.app.AlertDialog;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.graphics.Bitmap;
import android.net.Uri;
import android.net.wifi.WifiManager;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.text.TextUtils;
import android.view.View;
import android.view.ViewGroup;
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
import android.widget.LinearLayout;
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

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedInputStream;
import java.io.DataInputStream;
import java.io.File;
import java.io.IOException;
import java.io.OutputStream;
import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.InterfaceAddress;
import java.net.NetworkInterface;
import java.net.Socket;
import java.net.SocketTimeoutException;
import java.net.URLDecoder;
import java.nio.charset.StandardCharsets;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Date;
import java.util.HashSet;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicReference;

public class MainActivity extends AppCompatActivity {

    public static final String PREFS_NAME = "fefo_mobile_prefs";
    public static final String KEY_HOST = "server_host";
    public static final String KEY_PORT = "server_port";
    public static final String KEY_MEMBER_NAME = "family_member_name";

    public static final int DEFAULT_TCP_PORT = 9000;
    public static final int DEFAULT_UDP_PORT = 9001;
    public static final String UDP_DISCOVERY_REQUEST = "FEFO_DISCOVER";
    public static final String LOCAL_MOBILE_ASSET_URL = "file:///android_asset/mobile/index.html";

    private static final int TCP_CONNECT_TIMEOUT_MS = 4500;
    private static final int TCP_REQUEST_TIMEOUT_MS = 15000;
    private static final int TCP_AI_TIMEOUT_MS = 30000;
    private static final int ALARM_REQUEST_CODE = 9000;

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

    private final Object tcpStateLock = new Object();
    private final Object tcpSendLock = new Object();
    private final AtomicInteger seqGenerator = new AtomicInteger(0);
    private final ConcurrentHashMap<Integer, CompletableFuture<JSONObject>> pendingRequests =
            new ConcurrentHashMap<>();
    private final AtomicBoolean pushForwardingEnabled = new AtomicBoolean(false);

    private volatile Socket activeSocket;
    private volatile OutputStream activeOutputStream;
    private volatile Thread readerThread;
    private volatile boolean tcpClosing = false;
    private volatile String activeClientId = "mob-" + UUID.randomUUID().toString().replace("-", "").substring(0, 8);
    private volatile String activeRole = "client";

    private volatile String currentHost = "";
    private volatile int currentPort = DEFAULT_TCP_PORT;
    private volatile String currentMemberName = "";
    private volatile boolean hasLoadedAppOnce = false;

    private ValueCallback<Uri[]> filePathCallback;
    private Uri pendingCameraPhotoUri;
    private ActivityResultLauncher<Intent> fileChooserLauncher;
    private ActivityResultLauncher<Uri> takePictureLauncher;
    private ActivityResultLauncher<String> cameraPermissionLauncher;
    private ActivityResultLauncher<String> notificationPermissionLauncher;

    static String sanitizeLanHost(String rawHost) {
        if (rawHost == null) return "";
        String clean = rawHost.trim();
        String lower = clean.toLowerCase(Locale.ROOT);
        if (clean.isEmpty() || lower.contains("://") || lower.contains("onrender.")) {
            return "";
        }
        int slashIdx = clean.indexOf('/');
        if (slashIdx >= 0) {
            clean = clean.substring(0, slashIdx).trim();
        }
        int colonIdx = clean.indexOf(':');
        if (colonIdx >= 0) {
            clean = clean.substring(0, colonIdx).trim();
        }
        return clean;
    }

    static int sanitizeTcpPort(int rawPort) {
        if (rawPort <= 0 || rawPort > 65535 || rawPort == 443 || rawPort == 80 || rawPort == 8080) {
            return DEFAULT_TCP_PORT;
        }
        return rawPort;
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

        // Pure LAN TCP mode: hide legacy Cloud button and configure LAN controls.
        if (btnUseCloud != null) {
            btnUseCloud.setVisibility(View.GONE);
        }
        if (btnScanLan != null) {
            btnScanLan.setText("Dò Server LAN (UDP :9001)");
            ViewGroup.LayoutParams lp = btnScanLan.getLayoutParams();
            if (lp instanceof LinearLayout.LayoutParams) {
                ((LinearLayout.LayoutParams) lp).setMarginStart(0);
                btnScanLan.setLayoutParams(lp);
            }
        }
        inputHost.setHint("Ví dụ: 192.168.1.10");
        inputPort.setHint(String.valueOf(DEFAULT_TCP_PORT));

        SharedPreferences prefs = getSharedPreferences(PREFS_NAME, MODE_PRIVATE);
        if (prefs.contains("server_scheme")) {
            prefs.edit().remove("server_scheme").remove(KEY_HOST).remove(KEY_PORT).apply();
        }
        currentHost = sanitizeLanHost(prefs.getString(KEY_HOST, ""));
        int storedPort = prefs.getInt(KEY_PORT, DEFAULT_TCP_PORT);
        currentPort = sanitizeTcpPort(storedPort);
        currentMemberName = prefs.getString(KEY_MEMBER_NAME, "");

        inputMemberName.setText(currentMemberName);
        inputHost.setText(currentHost);
        inputPort.setText(String.valueOf(currentPort));

        setupPermissionAndFileLaunchers();
        setupWebView();
        setupOverlayActions();
        setupBackNavigation();

        ExpiryCheckReceiver.ensureNotificationChannel(this);
        requestNotificationPermissionIfNeeded();
        schedulePeriodicExpiryAlerts();

        if (!TextUtils.isEmpty(currentHost)) {
            connectTcpAndOpenApp(currentHost, currentPort, true);
        } else {
            showSetupOverlay("Đang dò tìm Máy chủ TCP LAN (UDP :9001)...", false);
            startLanAutoDiscovery(DEFAULT_TCP_PORT, true);
        }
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
                    ALARM_REQUEST_CODE,
                    intent,
                    PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE
            );
            long intervalMs = AlarmManager.INTERVAL_HALF_DAY;
            long firstTrigger = System.currentTimeMillis() + 60_000L * 30L;
            alarmManager.setInexactRepeating(AlarmManager.RTC_WAKEUP, firstTrigger, intervalMs, pi);
        } catch (Exception ignored) {
        }
    }

    @SuppressLint("SetJavaScriptEnabled")
    @SuppressWarnings("deprecation")
    private void setupWebView() {
        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setDatabaseEnabled(true);
        settings.setAllowFileAccess(true);
        settings.setAllowContentAccess(true);
        settings.setAllowFileAccessFromFileURLs(true);
        settings.setAllowUniversalAccessFromFileURLs(true);
        settings.setLoadWithOverviewMode(true);
        settings.setUseWideViewPort(true);
        settings.setMediaPlaybackRequiresUserGesture(false);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_ALWAYS_ALLOW);
        settings.setCacheMode(WebSettings.LOAD_DEFAULT);
        settings.setUserAgentString(settings.getUserAgentString() + " FEFOMobileAPK/2.0-TCP");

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
                if (url != null && (url.startsWith("file:///android_asset/mobile") || url.contains("/mobile"))) {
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
                            : "Không nạp được giao diện cục bộ";
                    showSetupOverlay(
                            "Không tải được giao diện nội bộ (assets/mobile/index.html): " + desc,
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
        btnConnect.setOnClickListener(v -> {
            saveMemberName(inputMemberName.getText().toString().trim());
            String rawHost = inputHost.getText().toString().trim();
            String rawPort = inputPort.getText().toString().trim();
            ParsedTcpEndpoint parsed = parseUserTcpEndpoint(rawHost, rawPort);
            if (parsed == null) {
                setBanner("Vui lòng nhập IP LAN hợp lệ của Máy chủ TCP (ví dụ 192.168.1.10, cổng 9000).", true);
                return;
            }
            inputHost.setText(parsed.host);
            inputPort.setText(String.valueOf(parsed.port));
            connectTcpAndOpenApp(parsed.host, parsed.port, false);
        });

        btnScanLan.setOnClickListener(v -> {
            saveMemberName(inputMemberName.getText().toString().trim());
            startLanAutoDiscovery(DEFAULT_TCP_PORT, false);
        });

        btnBackToApp.setOnClickListener(v -> {
            String newName = inputMemberName.getText().toString().trim();
            boolean nameChanged = !newName.equals(currentMemberName);
            saveMemberName(newName);
            setupOverlay.setVisibility(View.GONE);
            if (nameChanged && isSocketConnected()) {
                bgExecutor.execute(() -> {
                    try {
                        sendHelloFrame(activeClientId, buildDeviceLabel(), activeRole);
                    } catch (Exception ignored) {
                    }
                });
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
                String endpointLabel = TextUtils.isEmpty(currentHost)
                        ? "Chưa kết nối"
                        : (currentHost + ":" + currentPort + " (TCP)");
                String who = TextUtils.isEmpty(currentMemberName) ? buildDeviceLabel() : currentMemberName;
                String[] actions = new String[]{
                        "Đổi Tên thành viên / Đổi IP Server TCP LAN",
                        "Kiểm tra & hiện thông báo nhắc hạn FEFO ngay",
                        "Tải lại giao diện tủ lạnh",
                        "Thoát ứng dụng"
                };
                new AlertDialog.Builder(MainActivity.this)
                        .setTitle("Thực Phẩm FEFO · " + who)
                        .setItems(actions, (d, which) -> {
                            if (which == 0) {
                                showSetupOverlay(
                                        "Máy chủ TCP hiện tại: " + endpointLabel + "\nBạn có thể đổi Tên thành viên hoặc dò lại Server LAN.",
                                        false
                                );
                            } else if (which == 1) {
                                Toast.makeText(MainActivity.this, "Đang kiểm tra thực phẩm sắp hết hạn qua TCP...", Toast.LENGTH_SHORT).show();
                                bgExecutor.execute(() -> {
                                    String msg = ExpiryCheckReceiver.checkAndNotify(MainActivity.this, true);
                                    mainHandler.post(() -> Toast.makeText(MainActivity.this, msg, Toast.LENGTH_LONG).show());
                                });
                            } else if (which == 2) {
                                loadLocalMobileAsset();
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
        inputHost.setText(currentHost);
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

    private void saveEndpoint(String host, int port) {
        currentHost = sanitizeLanHost(host);
        currentPort = sanitizeTcpPort(port);
        getSharedPreferences(PREFS_NAME, MODE_PRIVATE)
                .edit()
                .putString(KEY_HOST, currentHost)
                .putInt(KEY_PORT, currentPort)
                .apply();
    }

    private void loadLocalMobileAsset() {
        webView.loadUrl(LOCAL_MOBILE_ASSET_URL);
    }

    private void connectTcpAndOpenApp(String host, int port, boolean autoScanOnFail) {
        btnConnect.setEnabled(false);
        String endpoint = host + ":" + port;
        setBanner("Đang kết nối Pure TCP Socket (" + endpoint + ")...", false);

        bgExecutor.execute(() -> {
            try {
                openPersistentTcpSocket(host, port, true);
                mainHandler.post(() -> {
                    btnConnect.setEnabled(true);
                    saveEndpoint(host, port);
                    setBanner("Đã kết nối TCP " + endpoint + "! Đang mở giao diện...", false);
                    loadLocalMobileAsset();
                    setupOverlay.setVisibility(View.GONE);
                    bgExecutor.execute(() -> ExpiryCheckReceiver.checkAndNotify(MainActivity.this, false));
                });
            } catch (Exception e) {
                mainHandler.post(() -> {
                    btnConnect.setEnabled(true);
                    showSetupOverlay(
                            "Chưa kết nối được TCP Socket tới " + endpoint + " (" + e.getMessage() + ").\n"
                                    + "Đảm bảo máy tính đã bật Server TCP :9000 và cùng mạng Wi-Fi.",
                            true
                    );
                    if (autoScanOnFail) {
                        startLanAutoDiscovery(DEFAULT_TCP_PORT, true);
                    }
                });
            }
        });
    }

    private void startLanAutoDiscovery(int fallbackPort, boolean autoConnectIfFound) {
        if (!isScanning.compareAndSet(false, true)) return;
        btnScanLan.setEnabled(false);
        btnScanLan.setText("Đang dò UDP :9001...");
        setBanner("Đang gửi gói UDP Broadcast FEFO_DISCOVER (:9001) tìm Server LAN...", false);

        bgExecutor.execute(() -> {
            List<DiscoveredServer> servers = discoverLanServers(MainActivity.this, 1600);
            DiscoveredServer discovered = servers.isEmpty() ? null : servers.get(0);

            mainHandler.post(() -> {
                isScanning.set(false);
                btnScanLan.setEnabled(true);
                btnScanLan.setText("Dò Server LAN (UDP :9001)");

                if (discovered != null) {
                    int targetPort = discovered.tcpPort > 0 ? discovered.tcpPort : fallbackPort;
                    inputHost.setText(discovered.ip);
                    inputPort.setText(String.valueOf(targetPort));
                    String wifiInfo = !TextUtils.isEmpty(discovered.wifiSsid)
                            ? " (Wi-Fi: " + discovered.wifiSsid + ")"
                            : "";
                    setBanner(
                            "Tìm thấy Máy chủ TCP tại " + discovered.ip + ":" + targetPort + wifiInfo + "!",
                            false
                    );
                    if (autoConnectIfFound) {
                        connectTcpAndOpenApp(discovered.ip, targetPort, false);
                    } else {
                        Toast.makeText(
                                MainActivity.this,
                                "Đã tìm thấy Server TCP: " + discovered.ip + ":" + targetPort,
                                Toast.LENGTH_SHORT
                        ).show();
                    }
                } else {
                    setBanner(
                            "Không tìm thấy Server TCP (:" + fallbackPort + ") trong Wi-Fi hiện tại.\n"
                                    + "Kiểm tra Server PC đang chạy và nhập IP LAN thủ công ở bên dưới.",
                            true
                    );
                }
            });
        });
    }

    // -------------------------------------------------------------------------
    // UDP :9001 Broadcast Discovery + Fallback TCP :9000 Subnet Probe
    // -------------------------------------------------------------------------

    static DiscoveredServer discoverFirstLanServer(Context context, int timeoutMs) {
        List<DiscoveredServer> list = discoverLanServers(context, timeoutMs);
        return list.isEmpty() ? null : list.get(0);
    }

    static List<DiscoveredServer> discoverLanServers(Context context, int timeoutMs) {
        List<DiscoveredServer> results = discoverViaUdpBroadcast(context, timeoutMs);
        if (!results.isEmpty()) {
            return results;
        }
        return probeLanSubnetTcpPort(context, DEFAULT_TCP_PORT);
    }

    private static List<DiscoveredServer> discoverViaUdpBroadcast(Context context, int timeoutMs) {
        List<DiscoveredServer> servers = new ArrayList<>();
        Set<String> seen = new HashSet<>();
        WifiManager.MulticastLock multicastLock = null;

        try {
            if (context != null) {
                try {
                    WifiManager wm = (WifiManager) context.getApplicationContext().getSystemService(Context.WIFI_SERVICE);
                    if (wm != null) {
                        multicastLock = wm.createMulticastLock("fefo_udp_discover");
                        multicastLock.setReferenceCounted(false);
                        multicastLock.acquire();
                    }
                } catch (Exception ignored) {
                }
            }

            try (DatagramSocket udpSocket = new DatagramSocket()) {
                udpSocket.setBroadcast(true);
                udpSocket.setSoTimeout(250);

                byte[] reqBytes = UDP_DISCOVERY_REQUEST.getBytes(StandardCharsets.UTF_8);
                List<String> targets = collectUdpBroadcastTargets();
                sendUdpDiscoveryBurst(udpSocket, reqBytes, targets);

                long started = System.currentTimeMillis();
                long deadline = started + Math.max(400, timeoutMs);
                boolean sentSecondPulse = false;
                byte[] buf = new byte[4096];

                while (System.currentTimeMillis() < deadline) {
                    if (!sentSecondPulse && servers.isEmpty() && System.currentTimeMillis() - started >= 350) {
                        sentSecondPulse = true;
                        sendUdpDiscoveryBurst(udpSocket, reqBytes, targets);
                    }
                    long remaining = deadline - System.currentTimeMillis();
                    if (remaining <= 0) break;
                    udpSocket.setSoTimeout((int) Math.min(250, remaining));

                    DatagramPacket rx = new DatagramPacket(buf, buf.length);
                    try {
                        udpSocket.receive(rx);
                    } catch (SocketTimeoutException ignored) {
                        continue;
                    }

                    String raw = new String(rx.getData(), rx.getOffset(), rx.getLength(), StandardCharsets.UTF_8).trim();
                    if (raw.isEmpty()) continue;

                    try {
                        JSONObject json = new JSONObject(raw);
                        String app = json.optString("app", "");
                        if (!"FEFO".equalsIgnoreCase(app) && !json.has("tcp_port") && !json.has("ip") && !json.has("lan_ip")) {
                            continue;
                        }
                        String ip = json.optString("lan_ip", "").trim();
                        if (TextUtils.isEmpty(ip)) {
                            ip = json.optString("ip", "").trim();
                        }
                        if (TextUtils.isEmpty(ip) && rx.getAddress() != null) {
                            ip = rx.getAddress().getHostAddress();
                        }
                        ip = sanitizeLanHost(ip);
                        if (TextUtils.isEmpty(ip)) continue;

                        int tcpPort = sanitizeTcpPort(json.optInt("tcp_port", DEFAULT_TCP_PORT));
                        int udpPort = json.optInt("udp_port", DEFAULT_UDP_PORT);
                        String wifiSsid = json.optString("wifi_ssid", "");
                        String pairingPin = json.optString("pairing_pin", "");

                        String key = ip + ":" + tcpPort;
                        if (seen.add(key)) {
                            servers.add(new DiscoveredServer(ip, tcpPort, udpPort, wifiSsid, pairingPin));
                        }
                    } catch (Exception ignored) {
                    }
                }
            }
        } catch (Exception ignored) {
        } finally {
            if (multicastLock != null && multicastLock.isHeld()) {
                try {
                    multicastLock.release();
                } catch (Exception ignored) {
                }
            }
        }
        return servers;
    }

    private static void sendUdpDiscoveryBurst(DatagramSocket socket, byte[] payload, List<String> targets) {
        for (String host : targets) {
            try {
                InetAddress addr = InetAddress.getByName(host);
                DatagramPacket packet = new DatagramPacket(payload, payload.length, addr, DEFAULT_UDP_PORT);
                socket.send(packet);
            } catch (Exception ignored) {
            }
        }
    }

    private static List<String> collectUdpBroadcastTargets() {
        Set<String> targets = new LinkedHashSet<>();
        targets.add("255.255.255.255");
        targets.add("10.0.2.2");
        targets.add("127.0.0.1");
        try {
            for (NetworkInterface nif : Collections.list(NetworkInterface.getNetworkInterfaces())) {
                if (!nif.isUp() || nif.isLoopback()) continue;
                for (InterfaceAddress ia : nif.getInterfaceAddresses()) {
                    InetAddress addr = ia.getAddress();
                    if (!(addr instanceof Inet4Address) || addr.isLoopbackAddress()) continue;
                    InetAddress bcast = ia.getBroadcast();
                    if (bcast != null && !TextUtils.isEmpty(bcast.getHostAddress())) {
                        targets.add(bcast.getHostAddress());
                    }
                    String ip = addr.getHostAddress();
                    if (ip != null && ip.contains(".")) {
                        targets.add(ip.substring(0, ip.lastIndexOf('.') + 1) + "255");
                    }
                }
            }
        } catch (Exception ignored) {
        }
        return new ArrayList<>(targets);
    }

    private static List<DiscoveredServer> probeLanSubnetTcpPort(Context context, int port) {
        List<String> candidates = new ArrayList<>();
        candidates.add("10.0.2.2");
        if (context != null) {
            String saved = sanitizeLanHost(
                    context.getSharedPreferences(PREFS_NAME, MODE_PRIVATE).getString(KEY_HOST, "")
            );
            if (!TextUtils.isEmpty(saved) && !candidates.contains(saved)) {
                candidates.add(saved);
            }
        }
        for (String prefix : getLocalIpv4Prefixes()) {
            for (int i = 1; i <= 254; i++) {
                String ip = prefix + i;
                if (!candidates.contains(ip)) {
                    candidates.add(ip);
                }
            }
        }

        ExecutorService pool = Executors.newFixedThreadPool(36);
        AtomicReference<DiscoveredServer> found = new AtomicReference<>(null);
        List<Future<?>> futures = new ArrayList<>();

        for (String ip : candidates) {
            futures.add(pool.submit(() -> {
                if (found.get() != null) return;
                if (isTcpPortOpen(ip, port, 300)) {
                    DiscoveredServer probed = probeFefoTcpServer(ip, port, 900);
                    if (probed != null) {
                        found.compareAndSet(null, probed);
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

        List<DiscoveredServer> out = new ArrayList<>();
        DiscoveredServer match = found.get();
        if (match != null) {
            out.add(match);
        }
        return out;
    }

    private static boolean isTcpPortOpen(String host, int port, int timeoutMs) {
        try (Socket socket = new Socket()) {
            socket.connect(new InetSocketAddress(host, port), timeoutMs);
            return true;
        } catch (Exception e) {
            return false;
        }
    }

    private static DiscoveredServer probeFefoTcpServer(String host, int port, int timeoutMs) {
        try (Socket socket = new Socket()) {
            socket.connect(new InetSocketAddress(host, port), timeoutMs);
            socket.setSoTimeout(timeoutMs);
            socket.setTcpNoDelay(true);

            JSONObject envelope = new JSONObject();
            envelope.put("action", "GET_STATUS");
            envelope.put("payload", new JSONObject());

            OutputStream out = socket.getOutputStream();
            out.write(ExpiryCheckReceiver.encodeFefoFrame(ExpiryCheckReceiver.TYPE_REQ, 1, envelope));
            out.flush();

            DataInputStream in = new DataInputStream(new BufferedInputStream(socket.getInputStream()));
            ExpiryCheckReceiver.FefoFrame frame = ExpiryCheckReceiver.readFefoFrame(in);
            if (frame.type == ExpiryCheckReceiver.TYPE_RES && frame.seq == 1) {
                JSONObject json = frame.payload;
                if (json.optBoolean("ok", false) || json.has("simulation_date") || json.has("tcp_port")) {
                    return new DiscoveredServer(
                            host,
                            sanitizeTcpPort(json.optInt("tcp_port", port)),
                            json.optInt("udp_port", DEFAULT_UDP_PORT),
                            json.optString("wifi_ssid", ""),
                            json.optString("pairing_pin", "")
                    );
                }
            }
        } catch (Exception ignored) {
        }
        return null;
    }

    private static List<String> getLocalIpv4Prefixes() {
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

    // -------------------------------------------------------------------------
    // Persistent Pure TCP Socket Client (14-byte FEFO Frame + Seq Demux + PUSH)
    // -------------------------------------------------------------------------

    private boolean isSocketConnected() {
        synchronized (tcpStateLock) {
            return activeSocket != null && !activeSocket.isClosed() && activeSocket.isConnected() && !tcpClosing;
        }
    }

    private void openPersistentTcpSocket(String host, int port, boolean sendHello) throws Exception {
        String cleanHost = sanitizeLanHost(host);
        int cleanPort = sanitizeTcpPort(port);
        if (TextUtils.isEmpty(cleanHost)) {
            throw new IOException("Địa chỉ IP máy chủ không hợp lệ.");
        }

        closePersistentTcpSocket();

        Socket sock = new Socket();
        try {
            sock.connect(new InetSocketAddress(cleanHost, cleanPort), TCP_CONNECT_TIMEOUT_MS);
            sock.setTcpNoDelay(true);
            sock.setSoTimeout(0);
        } catch (Exception e) {
            try {
                sock.close();
            } catch (IOException ignored) {
            }
            throw e;
        }

        OutputStream out = sock.getOutputStream();
        DataInputStream in = new DataInputStream(new BufferedInputStream(sock.getInputStream()));

        synchronized (tcpStateLock) {
            tcpClosing = false;
            activeSocket = sock;
            activeOutputStream = out;
            Thread t = new Thread(() -> tcpReaderLoop(sock, in), "fefo-tcp-reader");
            t.setDaemon(true);
            readerThread = t;
            t.start();
        }

        if (sendHello) {
            sendHelloFrame(activeClientId, buildDeviceLabel(), activeRole);
        }
    }

    private void closePersistentTcpSocket() {
        Socket sockToClose;
        Thread readerToWait;
        synchronized (tcpStateLock) {
            tcpClosing = true;
            sockToClose = activeSocket;
            activeSocket = null;
            activeOutputStream = null;
            readerToWait = readerThread;
            readerThread = null;
        }

        if (sockToClose != null) {
            try {
                sockToClose.shutdownInput();
            } catch (Exception ignored) {
            }
            try {
                sockToClose.shutdownOutput();
            } catch (Exception ignored) {
            }
            try {
                sockToClose.close();
            } catch (Exception ignored) {
            }
        }

        failAllPendingRequests(new IOException("TCP socket connection closed."));

        if (readerToWait != null && readerToWait != Thread.currentThread() && readerToWait.isAlive()) {
            try {
                readerToWait.join(500);
            } catch (InterruptedException ignored) {
                Thread.currentThread().interrupt();
            }
        }
    }

    private void failAllPendingRequests(Exception reason) {
        List<Integer> keys = new ArrayList<>(pendingRequests.keySet());
        for (Integer seq : keys) {
            CompletableFuture<JSONObject> fut = pendingRequests.remove(seq);
            if (fut != null) {
                fut.completeExceptionally(reason);
            }
        }
    }

    private void tcpReaderLoop(Socket sock, DataInputStream in) {
        Exception disconnectError = new IOException("TCP connection closed by server.");
        try {
            while (!tcpClosing) {
                ExpiryCheckReceiver.FefoFrame frame = ExpiryCheckReceiver.readFefoFrame(in);
                if (frame.type == ExpiryCheckReceiver.TYPE_RES || frame.type == ExpiryCheckReceiver.TYPE_PONG) {
                    CompletableFuture<JSONObject> waiter = pendingRequests.remove(frame.seq);
                    if (waiter != null) {
                        waiter.complete(frame.payload);
                    }
                } else if (frame.type == ExpiryCheckReceiver.TYPE_PUSH) {
                    if (pushForwardingEnabled.get()) {
                        forwardPushToWebView(frame.payload);
                    }
                } else if (frame.type == ExpiryCheckReceiver.TYPE_PING) {
                    try {
                        JSONObject pong = new JSONObject();
                        pong.put("ts", System.currentTimeMillis() / 1000.0);
                        writeFrameToSocket(sock, ExpiryCheckReceiver.TYPE_PONG, frame.seq, pong);
                    } catch (Exception e) {
                        disconnectError = e;
                        break;
                    }
                }
            }
        } catch (Exception e) {
            disconnectError = e;
        } finally {
            synchronized (tcpStateLock) {
                if (activeSocket == sock) {
                    activeSocket = null;
                    activeOutputStream = null;
                    readerThread = null;
                }
            }
            try {
                sock.close();
            } catch (IOException ignored) {
            }
            failAllPendingRequests(disconnectError);
        }
    }

    private void forwardPushToWebView(JSONObject pushPayload) {
        if (webView == null || pushPayload == null) return;
        String eventName = pushPayload.optString("event", "");
        if (TextUtils.isEmpty(eventName)) {
            eventName = pushPayload.optString("action", "message");
        }
        String payloadJson = pushPayload.toString()
                .replace("\u2028", "\\u2028")
                .replace("\u2029", "\\u2029");
        final String script = "window.__onTcpPush && window.__onTcpPush("
                + JSONObject.quote(eventName) + "," + payloadJson + ")";
        webView.post(() -> {
            if (!isDestroyed() && !isFinishing() && webView != null) {
                webView.evaluateJavascript(script, null);
            }
        });
    }

    private void writeFrameToSocket(Socket expectedSock, int pktType, int seq, JSONObject payload) throws IOException {
        byte[] frameBytes = ExpiryCheckReceiver.encodeFefoFrame(pktType, seq, payload);
        synchronized (tcpSendLock) {
            OutputStream out;
            synchronized (tcpStateLock) {
                if (activeSocket != expectedSock || activeOutputStream == null || tcpClosing) {
                    throw new IOException("TCP socket is not connected.");
                }
                out = activeOutputStream;
            }
            out.write(frameBytes);
            out.flush();
        }
    }

    private int nextSeq() {
        int next = seqGenerator.incrementAndGet();
        if (next == 0) {
            next = seqGenerator.incrementAndGet();
        }
        return next;
    }

    private void ensureTcpConnected() throws Exception {
        if (isSocketConnected()) return;
        String host = sanitizeLanHost(currentHost);
        if (TextUtils.isEmpty(host)) {
            throw new IOException("Chưa cấu hình IP Server TCP LAN (:9000).");
        }
        openPersistentTcpSocket(host, sanitizeTcpPort(currentPort), true);
    }

    private JSONObject sendHelloFrame(String clientId, String deviceName, String role) throws Exception {
        String cid = TextUtils.isEmpty(clientId) ? activeClientId : clientId.trim();
        String dev = TextUtils.isEmpty(deviceName) ? buildDeviceLabel() : deviceName.trim();
        String rl = TextUtils.isEmpty(role) ? "client" : role.trim().toLowerCase(Locale.ROOT);
        activeClientId = cid;
        activeRole = rl;

        JSONObject payload = new JSONObject();
        payload.put("client_id", cid);
        payload.put("device_name", dev);
        payload.put("role", rl);

        JSONObject headers = new JSONObject();
        headers.put("x-client-id", cid);
        headers.put("x-client-role", rl);

        return sendReqEnvelope("HELLO", payload, null, headers, TCP_REQUEST_TIMEOUT_MS);
    }

    private JSONObject sendReqEnvelope(
            String action,
            JSONObject payload,
            JSONObject query,
            JSONObject headers,
            int timeoutMs
    ) throws Exception {
        ensureTcpConnected();
        Socket sock;
        synchronized (tcpStateLock) {
            sock = activeSocket;
            if (sock == null || tcpClosing) {
                throw new IOException("Not connected to TCP server.");
            }
        }

        JSONObject envelope = new JSONObject();
        envelope.put("action", action);
        envelope.put("payload", payload != null ? payload : new JSONObject());
        if (query != null && query.length() > 0) {
            envelope.put("query", query);
        }
        if (headers != null && headers.length() > 0) {
            envelope.put("headers", headers);
        }

        int seq = nextSeq();
        CompletableFuture<JSONObject> future = new CompletableFuture<>();
        pendingRequests.put(seq, future);
        try {
            writeFrameToSocket(sock, ExpiryCheckReceiver.TYPE_REQ, seq, envelope);
            return future.get(timeoutMs, TimeUnit.MILLISECONDS);
        } catch (TimeoutException te) {
            throw new SocketTimeoutException("TCP request timeout after " + timeoutMs + "ms (seq=" + seq + ")");
        } catch (Exception e) {
            Throwable cause = e.getCause();
            if (cause instanceof Exception) {
                throw (Exception) cause;
            }
            throw e;
        } finally {
            pendingRequests.remove(seq);
        }
    }

    private static JSONObject parseJsonObjectSafe(String raw) {
        if (raw == null) return new JSONObject();
        String trimmed = raw.trim();
        if (trimmed.isEmpty() || "null".equalsIgnoreCase(trimmed) || "undefined".equalsIgnoreCase(trimmed)) {
            return new JSONObject();
        }
        try {
            return new JSONObject(trimmed);
        } catch (Exception e) {
            return new JSONObject();
        }
    }

    private static void parseQueryStringInto(String queryPart, JSONObject target) {
        if (TextUtils.isEmpty(queryPart)) return;
        String[] pairs = queryPart.split("&");
        for (String pair : pairs) {
            if (TextUtils.isEmpty(pair)) continue;
            int eq = pair.indexOf('=');
            try {
                String key = URLDecoder.decode(eq >= 0 ? pair.substring(0, eq) : pair, "UTF-8");
                String val = eq >= 0 ? URLDecoder.decode(pair.substring(eq + 1), "UTF-8") : "";
                if (!TextUtils.isEmpty(key)) {
                    target.put(key, val);
                }
            } catch (Exception ignored) {
            }
        }
    }

    private int parsePortSafe(String rawPort) {
        try {
            int p = Integer.parseInt(rawPort);
            return sanitizeTcpPort(p);
        } catch (Exception e) {
            return DEFAULT_TCP_PORT;
        }
    }

    private ParsedTcpEndpoint parseUserTcpEndpoint(String rawHost, String rawPort) {
        if (TextUtils.isEmpty(rawHost)) return null;
        String clean = rawHost.trim();
        String lower = clean.toLowerCase(Locale.ROOT);
        if (lower.startsWith("tcp://")) {
            clean = clean.substring("tcp://".length()).trim();
            lower = clean.toLowerCase(Locale.ROOT);
        }
        if (lower.contains("://") || lower.contains("onrender.")) {
            return null;
        }

        int port = parsePortSafe(rawPort);
        int slashIdx = clean.indexOf('/');
        if (slashIdx >= 0) {
            clean = clean.substring(0, slashIdx).trim();
        }
        if (clean.contains(":")) {
            String[] parts = clean.split(":", 2);
            clean = parts[0].trim();
            port = parsePortSafe(parts[1].trim());
        }
        if (TextUtils.isEmpty(clean)) return null;
        return new ParsedTcpEndpoint(clean, port);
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
        public boolean isTcpConnected() {
            return isSocketConnected();
        }

        @JavascriptInterface
        public void openServerSetup() {
            mainHandler.post(() -> {
                String ep = TextUtils.isEmpty(currentHost) ? "Chưa kết nối" : (currentHost + ":" + currentPort);
                showSetupOverlay(
                        "Máy chủ TCP hiện tại: " + ep + "\nBạn có thể đổi Tên thành viên hoặc dò lại Server LAN (UDP :9001):",
                        false
                );
            });
        }

        @JavascriptInterface
        public String tcpRequest(String method, String path, String payloadJson, String headersJson) {
            long startedNs = System.nanoTime();
            JSONObject out = new JSONObject();
            try {
                String rawPath = path == null ? "" : path.trim();
                if (TextUtils.isEmpty(rawPath)) {
                    out.put("ok", false);
                    out.put("status", 400);
                    out.put("data", JSONObject.NULL);
                    out.put("error", "Thiếu path hoặc action cho tcpRequest.");
                    out.put("code", "INVALID_REQUEST");
                    out.put("latency_ms", 1L);
                    return out.toString();
                }

                JSONObject queryObj = new JSONObject();
                String cleanPath = rawPath;
                int qIdx = rawPath.indexOf('?');
                if (qIdx >= 0) {
                    cleanPath = rawPath.substring(0, qIdx);
                    parseQueryStringInto(rawPath.substring(qIdx + 1), queryObj);
                }

                String action;
                if (cleanPath.startsWith("/")) {
                    String m = TextUtils.isEmpty(method) ? "GET" : method.trim().toUpperCase(Locale.ROOT);
                    action = m + " " + cleanPath;
                } else {
                    action = cleanPath;
                }

                JSONObject payloadObj = parseJsonObjectSafe(payloadJson);
                JSONObject headersObj = parseJsonObjectSafe(headersJson);
                int timeoutMs = cleanPath.contains("/ai/") || action.toUpperCase(Locale.ROOT).startsWith("AI_")
                        ? TCP_AI_TIMEOUT_MS
                        : TCP_REQUEST_TIMEOUT_MS;

                JSONObject resJson = sendReqEnvelope(action, payloadObj, queryObj, headersObj, timeoutMs);
                long latencyMs = Math.max(1L, (System.nanoTime() - startedNs) / 1_000_000L);

                boolean ok = resJson.optBoolean("ok", true);
                int status = resJson.optInt("status_code", ok ? 200 : 500);
                if (status >= 400) {
                    ok = false;
                }

                out.put("ok", ok);
                out.put("status", status);
                if (ok
                        && resJson.length() == 4
                        && resJson.has("ok")
                        && resJson.has("status_code")
                        && resJson.has("total")
                        && resJson.opt("data") instanceof JSONArray) {
                    out.put("data", resJson.getJSONArray("data"));
                } else {
                    out.put("data", resJson);
                }
                if (!ok) {
                    String err = resJson.optString("error", "");
                    String code = resJson.optString("code", "");
                    if (!TextUtils.isEmpty(err)) out.put("error", err);
                    if (!TextUtils.isEmpty(code)) out.put("code", code);
                }
                out.put("latency_ms", latencyMs);
                return out.toString();
            } catch (Exception e) {
                long latencyMs = Math.max(1L, (System.nanoTime() - startedNs) / 1_000_000L);
                boolean isTimeout = (e instanceof TimeoutException) || (e instanceof SocketTimeoutException);
                if (!isTimeout) {
                    closePersistentTcpSocket();
                }
                try {
                    out.put("ok", false);
                    out.put("status", isTimeout ? 504 : 0);
                    out.put("data", JSONObject.NULL);
                    out.put("error", e.getMessage() != null ? e.getMessage() : "Lỗi kết nối TCP Socket");
                    out.put("code", isTimeout ? "TIMEOUT" : "NETWORK_DROP");
                    out.put("latency_ms", latencyMs);
                } catch (Exception ignored) {
                }
                return out.toString();
            }
        }

        @JavascriptInterface
        public String registerTcpStream(String clientId, String deviceName, String role) {
            long startedNs = System.nanoTime();
            JSONObject out = new JSONObject();
            try {
                JSONObject resJson = sendHelloFrame(clientId, deviceName, role);
                pushForwardingEnabled.set(true);
                long latencyMs = Math.max(1L, (System.nanoTime() - startedNs) / 1_000_000L);
                boolean ok = resJson.optBoolean("ok", true);
                int status = resJson.optInt("status_code", ok ? 200 : 500);

                out.put("ok", ok && status < 400);
                out.put("status", status);
                out.put("client_id", resJson.optString("client_id", activeClientId));
                out.put("device_name", resJson.optString("device_name", buildDeviceLabel()));
                out.put("data", resJson);
                out.put("latency_ms", latencyMs);
                return out.toString();
            } catch (Exception e) {
                long latencyMs = Math.max(1L, (System.nanoTime() - startedNs) / 1_000_000L);
                try {
                    out.put("ok", false);
                    out.put("status", 0);
                    out.put("error", e.getMessage() != null ? e.getMessage() : "Không thể đăng ký TCP Stream");
                    out.put("code", "NETWORK_DROP");
                    out.put("latency_ms", latencyMs);
                } catch (Exception ignored) {
                }
                return out.toString();
            }
        }

        @JavascriptInterface
        public void disconnectTcpClient() {
            pushForwardingEnabled.set(false);
            closePersistentTcpSocket();
        }

        @JavascriptInterface
        public String connectToServer(String ip, int port) {
            long startedNs = System.nanoTime();
            JSONObject out = new JSONObject();
            ParsedTcpEndpoint parsed = parseUserTcpEndpoint(ip, String.valueOf(port > 0 ? port : DEFAULT_TCP_PORT));
            if (parsed == null) {
                try {
                    out.put("ok", false);
                    out.put("status", 400);
                    out.put("error", "Địa chỉ IP TCP LAN không hợp lệ.");
                    out.put("code", "INVALID_ADDRESS");
                } catch (Exception ignored) {
                }
                return out.toString();
            }

            try {
                openPersistentTcpSocket(parsed.host, parsed.port, true);
                pushForwardingEnabled.set(true);
                long latencyMs = Math.max(1L, (System.nanoTime() - startedNs) / 1_000_000L);

                mainHandler.post(() -> {
                    saveEndpoint(parsed.host, parsed.port);
                    inputHost.setText(parsed.host);
                    inputPort.setText(String.valueOf(parsed.port));
                    setupOverlay.setVisibility(View.GONE);
                    if (!hasLoadedAppOnce) {
                        loadLocalMobileAsset();
                    }
                });

                out.put("ok", true);
                out.put("status", 200);
                out.put("host", parsed.host);
                out.put("port", parsed.port);
                out.put("latency_ms", latencyMs);
                return out.toString();
            } catch (Exception e) {
                long latencyMs = Math.max(1L, (System.nanoTime() - startedNs) / 1_000_000L);
                try {
                    out.put("ok", false);
                    out.put("status", 0);
                    out.put("error", e.getMessage() != null ? e.getMessage() : "Không kết nối được tới " + parsed.host + ":" + parsed.port);
                    out.put("code", "NETWORK_DROP");
                    out.put("latency_ms", latencyMs);
                } catch (Exception ignored) {
                }
                return out.toString();
            }
        }

        @JavascriptInterface
        public String scanLan() {
            JSONObject out = new JSONObject();
            try {
                List<DiscoveredServer> list = discoverLanServers(MainActivity.this, 1600);
                JSONArray arr = new JSONArray();
                for (DiscoveredServer srv : list) {
                    JSONObject item = new JSONObject();
                    item.put("ip", srv.ip);
                    item.put("lan_ip", srv.ip);
                    item.put("tcp_port", srv.tcpPort);
                    item.put("port", srv.tcpPort);
                    item.put("udp_port", srv.udpPort);
                    item.put("wifi_ssid", srv.wifiSsid);
                    item.put("pairing_pin", srv.pairingPin);
                    item.put("pin", srv.pairingPin);
                    arr.put(item);
                }
                out.put("ok", !list.isEmpty());
                out.put("servers", arr);
                if (!list.isEmpty()) {
                    DiscoveredServer first = list.get(0);
                    out.put("ip", first.ip);
                    out.put("tcp_port", first.tcpPort);
                    out.put("port", first.tcpPort);
                    out.put("wifi_ssid", first.wifiSsid);
                    out.put("pairing_pin", first.pairingPin);
                    out.put("pin", first.pairingPin);
                } else {
                    out.put("error", "Không tìm thấy Server FEFO qua UDP :9001 hoặc TCP :9000.");
                }
                return out.toString();
            } catch (Exception e) {
                try {
                    out.put("ok", false);
                    out.put("servers", new JSONArray());
                    out.put("error", e.getMessage());
                } catch (Exception ignored) {
                }
                return out.toString();
            }
        }
    }

    private static final class ParsedTcpEndpoint {
        final String host;
        final int port;

        ParsedTcpEndpoint(String host, int port) {
            this.host = host;
            this.port = port;
        }
    }

    static final class DiscoveredServer {
        final String ip;
        final int tcpPort;
        final int udpPort;
        final String wifiSsid;
        final String pairingPin;

        DiscoveredServer(String ip, int tcpPort, int udpPort, String wifiSsid, String pairingPin) {
            this.ip = ip;
            this.tcpPort = tcpPort;
            this.udpPort = udpPort;
            this.wifiSsid = wifiSsid;
            this.pairingPin = pairingPin;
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
        pushForwardingEnabled.set(false);
        closePersistentTcpSocket();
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
