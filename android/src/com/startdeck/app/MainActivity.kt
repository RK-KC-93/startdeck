package com.startdeck.app

import android.annotation.SuppressLint
import android.app.Activity
import android.content.Context
import android.content.Intent
import android.content.SharedPreferences
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.view.View
import android.view.WindowInsets
import android.view.WindowInsetsController
import android.view.WindowManager
import android.webkit.JavascriptInterface
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Toast
import org.json.JSONObject
import java.io.File
import java.io.FileOutputStream
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.HttpURLConnection
import java.net.Inet4Address
import java.net.InetAddress
import java.net.NetworkInterface
import java.net.URL
import java.util.concurrent.atomic.AtomicBoolean

class MainActivity : Activity() {

    private lateinit var webView: WebView
    private lateinit var prefs: SharedPreferences
    private val mainHandler = Handler(Looper.getMainLooper())
    private val probing = AtomicBoolean(false)
    @Volatile private var showingOffline = false
    @Volatile private var destroyed = false
    @Volatile private var promptedUpdateCode = 0
    @Volatile private var updatingApk = false

    private val retryRunnable = Runnable { discoverAndConnect() }

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        prefs = getSharedPreferences("startdeck_prefs", Context.MODE_PRIVATE)

        webView = WebView(this)
        webView.setBackgroundColor(0xFF000000.toInt())
        val ws = webView.settings
        ws.javaScriptEnabled = true
        ws.domStorageEnabled = true
        ws.mediaPlaybackRequiresUserGesture = false
        ws.mixedContentMode = WebSettings.MIXED_CONTENT_ALWAYS_ALLOW

        webView.addJavascriptInterface(StartDeckBridge(), "StartDeckNative")
        webView.webViewClient = object : WebViewClient() {
            override fun onReceivedError(
                view: WebView?,
                request: WebResourceRequest?,
                error: WebResourceError?
            ) {
                if (request == null || request.isForMainFrame) {
                    showOfflineClock()
                }
            }

            @Suppress("DEPRECATION")
            override fun onReceivedError(
                view: WebView?,
                errorCode: Int,
                description: String?,
                failingUrl: String?
            ) {
                showOfflineClock()
            }
        }

