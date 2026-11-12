import 'dart:typed_data';
import 'dart:ui' as ui;

import 'models.dart';

/// Bytes the model can read: JPEG / PNG / GIF pass through untouched,
/// anything else the platform can decode (WebP, HEIC on Safari, AVIF, BMP…)
/// is redrawn as PNG. The web picker keeps the source format when it
/// downscales, so a WebP saved from a website would otherwise reach
/// llama.cpp as WebP and fail the turn. Throws when the bytes don't decode.
Future<Uint8List> toModelImage(Uint8List bytes) async {
  if (ImageAttachment.sniffKnownMime(bytes) != null) return bytes;
  final codec = await ui.instantiateImageCodec(bytes);
  try {
    final frame = await codec.getNextFrame();
    try {
      final png = await frame.image.toByteData(format: ui.ImageByteFormat.png);
      if (png == null) throw StateError('PNG encode failed');
      return png.buffer.asUint8List();
    } finally {
      frame.image.dispose();
    }
  } finally {
    codec.dispose();
  }
}
