import 'package:flutter/material.dart';
import 'package:image_picker/image_picker.dart';

import '../../theme/tokens.dart';
import '../../theme/typography.dart';
import '../../widgets/primitives.dart';

/// Siri-style attach menu: a rounded card that grows out of the + button,
/// listing where a photo can come from. Resolves to the chosen source, or
/// null when dismissed.
Future<ImageSource?> showAttachMenu(BuildContext context, {required Rect anchor}) =>
    Navigator.of(context).push(_AttachMenuRoute(anchor: anchor));

class _AttachMenuRoute extends PopupRoute<ImageSource> {
  _AttachMenuRoute({required this.anchor});

  /// The + button, in global coordinates.
  final Rect anchor;

  @override
  Color? get barrierColor => null;
  @override
  bool get barrierDismissible => true;
  @override
  String? get barrierLabel => 'Đóng';
  @override
  Duration get transitionDuration => const Duration(milliseconds: 220);
  @override
  Duration get reverseTransitionDuration => const Duration(milliseconds: 140);

  @override
  Widget buildPage(BuildContext context, Animation<double> a, Animation<double> b) {
    final screen = MediaQuery.sizeOf(context);
    // Card sits just above the button, left edges aligned, like Siri.
    return Stack(
      children: [
        Positioned(
          left: anchor.left,
          bottom: screen.height - anchor.top + 10,
          child: FadeTransition(
            opacity: CurvedAnimation(parent: animation!, curve: Curves.easeOut),
            child: ScaleTransition(
              alignment: Alignment.bottomLeft,
              scale: Tween(begin: 0.6, end: 1.0).animate(
                CurvedAnimation(
                  parent: animation!,
                  curve: Curves.easeOutBack,
                  reverseCurve: Curves.easeIn,
                ),
              ),
              child: const _AttachMenu(),
            ),
          ),
        ),
      ],
    );
  }
}

class _AttachMenu extends StatelessWidget {
  const _AttachMenu();

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    final dark = Theme.of(context).brightness == Brightness.dark;
    return Material(
      type: MaterialType.transparency,
      child: Container(
        width: 248,
        padding: const EdgeInsets.symmetric(vertical: 8),
        decoration: BoxDecoration(
          color: p.surface,
          borderRadius: BorderRadius.circular(28),
          border: Border.all(color: p.hairline),
          boxShadow: [
            BoxShadow(
              color: Colors.black.withValues(alpha: dark ? 0.5 : 0.10),
              blurRadius: 40,
              offset: const Offset(0, 12),
            ),
          ],
        ),
        child: const Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            _Item(icon: Icons.photo_camera_outlined, label: 'Camera', source: ImageSource.camera),
            _Item(icon: Icons.photo_library_outlined, label: 'Ảnh', source: ImageSource.gallery),
          ],
        ),
      ),
    );
  }
}

class _Item extends StatelessWidget {
  const _Item({required this.icon, required this.label, required this.source});
  final IconData icon;
  final String label;
  final ImageSource source;

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    return Semantics(
      button: true,
      label: label,
      child: Pressable(
        onTap: () => Navigator.of(context).pop(source),
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 22, vertical: 13),
          child: Row(
            children: [
              Icon(icon, size: 24, color: p.textPrimary),
              const SizedBox(width: 16),
              Text(
                label,
                style: AppType.message.copyWith(color: p.textPrimary),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
