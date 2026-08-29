package com.healthsecretary.sync.ui

import android.os.Bundle
import android.view.Gravity
import android.view.View
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import androidx.core.graphics.toColorInt
import androidx.lifecycle.lifecycleScope
import com.google.android.material.button.MaterialButton
import com.google.android.material.card.MaterialCardView
import com.healthsecretary.sync.api.HealthSecretaryApi
import com.healthsecretary.sync.data.SettingsStore
import com.healthsecretary.sync.health.HealthConnectManager
import com.healthsecretary.sync.worker.SyncScheduler
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.net.URI
import java.time.LocalDate

class MainActivity : AppCompatActivity() {
    private lateinit var settings: SettingsStore
    private lateinit var health: HealthConnectManager
    private lateinit var status: TextView
    private lateinit var stepsText: TextView
    private lateinit var connectButton: MaterialButton
    private lateinit var syncButton: MaterialButton

    private val permissionLauncher = registerForActivityResult(
        androidx.health.connect.client.permission.PermissionController.createRequestPermissionResultContract()
    ) { updateState() }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        settings = SettingsStore(this)
        health = HealthConnectManager(this)
        handleDeepLink()
        buildUi()
        updateState()
    }

    override fun onNewIntent(intent: android.content.Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        handleDeepLink()
        if (::status.isInitialized) updateState()
    }

    private fun handleDeepLink() {
        val data = intent?.data ?: return
        if (data.scheme != "healthsecretary" || data.host != "connect") return
        val server = data.getQueryParameter("server")
        val apiKey = data.getQueryParameter("api_key")
        if (!server.isNullOrBlank() && !apiKey.isNullOrBlank()) {
            settings.serverUrl = server
            settings.apiKey = apiKey
        }
    }

    private fun buildUi() {
        val density = resources.displayMetrics.density
        fun dp(v: Int) = (v * density).toInt()
        val root = ScrollView(this)
        val content = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(24), dp(32), dp(24), dp(32))
            setBackgroundColor("#031B16".toColorInt())
        }
        root.addView(content)

        fun text(value: String, size: Float, color: String = "#F1F5F3", bold: Boolean = false) = TextView(this).apply {
            this.text = value; textSize = size; setTextColor(color.toColorInt())
            if (bold) setTypeface(typeface, android.graphics.Typeface.BOLD)
        }
        fun gap(height: Int) = View(this).apply { layoutParams = LinearLayout.LayoutParams(1, dp(height)) }
        fun card(): MaterialCardView = MaterialCardView(this).apply {
            radius = dp(20).toFloat(); setCardBackgroundColor("#082B22".toColorInt())
            strokeColor = "#1B4A3B".toColorInt(); strokeWidth = dp(1)
            layoutParams = LinearLayout.LayoutParams(-1, -2)
        }

        content.addView(text("Health Secretary", 31f, "#57DCA8", true))
        content.addView(text("Шаги автоматически из Health Connect", 15f, "#A4B6B0"))
        content.addView(gap(30))

        val stepsCard = card()
        val stepsBox = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(24), dp(24), dp(24), dp(24)) }
        stepsBox.addView(text("СЕГОДНЯ", 11f, "#7D968D", true))
        stepsText = text("— шагов", 42f, "#F1F5F3")
        stepsBox.addView(stepsText)
        stepsBox.addView(gap(8))
        status = text("Проверяем подключение…", 14f, "#A4B6B0")
        stepsBox.addView(status)
        stepsCard.addView(stepsBox)
        content.addView(stepsCard)
        content.addView(gap(20))

        connectButton = MaterialButton(this).apply {
            text = "Подключить Health Connect"; isAllCaps = false
            setBackgroundColor("#57DCA8".toColorInt()); setTextColor("#062018".toColorInt())
        }
        connectButton.setOnClickListener { requestHealthPermission() }
        content.addView(connectButton, LinearLayout.LayoutParams(-1, dp(54)))
        content.addView(gap(12))

        syncButton = MaterialButton(this).apply {
            text = "Синхронизировать сейчас"; isAllCaps = false
            setTextColor("#DDF5EB".toColorInt())
            strokeColor = "#57DCA8".toColorInt(); strokeWidth = dp(1)
            setBackgroundColor("#082B22".toColorInt())
        }
        syncButton.setOnClickListener { syncNow() }
        content.addView(syncButton, LinearLayout.LayoutParams(-1, dp(54)))
        content.addView(gap(20))

        val info = card()
        val infoBox = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(20), dp(20), dp(20), dp(20)) }
        infoBox.addView(text("Как это работает", 17f, "#F1F5F3", true))
        infoBox.addView(gap(8))
        infoBox.addView(text("1. Нажмите «Подключить Health Connect»\n2. Разрешите только чтение шагов\n3. Нажмите «Синхронизировать сейчас»\n\nВ первой версии синхронизация выполняется при открытом приложении — это не требует отдельного разрешения на фоновый доступ к медицинским данным.", 13f, "#A4B6B0"))
        info.addView(infoBox)
        content.addView(info)
        content.addView(gap(18))

        val reset = MaterialButton(this).apply {
            text = "Отключить это устройство"; isAllCaps = false
            setTextColor("#A4B6B0".toColorInt())
            setOnClickListener {
                settings.clear(); SyncScheduler.cancel(this@MainActivity); updateState()
            }
        }
        content.addView(reset)
        content.addView(gap(10))
        val footer = text("Приложение читает только количество шагов. Ключ синхронизации хранится в зашифрованном хранилище Android.", 11f, "#6D8279")
        footer.gravity = Gravity.CENTER_HORIZONTAL
        content.addView(footer)

        setContentView(root)
    }

    private fun requestHealthPermission() {
        lifecycleScope.launch {
            if (!settings.isConfigured()) {
                status.text = "Сначала подключите приложение через кнопку в личном кабинете Health Secretary."
                return@launch
            }
            if (health.sdkStatus() != androidx.health.connect.client.HealthConnectClient.SDK_AVAILABLE) {
                status.text = "Health Connect недоступен. Обновите Android/Health Connect и попробуйте снова."
                return@launch
            }
            if (!health.hasPermissions()) health.requestPermissions(permissionLauncher)
            else updateState()
        }
    }

    private fun updateState() {
        lifecycleScope.launch {
            if (!settings.isConfigured()) {
                status.text = "Откройте приложение через кнопку «Подключить Android» в личном кабинете."
                stepsText.text = "— шагов"
                connectButton.isEnabled = false
                syncButton.isEnabled = false
                return@launch
            }
            connectButton.isEnabled = true
            if (health.sdkStatus() != androidx.health.connect.client.HealthConnectClient.SDK_AVAILABLE) {
                status.text = "Health Connect недоступен на этом устройстве."
                stepsText.text = "— шагов"
                syncButton.isEnabled = false
                return@launch
            }
            if (!health.hasPermissions()) {
                status.text = "Разрешите приложению читать количество шагов."
                stepsText.text = "— шагов"
                connectButton.text = "Разрешить доступ к шагам"
                syncButton.isEnabled = false
                return@launch
            }
            connectButton.text = "Health Connect подключён ✓"
            connectButton.isEnabled = false
            syncButton.isEnabled = true
            val steps = withContext(Dispatchers.IO) { health.readTodaySteps() }
            stepsText.text = "${"%,d".format(steps).replace(',', ' ')} шагов"
            status.text = "Готово к синхронизации"
        }
    }

    private fun syncNow() {
        lifecycleScope.launch {
            syncButton.isEnabled = false
            status.text = "Синхронизируем…"
            val result = withContext(Dispatchers.IO) {
                val steps = health.readTodaySteps()
                HealthSecretaryApi(settings).syncSteps(LocalDate.now().toString(), steps)
            }
            if (result.success) {
                status.text = "✓ Шаги сохранены в Health Secretary"
                updateState()
            } else {
                status.text = "Ошибка: ${result.message}"
            }
            syncButton.isEnabled = true
        }
    }
}
