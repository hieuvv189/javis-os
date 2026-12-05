---
bump: patch
title: Team steps cannot attach Javis's code and stop writing once their job is cancelled
---
## vi
### Sửa lỗi
- **Bước việc nhóm không gắn được mã nguồn Javis, kể cả khi tự điền mã phiên chat web của chủ.** Trước đây rào chỉ chặn khi lượt nhóm thiếu mã phiên. Giờ mọi lượt nhóm gọi `javis_improve op=source` đều nhận hướng dẫn ghi đề xuất sửa cho chủ.
- **Việc nhóm bị huỷ hay giao lại giữa chừng thì bước đang chạy không ghi tiếp được.** `javis_improve` hỏi lại ngay trước mỗi lần ghi: việc còn chạy, đúng phiên bản giao, thành viên còn trong nhóm. Không trả lời được thì từ chối.

## en
### Fixed
- **A team step can no longer attach Javis's code, even by naming the owner's web chat id.** The guard used to stop only team turns without a session id. Every team turn calling `javis_improve op=source` now gets the instruction to write a proposed fix for the owner.
- **A team step whose job is cancelled or reassigned while it runs stops writing.** `javis_improve` asks again right before each write whether the job is still running at the step's revision with the member still on the team, and refuses when it cannot tell.
