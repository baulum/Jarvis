package systems.pje.jarvis_mobile.bridge

import android.app.NotificationManager
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import io.flutter.plugin.common.BinaryMessenger
import io.flutter.plugin.common.EventChannel
import io.flutter.plugin.common.MethodCall
import io.flutter.plugin.common.MethodChannel
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import org.json.JSONObject
import systems.pje.jarvis_mobile.JarvisApp
import systems.pje.jarvis_mobile.assist.Assist
import systems.pje.jarvis_mobile.assist.WakeWord
import systems.pje.jarvis_mobile.assist.WavPreview
import systems.pje.jarvis_mobile.call.CallManager
import systems.pje.jarvis_mobile.location.LocationShare
import systems.pje.jarvis_mobile.net.Gateway
import systems.pje.jarvis_mobile.net.randomNonce
import systems.pje.jarvis_mobile.phone.PhoneControlService
import systems.pje.jarvis_mobile.net.sha256Hex
import systems.pje.jarvis_mobile.push.PushRegistration
import systems.pje.jarvis_mobile.secure.DeviceKey
import systems.pje.jarvis_mobile.update.AppUpdater
import systems.pje.jarvis_mobile.update.UpdateJob

/** Native → Flutter events (JSON strings). Buffered while no Flutter listener is attached. */
object NativeEvents {
    private val main = Handler(Looper.getMainLooper())
    private var sink: EventChannel.EventSink? = null
    private val pending = ArrayDeque<String>()

    fun emit(type: String, data: String) {
        val payload = "{\"type\":\"$type\",\"data\":$data}"
        main.post {
            val s = sink
            if (s != null) s.success(payload)
            else if (type != "call_level") { pending.addLast(payload); while (pending.size > 50) pending.removeFirst() }
        }
    }

    fun attach(s: EventChannel.EventSink?) {
        sink = s
        while (s != null && pending.isNotEmpty()) s.success(pending.removeFirst())
    }
}

class NativeBridge(private val context: Context, messenger: BinaryMessenger) : MethodChannel.MethodCallHandler {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    private val gw = Gateway.get(context)

    init {
        MethodChannel(messenger, "jarvis/native").setMethodCallHandler(this)
        EventChannel(messenger, "jarvis/events").setStreamHandler(object : EventChannel.StreamHandler {
            override fun onListen(arguments: Any?, events: EventChannel.EventSink?) = NativeEvents.attach(events)
            override fun onCancel(arguments: Any?) = NativeEvents.attach(null)
        })
        gw.onRevoked = { NativeEvents.emit("revoked", "{}") }
        scope.launch { CallManager.state.collect { NativeEvents.emit("call_state", it.toJson()) } }
    }

    override fun onMethodCall(call: MethodCall, result: MethodChannel.Result) {
        fun async(block: suspend () -> Any?) = scope.launch {
            try { result.success(block()) } catch (e: Exception) { result.error("jarvis", e.message ?: e.toString(), null) }
        }
        when (call.method) {
            "status" -> result.success(status())
            "pair" -> async {
                val res = gw.pair(call.argument<String>("payload")!!, call.argument<String>("name")!!, PushRegistration.appVersion(context))
                Setup.setDone(context, false) // a new pairing walks through the setup again
                res.toString()
            }
            "accessToken" -> async { gw.accessToken() }
            "baseUrl" -> async { gw.resolveBase(force = call.argument<Boolean>("force") == true) }
            "logout" -> async { gw.logout(); true }
            "forget" -> { gw.forget(); result.success(true) }
            "configurePush" -> async { (context.applicationContext as JarvisApp).configureFirebase(call.argument<String>("options")) }
            "sign" -> {
                val purpose = call.argument<String>("purpose")!!
                val body = call.argument<String>("body") ?: ""
                val ts = System.currentTimeMillis() / 1000
                val nonce = randomNonce()
                val sig = DeviceKey.sign("$purpose|${gw.deviceId}|$ts|$nonce|${sha256Hex(body.toByteArray())}".toByteArray())
                result.success(mapOf("ts" to ts.toString(), "nonce" to nonce, "signature" to sig))
            }
            "callState" -> result.success(CallManager.state.value.toJson())
            "startCall" -> { CallManager.startOutgoing(context); result.success(true) }
            "answer" -> { CallManager.answer(context); result.success(true) }
            "decline" -> { CallManager.decline(context); result.success(true) }
            "hangup" -> { CallManager.hangup(context); result.success(true) }
            "setMuted" -> { CallManager.setMuted(context, call.argument<Boolean>("muted") == true); result.success(true) }
            "setEndpoint" -> { CallManager.setEndpoint(context, call.argument<String>("id")!!); result.success(true) }
            "openSettings" -> result.success(openSettings(call.argument<String>("kind") ?: "app"))
            // setup flow after pairing: real state of every permission/setting it offers (see Setup)
            "setupStatus" -> result.success(Setup.status(context).toString())
            "setSetupDone" -> { Setup.setDone(context, call.argument<Boolean>("done") != false); result.success(true) }
            "locationStatus" -> result.success(LocationShare.status(context).toString())
            "setLocationSharing" -> async {
                val sent = LocationShare.setEnabled(context, call.argument<Boolean>("enabled") == true)
                LocationShare.status(context).put("sent", sent).toString()
            }
            "reportLocation" -> async { LocationShare.report(context) }
            "phoneControlStatus" -> result.success(PhoneControlService.isEnabled(context))
            "wakeStatus" ->result.success(WakeWord.status(context))
            "wakeConfigure" -> try {
                WakeWord.configure(context, call.argument<Boolean>("enabled"), call.argument<Boolean>("screenOnly"), call.argument<Boolean>("bargeIn"))
                result.success(WakeWord.status(context))
            } catch (e: Exception) {
                android.util.Log.w("JarvisWake", "configure failed: ${e.javaClass.simpleName}")
                result.error("jarvis", "„Hey Jarvis“ konnte nicht gespeichert werden: ${e.javaClass.simpleName}", null)
            }
            "openAssist" -> { Assist.launch(context, "app"); result.success(true) }
            "openUrl" -> result.success(openUrl(call.argument<String>("url").orEmpty()))
            // Kundensuche export: a downloaded file in cache/exports → share sheet ("share") or "Öffnen mit" ("open")
            "handFile" -> result.success(
                FileShare.hand(context, call.argument<String>("path").orEmpty(), call.argument<String>("mime").orEmpty(), call.argument<String>("mode") ?: "share")
            )
            // app updates from the core (update/AppUpdater); status JSON, also pushed as event "app_update"
            "updateStatus" -> result.success(AppUpdater.status(context).toString())
            "updateCheck" -> async {
                UpdateJob.schedule(context)
                AppUpdater.check(context, manual = call.argument<Boolean>("manual") == true).toString()
            }
            "updateInstall" -> { AppUpdater.installNow(context); result.success(true) }
            // Hörprobe of a personality (Einstellungen → Persönlichkeit): a WAV from the core
            "playWav" -> async { WavPreview.play(call.argument<ByteArray>("wav") ?: ByteArray(0)) }
            "stopWav" -> { WavPreview.stop(); result.success(true) }
            else -> result.notImplemented()
        }
    }

