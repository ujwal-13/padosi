package com.padosi.padosi_app

import android.Manifest
import android.app.Activity
import android.content.Context
import android.content.pm.PackageManager
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import android.os.Handler
import android.os.Looper
import android.util.Log
import androidx.core.app.ActivityCompat
import androidx.core.content.ContextCompat
import io.flutter.plugin.common.BinaryMessenger
import io.flutter.plugin.common.EventChannel
import io.flutter.plugin.common.MethodCall
import io.flutter.plugin.common.MethodChannel
import org.json.JSONArray
import org.json.JSONObject
import org.vosk.Model
import org.vosk.Recognizer
import java.io.ByteArrayOutputStream
import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder
import kotlin.math.sqrt

/**
 * On-device "Paytm" / "Hey Paytm" wake word (Vosk, offline).
 *
 * MethodChannel "padosi/wakeword": start, stop, isRunning, requestPermission.
 * EventChannel "padosi/wakeword/events":
 *   {"type":"ready"}            mic open, listening
 *   {"type":"wake"}             keyword heard
 *   {"type":"level","v":0..1}   ~every 50 ms while capturing the question
 *   {"type":"utterance","wav":ByteArray}  16 kHz mono WAV from the wake word on (empty if nothing followed)
 *   {"type":"error","message":String}
 *   {"type":"stopped"}          stopped by stop()/app pause, nothing captured
 * After "utterance", "error" or "stopped" the listener has stopped and released the mic.
 * Audio never leaves the device and is never written to disk.
 */
