package com.qqbots.launcher

import android.app.Application
import android.os.Build
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.qqbots.launcher.data.ApkUpdate
import com.qqbots.launcher.data.ExternalRequest
import com.qqbots.launcher.data.Guide
import com.qqbots.launcher.data.GuideLoader
import com.qqbots.launcher.data.QrFormatException
import com.qqbots.launcher.data.QrPayloadParser
import com.qqbots.launcher.data.RemoteService
import com.qqbots.launcher.data.SecureStore
import com.qqbots.launcher.data.StoredSession
import com.qqbots.launcher.data.UpdateVerificationException
import com.qqbots.launcher.net.ApiClient
import com.qqbots.launcher.net.ApiException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import java.io.File
import java.io.IOException
import java.util.concurrent.atomic.AtomicLong

data class UiMessage(val id: Long, val text: String)

data class UpdateUi(
    val file: File,
    val versionName: String,
    val versionCode: Long,
)

data class LauncherUiState(
    val booting: Boolean = true,
    val session: StoredSession? = null,
    val theme: String = "system",
    val guide: Guide? = null,
    val guideError: String? = null,
    val pairing: Boolean = false,
    val onboardingError: String? = null,
    val services: List<RemoteService> = emptyList(),
    val servicesLoaded: Boolean = false,
    val servicesLoading: Boolean = false,
    val serviceError: String? = null,
    val busyService: String? = null,
    val busyAction: String? = null,
    val externalRequest: ExternalRequest? = null,
    val logKind: String? = null,
    val logLines: List<String> = emptyList(),
    val logsLoading: Boolean = false,
    val logError: String? = null,
    val updateBusy: Boolean = false,
    val update: UpdateUi? = null,
    val updateError: String? = null,
    val message: UiMessage? = null,
)

class LauncherViewModel(application: Application) : AndroidViewModel(application) {
    private val store = SecureStore(application)
    private val messageIds = AtomicLong(0)
    private val serviceMutex = Mutex()
    private var client: ApiClient? = null
    private var logJob: Job? = null

    private val _state = MutableStateFlow(
        LauncherUiState(
            theme = store.theme(),
            guide = GuideLoader.load(application),
            guideError = null,
        ),
    )
    val state: StateFlow<LauncherUiState> = _state.asStateFlow()

    init {
        viewModelScope.launch {
            val loaded = withContext(Dispatchers.IO) {
                try {
                    store.loadSession()
                } catch (_: Exception) {
                    null
                }
            }
            if (loaded == null) {
                _state.update { it.copy(booting = false, guideError = if (it.guide == null) GUIDE_LOAD_ERROR else null) }
            } else {
                try {
                    client = withContext(Dispatchers.IO) {
                        ApiClient(loaded.baseUrl, loaded.pin, loaded.token)
                    }
                    _state.update {
                        it.copy(
                            session = loaded,
                            booting = false,
                            guideError = if (it.guide == null) GUIDE_LOAD_ERROR else null,
                        )
                    }
                    refreshServices()
                } catch (_: Exception) {
                    withContext(Dispatchers.IO) { store.clearSession() }
                    _state.update {
                        it.copy(
                            session = null,
                            booting = false,
                            onboardingError = "保存的连接信息已经损坏，请重新扫描电脑上的二维码。",
                            guideError = if (it.guide == null) GUIDE_LOAD_ERROR else null,
                        )
                    }
                }
            }
            startPolling()
        }
    }

    private fun startPolling() {
        viewModelScope.launch {
            while (isActive) {
                delay(POLL_INTERVAL_MS)
                val snapshot = _state.value
                if (snapshot.session != null && !snapshot.pairing && snapshot.busyService == null) {
                    fetchServices(showLoading = false)
                }
            }
        }
    }

    private fun postMessage(text: String) {
        _state.update { it.copy(message = UiMessage(messageIds.incrementAndGet(), text)) }
    }

    fun notify(text: String) {
        postMessage(text)
    }

    fun consumeMessage(id: Long) {
        _state.update { if (it.message?.id == id) it.copy(message = null) else it }
    }

    fun clearOnboardingError() {
        _state.update { it.copy(onboardingError = null) }
    }

