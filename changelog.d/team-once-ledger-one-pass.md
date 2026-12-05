---
bump: patch
title: The once-only ledger lets a held call through only once, so a child task still gets BUSY
---
## vi
### Sửa lỗi
- **Sổ "làm đúng một lần" chỉ cho lớp trong của cùng một lời gọi chạy thẳng đúng một lần.** Bản trước cho mọi lời gọi trùng nằm bên trong chạy thẳng, nên một việc con tạo ra trong lúc gọi, hoặc gọi lồng lần hai, có thể làm thao tác hai lần. Giờ lượt chạy thẳng dùng xong là hết; việc con và lần gọi thứ hai nhận thông báo "đang được gọi ở nhánh khác" như bình thường.

## en
### Fixed
- **The once-only ledger now lets the inner record of the same call through exactly once.** The previous version let every repeat call nested inside run straight through, so a child task created during the call, or a second nested call, could perform the action twice. The pass is now spent on first use; the child task and the second call get the normal "already being called in another branch" answer.