        setContentView(webView)
        applyFullscreen()
        discoverAndConnect()
    }

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (hasFocus) applyFullscreen()
    }

    override fun onDestroy() {
        destroyed = true
        mainHandler.removeCallbacks(retryRunnable)
        super.onDestroy()
    }

    @Suppress("DEPRECATION")
    private fun applyFullscreen() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            window.insetsController?.let { ctrl ->
                ctrl.hide(WindowInsets.Type.statusBars() or WindowInsets.Type.navigationBars())
                ctrl.systemBarsBehavior = WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
            }
        } else {
            window.decorView.systemUiVisibility = (
                View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                    or View.SYSTEM_UI_FLAG_FULLSCREEN
                    or View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                    or View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                    or View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
                    or View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                )
        }
    }

    private fun setKeepScreenOnInternal(enabled: Boolean) {
        mainHandler.post {
            if (enabled) {
                window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
            } else {
                window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
            }
        }
    }

    private fun setScreenBrightnessInternal(level: Float) {
        mainHandler.post {
            val lp = window.attributes
            lp.screenBrightness = if (level < 0f) {
                WindowManager.LayoutParams.BRIGHTNESS_OVERRIDE_NONE
            } else {
                level.coerceIn(0.01f, 1.0f)
            }
            window.attributes = lp
        }
    }

    private fun discoverAndConnect() {
        if (destroyed || !probing.compareAndSet(false, true)) return
        Thread {
            try {
                val savedIp = prefs.getString("pc_ip", "") ?: ""
                val savedPort = prefs.getInt("pc_port", 8080)

                if (savedIp.isNotEmpty() && isPcReachable(savedIp, savedPort)) {
                    openLivePc(savedIp, savedPort)
                    return@Thread
                }

                val found = discoverViaUdp()
                if (found != null) {
                    val ip = found.optString("ip", "")
                    val port = found.optInt("port", 8080)
                    val mac = found.optString("mac", "")
                    val host = found.optString("host", "")
                    if (ip.isNotEmpty() && isPcReachable(ip, port)) {
                        savePcInfoInternal(ip, port, mac, host)
                        openLivePc(ip, port)
                        return@Thread
                    }
                }

                showOfflineClock()
            } finally {
                probing.set(false)
            }
        }.start()
    }

    private fun isPcReachable(ip: String, port: Int): Boolean {
        return try {
            val conn = URL("http://$ip:$port/status").openConnection() as HttpURLConnection
            conn.connectTimeout = 1500
            conn.readTimeout = 1500
            conn.requestMethod = "GET"
            val code = conn.responseCode
            conn.disconnect()
            code == 200
        } catch (_: Exception) {
            false
        }
    }

    private fun discoverViaUdp(): JSONObject? {
        var socket: DatagramSocket? = null
        return try {
            socket = DatagramSocket()
            socket.broadcast = true
            socket.soTimeout = 700
            val probe = "STARTDECK_DISCOVER".toByteArray(Charsets.UTF_8)
            for (addr in getBroadcastAddresses()) {
                try {
                    socket.send(DatagramPacket(probe, probe.size, addr, 8081))
                } catch (_: Exception) {
                }
            }
            val buf = ByteArray(1024)
            val deadline = System.currentTimeMillis() + 2200L
            while (System.currentTimeMillis() < deadline) {
                try {
                    val pkt = DatagramPacket(buf, buf.size)
                    socket.receive(pkt)
                    val text = String(pkt.data, 0, pkt.length, Charsets.UTF_8).trim()
                    if (text.startsWith("{")) {
                        val obj = JSONObject(text)
                        if (obj.optString("app") == "StartDeck" && obj.optString("ip").isNotEmpty()) {
                            return obj
                        }
                    }
                } catch (_: Exception) {
                }
            }
            null
        } catch (_: Exception) {
            null
        } finally {
            try {
                socket?.close()
            } catch (_: Exception) {
            }
        }
    }

    private fun getBroadcastAddresses(): List<InetAddress> {
        val list = ArrayList<InetAddress>()
        try {
            list.add(InetAddress.getByName("255.255.255.255"))
        } catch (_: Exception) {
        }
        try {
            val ifaces = NetworkInterface.getNetworkInterfaces()
            while (ifaces.hasMoreElements()) {
                val iface = ifaces.nextElement()
                if (!iface.isUp || iface.isLoopback) continue
                for (ia in iface.interfaceAddresses) {
                    val bc = ia.broadcast
                    if (bc != null && ia.address is Inet4Address && !list.contains(bc)) {
                        list.add(bc)
                    }
                }
            }
        } catch (_: Exception) {
        }
        return list
    }

    private fun openLivePc(ip: String, port: Int) {
        showingOffline = false
        setKeepScreenOnInternal(true)
        setScreenBrightnessInternal(-1f)
        mainHandler.removeCallbacks(retryRunnable)
        mainHandler.post {
            if (!destroyed) {
                webView.loadUrl("http://$ip:$port/")
            }
        }
    }

    private fun showOfflineClock() {
        setKeepScreenOnInternal(false)
        mainHandler.removeCallbacks(retryRunnable)
        mainHandler.postDelayed(retryRunnable, 3000)
        if (showingOffline) return
        showingOffline = true
        val host = prefs.getString("pc_host", "") ?: ""
        val ip = prefs.getString("pc_ip", "") ?: ""
        val port = prefs.getInt("pc_port", 8080)
        val mac = prefs.getString("pc_mac", "") ?: ""
        val html = buildOfflineHtml(host, ip, port, mac)
        mainHandler.post {
            if (!destroyed) {
                webView.loadDataWithBaseURL(null, html, "text/html", "UTF-8", null)
            }
        }
    }

    private fun savePcInfoInternal(ip: String, port: Int, mac: String, host: String) {
        prefs.edit()
            .putString("pc_ip", ip.trim())
            .putInt("pc_port", if (port in 1..65535) port else 8080)
            .putString("pc_mac", mac.trim())
            .putString("pc_host", host.trim())
            .apply()
    }

    private fun sendWolPacket(macInput: String): Boolean {
        val raw = macInput.ifBlank { prefs.getString("pc_mac", "") ?: "" }
        val hex = raw.replace(":", "").replace("-", "").replace(".", "").trim()
        if (hex.length != 12) return false
        val macBytes = ByteArray(6)
        try {
            for (i in 0 until 6) {
                macBytes[i] = hex.substring(i * 2, i * 2 + 2).toInt(16).toByte()
            }
        } catch (_: Exception) {
            return false
        }
        val packet = ByteArray(6 + 16 * 6)
        for (i in 0 until 6) packet[i] = 0xFF.toByte()
        for (i in 0 until 16) {
            System.arraycopy(macBytes, 0, packet, 6 + i * 6, 6)
        }
        var sent = false
        var socket: DatagramSocket? = null
        try {
            socket = DatagramSocket()
            socket.broadcast = true
            val addrs = getBroadcastAddresses()
            for (burst in 0 until 3) {
                for (addr in addrs) {
                    for (p in intArrayOf(9, 7)) {
                        try {
                            socket.send(DatagramPacket(packet, packet.size, addr, p))
                            sent = true
                        } catch (_: Exception) {
                        }
                    }
                }
            }
        } catch (_: Exception) {
        } finally {
            try {
                socket?.close()
            } catch (_: Exception) {
            }
        }
        return sent
    }

    private fun escHtml(s: String): String {
        return s.replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace("\"", "&quot;")
    }

    private fun buildOfflineHtml(host: String, ip: String, port: Int, mac: String): String {
        val pcName = escHtml(if (host.isNotBlank()) host else if (ip.isNotBlank()) "$ip:$port" else "PC")
        val ipLabel = escHtml(if (ip.isNotBlank()) "$ip:$port" else "Not configured")
        val hasMac = mac.isNotBlank()
        val wakeBtnStyle = if (hasMac) "" else "display:none;"
        val verName = escHtml(getInstalledVersionName())
        val verCode = getInstalledVersionCode()
        val verText = if (verName.isNotEmpty()) "App v$verName ($verCode)" else "App ($verCode)"
        return """
<!DOCTYPE html>
<html>
<head>
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no">
<style>
*{box-sizing:border-box;margin:0;padding:0;-webkit-tap-highlight-color:transparent;}
html,body{width:100%;height:100%;background:#000000;color:#e2e8f0;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;overflow:hidden;}
.wrap{display:flex;flex-direction:column;justify-content:space-between;align-items:center;height:100%;padding:10px;text-align:center;}
.top-bar{width:100%;margin-bottom:10px;}
.ver-line{margin-top:6px;font-size:11px;color:#64748b;}
.wake-btn{width:100%;height:58px;background:rgba(16,185,129,.22);color:#d1fae5;border:1px solid rgba(52,211,153,.55);border-radius:14px;font-size:16px;font-weight:700;}
.wake-btn:active{transform:scale(.99);}
.center{display:flex;flex-direction:column;align-items:center;justify-content:center;flex:1;width:100%;position:relative;transition:transform 0.8s ease;}
.time{font-size:76px;font-weight:800;letter-spacing:-2px;line-height:1;color:#e2e8f0;}
.date{font-size:18px;color:#94a3b8;margin-top:10px;}
.status{margin-top:14px;font-size:13px;color:#94a3b8;background:#080a10;border:1px solid #1a2030;padding:6px 14px;border-radius:999px;}
.bottom{display:flex;flex-direction:column;align-items:center;width:100%;margin-top:10px;}
.set-link{background:none;border:none;color:#64748b;font-size:13px;padding:6px 12px;text-decoration:underline;}
.toast{position:fixed;bottom:84px;left:50%;transform:translateX(-50%);background:#0f172a;color:#f8fafc;border:1px solid #38bdf8;padding:8px 16px;border-radius:999px;font-size:13px;display:none;}
.blackout{position:fixed;top:0;left:0;right:0;bottom:0;background:#000000;z-index:9999;display:none;}
</style>
</head>
<body>
<div class="wrap">
  <div class="top-bar">
    <button class="wake-btn" id="wakeBtn" style="$wakeBtnStyle" onclick="doWake()">Power On PC</button>
    <div class="ver-line">$verText</div>
  </div>
  <div class="center" id="centerBox">
    <div class="time" id="t">--:--</div>
    <div class="date" id="d">---</div>
    <div class="status">$pcName &bull; Offline ($ipLabel) &bull; Waiting to reconnect&hellip;</div>
  </div>
  <div class="bottom">
    <button class="set-link" onclick="setIp()">Set PC IP manually</button>
  </div>
</div>
<div class="blackout" id="blackout" onclick="wakeScreen()"></div>
<div class="toast" id="toast"></div>
<script>
var offlineAt=Date.now(),isBlackout=false,shiftStep=0;
var shiftPts=[[0,0],[10,0],[10,10],[0,10],[-10,10],[-10,0],[-10,-10],[0,-10],[10,-10]];
function tick(){
  var n=new Date();
  var h=n.getHours(),m=n.getMinutes();
  document.getElementById('t').textContent=(h<10?'0':'')+h+':'+(m<10?'0':'')+m;
  var days=['Sunday','Monday','Tuesday','Wednesday','Thursday','Friday','Saturday'];
  var mos=['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
  document.getElementById('d').textContent=days[n.getDay()]+', '+mos[n.getMonth()]+' '+n.getDate();
  if(!isBlackout && Date.now()-offlineAt>=600000){
    isBlackout=true;
    document.getElementById('blackout').style.display='block';
    if(window.StartDeckNative && StartDeckNative.setScreenBrightness){StartDeckNative.setScreenBrightness(0.01);}
  }
}
function wakeScreen(){
  isBlackout=false;
  offlineAt=Date.now();
  document.getElementById('blackout').style.display='none';
  if(window.StartDeckNative && StartDeckNative.setScreenBrightness){StartDeckNative.setScreenBrightness(-1);}
}
function shiftCenter(){
  shiftStep=(shiftStep+1)%shiftPts.length;
  var pt=shiftPts[shiftStep];
  var c=document.getElementById('centerBox');
  if(c){c.style.transform='translate('+pt[0]+'px,'+pt[1]+'px)';}
}
function showToast(msg){
  var el=document.getElementById('toast');
  el.textContent=msg;el.style.display='block';
  setTimeout(function(){el.style.display='none';},2500);
}
function doWake(){
  offlineAt=Date.now();
  if(window.StartDeckNative && StartDeckNative.wakePc('')){
    showToast('Wake-on-LAN magic packet sent!');
  } else {
    showToast('MAC address not saved yet. Connect once while PC is on.');
  }
}
function setIp(){
  offlineAt=Date.now();
  var v=prompt('Enter PC IP or IP:Port', '$ipLabel');
  if(v && window.StartDeckNative){StartDeckNative.setManualPc(v);}
}
tick();setInterval(tick,1000);setInterval(shiftCenter,60000);
</script>
</body>
</html>
""".trimIndent()
    }

    private fun getInstalledVersionName(): String {
        return try {
            packageManager.getPackageInfo(packageName, 0).versionName ?: ""
        } catch (_: Exception) {
            ""
        }
    }

    @Suppress("DEPRECATION")
    private fun getInstalledVersionCode(): Int {
        return try {
            val pi = packageManager.getPackageInfo(packageName, 0)
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
                pi.longVersionCode.toInt()
            } else {
                pi.versionCode
            }
        } catch (_: Exception) {
            0
        }
    }

    private fun downloadAndInstallApk(apkUrl: String) {
        if (updatingApk || apkUrl.isBlank()) return
        updatingApk = true
        Thread {
            try {
                val outFile = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.N) {
                    File(cacheDir, "StartDeck-update.apk")
                } else {
                    File(externalCacheDir ?: cacheDir, "StartDeck-update.apk")
                }
                val conn = URL(apkUrl).openConnection() as HttpURLConnection
                conn.connectTimeout = 5000
                conn.readTimeout = 15000
                conn.requestMethod = "GET"
                if (conn.responseCode != 200) {
                    conn.disconnect()
                    return@Thread
                }
                conn.inputStream.use { inp ->
                    FileOutputStream(outFile).use { out ->
                        inp.copyTo(out)
                    }
                }
                conn.disconnect()
                mainHandler.post {
                    if (destroyed) return@post
                    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && !packageManager.canRequestPackageInstalls()) {
                        promptedUpdateCode = 0
                        Toast.makeText(
                            this,
                            "Allow StartDeck to install updates, then tap Update again",
                            Toast.LENGTH_LONG
                        ).show()
                        val permIntent = Intent(
                            Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                            Uri.parse("package:$packageName")
                        )
                        permIntent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                        startActivity(permIntent)
                    } else {
                        val installIntent = Intent(Intent.ACTION_VIEW).apply {
                            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.N) {
                                val uri = Uri.parse("content://com.startdeck.app.apkprovider/update.apk")
                                setDataAndType(uri, "application/vnd.android.package-archive")
                                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_GRANT_READ_URI_PERMISSION)
                            } else {
                                outFile.setReadable(true, false)
                                setDataAndType(Uri.fromFile(outFile), "application/vnd.android.package-archive")
                                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                            }
                        }
                        startActivity(installIntent)
                    }
                }
            } catch (_: Exception) {
                promptedUpdateCode = 0
            } finally {
                updatingApk = false
            }
        }.start()
    }

    private fun getDeviceDisplayName(): String {
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.N_MR1) {
                val dn = Settings.Global.getString(contentResolver, Settings.Global.DEVICE_NAME)
                if (!dn.isNullOrBlank()) return dn.trim().take(40)
            }
        } catch (_: Exception) {
        }
        val mfg = (Build.MANUFACTURER ?: "").trim()
        val mdl = (Build.MODEL ?: "").trim()
        val raw = when {
            mdl.isEmpty() -> "Android App"
            mfg.isEmpty() || mdl.lowercase().startsWith(mfg.lowercase()) -> mdl
            else -> "$mfg $mdl"
        }
        return raw.replaceFirstChar { if (it.isLowerCase()) it.titlecase() else it.toString() }.take(40)
    }

    inner class StartDeckBridge {
        @JavascriptInterface
        fun isApp(): Boolean = true

        @JavascriptInterface
        fun getDeviceName(): String = getDeviceDisplayName()

        @JavascriptInterface
        fun getVersionCode(): Int = getInstalledVersionCode()

        @JavascriptInterface
        fun getVersionName(): String = getInstalledVersionName()

        @JavascriptInterface
        fun checkAppUpdate(serverCode: Int, apkUrl: String) {
            if (serverCode > getInstalledVersionCode() && serverCode != promptedUpdateCode && !updatingApk) {
                promptedUpdateCode = serverCode
                downloadAndInstallApk(apkUrl)
            }
        }

        @JavascriptInterface
        fun triggerAppUpdate(apkUrl: String) {
            downloadAndInstallApk(apkUrl)
        }

        @JavascriptInterface
        fun savePcInfo(ip: String, port: Int, mac: String, host: String) {
            savePcInfoInternal(ip, port, mac, host)
        }

        @JavascriptInterface
        fun setKeepScreenOn(enabled: Boolean) {
            setKeepScreenOnInternal(enabled)
        }

        @JavascriptInterface
        fun setScreenBrightness(level: Float) {
            setScreenBrightnessInternal(level)
        }

        @JavascriptInterface
        fun wakePc(macArg: String?): Boolean {
            return sendWolPacket(macArg ?: "")
        }

        @JavascriptInterface
        fun setManualPc(hostPort: String) {
            val parts = hostPort.trim().split(":")
            val ip = parts[0].trim()
            val port = if (parts.size > 1) parts[1].trim().toIntOrNull() ?: 8080 else 8080
            if (ip.isNotEmpty()) {
                savePcInfoInternal(ip, port, prefs.getString("pc_mac", "") ?: "", prefs.getString("pc_host", "") ?: "")
                showingOffline = false
                discoverAndConnect()
            }
        }
    }
}
