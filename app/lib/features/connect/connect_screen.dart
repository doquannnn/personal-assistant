import 'package:flutter/material.dart';

import '../../theme/tokens.dart';
import '../../theme/typography.dart';
import '../../widgets/bolt_mark.dart';

/// One-field screen asking for the Hermes `API_SERVER_KEY`.
/// Shown on first launch and whenever the server answers 401.
class ConnectScreen extends StatefulWidget {
  const ConnectScreen({super.key, required this.onSubmit, this.rejected = false});

  final Future<void> Function(String key) onSubmit;
  final bool rejected;

  @override
  State<ConnectScreen> createState() => _ConnectScreenState();
}

class _ConnectScreenState extends State<ConnectScreen> {
  final _controller = TextEditingController();
  bool _obscure = true;

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  void _submit() {
    final key = _controller.text.trim();
    if (key.isNotEmpty) widget.onSubmit(key);
  }

  @override
  Widget build(BuildContext context) {
    final p = context.palette;
    return Scaffold(
      backgroundColor: p.canvas,
      body: SafeArea(
        child: Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(AppSpacing.s24),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 420),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  BoltMark(size: 40, color: p.mark),
                  const SizedBox(height: AppSpacing.s24),
                  Text('Kết nối trợ lý',
                      style: AppType.heading.copyWith(color: p.textPrimary)),
                  const SizedBox(height: AppSpacing.s8),
                  Text(
                    widget.rejected
                        ? 'Máy chủ từ chối key hiện tại. Nhập lại API key.'
                        : 'Nhập API key của máy chủ (API_SERVER_KEY). Key chỉ lưu trên thiết bị này.',
                    style: AppType.body.copyWith(color: p.textMuted),
                  ),
                  const SizedBox(height: AppSpacing.s24),
                  Container(
                    padding: const EdgeInsets.symmetric(horizontal: AppSpacing.s16),
                    decoration: BoxDecoration(
                      color: p.surface,
                      borderRadius: BorderRadius.circular(AppRadius.md),
                      boxShadow: p.ring,
                    ),
                    child: Row(
                      children: [
                        Expanded(
                          child: TextField(
                            controller: _controller,
                            autofocus: true,
                            obscureText: _obscure,
                            autocorrect: false,
                            enableSuggestions: false,
                            onSubmitted: (_) => _submit(),
                            style: AppType.monoSmall.copyWith(color: p.textPrimary),
                            decoration: InputDecoration(
                              border: InputBorder.none,
                              hintText: 'API key',
                              hintStyle: AppType.body.copyWith(color: p.textFaint),
                            ),
                          ),
                        ),
                        IconButton(
                          tooltip: _obscure ? 'Hiện key' : 'Ẩn key',
                          onPressed: () => setState(() => _obscure = !_obscure),
                          icon: Icon(
                            _obscure ? Icons.visibility_outlined : Icons.visibility_off_outlined,
                            color: p.textMuted,
                          ),
                        ),
                      ],
                    ),
                  ),
                  const SizedBox(height: AppSpacing.s16),
                  SizedBox(
                    width: double.infinity,
                    height: AppSpacing.s44,
                    child: FilledButton(
                      style: FilledButton.styleFrom(
                        backgroundColor: p.inverted,
                        foregroundColor: p.onInverted,
                        shape: RoundedRectangleBorder(
                            borderRadius: BorderRadius.circular(AppRadius.md)),
                      ),
                      onPressed: _submit,
                      child: Text('Kết nối', style: AppType.bodyStrong),
                    ),
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}
