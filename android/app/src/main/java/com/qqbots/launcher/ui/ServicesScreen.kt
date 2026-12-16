package com.qqbots.launcher.ui

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.ArrowBack
import androidx.compose.material.icons.outlined.Description
import androidx.compose.material.icons.outlined.Refresh
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.qqbots.launcher.LauncherUiState
import com.qqbots.launcher.data.RemoteService

private val stateText = mapOf(
    "running" to Pair("运行中", BadgeTone.Success),
    "stopped" to Pair("已停止", BadgeTone.Neutral),
    "starting" to Pair("正在启动", BadgeTone.Warning),
    "external" to Pair("外部启动", BadgeTone.Info),
    "port_conflict" to Pair("端口被占用", BadgeTone.Warning),
    "not_installed" to Pair("未安装", BadgeTone.Neutral),
    "needs_import" to Pair("待导入", BadgeTone.Neutral),
    "error" to Pair("状态异常", BadgeTone.Danger),
)

private val actionText = mapOf("start" to "启动", "stop" to "停止", "restart" to "重启")

private fun serviceDescription(id: String): String = when (id) {
    "astrbot" -> "会话框架和插件运行在这里。模型、人格和插件在它自己的面板里修改。"
    "snowluma" -> "负责和 QQ 客户端通信，再通过 OneBot 把消息交给 AstrBot。"
    else -> ""
}

private fun formatMemory(value: Double?): String? {
    if (value == null) return null
    return if (value >= 1024) String.format("%.1f GB", value / 1024) else String.format("%.0f MB", value)
}

private fun formatUptime(seconds: Long?): String? {
    if (seconds == null) return null
    val safe = seconds.coerceAtLeast(0)
    val days = safe / 86400
    val hours = (safe % 86400) / 3600
    val minutes = (safe % 3600) / 60
    val secs = safe % 60
    return when {
        days > 0 -> "$days 天 $hours 小时"
        hours > 0 -> "$hours 小时 $minutes 分"
        minutes > 0 -> "$minutes 分 $secs 秒"
        else -> "$secs 秒"
    }
}

@Composable
fun ServicesScreen(
    state: LauncherUiState,
    onRefresh: () -> Unit,
    onAction: (String, String) -> Unit,
    onOpenLogs: (String) -> Unit,
) {
    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(horizontal = 20.dp, vertical = 18.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp),
    ) {
        item {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.Top,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                PageHeading(
                    title = "服务",
                    subtitle = "在这里控制电脑上的 AstrBot 和 SnowLuma。",
                )
                IconButton(onClick = onRefresh, enabled = !state.servicesLoading && state.busyService == null) {
                    if (state.servicesLoading) {
                        CircularProgressIndicator(
                            modifier = Modifier.size(20.dp),
                            strokeWidth = 2.dp,
                            color = MaterialTheme.colorScheme.primary,
                        )
                    } else {
                        Icon(Icons.Outlined.Refresh, contentDescription = "刷新服务状态")
                    }
                }
            }
        }
        if (!state.serviceError.isNullOrBlank()) {
            item {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Notice(text = state.serviceError, tone = NoticeTone.Error)
                    SecondaryButton(text = "重试", onClick = onRefresh)
                }
            }
        }
        if (!state.servicesLoaded && state.servicesLoading) {
            item {
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(top = 40.dp),
                    contentAlignment = Alignment.Center,
                ) {
                    CircularProgressIndicator(color = MaterialTheme.colorScheme.primary)
                }
            }
        } else if (state.servicesLoaded && state.services.isEmpty()) {
            item {
                AppCard {
                    Text(
                        text = "还没有读到服务状态。",
                        style = MaterialTheme.typography.bodyMedium,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
            }
        }
        items(state.services, key = { it.id }) { service ->
            ServiceCard(
                service = service,
                state = state,
                onAction = onAction,
                onOpenLogs = onOpenLogs,
            )
        }
        item {
            HintText("状态每 3 秒自动更新。启动或停止服务需要等一会儿，请看着卡片上的状态变化。")
        }
    }
}

