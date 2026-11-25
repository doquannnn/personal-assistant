# app/ — Flutter 3.47.9, Dart 3.13.7

Dependency (bản ghim ở `pubspec.lock`): `http`, `shared_preferences`, `image_picker` (ảnh: camera/thư
viện; trên web resize bằng canvas), `crypto` (sha256 ghép ảnh đã gửi với transcript),
`flutter_markdown_plus`, `url_launcher`, `cupertino_icons`, lint `flutter_lints` 6.
Ảnh: picker web giữ nguyên định dạng gốc khi resize, mà llama.cpp chỉ đọc JPEG/PNG/GIF, nên
`data/image_format.dart` vẽ lại WebP/HEIC/… thành PNG trước khi gửi. Safari iOS luôn hiện sheet
riêng (Photo Library / Take Photo / Choose File) cho input file, web không mở thẳng thư viện được:
trên iOS web nút + gọi picker ngay, không hiện menu của app.
Thêm gói: `./dc run --rm flutter flutter pub add <gói>` (ghi `pubspec.lock`); không sửa tay
`pubspec.lock`. Script build dùng `flutter pub get --enforce-lockfile`.

Tra cứu: hướng dẫn và breaking changes ở
`../docs-index/raw/flutter@3.47.9/sites/docs/src/content/` (mục lục theo bản:
`release/breaking-changes/index.md`). Chữ ký hàm: MCP `dart` hoặc đọc
`~/flutter/packages/flutter/lib/src/`.

## Điều cần nhớ ở bản này (đã đối chiếu docs)

- **Màu**: dùng `Color.withValues(alpha: ...)` (code đang dùng), không dùng `withOpacity`.
- **Font biến thiên (Geist)**: từ 3.41, `fontWeight` tự đặt trục `wght`; không cần
  `FontVariation('wght', ...)` kèm theo nữa. `theme/typography.dart` còn đặt `fontVariations` thủ công,
  giữ đồng bộ với `fontWeight` nếu sửa. `FontWeight` nhận số nguyên bất kỳ 1–1000.
- **`describeEnum` đã bị xoá** (3.47): dùng `enumValue.name`.
- **`IconData` là `final`** (3.44): không kế thừa/implement.
- **`cacheExtent` / `cacheExtentStyle` deprecated** (3.44), `onReorder` deprecated (3.44):
  đọc `scroll-cache-extent.md`, `deprecate-onreorder-callback.md` trước khi dùng.
- **SnackBar có action không tự đóng** (3.38).
- **`ListView.separated`**: `findChildIndexCallback` → `findItemIndexCallback` (3.41).
- **`$FLUTTER_ROOT/version` không còn** (3.35): đọc `bin/cache/flutter.version.json`.

## Sắp tới: Flutter 3.50

`package:flutter/material.dart` và `cupertino.dart` bị deprecated chính thức ở 3.50, thay bằng
gói `material_ui` / `cupertino_ui` trên pub.dev (bản 1.0 có từ 3.47, giống hệt code trong SDK).
Phần lớn file UI import `package:flutter/material.dart`. Chưa cần đổi; khi nâng lên 3.50 đọc
`release/breaking-changes/material-ui-and-cupertino-ui.md` rồi chuyển một lượt.

## Build

- Web release: `flutter build web --release` (bản chính build trong image `pa-web`, `infra/docker/flutter.Dockerfile`).
- UI không cần server: `flutter run -d web-server --dart-define=MOCK=true` (client giả lập).
- Chỉ web, `analyze`, `test` là chạy được trên máy Linux này; iOS cần macOS.
- `analysis_options.yaml` loại trừ `build/`, `android/`, `ios/`, `web/`, `linux/`.
