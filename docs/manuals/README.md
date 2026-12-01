# คู่มือ Broadcast QC Suite v4.0

| คู่มือ | สำหรับ | เนื้อหา |
|---|---|---|
| [INSTALL_MACOS.md](INSTALL_MACOS.md) | IT / Administrator / ผู้ใช้ Mac | ติดตั้ง Web Server, Desktop App และแอป Standalone บน macOS |
| [INSTALL_WINDOWS.md](INSTALL_WINDOWS.md) | IT / Administrator / ผู้ใช้ Windows | ติดตั้ง Desktop App, แอป Standalone และ Web Server บน Windows |
| [USER_MANUAL.md](USER_MANUAL.md) | ผู้ใช้ทุกคน | ใช้งานประจำวัน: ตรวจไฟล์ อ่านผล จัดการงานที่ไม่ผ่าน ใช้แอป Standalone |
| [SETTINGS_MANUAL.md](SETTINGS_MANUAL.md) | Supervisor / Administrator | ตั้งค่าทุกหน้าจอ: เกณฑ์ QC, กฎ Pass / Fail, Metadata Rule, โฟลเดอร์, ผู้ใช้, ค่าของ Desktop และ Standalone |
| [MIGRATE_MANUAL.md](MIGRATE_MANUAL.md) | IT / Administrator | อัปเกรดเวอร์ชัน, ย้าย Server / Desktop / Standalone ไปเครื่องใหม่, สำรองและกู้คืน, ย้อนกลับเวอร์ชันเดิม |

## ระบบมี 3 ส่วน

| ส่วน | ทำหน้าที่ | ติดตั้งที่ |
|---|---|---|
| **Web Server** (หน้าเว็บหลัก) | บัญชีผู้ใช้, ค่ากลาง, ดูผล, อัปโหลด, หน้าดาวน์โหลด `/download` · รันได้ 2 แบบ: **เครื่องเดียว** (role `standalone` = ตรวจ QC เองด้วย) หรือ **Web App** (role `web` = ไม่ตรวจเอง ให้ Desktop ตรวจ) | Server 1 เครื่อง |
| **Desktop App** | ตรวจ QC จริง (Manual / Auto) ใช้บัญชีและค่ากลางของ Web App · ตรวจไฟล์ในเครื่องและบน NAS | เครื่องที่ทำงาน QC |
| **แอป QC Suite Standalone** | ผู้ใช้ตรวจไฟล์บนเครื่องตัวเอง ไม่ต้องมี Server ระหว่างใช้งาน · บอกว่าตรงมาตรฐานหรือไม่ ไม่ย้ายไฟล์ | เครื่องผู้ใช้ทั่วไป (ดาวน์โหลดจาก `/download`) |

> คำว่า **standalone** มี 2 ความหมาย: role `standalone` ของ Web Server (เครื่องเดียวทำทุกอย่าง) กับ **แอป QC Suite Standalone** ที่ติดตั้งบนเครื่องผู้ใช้ คู่มือนี้เรียกแบบแรกว่า "Server แบบเครื่องเดียว" และแบบหลังว่า "แอป Standalone"

## เลือกรูปแบบติดตั้ง

| ทีมของคุณ | ติดตั้ง |
|---|---|
| ทีมเล็ก ตรวจที่เครื่องเดียว | Server แบบเครื่องเดียว (+ แอป Standalone ให้ผู้ใช้ที่อยากเช็กไฟล์เอง) |
| หลายเครื่องช่วยกันตรวจไฟล์บน NAS | Web App 1 เครื่อง + Desktop App ทุกเครื่องตรวจ |
| ผู้ผลิตรายการ / ฝ่ายตัดต่อ อยากเช็กก่อนส่ง | แอป Standalone (ต้องมี Server ไว้สำหรับดาวน์โหลดและอัปเดตเกณฑ์) |

## เอกสารอ้างอิงทางเทคนิค

[../CONFIG.md](../CONFIG.md) (ค่าทุกตัว สร้างจากโค้ดอัตโนมัติ) · [../USAGE.md](../USAGE.md) (รายละเอียดทุกหน้าจอ) · [../STANDALONE.md](../STANDALONE.md) · [../DEPLOY.md](../DEPLOY.md) (Web + Desktop แบบละเอียด) · [../BUILD.md](../BUILD.md) (สร้างตัวติดตั้ง) · [../INTEGRATION.md](../INTEGRATION.md) (API / Watch folder) · [../ARCHITECTURE.md](../ARCHITECTURE.md)