    fun refreshGuide() {
        val guide = GuideLoader.load(getApplication())
        _state.update { it.copy(guide = guide, guideError = if (guide == null) GUIDE_LOAD_ERROR else null) }
    }

    fun setTheme(theme: String) {
        if (theme !in SecureStore.THEMES) return
        store.setTheme(theme)
        _state.update { it.copy(theme = theme) }
    }

    fun refreshServices() {
        viewModelScope.launch { fetchServices(showLoading = true) }
    }

    private suspend fun fetchServices(showLoading: Boolean) {
        val api = client ?: return
        if (showLoading) {
            _state.update { it.copy(servicesLoading = true, serviceError = null) }
        }
        serviceMutex.withLock {
            try {
                val services = withContext(Dispatchers.IO) { api.services() }
                _state.update {
                    it.copy(
                        services = services,
                        servicesLoaded = true,
                        servicesLoading = false,
                        serviceError = null,
                    )
                }
            } catch (error: ApiException) {
                if (error.unauthorized) {
                    sessionExpired()
                } else {
                    _state.update {
                        it.copy(servicesLoading = false, serviceError = humanMessage(error))
                    }
                }
            } catch (error: IOException) {
                _state.update {
                    it.copy(servicesLoading = false, serviceError = networkMessage(error))
                }
            } catch (error: Exception) {
                _state.update {
                    it.copy(servicesLoading = false, serviceError = humanMessage(error))
                }
            }
        }
    }

    fun serviceAction(kind: String, action: String) {
        val snapshot = _state.value
        if (snapshot.busyService != null) return
        val labels = snapshot.services.associateBy { it.id }
        val title = labels[kind]?.title ?: kind
        _state.update {
            it.copy(
                busyService = kind,
                busyAction = action,
                externalRequest = null,
            )
        }
        viewModelScope.launch {
            try {
                val api = client ?: return@launch
                withContext(Dispatchers.IO) {
                    api.serviceAction(kind, action, allowExternal = false)
                }
                fetchServices(showLoading = false)
                _state.update { it.copy(busyService = null, busyAction = null) }
            } catch (error: ApiException) {
                if (error.code == "external_confirmation_required") {
                    _state.update {
                        it.copy(
                            busyService = null,
                            busyAction = null,
                            externalRequest = ExternalRequest(kind, action, humanMessage(error)),
                        )
                    }
                } else if (error.unauthorized) {
                    _state.update { it.copy(busyService = null, busyAction = null) }
                    sessionExpired()
                } else {
                    _state.update { it.copy(busyService = null, busyAction = null) }
                    postMessage("$title：${humanMessage(error)}")
                }
            } catch (error: IOException) {
                _state.update { it.copy(busyService = null, busyAction = null) }
                postMessage(networkMessage(error))
            } catch (error: Exception) {
                _state.update { it.copy(busyService = null, busyAction = null) }
                postMessage(humanMessage(error))
            }
        }
    }

    fun confirmExternalAction() {
        val request = _state.value.externalRequest ?: return
        _state.update { it.copy(externalRequest = null) }
        val snapshot = _state.value
        if (snapshot.busyService != null) return
        val title = snapshot.services.firstOrNull { it.id == request.kind }?.title ?: request.kind
        _state.update {
            it.copy(
                busyService = request.kind,
                busyAction = request.action,
            )
        }
        viewModelScope.launch {
            try {
                val api = client ?: return@launch
                withContext(Dispatchers.IO) {
                    api.serviceAction(request.kind, request.action, allowExternal = true)
                }
                fetchServices(showLoading = false)
                _state.update { it.copy(busyService = null, busyAction = null) }
            } catch (error: ApiException) {
                _state.update { it.copy(busyService = null, busyAction = null) }
                if (error.unauthorized) sessionExpired() else postMessage("$title：${humanMessage(error)}")
            } catch (error: IOException) {
                _state.update { it.copy(busyService = null, busyAction = null) }
                postMessage(networkMessage(error))
            } catch (error: Exception) {
                _state.update { it.copy(busyService = null, busyAction = null) }
                postMessage(humanMessage(error))
            }
        }
    }

    fun cancelExternalAction() {
        _state.update { it.copy(externalRequest = null) }
    }

