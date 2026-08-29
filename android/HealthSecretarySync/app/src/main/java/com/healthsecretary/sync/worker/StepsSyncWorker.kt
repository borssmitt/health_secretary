package com.healthsecretary.sync.worker

import android.content.Context
import androidx.work.CoroutineWorker
import androidx.work.WorkerParameters
import com.healthsecretary.sync.api.HealthSecretaryApi
import com.healthsecretary.sync.data.SettingsStore
import com.healthsecretary.sync.health.HealthConnectManager
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.time.LocalDate

class StepsSyncWorker(appContext: Context, params: WorkerParameters) : CoroutineWorker(appContext, params) {
    override suspend fun doWork(): Result = withContext(Dispatchers.IO) {
        val settings = SettingsStore(applicationContext)
        if (!settings.syncEnabled || !settings.isConfigured()) return@withContext Result.success()

        val health = HealthConnectManager(applicationContext)
        if (!health.hasPermissions()) return@withContext Result.success()

        val steps = try { health.readTodaySteps() } catch (_: Exception) { return@withContext Result.retry() }
        val result = HealthSecretaryApi(settings).syncSteps(LocalDate.now().toString(), steps)
        if (result.success) Result.success() else Result.retry()
    }
}
