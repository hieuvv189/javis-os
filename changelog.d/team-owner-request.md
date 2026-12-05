---
bump: patch
title: Preserve verified owner requests in team improvement steps
---
## vi
### Sửa lỗi
- Việc cải tiến được giao trong nhóm giữ được nguồn yêu cầu của chủ qua từng bước. Nguồn giả, phân công đã đổi và lượt đã kết thúc không được dùng quyền cũ.

## en
### Fixed
- Team improvement jobs retain the owner's request across assigned steps. Forged origins, changed assignments and ended turns cannot reuse authorization.
