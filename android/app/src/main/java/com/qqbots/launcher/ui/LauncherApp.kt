package com.qqbots.launcher.ui

import android.Manifest
import android.content.pm.PackageManager
import android.widget.Toast
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Dns
import androidx.compose.material.icons.outlined.MenuBook
import androidx.compose.material.icons.outlined.Settings
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.journeyapps.barcodescanner.ScanContract
import com.journeyapps.barcodescanner.ScanOptions
import com.qqbots.launcher.LauncherViewModel

@Composable
fun LauncherApp(viewModel: LauncherViewModel) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    LauncherTheme(state.theme) {
        val context = LocalContext.current
        val snackbarHostState = remember { SnackbarHostState() }
        val scanOptions = remember {
            ScanOptions()
                .setDesiredBarcodeFormats(ScanOptions.QR_CODE)
                .setPrompt("对准电脑上的配对二维码")
                .setBeepEnabled(false)
                .setOrientationLocked(false)
        }
        val scanLauncher = rememberLauncherForActivityResult(ScanContract()) { result ->
            val text = result.contents
            if (!text.isNullOrBlank()) {
                viewModel.clearOnboardingError()
                viewModel.pairWithScanResult(text)
            }
        }
        val permissionLauncher = rememberLauncherForActivityResult(
            ActivityResultContracts.RequestPermission(),
        ) { granted ->
            if (granted) {
                scanLauncher.launch(scanOptions)
            } else {
                Toast.makeText(context, "需要相机权限才能扫描二维码。", Toast.LENGTH_LONG).show()
            }
        }
        val onScan: () -> Unit = {
            viewModel.clearOnboardingError()
            val granted = ContextCompat.checkSelfPermission(
                context,
                Manifest.permission.CAMERA,
            ) == PackageManager.PERMISSION_GRANTED
            if (granted) {
                scanLauncher.launch(scanOptions)
            } else {
                permissionLauncher.launch(Manifest.permission.CAMERA)
            }
        }

        var selectedTab by rememberSaveable { mutableStateOf(0) }
        var pairingOverlay by rememberSaveable { mutableStateOf(false) }
        LaunchedEffect(state.session?.token) {
            if (state.session != null) pairingOverlay = false
        }
        val message = state.message
        LaunchedEffect(message?.id) {
            if (message != null) {
                snackbarHostState.showSnackbar(message.text)
                viewModel.consumeMessage(message.id)
            }
        }

        val hasSession = state.session != null
        val showLogs = hasSession && !pairingOverlay && state.logKind != null
        val showMain = hasSession && !pairingOverlay && state.logKind == null
        val showOnboarding = !state.booting && (!hasSession || pairingOverlay)

        BackHandler(enabled = hasSession && pairingOverlay) {
            if (!state.pairing) {
                pairingOverlay = false
                viewModel.clearOnboardingError()
            }
        }

        Box(
            modifier = Modifier
                .fillMaxSize()
                .background(MaterialTheme.colorScheme.background),
        ) {
            when {
                state.booting -> BootScreen()
                showOnboarding -> {
                    OnboardingScreen(
                        state = state,
                        onScan = onScan,
                        onCancel = if (hasSession) {
                            {
                                if (!state.pairing) {
                                    pairingOverlay = false
                                    viewModel.clearOnboardingError()
                                }
                            }
                        } else {
                            null
                        },
                    )
                }
                showLogs -> {
                    LogScreen(
                        state = state,
                        onBack = viewModel::closeLogs,
                        onRefresh = viewModel::loadLogs,
                    )
                }
                showMain -> {
                    MainScreen(
                        state = state,
                        selectedTab = selectedTab,
                        onTabSelected = { selectedTab = it },
                        onRefreshServices = viewModel::refreshServices,
                        onServiceAction = viewModel::serviceAction,
                        onOpenLogs = viewModel::openLogs,
                        onThemeChange = viewModel::setTheme,
                        onRepair = {
                            viewModel.clearOnboardingError()
                            pairingOverlay = true
                        },
                        onDisconnect = viewModel::forgetCurrentConnection,
                        onCheckUpdate = viewModel::checkForUpdate,
                        onInstallUpdate = viewModel::installUpdate,
                        onOpenInstallPermission = viewModel::openInstallPermission,
                        onRetryGuide = viewModel::refreshGuide,
                    )
                }
            }

            SnackbarHost(
                hostState = snackbarHostState,
                modifier = Modifier
                    .align(Alignment.BottomCenter)
                    .navigationBarsPadding()
                    .padding(horizontal = 16.dp)
                    .padding(bottom = if (showMain) 88.dp else 10.dp),
            )
        }

        val external = state.externalRequest
        if (external != null) {
            val actionName = when (external.action) {
                "stop" -> "停止"
                "restart" -> "重启"
                else -> "操作"
            }
            AlertDialog(
                onDismissRequest = viewModel::cancelExternalAction,
                title = { Text("${actionName}外部启动的服务？") },
                text = {
                    Text(
                        external.message.ifBlank {
                            "这个服务不是由启动器打开的，继续操作会结束它现在的进程。"
                        } + "\n\n要继续吗？",
                    )
                },
                confirmButton = {
                    TextButton(onClick = viewModel::confirmExternalAction) {
                        Text("继续$actionName")
                    }
                },
                dismissButton = {
                    TextButton(onClick = viewModel::cancelExternalAction) {
                        Text("取消")
                    }
                },
            )
        }
    }
}

