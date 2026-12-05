---
bump: patch
title: javis_improve edits Javis's code on this install's fork
---
## vi
### Sửa lỗi
- **`javis_improve` trỏ mã nguồn Javis về fork `hieuvv189/javis-os`.** Trước đây nó ghi cứng repo gốc, nơi máy này không có quyền ghi, nên sửa code Javis qua công cụ luôn bị chặn. Muốn trỏ repo khác thì đặt biến môi trường `JAVIS_SOURCE_REPO` (dạng `chủ/tên`).
- Bước việc nhóm không tự sửa code hay mở PR: nó ghi đề xuất sửa (file, đổi gì, vì sao) để chủ nhờ Javis Core làm trong chat web.

## en
### Fixed
- **`javis_improve` points Javis's code at the fork `hieuvv189/javis-os`.** It used to hardcode the upstream repo, which this install cannot write to, so editing Javis's code through the tool was always blocked. Set `JAVIS_SOURCE_REPO` (`owner/name`) to point elsewhere.
- A team step never edits code or opens a PR itself: it writes the proposed fix (files, what to change, why) for the owner to have Javis Core apply in a web chat.
