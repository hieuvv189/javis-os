---
bump: patch
title: A team step's full-level plugin tool no longer answers BUSY on its first call
---
## vi
### Sửa lỗi
- **Bước việc nhóm gọi tool plugin mức cao nhất không còn bị báo "đang được gọi ở một nhánh khác" ngay lần đầu.** Sổ "làm đúng một lần" ghi cùng một lời gọi hai lớp lồng nhau (ở hub và ở plugin) nên lớp trong tưởng là nhánh khác. Giờ lớp trong nhận ra chính lời gọi đó và chạy thẳng; hai nhánh song song thật vẫn bị chặn như cũ.

## en
### Fixed
- **A team step calling a full-level plugin tool no longer gets "already being called in another branch" on its first call.** The once-only ledger recorded the same call twice, nested (in the hub and in the plugin host), so the inner record took it for another branch. The inner record now knows its own call and runs straight through; two real parallel branches are still stopped as before.
