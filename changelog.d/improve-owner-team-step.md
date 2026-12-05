---
bump: patch
title: javis_improve accepts team steps of jobs the owner asked for
---
## vi
### Sửa lỗi
- **`javis_improve` không còn từ chối bước việc nhóm mà chủ đã yêu cầu.** Trước đây mọi lượt trong nhóm bị coi là "không phải chủ", nên việc chủ giao trong nhóm (vd sửa một trợ lý) luôn bị chặn. Giờ máy tự lần việc đó về đúng tin chủ đã viết trong nhóm: chủ giao, thành viên mở việc khi trả lời chủ, hoặc trưởng nhóm mở việc trong lượt trả lời chủ. Lần được thì bước có công cụ của việc đó được sửa như chủ yêu cầu.
- Việc từ đề xuất của trợ lý, từ Auto, từ mandate, hay từ tin không phải của chủ vẫn bị từ chối như cũ. Lượt nhóm vẫn không được coi là chủ ở chỗ khác (giao việc cho nhóm, bài học, thử cải tiến).

## en
### Fixed
- **`javis_improve` no longer refuses a team step of a job the owner asked for.** Every team turn used to count as "not the owner", so a job the owner gave in a team (such as fixing an assistant) was always blocked. The host now traces the job back to the message the owner wrote in that team: the owner assigned it, a member opened it answering the owner, or the leader opened it in its reply to the owner. When that holds, the job's tool steps may make the change.
- Jobs from an assistant's proposal, Auto, a mandate or a message the owner did not write are still refused. Team turns still do not count as the owner anywhere else (team dispatch, lessons, improvement trials).