    fun openLogs(kind: String) {
        _state.update {
            it.copy(
                logKind = kind,
                logLines = emptyList(),
                logsLoading = true,
                logError = null,
            )
        }
        loadLogs()
    }

    fun loadLogs() {
        val kind = _state.value.logKind ?: return
        val api = client ?: return
        logJob?.cancel()
        logJob = viewModelScope.launch {
            _state.update { it.copy(logsLoading = true, logError = null) }
            try {
                val lines = withContext(Dispatchers.IO) { api.logs(kind, 200) }
                _state.update { it.copy(logLines = lines, logsLoading = false) }
            } catch (error: ApiException) {
                if (error.unauthorized) {
                    _state.update { it.copy(logsLoading = false) }
                    sessionExpired()
                } else {
                    _state.update { it.copy(logsLoading = false, logError = humanMessage(error)) }
                }
            } catch (error: IOException) {
                _state.update { it.copy(logsLoading = false, logError = networkMessage(error)) }
            } catch (error: Exception) {
                _state.update { it.copy(logsLoading = false, logError = humanMessage(error)) }
            }
        }
    }

    fun closeLogs() {
        logJob?.cancel()
        logJob = null
        _state.update {
            it.copy(
                logKind = null,
                logLines = emptyList(),
                logsLoading = false,
                logError = null,
            )
        }
    }

    fun pairWithScanResult(raw: String) {
        if (_state.value.pairing) return
        val payload = try {
            QrPayloadParser.parse(raw)
        } catch (error: QrFormatException) {
            _state.update { it.copy(onboardingError = error.message ?: "二维码内容不正确。") }
            return
        }
        _state.update { it.copy(pairing = true, onboardingError = null) }
        viewModelScope.launch {
            try {
                val app = getApplication<Application>()
                val result = withContext(Dispatchers.IO) {
                    val unauthenticated = ApiClient(payload.baseUrl, payload.pin)
                    val response = unauthenticated.pair(payload.code, store.deviceId(), deviceName())
                    if (response.token.isBlank()) {
                        throw ApiException("配对已经完成，但电脑端没有返回访问凭据，请重新生成二维码。", "pairing_failed")
                    }
                    val session = StoredSession(
                        baseUrl = payload.baseUrl,
                        pin = payload.pin,
                        token = response.token,
                        hostName = response.hostName.ifBlank { "电脑" },
                        serverName = response.serverName.ifBlank { "QQ Bots Launcher" },
                        serverVersion = response.serverVersion,
                    )
                    store.saveSession(session)
                    val authenticated = ApiClient(session.baseUrl, session.pin, session.token)
                    session to authenticated
                }
                client = result.second
                _state.update {
                    it.copy(
                        session = result.first,
                        pairing = false,
                        onboardingError = null,
                        services = emptyList(),
                        servicesLoaded = false,
                        servicesLoading = false,
                        serviceError = null,
                        logKind = null,
                        logLines = emptyList(),
                        logError = null,
                        update = null,
                        updateError = null,
                    )
                }
                launch(Dispatchers.Main) {
                    val api = client
                    if (api != null) {
                        fetchServices(showLoading = true)
                    }
                }
            } catch (error: ApiException) {
                _state.update {
                    it.copy(pairing = false, onboardingError = humanMessage(error))
                }
            } catch (error: IOException) {
                _state.update {
                    it.copy(pairing = false, onboardingError = networkMessage(error))
                }
            } catch (error: Exception) {
                _state.update {
                    it.copy(pairing = false, onboardingError = "配对没有完成，请重新生成二维码再试一次。")
                }
            }
        }
    }

    fun forgetCurrentConnection() {
        client = null
        logJob?.cancel()
        logJob = null
        viewModelScope.launch(Dispatchers.IO) {
            try {
                store.clearSession()
            } catch (_: Exception) {
                // The in-memory session is still dropped; the stale ciphertext is unusable here.
            }
        }
        _state.update {
            it.copy(
                session = null,
                pairing = false,
                onboardingError = null,
                services = emptyList(),
                servicesLoaded = false,
                servicesLoading = false,
                serviceError = null,
                busyService = null,
                busyAction = null,
                externalRequest = null,
                logKind = null,
                logLines = emptyList(),
                logsLoading = false,
                logError = null,
                update = null,
                updateError = null,
                updateBusy = false,
                message = null,
            )
        }
    }

