package com.qqbots.launcher.net

import com.qqbots.launcher.data.PairResponse
import com.qqbots.launcher.data.RemoteService
import com.qqbots.launcher.data.ServerInfo
import okhttp3.ConnectionSpec
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.TlsVersion
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.IOException
import java.security.KeyStore
import java.security.MessageDigest
import java.security.SecureRandom
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import java.util.Base64
import java.util.concurrent.TimeUnit
import javax.net.ssl.SSLContext
import javax.net.ssl.TrustManager
import javax.net.ssl.X509TrustManager

class ApiException(
    message: String,
    val code: String? = null,
    val httpStatus: Int = 0,
) : Exception(message) {
    val unauthorized: Boolean get() = httpStatus == 401
}

private class PinnedTrustManager(private val expectedPin: ByteArray) : X509TrustManager {
    override fun checkServerTrusted(chain: Array<out X509Certificate>?, authType: String?) {
        val leaf = chain?.firstOrNull() ?: throw CertificateException("empty certificate chain")
        leaf.checkValidity()
        val digest = MessageDigest.getInstance("SHA-256").digest(leaf.publicKey.encoded)
        if (!MessageDigest.isEqual(digest, expectedPin)) {
            throw CertificateException("certificate pin mismatch")
        }
    }

    override fun checkClientTrusted(chain: Array<out X509Certificate>?, authType: String?) {
        throw CertificateException("client certificates are not used")
    }

    override fun getAcceptedIssuers(): Array<X509Certificate> = emptyArray()
}

class ApiClient(baseUrl: String, pin: String, private val token: String = "") {
    private val base: String = baseUrl.trimEnd('/').also {
        if (it.toHttpUrlOrNull() == null) throw IllegalArgumentException("电脑地址不正确")
    }
    private val pinBytes: ByteArray = try {
        Base64.getUrlDecoder().decode(pin)
    } catch (_: IllegalArgumentException) {
        throw IllegalArgumentException("证书指纹不正确")
    }.also {
        if (it.size != 32) throw IllegalArgumentException("证书指纹不正确")
    }

    private val standard: OkHttpClient = buildClient(20)
    private val actionClient: OkHttpClient = buildClient(300)
    private val downloadClient: OkHttpClient = buildClient(60)

    private fun buildClient(readTimeoutSeconds: Long): OkHttpClient {
        val manager = PinnedTrustManager(pinBytes)
        val context = SSLContext.getInstance("TLS")
        context.init(null, arrayOf<TrustManager>(manager), SecureRandom())
        val tls = ConnectionSpec.Builder(ConnectionSpec.MODERN_TLS)
            .tlsVersions(TlsVersion.TLS_1_2, TlsVersion.TLS_1_3)
            .build()
        return OkHttpClient.Builder()
            .sslSocketFactory(context.socketFactory, manager)
            // The self-signed certificate has no hostname SAN. Its SPKI is pinned
            // from the QR code instead, which makes the hostname redundant here.
            .hostnameVerifier { _, _ -> true }
            .connectionSpecs(listOf(tls))
            .connectTimeout(8, TimeUnit.SECONDS)
            .readTimeout(readTimeoutSeconds, TimeUnit.SECONDS)
            .writeTimeout(20, TimeUnit.SECONDS)
            .callTimeout(0, TimeUnit.SECONDS)
            .retryOnConnectionFailure(false)
            .build()
    }

    private fun builder(path: String): Request.Builder {
        val request = Request.Builder()
            .url("$base$path")
            .header("Accept", "application/json")
        if (token.isNotEmpty()) request.header("Authorization", "Bearer $token")
        return request
    }

    private fun errorFrom(response: okhttp3.Response, bodyText: String): ApiException {
        val obj = try {
            JSONObject(bodyText)
        } catch (_: Exception) {
            null
        }
        val message = obj?.optString("message")?.takeIf { it.isNotBlank() }
            ?: when (response.code) {
                401 -> "连接已失效，请在电脑上重新配对。"
                403 -> "电脑端拒绝了这次请求。"
                404 -> "电脑端没有找到这项内容。"
                429 -> "尝试次数过多，请稍后再试。"
                else -> "电脑端处理失败（${response.code}）。"
            }
        val code = obj?.optString("error")?.takeIf { it.isNotBlank() }
        return ApiException(message, code, response.code)
    }

