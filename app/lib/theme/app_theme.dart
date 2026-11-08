import 'package:flutter/material.dart';

import 'tokens.dart';
import 'typography.dart';

abstract final class AppTheme {
  static ThemeData light() => _build(Brightness.light, Palette.light);
  static ThemeData dark() => _build(Brightness.dark, Palette.dark);

  static ThemeData _build(Brightness b, Palette p) {
    final scheme = ColorScheme(
      brightness: b,
      primary: p.inverted,
      onPrimary: p.onInverted,
      secondary: p.textBody,
      onSecondary: p.surface,
      error: const Color(0xFFE5484D),
      onError: AppColors.pureWhite,
      surface: p.canvas,
      onSurface: p.textPrimary,
      outline: p.hairline,
    );
    return ThemeData(
      useMaterial3: true,
      brightness: b,
      colorScheme: scheme,
      scaffoldBackgroundColor: p.canvas,
      fontFamily: AppType.sans,
      splashFactory: NoSplash.splashFactory,
      highlightColor: Colors.transparent,
      dividerColor: p.hairline,
      textSelectionTheme: TextSelectionThemeData(
        cursorColor: p.textPrimary,
        selectionColor: p.textPrimary.withValues(alpha: 0.12),
        selectionHandleColor: p.textPrimary,
      ),
      textTheme: TextTheme(
        bodyMedium: AppType.body.copyWith(color: p.textBody),
        bodyLarge: AppType.bodyLg.copyWith(color: p.textBody),
      ),
      extensions: [p],
    );
  }
}
