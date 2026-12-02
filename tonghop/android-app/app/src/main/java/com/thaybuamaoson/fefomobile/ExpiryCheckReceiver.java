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
import android.text.TextUtils;

import androidx.core.app.NotificationCompat;
import androidx.core.app.NotificationManagerCompat;
import androidx.core.content.ContextCompat;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.BufferedInputStream;
import java.io.DataInputStream;
import java.io.IOException;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.concurrent.Executors;

public class ExpiryCheckReceiver extends BroadcastReceiver {

    public static final String CHANNEL_ID = "fefo_expiry_alerts";
    public static final int NOTIFICATION_ID = 9000;

    static final byte[] FEFO_MAGIC = new byte[]{'F', 'E', 'F', 'O'};
    static final int PROTOCOL_VERSION = 1;
    static final int HEADER_SIZE = 14;
    static final int MAX_BODY_BYTES = 4 * 1024 * 1024;

    static final int TYPE_REQ = 1;
    static final int TYPE_RES = 2;
    static final int TYPE_PUSH = 3;
    static final int TYPE_PING = 4;
    static final int TYPE_PONG = 5;

    static final class FefoFrame {
        final int type;
        final int seq;
        final JSONObject payload;

        FefoFrame(int type, int seq, JSONObject payload) {
            this.type = type;
            this.seq = seq;
            this.payload = payload;
        }
    }

    static byte[] encodeFefoFrame(int pktType, int seq, JSONObject payload) throws IOException {
        byte[] bodyBytes = payload == null
                ? new byte[0]
                : payload.toString().getBytes(StandardCharsets.UTF_8);
        if (bodyBytes.length > MAX_BODY_BYTES) {
            throw new IOException("FEFO frame body exceeds MAX_BODY_BYTES (" + bodyBytes.length + ")");
        }
        ByteBuffer buf = ByteBuffer.allocate(HEADER_SIZE + bodyBytes.length).order(ByteOrder.BIG_ENDIAN);
        buf.put(FEFO_MAGIC);
        buf.put((byte) PROTOCOL_VERSION);
        buf.put((byte) (pktType & 0xFF));
        buf.putInt(seq);
        buf.putInt(bodyBytes.length);
        if (bodyBytes.length > 0) {
            buf.put(bodyBytes);
        }
        return buf.array();
    }

    static FefoFrame readFefoFrame(DataInputStream in) throws IOException {
        byte[] header = new byte[HEADER_SIZE];
        in.readFully(header);
        ByteBuffer hb = ByteBuffer.wrap(header).order(ByteOrder.BIG_ENDIAN);
        byte[] magic = new byte[4];
        hb.get(magic);
        if (!Arrays.equals(magic, FEFO_MAGIC)) {
            throw new IOException("Invalid FEFO magic header");
        }
        int version = hb.get() & 0xFF;
        if (version != PROTOCOL_VERSION) {
            throw new IOException("Unsupported FEFO protocol version: " + version);
        }
        int pktType = hb.get() & 0xFF;
        int seq = hb.getInt();
        long length = hb.getInt() & 0xFFFFFFFFL;
        if (length > MAX_BODY_BYTES) {
            throw new IOException("FEFO frame length exceeds MAX_BODY_BYTES: " + length);
        }
        JSONObject payload;
        if (length == 0) {
            payload = new JSONObject();
        } else {
            byte[] body = new byte[(int) length];
            in.readFully(body);
            String jsonText = new String(body, StandardCharsets.UTF_8);
            try {
                payload = new JSONObject(jsonText);
            } catch (JSONException e) {
                throw new IOException("Invalid UTF-8 JSON frame body: " + e.getMessage(), e);
            }
        }
        return new FefoFrame(pktType, seq, payload);
    }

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
        String host = MainActivity.sanitizeLanHost(prefs.getString(MainActivity.KEY_HOST, ""));
        int port = MainActivity.sanitizeTcpPort(prefs.getInt(MainActivity.KEY_PORT, MainActivity.DEFAULT_TCP_PORT));

        if (TextUtils.isEmpty(host)) {
            MainActivity.DiscoveredServer discovered = MainActivity.discoverFirstLanServer(context, 1200);
            if (discovered != null) {
                host = discovered.ip;
                port = discovered.tcpPort;
            }
        }
        if (TextUtils.isEmpty(host)) {
            return "Chưa có IP Máy chủ TCP LAN (cổng " + MainActivity.DEFAULT_TCP_PORT + ").";
        }

        try (Socket socket = new Socket()) {
            socket.connect(new InetSocketAddress(host, port), 5000);
            socket.setSoTimeout(8000);
            socket.setTcpNoDelay(true);

            JSONObject reqEnvelope = new JSONObject();
            reqEnvelope.put("action", "GET_ALERTS");
            reqEnvelope.put("payload", new JSONObject());

            int seq = 1;
            OutputStream out = socket.getOutputStream();
            out.write(encodeFefoFrame(TYPE_REQ, seq, reqEnvelope));
            out.flush();

            DataInputStream in = new DataInputStream(new BufferedInputStream(socket.getInputStream()));
            JSONObject json = null;
            while (true) {
                FefoFrame frame = readFefoFrame(in);
                if (frame.type == TYPE_PUSH) {
                    continue;
                }
                if (frame.type == TYPE_PING) {
                    JSONObject pongPayload = new JSONObject();
                    pongPayload.put("ts", System.currentTimeMillis() / 1000.0);
                    out.write(encodeFefoFrame(TYPE_PONG, frame.seq, pongPayload));
                    out.flush();
                    continue;
                }
                if (frame.type == TYPE_RES && frame.seq == seq) {
                    json = frame.payload;
                    break;
                }
                return "Nhận frame FEFO không hợp lệ từ Server (type=" + frame.type + ").";
            }

            boolean ok = json.optBoolean("ok", true);
            int statusCode = json.optInt("status_code", ok ? 200 : 500);
            if (!ok || statusCode >= 400) {
                String err = json.optString("error", "TCP " + statusCode);
                return "Không kiểm tra được cảnh báo (" + err + ")";
            }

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
            return "Chưa lấy được cảnh báo TCP: " + e.getMessage();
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
