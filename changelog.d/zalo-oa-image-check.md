---
bump: patch
title: Zalo OA posts check images before sending
---
## vi
### Sửa lỗi
- Trước khi đăng bài viết hoặc bài video lên Zalo OA, Javis kiểm từng link ảnh (bìa, ảnh trong bài, ảnh đại diện video) và dừng ngay nếu ảnh là PNG, nặng hơn 1 MB hoặc không mở được, kèm hướng dẫn đổi sang JPG. Ảnh PNG khoảng 2 MB trước đây làm Zalo trả lỗi -200 exchangeToken mà không nói rõ lý do; lỗi này giờ cũng có gợi ý cách sửa.

## en
### Fixed
- Before publishing an article or video post on a Zalo OA, Javis checks every image link (cover, body images, video avatar) and stops early when one is a PNG, larger than 1 MB or unreachable, with a hint to convert it to JPG. PNG images of about 2 MB used to make Zalo answer -200 exchangeToken with no explanation; that error now carries a fix hint too.
