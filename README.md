<p align="center">
  <img src="static/favicon.png" width="96" alt="Rebecca Vload logo">
</p>

# Rebecca Vload — ดาวน์โหลด MP4 / MP3 จาก YouTube, Facebook, TikTok

![ตัวอย่างหน้าเว็บ Rebecca Vload](docs/screenshot.png)

## วิธีใช้
1. ดับเบิลคลิก `run.bat` (ครั้งแรกจะติดตั้งแพ็กเกจให้เอง) เบราว์เซอร์จะเปิด http://127.0.0.1:5000
2. วางลิงก์ (หรือกดปุ่ม **วาง**) เลือก **วิดีโอ** (MP4) หรือ **เสียง** (MP3) แล้วกด → ไฟล์จะโหลดให้ทันที
3. ปรับความละเอียดวิดีโอ / bitrate MP3 ได้ที่เมนู **ตั้งค่า**

## สถาปัตยกรรม

```
Browser (static/index.html)
   │  1. POST /api/download  → สร้างงาน (job_id) ทำงานใน background thread
   │  2. GET  /api/jobs/:id  → poll ความคืบหน้าทุก 1 วินาที
   │  3. GET  /api/files/:id → ดาวน์โหลดไฟล์ที่เสร็จแล้ว
   │  (POST /api/info        → ดึงชื่อ/ปก/ความละเอียด — มีไว้ แต่หน้าเว็บปัจจุบันไม่ได้ใช้)
   ▼
Flask (app.py)
   ├─ ตรวจโดเมน: youtube.com, youtu.be, facebook.com, fb.watch, tiktok.com
   ├─ yt-dlp      : ดึงข้อมูล + ดาวน์โหลด
   ├─ ffmpeg      : รวมภาพ+เสียงเป็น MP4 / แปลงเป็น MP3 (จาก imageio-ffmpeg)
   ├─ Semaphore   : จำกัดงานพร้อมกัน 3 งาน
   └─ Cleanup     : ลบไฟล์ใน downloads/ ที่เก่ากว่า 1 ชั่วโมง
```

| โหมด | การเลือก format |
|------|----------------|
| MP4  | วิดีโอดีที่สุด ≤ ความละเอียดที่เลือก + เสียง m4a → รวมเป็น .mp4 |
| MP3  | เสียงดีที่สุด → แปลงเป็น MP3 ตาม bitrate (128–320 kbps) |

## ตั้งค่า
- `PORT` — พอร์ต (ค่าเริ่มต้น 5000)
- `FFMPEG_PATH` — ใช้ ffmpeg ของตัวเองแทนตัวที่มากับแพ็กเกจ
- แก้ `FILE_TTL_SECONDS`, `MAX_CONCURRENT` ใน `app.py`
- ช่องทางสนับสนุน (PromptPay / Ko-fi ฯลฯ) แก้ที่ตัวแปร `SUPPORT` ใน `static/index.html`

## หมายเหตุ
- ถ้าเว็บต้นทางเปลี่ยนระบบจนโหลดไม่ได้ ให้อัปเดต: `.venv\Scripts\python -m pip install -U yt-dlp`
- วิดีโอ Facebook/TikTok ที่เป็นส่วนตัวหรือต้องล็อกอินจะโหลดไม่ได้
- ใช้กับคอนเทนต์ที่คุณมีสิทธิ์ดาวน์โหลดเท่านั้น
