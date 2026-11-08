import 'package:flutter/material.dart';

/// Design tokens — Vercel-style "typeset terminal on white paper".
/// Monochrome only: the single chromatic note is [terminalGreen].
abstract final class AppColors {
  static const paperWhite = Color(0xFFFAFAFA);
  static const pureWhite = Color(0xFFFFFFFF);
  static const hairline = Color(0xFFEBEBEB);
  static const ash = Color(0xFFC9C9C9);
  static const smoke = Color(0xFFA8A8A8);
  static const graphite = Color(0xFF8F8F8F);
  static const slate = Color(0xFF7D7D7D);
  static const stone = Color(0xFF666666);
  static const charcoal = Color(0xFF4D4D4D);
  static const obsidian = Color(0xFF171717);
  static const carbon = Color(0xFF000000);
  static const terminalGreen = Color(0xFF297A3A);
}

abstract final class AppSpacing {
  static const s4 = 4.0;
  static const s6 = 6.0;
  static const s8 = 8.0;
  static const s12 = 12.0;
  static const s14 = 14.0;
  static const s16 = 16.0;
  static const s20 = 20.0;
  static const s24 = 24.0;
  static const s32 = 32.0;
  static const s40 = 40.0;
  static const s44 = 44.0;
}

abstract final class AppRadius {
  static const nav = 2.0;
  static const md = 6.0; // cards, buttons
  static const pill = 9999.0;
}

/// Semantic palette resolved per brightness. Light is the canonical theme;
/// dark flips the value scale (canvas ↔ obsidian) and keeps 0% colourfulness.
@immutable
class Palette extends ThemeExtension<Palette> {
  const Palette({
    required this.canvas,
    required this.surface,
    required this.inverted,
    required this.onInverted,
    required this.hairline,
    required this.textPrimary,
    required this.textBody,
    required this.textMuted,
    required this.textFaint,
    required this.mark,
    required this.accent,
  });

  final Color canvas; // level 0
  final Color surface; // level 1 (cards, inputs)
  final Color inverted; // level 2 (filled buttons, user bubbles)
  final Color onInverted;
  final Color hairline;
  final Color textPrimary;
  final Color textBody;
  final Color textMuted;
  final Color textFaint;
  final Color mark; // brand glyph — pure black/white only
  final Color accent;

  static const light = Palette(
    canvas: AppColors.paperWhite,
    surface: AppColors.pureWhite,
    inverted: AppColors.obsidian,
    onInverted: AppColors.pureWhite,
    hairline: AppColors.hairline,
    textPrimary: AppColors.obsidian,
    textBody: AppColors.charcoal,
    textMuted: AppColors.stone,
    textFaint: AppColors.smoke,
    mark: AppColors.carbon,
    accent: AppColors.terminalGreen,
  );

  static const dark = Palette(
    canvas: Color(0xFF0A0A0A),
    surface: AppColors.obsidian,
    inverted: AppColors.paperWhite,
    onInverted: AppColors.obsidian,
    hairline: Color(0xFF2E2E2E),
    textPrimary: Color(0xFFEDEDED),
    textBody: AppColors.smoke,
    textMuted: AppColors.graphite,
    textFaint: AppColors.stone,
    mark: AppColors.pureWhite,
    accent: Color(0xFF4BBE60),
  );

  /// Vercel double-ring hairline: inset 1px ring + outer canvas ring.
  List<BoxShadow> get ring => [
        BoxShadow(color: hairline, spreadRadius: 1),
      ];

  @override
  Palette copyWith() => this;

  @override
  Palette lerp(Palette? other, double t) {
    if (other == null) return this;
    Color l(Color a, Color b) => Color.lerp(a, b, t)!;
    return Palette(
      canvas: l(canvas, other.canvas),
      surface: l(surface, other.surface),
      inverted: l(inverted, other.inverted),
      onInverted: l(onInverted, other.onInverted),
      hairline: l(hairline, other.hairline),
      textPrimary: l(textPrimary, other.textPrimary),
      textBody: l(textBody, other.textBody),
      textMuted: l(textMuted, other.textMuted),
      textFaint: l(textFaint, other.textFaint),
      mark: l(mark, other.mark),
      accent: l(accent, other.accent),
    );
  }
}

extension PaletteX on BuildContext {
  Palette get palette => Theme.of(this).extension<Palette>()!;
}
