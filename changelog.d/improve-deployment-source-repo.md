---
bump: patch
title: Improve the configured deployment repository
---
## vi
### Sửa lỗi
- Công cụ cải tiến mã nguồn chọn đúng fork theo cấu hình triển khai và vẫn kiểm quyền ghi GitHub. Cấu hình không hợp lệ sẽ báo lỗi, không tự chuyển về kho gốc.

## en
### Fixed
- Source improvements now target the fork configured for the deployment and still require GitHub push permission. Invalid configuration fails instead of silently targeting upstream.
