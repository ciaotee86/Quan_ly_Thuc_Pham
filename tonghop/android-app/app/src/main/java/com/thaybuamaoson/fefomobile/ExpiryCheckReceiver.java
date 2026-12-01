package com.thaybuamaoson.fefomobile;

import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.os.Build;

import androidx.core.app.NotificationCompat;
import androidx.core.app.NotificationManagerCompat;
import androidx.core.content.ContextCompat;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.Executors;

public class ExpiryCheckReceiver extends BroadcastReceiver {

    public static final String CHANNEL_ID = "fefo_expiry_alerts";
    public static final int NOTIFICATION_ID = 8080;

    @Override
    public void onReceive(Context context, Intent intent) {
        PendingResult pendingResult = goAsync();
        Executors.newSingleThreadExecutor().execute(() -> {
            try {
                checkAndNotify(context, false);
            } finally {
                pendingResult.finish();
            }
        });
    }

    public static void ensureNotificationChannel(Context context) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            NotificationChannel channel = new NotificationChannel(
                    CHANNEL_ID,
                    "Nhắc hạn sử dụng thực phẩm FEFO",
                    NotificationManager.IMPORTANCE_HIGH
            );
            channel.setDescription("Thông báo khi trong tủ lạnh có thực phẩm sắp hết hạn hoặc hết tồn kho");
            NotificationManager manager = context.getSystemService(NotificationManager.class);
            if (manager != null) {
                manager.createNotificationChannel(channel);
            }
        }
    }

    public static String checkAndNotify(Context context, boolean forceNotifyIfEmpty) {
        ensureNotificationChannel(context);

        SharedPreferences prefs = context.getSharedPreferences(MainActivity.PREFS_NAME, Context.MODE_PRIVATE);
        String host = prefs.getString(MainActivity.KEY_HOST, MainActivity.DEFAULT_CLOUD_HOST);
        int port = prefs.getInt(MainActivity.KEY_PORT, MainActivity.DEFAULT_CLOUD_PORT);
        String scheme = prefs.getString(MainActivity.KEY_SCHEME, MainActivity.DEFAULT_CLOUD_SCHEME);

        String baseUrl = MainActivity.buildBaseUrl(host, port, scheme);
        HttpURLConnection conn = null;
        try {
            URL url = new URL(baseUrl + "/api/alerts");
            conn = (HttpURLConnection) url.openConnection();
            conn.setRequestMethod("GET");
            conn.setConnectTimeout(10000);
            conn.setReadTimeout(10000);
            conn.setRequestProperty("Accept", "application/json");
            if (conn.getResponseCode() != 200) {
                return "Không kiểm tra được cảnh báo (HTTP " + conn.getResponseCode() + ")";
            }

            StringBuilder sb = new StringBuilder();
            try (BufferedReader reader = new BufferedReader(
                    new InputStreamReader(conn.getInputStream(), StandardCharsets.UTF_8))) {
                String line;
                while ((line = reader.readLine()) != null) {
                    sb.append(line);
                }
            }

            JSONObject json = new JSONObject(sb.toString());
            JSONArray expired = json.optJSONArray("expired_items");
            JSONArray expiring = json.optJSONArray("expiring_soon_items");
            JSONArray lowStock = json.optJSONArray("low_stock_items");

            int expCount = expired != null ? expired.length() : 0;
            int soonCount = expiring != null ? expiring.length() : 0;
            int lowCount = lowStock != null ? lowStock.length() : 0;
            int urgentTotal = expCount + soonCount;

            if (urgentTotal == 0 && lowCount == 0) {
                if (forceNotifyIfEmpty) {
                    postNotification(
                            context,
                            "Tủ lạnh gia đình đang an toàn",
                            "Chưa có thực phẩm nào sắp hết hạn hay sắp hết tồn kho."
                    );
                }
                return "Tủ lạnh an toàn, chưa có món cần dùng gấp.";
            }

            List<String> names = new ArrayList<>();
            collectFoodNames(expired, names, 3);
            collectFoodNames(expiring, names, 4);
            if (names.isEmpty()) {
                collectFoodNames(lowStock, names, 3);
            }

            String title;
            if (urgentTotal > 0) {
                title = "Cần dùng gấp " + urgentTotal + " thực phẩm FEFO!";
            } else {
                title = "Cần mua thêm " + lowCount + " thực phẩm sắp hết";
            }

            StringBuilder body = new StringBuilder();
            if (expCount > 0) body.append(expCount).append(" đã hết hạn");
            if (soonCount > 0) {
                if (body.length() > 0) body.append(" · ");
                body.append(soonCount).append(" sắp hết hạn");
            }
            if (lowCount > 0) {
                if (body.length() > 0) body.append(" · ");
                body.append(lowCount).append(" sắp hết tồn");
            }
            if (!names.isEmpty()) {
                body.append("\nƯu tiên: ").append(String.join(", ", names));
            }

            postNotification(context, title, body.toString());
            return title;
        } catch (Exception e) {
            return "Chưa lấy được cảnh báo: " + e.getMessage();
        } finally {
            if (conn != null) conn.disconnect();
        }
    }

    private static void collectFoodNames(JSONArray arr, List<String> out, int limit) {
        if (arr == null) return;
        for (int i = 0; i < arr.length() && out.size() < limit; i++) {
            JSONObject obj = arr.optJSONObject(i);
            if (obj != null) {
                String name = obj.optString("food_name", "").trim();
                if (!name.isEmpty() && !out.contains(name)) {
                    out.add(name);
                }
            }
        }
    }

    private static void postNotification(Context context, String title, String message) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            if (ContextCompat.checkSelfPermission(context, android.Manifest.permission.POST_NOTIFICATIONS)
                    != PackageManager.PERMISSION_GRANTED) {
                return;
            }
        }
        Intent openIntent = new Intent(context, MainActivity.class);
        openIntent.setFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        PendingIntent pi = PendingIntent.getActivity(
                context,
                0,
                openIntent,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE
        );

        NotificationCompat.Builder builder = new NotificationCompat.Builder(context, CHANNEL_ID)
                .setSmallIcon(R.drawable.ic_launcher_foreground)
                .setContentTitle(title)
                .setContentText(message)
                .setStyle(new NotificationCompat.BigTextStyle().bigText(message))
                .setPriority(NotificationCompat.PRIORITY_HIGH)
                .setAutoCancel(true)
                .setContentIntent(pi);

        try {
            NotificationManagerCompat.from(context).notify(NOTIFICATION_ID, builder.build());
        } catch (SecurityException ignored) {
        }
    }
}
