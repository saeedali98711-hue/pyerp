# أدوات مجانية داعمة لـ PyERP

تم تنزيل أدوات رسمية مفتوحة المصدر (ملف exe واحد، بدون تثبيت) في مجلد `tools\`.
الملفات التنفيذية غير مرفوعة على GitHub (مثل `cloudflared\` و`pg\`) — لإعادة تنزيلها على أي جهاز:

```
powershell -ExecutionPolicy Bypass -File tools\download-tools.ps1
```

السكربت يحمّل من GitHub الرسمي ويتحقق من SHA256 قبل الاستخراج.

## الأدوات

| الأداة | الإصدار | الفائدة |
|---|---|---|
| **restic** | 0.20.0 | نسخ احتياطي مشفّر مع إزالة التكرار والتنظيف التلقائي (7 يومي / 4 أسبوعي / 6 شهري) |
| **Caddy** | 2.11.9 | Reverse proxy مع HTTPS تلقائي (بديل الشهادات اليدوية) |
| **rclone** | 1.76.1 | رفع النسخ الاحتياطي خارج الجهاز (Google Drive / OneDrive / S3) |

مدمج أصلاً في النظام ولا يحتاج تنزيل: PostgreSQL مرفق (`pg\` على منفذ 5433)،
Cloudflare Tunnel (`cloudflared\`)، Tailscale، إرسال بريد SMTP (`smtplib`)،
وتحقق ثنائي 2FA/TOTP داخلي. لا يوجد Docker/Node على هذا الجهاز، لذلك الأدوات المختارة exe مفردة.

## النسخ الاحتياطي

- نسخة قاعدة البيانات العادية (موجودة من قبل): `backup.bat` ← ملف `.sql` في `backups\`
- نسخة كاملة مشفّرة: `backup-full.bat`
  - يحتاج متغير بيئة `RESTIC_PASSWORD` (كلمة سر قوية) — يُضبط مرة واحدة:
    `setx RESTIC_PASSWORD "كلمة-سر-قوية"`
  - **تنبيه:** بدون كلمة السر هذه لا يمكن استعادة نسخ restic أبداً. احفظها في مكان آمن.
  - المستودع الافتراضي `backups-restic\repo` — الأفضل توجيهه لقرص خارجي عبر
    `RESTIC_REPOSITORY` (مثال: `D:\pyerp-backup\repo`)
- نسخة خارج الجهاز (سحابة): `backup-offsite.bat`
  - الإعداد مرة واحدة: `tools\rclone.exe config` ثم إنشاء remote باسم `pyerpbackups`
    (Google Drive مجاني حتى 15GB)

## الاستعادة

`restore.bat` — يعرض ملفات `backups\*.sql`، يأخذ أولاً نسخة أمان من القاعدة الحالية
(`backups\pre-restore_*.sql`)، ثم يحذف القاعدة ويعيد إنشاءها من الملف المختار.
**أوقف سيرفر PyERP أولاً** قبل التشغيل.

## البروكسي / HTTPS

`start-caddy.bat` يشغّل Caddy من `tools\Caddyfile`:

- تجربة محلية: `https://localhost:8443` ← PyERP على `127.0.0.1:8069` (شهادة محلية تلقائية)
- دومين حقيقي: فك تعليق كتلة الدومين في `tools\Caddyfile` ووجّه DNS لعنوان الجهاز،
  وافتح منفذي 80/443 — الشهادة تُجدد تلقائياً.

ملحوظة: الوصول الحالي للفروع عبر Tailscale Funnel / Cloudflare Tunnel يعمل ولا يتعارض مع Caddy.

## فحص سريع

`health-check.bat` — يفحص `/api/ping` ومنفذ PostgreSQL 5433 والمنافذ المستمعة.

## ملحوظة تبعيات Python

تمت إضافة الحزم الناقصة من `requirements.txt`: ‏`reportlab`, `lxml`, `arabic-reshaper`, `python-bidi`
(كانت مستخدمة في توليد PDF/QWeb وغير مكتوبة — أي تثبيت جديد بدونها كان سيفشل).
