---
bump: patch
title: Team plugin actions no longer block their own calls
---
## vi
### Sửa lỗi
- Thao tác plugin trong việc nhóm không còn báo bận do hai lớp chống gửi trùng cùng bọc một lời gọi. Vẫn chặn thao tác trùng thật và không tự thử lại kết quả chưa rõ.

## en
### Fixed
- Team plugin actions no longer report busy when two duplicate-protection wrappers cover the same call. Real duplicates remain blocked, and uncertain outcomes are not retried automatically.
