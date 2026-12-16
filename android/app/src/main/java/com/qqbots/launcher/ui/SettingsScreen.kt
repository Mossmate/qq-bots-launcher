package com.qqbots.launcher.ui

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.qqbots.launcher.BuildConfig
import com.qqbots.launcher.LauncherUiState

private val themeOptions = listOf(
    "system" to "跟随系统",
    "light" to "浅色",
    "dark" to "深色",
    "darkred" to "暗红",
)

@Composable
fun SettingsScreen(
    state: LauncherUiState,
    onThemeChange: (String) -> Unit,
    onRepair: () -> Unit,
    onDisconnect: () -> Unit,
    onCheckUpdate: () -> Unit,
    onInstallUpdate: () -> Unit,
    onOpenInstallPermission: () -> Unit,
) {
    var showDisconnectDialog by remember { mutableStateOf(false) }
    val session = state.session

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(horizontal = 20.dp, vertical = 18.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp),
    ) {
        item {
            PageHeading(
                title = "设置",
                subtitle = "调整手机端的外观和连接。AstrBot 与 SnowLuma 的内部设置不在手机这边改。",
            )
        }

        item {
            AppCard {
                CardTitle("连接的电脑")
                if (session == null) {
                    HintText("现在还没有连接到电脑。")
                } else {
                    InfoRow("电脑", session.hostName.ifBlank { "电脑" })
                    InfoRow("地址", session.baseUrl, monospace = true)
                    if (session.serverVersion.isNotBlank()) {
                        InfoRow("启动器版本", session.serverVersion)
                    }
                    InfoRow("本机版本", BuildConfig.VERSION_NAME)
                    Spacer(Modifier.height(2.dp))
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        SecondaryButton(
                            text = "重新配对",
                            onClick = onRepair,
                            modifier = Modifier.weight(1f),
                        )
                        SecondaryButton(
                            text = "断开连接",
                            onClick = { showDisconnectDialog = true },
                            modifier = Modifier.weight(1f),
                        )
                    }
                    HintText("重新配对时，扫到新二维码之后才会替换当前连接；旧的连接可以先留着。")
                }
            }
        }

        item {
            AppCard {
                CardTitle("外观")
                HintText("换主题会立刻生效，设置只保存在这台手机上。")
                Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                    themeOptions.forEach { (value, label) ->
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .clickable { onThemeChange(value) }
                                .padding(vertical = 2.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            RadioButton(
                                selected = state.theme == value,
                                onClick = { onThemeChange(value) },
                            )
                            Text(
                                text = label,
                                style = MaterialTheme.typography.bodyLarge,
                                color = MaterialTheme.colorScheme.onSurface,
                            )
                        }
                    }
                    HintText("“暗红”跟随电脑端图标的红黑色调，适合晚上用。")
                }
            }
        }

        item {
            AppCard {
                CardTitle("手机端更新")
                HintText("电脑端的“手机连接”设置好安装包之后，可以在这里获取新版。下载完会先检查签名和版本号，再交给系统安装。")
                if (state.updateBusy) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        CircularProgressIndicator(
                            modifier = Modifier.size(18.dp),
                            strokeWidth = 2.dp,
                            color = MaterialTheme.colorScheme.primary,
                        )
                        HintText("正在从电脑下载安装包…")
                    }
                }
                val updateError = state.updateError
                if (!updateError.isNullOrBlank()) {
                    Notice(text = updateError, tone = NoticeTone.Error)
                }
                val update = state.update
                if (update == null) {
                    ActionButton(
                        text = "检查电脑上的安装包",
                        onClick = onCheckUpdate,
                        modifier = Modifier.fillMaxWidth(),
                        enabled = !state.updateBusy,
                    )
                } else {
                    Notice(
                        text = "已找到新版本 ${update.versionName.ifBlank { "（未命名）" }}（版本代码 ${update.versionCode}）。",
                        tone = NoticeTone.Info,
                    )
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        SecondaryButton(
                            text = "再检查一次",
                            onClick = onCheckUpdate,
                            modifier = Modifier.weight(1f),
                            enabled = !state.updateBusy,
                        )
                        ActionButton(
                            text = "安装更新",
                            onClick = onInstallUpdate,
                            modifier = Modifier.weight(1f),
                            enabled = !state.updateBusy,
                        )
                    }
                }
                TextButton(
                    onClick = onOpenInstallPermission,
                    modifier = Modifier.align(Alignment.End),
                ) {
                    Text("安装权限设置")
                }
                HintText("如果点了“安装更新”没有出现安装界面，请到系统设置里允许“安装未知应用”。")
            }
        }

        item {
            HintText("这些设置都只影响这台手机。要改端口、目录或启动方式，请到电脑端的“设置”页面。")
        }
    }

    if (showDisconnectDialog) {
        AlertDialog(
            onDismissRequest = { showDisconnectDialog = false },
            title = { Text("断开连接？") },
            text = {
                Text("这台手机会忘掉现在连着的电脑，下次需要重新扫描电脑上的二维码。")
            },
            confirmButton = {
                TextButton(
                    onClick = {
                        showDisconnectDialog = false
                        onDisconnect()
                    },
                ) {
                    Text("断开", color = MaterialTheme.colorScheme.error)
                }
            },
            dismissButton = {
                TextButton(onClick = { showDisconnectDialog = false }) {
                    Text("算了")
                }
            },
        )
    }
}

@Composable
private fun InfoRow(label: String, value: String, monospace: Boolean = false) {
    Row(
        modifier = Modifier.fillMaxWidth(),
        verticalAlignment = Alignment.Top,
        horizontalArrangement = Arrangement.SpaceBetween,
    ) {
        Text(
            text = label,
            style = MaterialTheme.typography.bodyMedium,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            modifier = Modifier.width(82.dp),
        )
        val style = if (monospace) {
            MaterialTheme.typography.bodyMedium.copy(fontFamily = FontFamily.Monospace)
        } else {
            MaterialTheme.typography.bodyMedium
        }
        Text(
            text = value,
            style = style,
            color = MaterialTheme.colorScheme.onSurface,
            textAlign = TextAlign.End,
            modifier = Modifier.weight(1f),
        )
    }
}
