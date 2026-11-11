import 'package:flutter/painting.dart';

/// Two families only: Geist Sans for reading, Geist Mono for stamping.
/// Both are bundled as variable fonts so the signature 450 weight works.
abstract final class AppType {
  static const sans = 'Geist';
  static const mono = 'GeistMono';

  static const _features = [
    FontFeature.disable('calt'),
    FontFeature.enable('rlig'),
    FontFeature('ss11'),
  ];

  static TextStyle _sans(double size, double weight,
          {double height = 1.5, double tracking = 0}) =>
      TextStyle(
        fontFamily: sans,
        fontSize: size,
        height: height,
        letterSpacing: tracking,
        fontWeight: _nearest(weight),
        fontVariations: [FontVariation.weight(weight)],
        fontFeatures: _features,
      );

  static FontWeight _nearest(double w) =>
      FontWeight.values[((w / 100).round() - 1).clamp(0, 8)];

  /// 64 / 1.0 / -0.06em — hero only.
  static final display = _sans(64, 450, height: 1, tracking: -3.84);

  /// 56 / 1.0 / -0.06em
  static final headingLg = _sans(56, 450, height: 1, tracking: -3.36);

  /// Screen titles on mobile ("Conversations"): 40 / 1.0 / -0.06em.
  static final title = _sans(40, 450, height: 1, tracking: -2.4);

  /// 30 / 1.1 / -0.05em
  static final heading = _sans(30, 450, height: 1.1, tracking: -1.5);

  // — Siri-style list: heavy large title, bold grey section headers, bold row
  //   titles over a 2-line medium preview. Tracking is near-neutral (not the
  //   tight -0.06em of the display styles) so the heavy weights stay legible.

  /// Large screen title ("Hội thoại"): 42 / 1.1 / black.
  static final largeTitle = _sans(42, 900, height: 1.1, tracking: -1.2);

  /// Section header ("Hôm nay", "Tháng 10"): 23 / extra-bold, coloured faint by caller.
  static final sectionHeader = _sans(23, 800, height: 1.25, tracking: -0.4);

  /// Row title in a list: 20 / extra-bold.
  static final rowTitle = _sans(20, 800, height: 1.3, tracking: -0.35);

  /// Row preview under [rowTitle]: 18 / medium, coloured muted by caller.
  static final rowPreview = _sans(18, 500, height: 1.35, tracking: -0.15);

  /// Chat message text (both sides): 18 / medium, same voice as [rowPreview].
  static final message = _sans(18, 500, height: 1.45, tracking: -0.15);

  /// Small bold label (chat top bar, "Trợ lý · 21:07", chips): 15 / bold.
  static final label = _sans(15, 700, height: 1.3, tracking: -0.1);

  static final bodyLg = _sans(17, 400, height: 1.5);
  static final body = _sans(16, 400, height: 1.5);
  static final bodyStrong = _sans(16, 500, height: 1.4, tracking: -0.2);
  static final small = _sans(14, 400, height: 1.43);
  static final caption = _sans(13, 400, height: 1.54);

  /// Mono eyebrow: 11 / uppercase / 0.071em. Callers uppercase the text.
  static final eyebrow = TextStyle(
    fontFamily: mono,
    fontSize: 11,
    height: 1.5,
    letterSpacing: 11 * 0.071,
    fontWeight: FontWeight.w400,
    fontVariations: const [FontVariation('wght', 400)],
    fontFeatures: _features,
  );

  static final monoSmall = TextStyle(
    fontFamily: mono,
    fontSize: 12,
    height: 1.6,
    fontVariations: const [FontVariation('wght', 400)],
    fontFeatures: _features,
  );
}