    private fun sessionExpired(message: String = SESSION_EXPIRED_TEXT) {
        client = null
        logJob?.cancel()
        logJob = null
        viewModelScope.launch(Dispatchers.IO) {
            try {
                store.clearSession()
            } catch (_: Exception) {
                // Nothing else to do; the credentials are already unusable.
            }
        }
        _state.update {
            it.copy(
                session = null,
                pairing = false,
                onboardingError = message,
                services = emptyList(),
                servicesLoaded = false,
                servicesLoading = false,
                serviceError = null,
                busyService = null,
                busyAction = null,
                externalRequest = null,
                logKind = null,
                logLines = emptyList(),
                logsLoading = false,
                logError = null,
                update = null,
                updateError = null,
                updateBusy = false,
            )
        }
    }

    fun checkForUpdate() {
        if (_state.value.updateBusy) return
        val api = client ?: return
        val app = getApplication<Application>()
        _state.update { it.copy(updateBusy = true, updateError = null, update = null) }
        viewModelScope.launch {
            val destination = File(app.cacheDir, "updates/QQBotsLauncher.apk")
            try {
                val verified = withContext(Dispatchers.IO) {
                    api.downloadApk(destination)
                    ApkUpdate.verify(app, destination)
                }
                _state.update {
                    it.copy(
                        updateBusy = false,
                        update = UpdateUi(destination, verified.versionName, verified.versionCode),
                        updateError = null,
                    )
                }
            } catch (error: ApiException) {
                if (error.unauthorized) {
                    _state.update { it.copy(updateBusy = false) }
                    sessionExpired()
                } else {
                    _state.update { it.copy(updateBusy = false, updateError = humanMessage(error)) }
                }
            } catch (error: UpdateVerificationException) {
                _state.update {
                    it.copy(
                        updateBusy = false,
                        updateError = error.message ?: "安装包没有通过校验。",
                        update = null,
                    )
                }
            } catch (error: IOException) {
                _state.update { it.copy(updateBusy = false, updateError = networkMessage(error)) }
            } catch (error: Exception) {
                _state.update { it.copy(updateBusy = false, updateError = "没有拿到可用的更新包。") }
            }
        }
    }

    fun openInstallPermission() {
        ApkUpdate.openInstallPermission(getApplication())
    }

    fun installUpdate() {
        val update = _state.value.update ?: return
        val app = getApplication<Application>()
        if (!ApkUpdate.canRequestInstall(app)) {
            postMessage("请先在系统设置里允许安装未知应用，再回来点“安装更新”。")
            ApkUpdate.openInstallPermission(app)
            return
        }
        try {
            val verified = ApkUpdate.verify(app, update.file)
            _state.update {
                it.copy(update = update.copy(versionName = verified.versionName, versionCode = verified.versionCode))
            }
            ApkUpdate.install(app, update.file)
        } catch (error: UpdateVerificationException) {
            _state.update {
                it.copy(update = null, updateError = error.message ?: "安装包没有通过校验。")
            }
        } catch (_: Exception) {
            postMessage("没有打开系统安装界面，请检查安装权限后再试。")
        }
    }

    private fun deviceName(): String {
        val raw = "${Build.MANUFACTURER} ${Build.MODEL}".trim()
        return raw.take(60).ifBlank { "Android 手机" }
    }

    private fun humanMessage(error: Throwable): String {
        return when (error) {
            is ApiException -> error.message ?: "电脑端没有完成这个操作。"
            is IOException -> networkMessage(error)
            else -> error.message?.takeIf { it.isNotBlank() } ?: "操作没有完成，请稍后再试。"
        }
    }

    private fun networkMessage(error: IOException): String {
        return "连不上电脑。请确认手机和电脑连着同一个 Wi-Fi，电脑端的手机访问也已打开。"
    }

    private companion object {
        const val POLL_INTERVAL_MS = 3000L
        const val SESSION_EXPIRED_TEXT = "这台手机和电脑的连接已经失效，请重新扫描电脑上的二维码。"
        const val GUIDE_LOAD_ERROR = "指南文件读取失败，请重新安装应用。"
    }
}