    private fun executeJson(builder: Request.Builder, client: OkHttpClient = standard): JSONObject {
        client.newCall(builder.build()).execute().use { response ->
            val text = response.body?.string().orEmpty()
            if (!response.isSuccessful) throw errorFrom(response, text)
            if (text.isBlank()) return JSONObject()
            return try {
                JSONObject(text)
            } catch (_: Exception) {
                throw ApiException("电脑端返回了无法识别的数据。", "bad_response", response.code)
            }
        }
    }

    fun pair(code: String, deviceId: String, deviceName: String): PairResponse {
        val body = JSONObject()
            .put("code", code)
            .put("device_id", deviceId)
            .put("device_name", deviceName)
            .toString()
            .toRequestBody(JSON_MEDIA_TYPE)
        val request = builder("/api/v1/pair").post(body)
        val json = executeJson(request)
        val server = json.optJSONObject("server")
        return PairResponse(
            token = json.optString("token"),
            hostName = server?.optString("host_name").orEmpty(),
            serverName = server?.optString("name", "QQ Bots Launcher").orEmpty().ifBlank { "QQ Bots Launcher" },
            serverVersion = server?.optString("version").orEmpty(),
        )
    }

    fun info(): ServerInfo {
        val json = executeJson(builder("/api/v1/info").get())
        return ServerInfo(
            name = json.optString("name", "QQ Bots Launcher"),
            version = json.optString("version"),
            hostName = json.optString("host_name"),
        )
    }

    fun services(): List<RemoteService> {
        val json = executeJson(builder("/api/v1/services").get())
        val array = json.optJSONArray("services") ?: return emptyList()
        val result = ArrayList<RemoteService>(array.length())
        for (i in 0 until array.length()) {
            val item = array.optJSONObject(i) ?: continue
            result.add(
                RemoteService(
                    id = item.optString("id"),
                    title = item.optString("title"),
                    state = item.optString("state", "error"),
                    installed = item.optBoolean("installed"),
                    ready = item.optBoolean("ready"),
                    port = item.optInt("port"),
                    pid = if (item.isNull("pid")) null else item.optInt("pid"),
                    memoryMb = if (item.isNull("memory_mb")) null else item.optDouble("memory_mb"),
                    uptimeSeconds = if (item.isNull("uptime_seconds")) null else item.optLong("uptime_seconds"),
                    message = item.optString("message"),
                ),
            )
        }
        return result
    }

    fun serviceAction(kind: String, action: String, allowExternal: Boolean) {
        val body = JSONObject().put("allow_external", allowExternal).toString().toRequestBody(JSON_MEDIA_TYPE)
        executeJson(
            builder("/api/v1/services/$kind/$action").post(body),
            actionClient,
        )
    }

    fun logs(kind: String, tail: Int = 200): List<String> {
        val safeTail = tail.coerceIn(1, 500)
        val json = executeJson(builder("/api/v1/services/$kind/logs?tail=$safeTail").get())
        val array = json.optJSONArray("lines") ?: return emptyList()
        val lines = ArrayList<String>(array.length())
        for (i in 0 until array.length()) lines.add(array.optString(i))
        return lines
    }

    @Throws(IOException::class, ApiException::class)
    fun downloadApk(destination: File) {
        destination.parentFile?.mkdirs()
        val temp = File(destination.parentFile, destination.name + ".part")
        val request = builder("/api/v1/apk").get().build()
        try {
            downloadClient.newCall(request).execute().use { response ->
                if (!response.isSuccessful) {
                    throw errorFrom(response, response.body?.string().orEmpty())
                }
                val body = response.body ?: throw ApiException("电脑端没有返回安装包。", "empty_body", response.code)
                temp.outputStream().use { output ->
                    body.byteStream().use { input -> input.copyTo(output) }
                }
            }
            if (destination.exists()) destination.delete()
            if (!temp.renameTo(destination)) {
                temp.copyTo(destination, overwrite = true)
                temp.delete()
            }
        } catch (error: Exception) {
            temp.delete()
            throw error
        }
    }

    companion object {
        private val JSON_MEDIA_TYPE = "application/json; charset=utf-8".toMediaType()
    }
}
