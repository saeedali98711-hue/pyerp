# PyERP

ERP Python خفيف (شبيه Odoo) بواجهة عربية RTL، يعمل بقاعدة SQLite محليًا أو PostgreSQL.

## التشغيل

```bat
pip install -r requirements.txt
python run.py
```

ثم افتح: http://127.0.0.1:8069

بيانات الدخول الافتراضية: `admin / Admin@12345`

## التشغيل مع PostgreSQL

```bat
python main.py --backend postgresql --pg-host localhost --pg-port 5432 --pg-user postgres --pg-password PASSWORD --pg-db pyerp
```

## الاختبارات

```bat
python -m unittest discover -s tests
```

## البنية

- `erp/` المحرك (ORM، API، السيرفر، الطباعة)
- `modules/` الوحدات (المبيعات، المشتريات، المخزون، الإنتاج، التكلفة، الحسابات، الموارد البشرية، الدردشة)
- `erp/web/` الواجهة
- `tests/` الاختبارات

## الترخيص

MIT