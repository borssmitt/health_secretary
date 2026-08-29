package com.healthsecretary.sync.api

import com.healthsecretary.sync.data.SettingsStore
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

class HealthSecretaryApi(private val settings: SettingsStore) {
    fun syncSteps(date: String, steps: Long): SyncResult {
        val base = settings.serverUrl?.trimEnd('/') ?: return SyncResult(false, "Не указан адрес сервера")
        val key = settings.apiKey ?: return SyncResult(false, "Не указан ключ синхронизации")
        val connection = (URL("$base/api/activity/sync/").openConnection() as HttpURLConnection).apply {
            requestMethod = "POST"
            connectTimeout = 15_000
            readTimeout = 15_000
            doOutput = true
            setRequestProperty("Content-Type", "application/json")
            setRequestProperty("Authorization", "Bearer $key")
        }

        return try {
            val payload = JSONObject().apply {
                put("date", date)
                put("steps", steps)
            }
            connection.outputStream.use { it.write(payload.toString().toByteArray(Charsets.UTF_8)) }
            val code = connection.responseCode
            val body = (if (code in 200..299) connection.inputStream else connection.errorStream)
                ?.bufferedReader()?.use { it.readText() }.orEmpty()
            if (code in 200..299) SyncResult(true, "Синхронизировано", body)
            else SyncResult(false, "Сервер вернул $code: $body")
        } catch (e: Exception) {
            SyncResult(false, e.message ?: "Ошибка сети")
        } finally {
            connection.disconnect()
        }
    }
}

data class SyncResult(val success: Boolean, val message: String, val body: String? = null)