@Composable
private fun ServiceCard(
    service: RemoteService,
    state: LauncherUiState,
    onAction: (String, String) -> Unit,
    onOpenLogs: (String) -> Unit,
) {
    val (label, tone) = stateText[service.state] ?: Pair("状态未知", BadgeTone.Neutral)
    val busy = state.busyService == service.id
    val anyBusy = state.busyService != null
    val canStart = !anyBusy && service.ready && service.state in setOf("stopped", "error")
    val canStop = !anyBusy && service.state in setOf("running", "starting", "external")
    val canRestart = !anyBusy && service.state in setOf("running", "external")
    val meta = buildList {
        if (service.port > 0) add("端口 ${service.port}")
        service.pid?.let { add("PID $it") }
        formatMemory(service.memoryMb)?.let { add(it) }
        formatUptime(service.uptimeSeconds)?.let { add("已运行 $it") }
    }.joinToString("  ·  ")

    AppCard {
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.Top,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = service.title,
                    style = MaterialTheme.typography.titleMedium,
                    color = MaterialTheme.colorScheme.onSurface,
                )
                val description = serviceDescription(service.id)
                if (description.isNotBlank()) {
                    Spacer(Modifier.height(4.dp))
                    Text(
                        text = description,
                        style = MaterialTheme.typography.bodyMedium,
                        color = MaterialTheme.colorScheme.onSurface,
                    )
                }
            }
            Column(horizontalAlignment = Alignment.End) {
                StatusBadge(label, tone)
                if (busy) {
                    Spacer(Modifier.height(8.dp))
                    CircularProgressIndicator(
                        modifier = Modifier.size(18.dp),
                        strokeWidth = 2.dp,
                        color = MaterialTheme.colorScheme.primary,
                    )
                }
            }
        }
        if (meta.isNotBlank()) {
            HintText(meta)
        }
        val note = when {
            service.state == "external" -> "这个服务是在启动器外面打开的。停止或重启前会先问你。"
            service.message.isNotBlank() -> service.message
            else -> ""
        }
        if (note.isNotBlank()) {
            Text(
                text = note,
                style = MaterialTheme.typography.bodySmall,
                color = if (service.state == "error") StatusDanger else MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
        if (busy) {
            val verb = actionText[state.busyAction] ?: "处理"
            HintText("正在$verb，请稍等…")
        }
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Button(
                onClick = { onAction(service.id, "start") },
                enabled = canStart,
                modifier = Modifier.weight(1f).height(42.dp),
                shape = ControlShape,
                colors = ButtonDefaults.buttonColors(
                    containerColor = MaterialTheme.colorScheme.primary,
                    contentColor = MaterialTheme.colorScheme.onPrimary,
                ),
                contentPadding = PaddingValues(horizontal = 8.dp),
            ) { Text("启动") }
            OutlinedButton(
                onClick = { onAction(service.id, "stop") },
                enabled = canStop,
                modifier = Modifier.weight(1f).height(42.dp),
                shape = ControlShape,
                contentPadding = PaddingValues(horizontal = 8.dp),
            ) { Text("停止") }
            OutlinedButton(
                onClick = { onAction(service.id, "restart") },
                enabled = canRestart,
                modifier = Modifier.weight(1f).height(42.dp),
                shape = ControlShape,
                contentPadding = PaddingValues(horizontal = 8.dp),
            ) { Text("重启") }
        }
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.End,
        ) {
            TextButton(
                onClick = { onOpenLogs(service.id) },
                enabled = !anyBusy || busy,
            ) {
                Icon(
                    imageVector = Icons.Outlined.Description,
                    contentDescription = null,
                    modifier = Modifier.size(18.dp),
                )
                Spacer(Modifier.height(0.dp))
                Text(" 查看日志")
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun LogScreen(
    state: LauncherUiState,
    onBack: () -> Unit,
    onRefresh: () -> Unit,
) {
    val kind = state.logKind ?: return
    val title = state.services.firstOrNull { it.id == kind }?.title ?: when (kind) {
        "astrbot" -> "AstrBot"
        "snowluma" -> "SnowLuma"
        else -> kind
    }
    BackHandler(onBack = onBack)

    Scaffold(
        containerColor = MaterialTheme.colorScheme.background,
        topBar = {
            TopAppBar(
                title = {
                    Column {
                        Text(title, fontWeight = FontWeight.SemiBold)
                        HintText("最近 200 行")
                    }
                },
                navigationIcon = {
                    IconButton(onClick = onBack) {
                        Icon(Icons.Outlined.ArrowBack, contentDescription = "返回")
                    }
                },
                actions = {
                    IconButton(onClick = onRefresh, enabled = !state.logsLoading) {
                        if (state.logsLoading) {
                            CircularProgressIndicator(
                                modifier = Modifier.size(18.dp),
                                strokeWidth = 2.dp,
                                color = MaterialTheme.colorScheme.primary,
                            )
                        } else {
                            Icon(Icons.Outlined.Refresh, contentDescription = "刷新日志")
                        }
                    }
                },
                colors = TopAppBarDefaults.topAppBarColors(
                    containerColor = MaterialTheme.colorScheme.background,
                    titleContentColor = MaterialTheme.colorScheme.onBackground,
                ),
            )
        },
    ) { padding ->
        Box(
            modifier = Modifier
                .fillMaxSize()
                .padding(padding),
        ) {
            if (state.logError != null) {
                Column(
                    modifier = Modifier
                        .fillMaxSize()
                        .padding(20.dp),
                    verticalArrangement = Arrangement.spacedBy(12.dp),
                    horizontalAlignment = Alignment.CenterHorizontally,
                ) {
                    Notice(text = state.logError, tone = NoticeTone.Error)
                    SecondaryButton(text = "再试一次", onClick = onRefresh)
                }
            } else if (state.logLines.isEmpty() && !state.logsLoading) {
                Box(
                    modifier = Modifier.fillMaxSize(),
                    contentAlignment = Alignment.Center,
                ) {
                    Text(
                        text = "这个服务现在没有日志。",
                        style = MaterialTheme.typography.bodyMedium,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
            } else {
                LazyColumn(
                    modifier = Modifier.fillMaxSize(),
                    contentPadding = PaddingValues(horizontal = 16.dp, vertical = 12.dp),
                    verticalArrangement = Arrangement.spacedBy(3.dp),
                ) {
                    items(state.logLines.size) { index ->
                        Text(
                            text = state.logLines[index],
                            fontFamily = FontFamily.Monospace,
                            fontSize = 12.5.sp,
                            lineHeight = 18.sp,
                            color = MaterialTheme.colorScheme.onSurface,
                        )
                    }
                }
                if (state.logsLoading) {
                    LinearProgressIndicator(
                        modifier = Modifier
                            .fillMaxWidth()
                            .align(Alignment.TopCenter),
                        color = MaterialTheme.colorScheme.primary,
                        trackColor = MaterialTheme.colorScheme.surfaceVariant,
                    )
                }
            }
        }
    }
}