class WakeWordPlugin(private val activity: Activity, messenger: BinaryMessenger) :
    MethodChannel.MethodCallHandler, EventChannel.StreamHandler {

    companion object {
        private const val TAG = "WakeWord"
        private const val SR = 16000
        private const val CHUNK = 800 // 50 ms
        private const val PERM_REQ = 0x5157
        private const val MODEL_ASSET = "vosk-model-en-in"
        private const val MODEL_VERSION = "small-en-in-0.4"

        // Keyword + distractors so look-alikes ("pay time", "pay them", "pay team", ...)
        // have somewhere else to go. "paytm" itself is not in the model vocab.
        private val GRAMMAR = listOf(
            "pay t m", "hey pay t m", "p t m", "hey p t m", "[unk]",
            "pay", "paid", "pay time", "pay them", "pay team", "paid him", "time", "them", "team",
            "him", "tea", "p t a", "pm", "p m", "the", "it", "is", "at", "a", "i", "to", "my", "me",
            "how", "much", "did", "spend", "this", "week", "show", "last", "payments", "hey", "siri",
            "play", "music", "please", "tomorrow", "our", "will", "call", "you", "school", "today",
            "meeting", "not", "word", "office", "stall", "and", "what", "was", "where", "petrol",
            "pump", "batman", "betam", "peter", "patty", "party",
        )

        // Keyword must open the utterance; "PTM meeting" is vetoed.
        private val KW = Regex("""^(?:\[unk\] )?(?:(?:hey |he |a )?(?:pay|p|p p) t m|hey pay team)\b(.*)$""")
        private val VETO = setOf("meeting", "meet")

        @Volatile private var model: Model? = null
        private val modelLock = Any()

        /** Words after the keyword if [text] counts as a wake, else null. A partial needs one follower word. */
        fun matches(text: String, isFinal: Boolean): List<String>? {
            val m = KW.find(text.trim()) ?: return null
            val rest = m.groupValues[1].trim().split(' ').filter { it.isNotEmpty() }
            if (rest.isNotEmpty() && rest[0] in VETO) return null
            return if (isFinal || rest.isNotEmpty()) rest else null
        }
    }

    private val methods = MethodChannel(messenger, "padosi/wakeword")
    private val events = EventChannel(messenger, "padosi/wakeword/events")
    private val main = Handler(Looper.getMainLooper())
    private var sink: EventChannel.EventSink? = null

    @Volatile private var running = false
    @Volatile private var stopRequested = false
    private var worker: Thread? = null
    private var pendingStart: MethodChannel.Result? = null
    private var pendingPerm: MethodChannel.Result? = null

    init {
        methods.setMethodCallHandler(this)
        events.setStreamHandler(this)
    }

    fun dispose() {
        stopListening()
        methods.setMethodCallHandler(null)
        events.setStreamHandler(null)
    }

    override fun onListen(arguments: Any?, events: EventChannel.EventSink?) { sink = events }
    override fun onCancel(arguments: Any?) { sink = null }

    private fun emit(m: Map<String, Any>) = main.post { sink?.success(m) }

    private fun hasPerm() = ContextCompat.checkSelfPermission(
        activity, Manifest.permission.RECORD_AUDIO
    ) == PackageManager.PERMISSION_GRANTED

    override fun onMethodCall(call: MethodCall, result: MethodChannel.Result) {
        when (call.method) {
            "start" -> {
                if (hasPerm()) result.success(startListening())
                else if (pendingStart != null || pendingPerm != null) result.success(false)
                else {
                    pendingStart = result
                    ActivityCompat.requestPermissions(activity, arrayOf(Manifest.permission.RECORD_AUDIO), PERM_REQ)
                }
            }
            "stop" -> { stopListening(); result.success(null) }
            "isRunning" -> result.success(running)
            "requestPermission" -> {
                if (hasPerm()) result.success(true)
                else if (pendingStart != null || pendingPerm != null) result.success(false)
                else {
                    pendingPerm = result
                    ActivityCompat.requestPermissions(activity, arrayOf(Manifest.permission.RECORD_AUDIO), PERM_REQ)
                }
            }
            else -> result.notImplemented()
        }
    }

    /** Forwarded from MainActivity.onRequestPermissionsResult. */
    fun onPermissionResult(requestCode: Int, grantResults: IntArray): Boolean {
        if (requestCode != PERM_REQ) return false
        val granted = grantResults.isNotEmpty() && grantResults[0] == PackageManager.PERMISSION_GRANTED
        pendingPerm?.success(granted); pendingPerm = null
        pendingStart?.success(if (granted) startListening() else false); pendingStart = null
        return true
    }

    @Synchronized
    private fun startListening(): Boolean {
        if (running) return true
        stopRequested = false
        running = true
        worker = Thread({ loop() }, "padosi-wakeword").also { it.start() }
        return true
    }

    /** Signals the loop and waits briefly so the mic is released before returning. */
    fun stopListening() {
        stopRequested = true
        val t = worker
        if (t != null && t !== Thread.currentThread()) {
            try { t.join(800) } catch (_: InterruptedException) {}
        }
    }

    private fun loadModel(ctx: Context): Model {
        model?.let { return it }
        synchronized(modelLock) {
            model?.let { return it }
            val dir = File(ctx.filesDir, MODEL_ASSET)
            val marker = File(dir, ".unpacked")
            if (!marker.exists() || marker.readText() != MODEL_VERSION) {
                dir.deleteRecursively()
                copyAssetDir(ctx, MODEL_ASSET, dir)
                marker.writeText(MODEL_VERSION)
            }
            return Model(dir.absolutePath).also { model = it }
        }
    }

    private fun copyAssetDir(ctx: Context, path: String, out: File) {
        val children = ctx.assets.list(path) ?: emptyArray()
        if (children.isEmpty()) {
            out.parentFile?.mkdirs()
            ctx.assets.open(path).use { inp -> out.outputStream().use { inp.copyTo(it) } }
        } else {
            out.mkdirs()
            for (c in children) copyAssetDir(ctx, "$path/$c", File(out, c))
        }
    }

    private fun loop() {
        var rec: AudioRecord? = null
        var recognizer: Recognizer? = null
        var outcome: Map<String, Any>? = null
        try {
            val m = loadModel(activity.applicationContext)
            if (stopRequested) return
            recognizer = Recognizer(m, SR.toFloat(), JSONArray(GRAMMAR).toString())
            val minBuf = AudioRecord.getMinBufferSize(SR, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
            rec = AudioRecord(
                MediaRecorder.AudioSource.VOICE_RECOGNITION, SR,
                AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT,
                maxOf(minBuf, CHUNK * 2 * 8)
            )
            if (rec.state != AudioRecord.STATE_INITIALIZED) throw IllegalStateException("mic unavailable")
            rec.startRecording()
            emit(mapOf("type" to "ready"))

            val buf = ShortArray(CHUNK)
            // Audio of the current Vosk utterance, so the WAV includes the wake word.
            val preroll = ArrayDeque<ShortArray>()
            val prerollMax = 160 // 8 s
            var noise = 300.0

            // Phase 1: listen for the keyword.
            var spokeAfterWake = false
            var complete = false
            while (!stopRequested) {
                val n = rec.read(buf, 0, CHUNK)
                if (n < 0) throw IllegalStateException("mic read error $n")
                if (n == 0) continue
                val chunk = buf.copyOf(n)
                preroll.addLast(chunk); if (preroll.size > prerollMax) preroll.removeFirst()
                val r = rms(chunk)
                noise = if (r < noise) 0.9 * noise + 0.1 * r else 0.995 * noise + 0.005 * r
                if (recognizer.acceptWaveForm(chunk, n)) {
                    val rest = matches(JSONObject(recognizer.result).optString("text"), true)
                    if (rest != null) {
                        // Endpoint already reached: "Paytm." alone waits for the question,
                        // "Paytm, how much..." is already complete.
                        spokeAfterWake = rest.isNotEmpty(); complete = rest.isNotEmpty(); break
                    }
                    while (preroll.size > 5) preroll.removeFirst()
                } else {
                    val p = JSONObject(recognizer.partialResult).optString("partial")
                    if (matches(p, false) != null) { spokeAfterWake = true; break }
                }
            }
            if (stopRequested) return
            emit(mapOf("type" to "wake"))

            // Phase 2: capture the question until ~700 ms of silence.
            val audio = ByteArrayOutputStream()
            for (c in preroll) audio.write(toBytes(c))
            val speechThr = maxOf(noise * 3.0, 450.0)
            var silenceMs = 0
            var sinceWakeMs = 0
            while (!complete && !stopRequested) {
                val n = rec.read(buf, 0, CHUNK)
                if (n < 0) throw IllegalStateException("mic read error $n")
                if (n == 0) continue
                val chunk = buf.copyOf(n)
                audio.write(toBytes(chunk))
                val ms = n * 1000 / SR
                sinceWakeMs += ms
                val r = rms(chunk)
                emit(mapOf("type" to "level", "v" to (r / 4000.0).coerceIn(0.0, 1.0)))
                if (r > speechThr) { spokeAfterWake = true; silenceMs = 0 } else silenceMs += ms
                if (spokeAfterWake && silenceMs >= 700) break
                if (!spokeAfterWake && sinceWakeMs >= 1500) break
                if (sinceWakeMs >= 8000) break
            }
            if (stopRequested) return
            val wav = if (spokeAfterWake) wavOf(audio.toByteArray()) else ByteArray(0)
            outcome = mapOf("type" to "utterance", "wav" to wav)
        } catch (e: Throwable) {
            Log.e(TAG, "wake word loop failed", e)
            outcome = mapOf("type" to "error", "message" to (e.message ?: e.javaClass.simpleName))
        } finally {
            try { rec?.stop() } catch (_: Throwable) {}
            try { rec?.release() } catch (_: Throwable) {}
            try { recognizer?.close() } catch (_: Throwable) {}
            running = false
            worker = null
            emit(outcome ?: mapOf("type" to "stopped"))
        }
    }

    private fun rms(s: ShortArray): Double {
        if (s.isEmpty()) return 0.0
        var acc = 0.0
        for (v in s) acc += v.toDouble() * v
        return sqrt(acc / s.size)
    }

    private fun toBytes(s: ShortArray): ByteArray {
        val bb = ByteBuffer.allocate(s.size * 2).order(ByteOrder.LITTLE_ENDIAN)
        for (v in s) bb.putShort(v)
        return bb.array()
    }

    private fun wavOf(pcm: ByteArray): ByteArray {
        val h = ByteBuffer.allocate(44).order(ByteOrder.LITTLE_ENDIAN)
        h.put("RIFF".toByteArray()); h.putInt(36 + pcm.size); h.put("WAVE".toByteArray())
        h.put("fmt ".toByteArray()); h.putInt(16); h.putShort(1); h.putShort(1)
        h.putInt(SR); h.putInt(SR * 2); h.putShort(2); h.putShort(16)
        h.put("data".toByteArray()); h.putInt(pcm.size)
        return h.array() + pcm
    }
}