    private fun status(): String {
        val nm = context.getSystemService(NotificationManager::class.java)
        return JSONObject()
            .put("paired", gw.paired)
            .put("device_id", gw.deviceId)
            .put("base_url", gw.baseUrl)
            .put("pin", gw.pin)
            .put("urls", org.json.JSONArray(gw.urls()))
            .put("notifications_enabled", nm.areNotificationsEnabled())
            .put("full_screen_allowed", if (Build.VERSION.SDK_INT >= 34) nm.canUseFullScreenIntent() else true)
            .put("push_ready", (context.applicationContext as JarvisApp).firebaseReady)
            .put("push_token_uploaded", gw.store.get("fcm_token_uploaded") != null)
            .put("model", "${Build.MANUFACTURER} ${Build.MODEL}")
            .put("sdk", Build.VERSION.SDK_INT)
            .put("setup_done", Setup.done(context))
            .toString()
    }

    /** Links in chat answers: only web and mail links, opened by the system's default app. */
    private fun openUrl(url: String): Boolean {
        val uri = Uri.parse(url.trim())
        if (uri.scheme?.lowercase() !in listOf("http", "https", "mailto")) return false
        return try {
            context.startActivity(Intent(Intent.ACTION_VIEW, uri).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            true
        } catch (e: ActivityNotFoundException) {
            false
        }
    }

    /**
     * Opens the system page for [kind]. Tries the most direct page first and falls back to broader ones (some
     * manufacturers remove pages); false only when none of them could be opened. The page reports nothing back –
     * the Flutter side reads the real state again when the app returns to the foreground.
     */
    private fun openSettings(kind: String): Boolean {
        val pkg = Uri.parse("package:${context.packageName}")
        val details = Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, pkg)
        val candidates = when (kind) {
            "notifications" -> listOf(Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, context.packageName))
            "fullscreen" -> if (Build.VERSION.SDK_INT >= 34) listOf(Intent(Settings.ACTION_MANAGE_APP_USE_FULL_SCREEN_INTENT, pkg)) else emptyList()
            // the list of all apps ("Nicht optimiert" / "Alle Apps")
            "battery" -> listOf(Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS))
            // Android's own dialog "Akku-Optimierung ignorieren?" for this app (needs REQUEST_IGNORE_BATTERY_OPTIMIZATIONS
            // in the manifest); already exempt → the list, so the tap still visibly does something
            "battery_request" -> if (WakeWord.batteryUnrestricted(context)) listOf(Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS))
                else listOf(Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, pkg), Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS))
            "overlay" -> listOf(Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, pkg), Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION))
            // "Handy-Steuerung durch Jarvis" is an accessibility service: straight to the system's list
            "accessibility" -> listOf(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS))
            // "Digital assistant app" page on Pixel/Samsung; elsewhere the list of default apps
            "assistant" -> listOf(Intent(Settings.ACTION_VOICE_INPUT_SETTINGS), Intent(Settings.ACTION_MANAGE_DEFAULT_APPS_SETTINGS))
            // "Install unknown apps" for J.A.R.V.I.S. – needed once for self-updates
            "install" -> listOf(Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, pkg))
            else -> emptyList()
        } + details
        for (intent in candidates) {
            try {
                context.startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
                return true
            } catch (e: ActivityNotFoundException) {
                continue
            } catch (e: SecurityException) {
                android.util.Log.w("JarvisSettings", "$kind: ${intent.action} refused")
                continue
            }
        }
        return false
    }
}
