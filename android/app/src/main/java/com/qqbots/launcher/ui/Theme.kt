package com.qqbots.launcher.ui

import android.app.Activity
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.SideEffect
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.luminance
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp
import androidx.core.view.WindowCompat

private val LightColors = lightColorScheme(
    primary = Color(0xFFC63E49),
    onPrimary = Color(0xFFFFFFFF),
    primaryContainer = Color(0xFFFBEAEC),
    onPrimaryContainer = Color(0xFF5A121A),
    secondary = Color(0xFF6C5A5D),
    onSecondary = Color(0xFFFFFFFF),
    secondaryContainer = Color(0xFFF2DDE0),
    onSecondaryContainer = Color(0xFF2B1518),
    tertiary = Color(0xFF2563A8),
    onTertiary = Color(0xFFFFFFFF),
    tertiaryContainer = Color(0xFFEAF2FB),
    onTertiaryContainer = Color(0xFF12345E),
    background = Color(0xFFF4F5F7),
    onBackground = Color(0xFF1F2329),
    surface = Color(0xFFFFFFFF),
    onSurface = Color(0xFF1F2329),
    surfaceVariant = Color(0xFFF2F3F6),
    onSurfaceVariant = Color(0xFF5F6673),
    outline = Color(0xFFC5CAD3),
    outlineVariant = Color(0xFFE3E5EA),
    error = Color(0xFFB3261E),
    onError = Color(0xFFFFFFFF),
    errorContainer = Color(0xFFFDECEA),
    onErrorContainer = Color(0xFF6E1610),
)

private val DarkColors = darkColorScheme(
    primary = Color(0xFFE05D68),
    onPrimary = Color(0xFF1A0B0D),
    primaryContainer = Color(0xFF3A2227),
    onPrimaryContainer = Color(0xFFF3E6E6),
    secondary = Color(0xFFD0B8BB),
    onSecondary = Color(0xFF352729),
    secondaryContainer = Color(0xFF3A2D30),
    onSecondaryContainer = Color(0xFFF3E0E2),
    tertiary = Color(0xFF7FB2EC),
    onTertiary = Color(0xFF0E2E50),
    tertiaryContainer = Color(0xFF1F2E40),
    onTertiaryContainer = Color(0xFFD6E5F7),
    background = Color(0xFF17181D),
    onBackground = Color(0xFFEDEFF3),
    surface = Color(0xFF22242C),
    onSurface = Color(0xFFEDEFF3),
    surfaceVariant = Color(0xFF2A2D36),
    onSurfaceVariant = Color(0xFFC5C9D3),
    outline = Color(0xFF4A4F5E),
    outlineVariant = Color(0xFF353845),
    error = Color(0xFFF07B73),
    onError = Color(0xFF3B0A07),
    errorContainer = Color(0xFF3C2021),
    onErrorContainer = Color(0xFFF7DAD8),
)

private val DarkRedColors = darkColorScheme(
    primary = Color(0xFFD94B4B),
    onPrimary = Color(0xFF1B0B0D),
    primaryContainer = Color(0xFF3A1B20),
    onPrimaryContainer = Color(0xFFF3E6E6),
    secondary = Color(0xFFD3B9BC),
    onSecondary = Color(0xFF352729),
    secondaryContainer = Color(0xFF3A2B2F),
    onSecondaryContainer = Color(0xFFF3E0E2),
    tertiary = Color(0xFF82A9D9),
    onTertiary = Color(0xFF0E2E50),
    tertiaryContainer = Color(0xFF1E2A38),
    onTertiaryContainer = Color(0xFFD6E5F7),
    background = Color(0xFF140B0D),
    onBackground = Color(0xFFF3E6E6),
    surface = Color(0xFF211316),
    onSurface = Color(0xFFF3E6E6),
    surfaceVariant = Color(0xFF2A181C),
    onSurfaceVariant = Color(0xFFD3B9BC),
    outline = Color(0xFF5A3037),
    outlineVariant = Color(0xFF3B2025),
    error = Color(0xFFF07D7D),
    onError = Color(0xFF3B0A07),
    errorContainer = Color(0xFF3E1F22),
    onErrorContainer = Color(0xFFF7DAD8),
)

private val AppTypography = Typography(
    titleLarge = TextStyle(fontSize = 26.sp, lineHeight = 32.sp, fontWeight = FontWeight.Bold),
    titleMedium = TextStyle(fontSize = 17.sp, lineHeight = 24.sp, fontWeight = FontWeight.SemiBold),
    bodyLarge = TextStyle(fontSize = 16.sp, lineHeight = 25.sp),
    bodyMedium = TextStyle(fontSize = 14.5.sp, lineHeight = 22.sp),
    bodySmall = TextStyle(fontSize = 13.sp, lineHeight = 20.sp),
    labelLarge = TextStyle(fontSize = 14.sp, lineHeight = 20.sp, fontWeight = FontWeight.SemiBold),
)

@Composable
fun LauncherTheme(themeName: String, content: @Composable () -> Unit) {
    val systemDark = isSystemInDarkTheme()
    val colors = when (themeName) {
        "light" -> LightColors
        "dark" -> DarkColors
        "darkred" -> DarkRedColors
        else -> if (systemDark) DarkColors else LightColors
    }
    val dark = themeName == "dark" || themeName == "darkred" || (themeName == "system" && systemDark)
    val view = LocalView.current
    if (!view.isInEditMode) {
        SideEffect {
            val window = (view.context as? Activity)?.window ?: return@SideEffect
            val controller = WindowCompat.getInsetsController(window, view)
            controller.isAppearanceLightStatusBars = !dark
            controller.isAppearanceLightNavigationBars = !dark
        }
    }
    MaterialTheme(
        colorScheme = colors,
        typography = AppTypography,
        content = content,
    )
}

val StatusSuccess: Color @Composable get() = if (isDarkTheme()) Color(0xFF7CC79A) else Color(0xFF19734B)
val StatusWarning: Color @Composable get() = if (isDarkTheme()) Color(0xFFE2A854) else Color(0xFF9A5708)
val StatusDanger: Color @Composable get() = if (isDarkTheme()) Color(0xFFF07D7D) else Color(0xFFB3261E)
val StatusInfo: Color @Composable get() = if (isDarkTheme()) Color(0xFF82A9D9) else Color(0xFF2563A8)
val StatusNeutral: Color @Composable get() = MaterialTheme.colorScheme.onSurfaceVariant

@Composable
private fun isDarkTheme(): Boolean {
    val background = MaterialTheme.colorScheme.background
    return background.luminance() < 0.5f
}
