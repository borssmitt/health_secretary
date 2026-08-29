package com.healthsecretary.sync.ui

import android.os.Bundle
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import com.healthsecretary.sync.R

class PermissionRationaleActivity : AppCompatActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        MaterialAlertDialogBuilder(this)
            .setTitle("Зачем Health Secretary нужны шаги")
            .setMessage(getString(R.string.health_connect_rationale))
            .setPositiveButton("Понятно") { _, _ -> finish() }
            .setOnDismissListener { finish() }
            .show()
        setContentView(TextView(this).apply { text = "Health Secretary" })
    }
}