@Composable
private fun MainScreen(
    state: com.qqbots.launcher.LauncherUiState,
    selectedTab: Int,
    onTabSelected: (Int) -> Unit,
    onRefreshServices: () -> Unit,
    onServiceAction: (String, String) -> Unit,
    onOpenLogs: (String) -> Unit,
    onThemeChange: (String) -> Unit,
    onRepair: () -> Unit,
    onDisconnect: () -> Unit,
    onCheckUpdate: () -> Unit,
    onInstallUpdate: () -> Unit,
    onOpenInstallPermission: () -> Unit,
    onRetryGuide: () -> Unit,
) {
    Scaffold(
        containerColor = MaterialTheme.colorScheme.background,
        bottomBar = {
            NavigationBar {
                NavigationBarItem(
                    selected = selectedTab == 0,
                    onClick = { onTabSelected(0) },
                    icon = { Icon(Icons.Outlined.Dns, contentDescription = null) },
                    label = { Text("服务") },
                )
                NavigationBarItem(
                    selected = selectedTab == 1,
                    onClick = { onTabSelected(1) },
                    icon = { Icon(Icons.Outlined.Settings, contentDescription = null) },
                    label = { Text("设置") },
                )
                NavigationBarItem(
                    selected = selectedTab == 2,
                    onClick = { onTabSelected(2) },
                    icon = { Icon(Icons.Outlined.MenuBook, contentDescription = null) },
                    label = { Text("指南") },
                )
            }
        },
    ) { innerPadding ->
        Box(
            modifier = Modifier
                .fillMaxSize()
                .padding(innerPadding),
        ) {
            when (selectedTab) {
                0 -> ServicesScreen(
                    state = state,
                    onRefresh = onRefreshServices,
                    onAction = onServiceAction,
                    onOpenLogs = onOpenLogs,
                )
                1 -> SettingsScreen(
                    state = state,
                    onThemeChange = onThemeChange,
                    onRepair = onRepair,
                    onDisconnect = onDisconnect,
                    onCheckUpdate = onCheckUpdate,
                    onInstallUpdate = onInstallUpdate,
                    onOpenInstallPermission = onOpenInstallPermission,
                )
                else -> GuideScreen(
                    state = state,
                    onRetry = onRetryGuide,
                )
            }
        }
    }
}
