package com.karanhunt.zonecontrol.ui.theme

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight

/** Status colours used across screens (same in light and dark). */
object StatusColors {
    val on = Color(0xFFF59E0B)       // appliance ON / zone occupied
    val ok = Color(0xFF16A34A)
    val warn = Color(0xFFD97706)
    val bad = Color(0xFFDC2626)
}

// Same palette as the Windows setup app (slate + blue).
private val Light = lightColorScheme(
    primary = Color(0xFF2563EB), onPrimary = Color.White,
    primaryContainer = Color(0xFFDBEAFE), onPrimaryContainer = Color(0xFF1E3A8A),
    secondary = Color(0xFF475569), background = Color(0xFFF4F6F9), onBackground = Color(0xFF0F172A),
    surface = Color(0xFFF4F6F9), onSurface = Color(0xFF0F172A),
    surfaceVariant = Color(0xFFE2E8F0), onSurfaceVariant = Color(0xFF475569),
    surfaceContainerLow = Color.White, surfaceContainer = Color.White,
    surfaceContainerHigh = Color(0xFFEEF2F7), surfaceContainerHighest = Color(0xFFE8EDF4),
    secondaryContainer = Color(0xFFDBEAFE), onSecondaryContainer = Color(0xFF1E3A8A),
    outlineVariant = Color(0xFFCBD5E1),
)
private val Dark = darkColorScheme(
    primary = Color(0xFF60A5FA), onPrimary = Color(0xFF0B1220),
    primaryContainer = Color(0xFF1E3A8A), onPrimaryContainer = Color(0xFFDBEAFE),
    secondary = Color(0xFF94A3B8), background = Color(0xFF0B1220), onBackground = Color(0xFFE2E8F0),
    surface = Color(0xFF0B1220), onSurface = Color(0xFFE2E8F0),
    surfaceVariant = Color(0xFF1E293B), onSurfaceVariant = Color(0xFF94A3B8),
    surfaceContainerLow = Color(0xFF111A2E), surfaceContainer = Color(0xFF111A2E),
    surfaceContainerHigh = Color(0xFF16213A), surfaceContainerHighest = Color(0xFF1B2742),
    secondaryContainer = Color(0xFF1E3A8A), onSecondaryContainer = Color(0xFFDBEAFE),
    outlineVariant = Color(0xFF334155),
)

@Composable
fun ZoneTheme(content: @Composable () -> Unit) {
    val base = Typography()
    MaterialTheme(
        colorScheme = if (isSystemInDarkTheme()) Dark else Light,
        typography = base.copy(
            titleLarge = base.titleLarge.copy(fontWeight = FontWeight.Bold),
            titleMedium = base.titleMedium.copy(fontWeight = FontWeight.SemiBold),
        ),
        content = content,
    )
}
