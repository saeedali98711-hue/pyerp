"""Fleet / Transport module (الحركة: النقل والعربيات والسواقين).

Models:
  - fleet.vehicle  العربية: اللوحة، النوع، الحمولة، العداد، التراخيص، الحالة
  - fleet.driver   السائق: الرخصة، الهاتف، الحالة
  - fleet.trip     رحلة/حركة نقل: عربية + سائق + وجهة (فرع/عميل) +
                   إذن نقل مرتبط اختيارياً + مسافة وتكاليف (وقود/رسوم/بدلات)
  - fleet.report   لوحة الحركة: أرصدة اليوم والشهر وتكاليف كل عربية/سائق
"""
import datetime
from erp.orm import BaseModel, registry
from erp import fields as f

manifest = {
    "name": "الحركة (النقل)",
    "depends": ["base", "stock"],
}


def _one(model_name, rid):
    if not rid:
        return {}
    M = registry.get(model_name)
    if M is None:
        return {}
    recs = M.read(rid, load=False)
    return recs[0] if recs else {}


def _now():
    return datetime.datetime.now().isoformat(timespec="seconds")


class FleetVehicle(BaseModel):
    _name = "fleet.vehicle"
    _description = "عربية نقل"
    name = f.Char(string="الاسم", required=True)
    plate = f.Char(string="رقم اللوحة")
    vtype = f.Selection(
        [("truck", "شاحنة"), ("van", "فان / ميكروباص"),
         ("pickup", "بيك أب"), ("car", "ملاكي"), ("moto", "موتوسيكل")],
        string="النوع", default="van")
    brand = f.Char(string="الماركة")
    model = f.Char(string="الموديل")
    year = f.Integer(string="سنة الصنع")
    capacity = f.Float(string="الحمولة (كجم)", default=0.0)
    fuel_type = f.Selection(
        [("petrol", "بنزين"), ("diesel", "سولار"), ("gas", "غاز"),
         ("electric", "كهرباء")], string="الوقود", default="diesel")
    odometer = f.Float(string="عداد الكيلومترات", default=0.0)
    driver_id = f.Many2one("fleet.driver", string="السائق الافتراضي")
    license_expiry = f.Date(string="انتهاء الترخيص")
    insurance_expiry = f.Date(string="انتهاء التأمين")
    state = f.Selection(
        [("available", "متاحة"), ("on_trip", "في رحلة"),
         ("maintenance", "صيانة"), ("inactive", "موقوفة")],
        string="الحالة", default="available")
    trips_count = f.Integer(string="عدد الرحلات", compute="_compute_trips")
    total_km = f.Float(string="إجمالي الكيلومترات", compute="_compute_total_km")
    active = f.Boolean(string="نشط", default=True)
    notes = f.Text(string="ملاحظات")
    _order = "name"

    @classmethod
    def _compute_trips(cls, rec):
        trips = registry.get("fleet.trip")
        if trips is None or not rec.get("id"):
            return 0
        return len(trips.search(
            [("vehicle_id", "=", rec["id"]), ("state", "=", "done")]))

    @classmethod
    def _compute_total_km(cls, rec):
        trips = registry.get("fleet.trip")
        if trips is None or not rec.get("id"):
            return 0.0
        rows = trips.read(trips.search(
            [("vehicle_id", "=", rec["id"]), ("state", "=", "done")]), load=False)
        return round(sum(r.get("distance") or 0 for r in rows), 2)


class FleetDriver(BaseModel):
    _name = "fleet.driver"
    _description = "سائق"
    name = f.Char(string="الاسم", required=True)
    phone = f.Char(string="الهاتف")
    national_id = f.Char(string="الرقم القومي")
    license_no = f.Char(string="رقم الرخصة")
    license_class = f.Char(string="درجة الرخصة")
    license_expiry = f.Date(string="انتهاء الرخصة")
    user_id = f.Many2one("res.users", string="حساب الدخول")
    salary = f.Float(string="الراتب الشهري", default=0.0)
    hire_date = f.Date(string="تاريخ التعيين")
    state = f.Selection(
        [("available", "متاح"), ("on_trip", "في رحلة"),
         ("off_duty", "إجازة / راحة"), ("suspended", "موقوف")],
        string="الحالة", default="available")
    trips_count = f.Integer(string="عدد الرحلات", compute="_compute_trips")
    total_km = f.Float(string="إجمالي الكيلومترات", compute="_compute_total_km")
    active = f.Boolean(string="نشط", default=True)
    notes = f.Text(string="ملاحظات")
    _order = "name"

    @classmethod
    def _compute_trips(cls, rec):
        trips = registry.get("fleet.trip")
        if trips is None or not rec.get("id"):
            return 0
        return len(trips.search(
            [("driver_id", "=", rec["id"]), ("state", "=", "done")]))

    @classmethod
    def _compute_total_km(cls, rec):
        trips = registry.get("fleet.trip")
        if trips is None or not rec.get("id"):
            return 0.0
        rows = trips.read(trips.search(
            [("driver_id", "=", rec["id"]), ("state", "=", "done")]), load=False)
        return round(sum(r.get("distance") or 0 for r in rows), 2)


class FleetTrip(BaseModel):
    _name = "fleet.trip"
    _description = "حركة / رحلة نقل"
    name = f.Char(string="رقم الرحلة", readonly=True)
    vehicle_id = f.Many2one("fleet.vehicle", string="العربية")
    driver_id = f.Many2one("fleet.driver", string="السائق")
    trip_type = f.Selection(
        [("delivery", "توصيل لفرع"), ("transfer", "نقل بين الفروع"),
         ("pickup", "استلام من مورد"), ("customer", "توصيل لعميل"),
         ("other", "أخرى")], string="نوع الحركة", default="delivery")
    picking_id = f.Many2one("stock.picking", string="إذن النقل المرتبط")
    dest_branch_id = f.Many2one("res.branch", string="الفرع الوجهة")
    partner_id = f.Many2one("res.partner", string="العميل / المورد")
    origin_name = f.Char(string="من")
    dest_name = f.Char(string="إلى")
    load_desc = f.Char(string="وصف الحمولة")
    load_weight = f.Float(string="وزن الحمولة (كجم)", default=0.0)
    picking_id = f.Many2one("stock.picking", string="إذن النقل المرتبط")
    requisition_id = f.Many2one("stock.requisition", string="طلب النواقص المرتبط")
    state = f.Selection(
        [("planned", "مخططة"), ("on_trip", "جارية في الطريق"),
         ("done", "مكتملة"), ("cancelled", "ملغاة")],
        string="الحالة", default="planned")
    date_start = f.DateTime(string="موعد الانطلاق")
    date_end = f.DateTime(string="موعد الوصول")
    start_km = f.Float(string="عداد بداية الرحلة", default=0.0)
    end_km = f.Float(string="عداد نهاية الرحلة", default=0.0)
    distance = f.Float(string="المسافة (كم)", default=0.0)
    fuel_cost = f.Float(string="تكلفة الوقود", default=0.0)
    tolls = f.Float(string="رسوم / كارتات", default=0.0)
    driver_allowance = f.Float(string="بدل السائق ومصاريفه", default=0.0)
    other_cost = f.Float(string="مصاريف أخرى", default=0.0)
    total_cost = f.Float(string="إجمالي التكلفة", compute="_compute_total_cost")
    user_id = f.Many2one("res.users", string="المسؤول")
    notes = f.Text(string="ملاحظات")
    _order = "id desc"

    @classmethod
    def _compute_total_cost(cls, rec):
        return round((rec.get("fuel_cost") or 0) + (rec.get("tolls") or 0)
                     + (rec.get("driver_allowance") or 0)
                     + (rec.get("other_cost") or 0), 2)

    @classmethod
    def create(cls, vals):
        vals = dict(vals)
        if not vals.get("name"):
            vals["name"] = cls._next_ref("TRIP/")
        return super().create(vals)

    @classmethod
    def _free_unit(cls, trip, vehicle_state="available", driver_state="available"):
        veh = _one("fleet.vehicle", trip.get("vehicle_id"))
        if veh and veh.get("state") == "on_trip":
            cls_v = registry.get("fleet.vehicle")
            cls_v.write(veh["id"], {"state": vehicle_state})
        drv = _one("fleet.driver", trip.get("driver_id"))
        if drv and drv.get("state") == "on_trip":
            registry.get("fleet.driver").write(
                drv["id"], {"state": driver_state})

    @classmethod
    def action_start(cls, oid):
        trip = cls.read(oid, load=False)[0]
        if trip["state"] != "planned":
            raise ValueError("الرحلة يجب أن تكون مخططة لبدء التحرك")
        veh = _one("fleet.vehicle", trip.get("vehicle_id"))
        if veh.get("state") == "maintenance":
            raise ValueError("العربية في الصيانة — لا يمكن بدء الرحلة بها")
        if veh.get("state") == "on_trip":
            raise ValueError("العربية في رحلة أخرى بالفعل")
        drv = _one("fleet.driver", trip.get("driver_id"))
        if drv.get("state") == "suspended":
            raise ValueError("السائق موقوف — لا يمكن بدء الرحلة به")
        if drv.get("state") == "on_trip":
            raise ValueError("السائق في رحلة أخرى بالفعل")
        vals = {"state": "on_trip", "date_start": trip.get("date_start") or _now()}
        if veh and not trip.get("start_km"):
            vals["start_km"] = veh.get("odometer") or 0.0
        cls.write(oid, vals)
        if veh:
            registry.get("fleet.vehicle").write(veh["id"], {"state": "on_trip"})
        if drv:
            registry.get("fleet.driver").write(drv["id"], {"state": "on_trip"})
        return True

    @classmethod
    def action_finish(cls, oid):
        trip = cls.read(oid, load=False)[0]
        if trip["state"] != "on_trip":
            raise ValueError("الرحلة ليست جارية — لا يمكن إنهاؤها")
        vals = {"state": "done", "date_end": trip.get("date_end") or _now()}
        start_km = trip.get("start_km") or 0.0
        end_km = trip.get("end_km") or 0.0
        if end_km and start_km and end_km > start_km:
            vals["distance"] = round(end_km - start_km, 2)
        cls.write(oid, vals)
        veh = _one("fleet.vehicle", trip.get("vehicle_id"))
        if veh:
            vvals = {"state": "available"}
            if end_km and end_km > (veh.get("odometer") or 0):
                vvals["odometer"] = end_km
            registry.get("fleet.vehicle").write(veh["id"], vvals)
        drv = _one("fleet.driver", trip.get("driver_id"))
        if drv and drv.get("state") == "on_trip":
            registry.get("fleet.driver").write(drv["id"], {"state": "available"})
        return True

    @classmethod
    def action_cancel(cls, oid):
        trip = cls.read(oid, load=False)[0]
        if trip["state"] == "done":
            raise ValueError("لا يمكن إلغاء رحلة مكتملة")
        was_on_trip = trip["state"] == "on_trip"
        cls.write(oid, {"state": "cancelled"})
        if was_on_trip:
            cls._free_unit(trip)
        return True


class FleetReport(BaseModel):
    _name = "fleet.report"
    _description = "تقارير الحركة"
    name = f.Char(string="العنوان")

    @classmethod
    def dashboard(cls):
        today = datetime.date.today()
        month = today.strftime("%Y-%m")
        Veh = registry.get("fleet.vehicle")
        Drv = registry.get("fleet.driver")
        Trip = registry.get("fleet.trip")

        def _name_of(model, rid, fields=("name",)):
            r = _one(model, rid)
            for fd in fields:
                if r.get(fd):
                    return r[fd]
            return ""

        vehicles = Veh.read(Veh.search([]), load=False) if Veh else []
        drivers = Drv.read(Drv.search([]), load=False) if Drv else []
        trips = Trip.read(Trip.search([], order="id desc"), load=False) if Trip else []

        def _trip_row(t):
            return {
                "ref": t.get("name") or ("#" + str(t["id"])),
                "state": t.get("state") or "",
                "type": t.get("trip_type") or "",
                "vehicle": _name_of("fleet.vehicle", t.get("vehicle_id"),
                                     ("plate", "name")),
                "driver": _name_of("fleet.driver", t.get("driver_id")),
                "branch": _name_of("res.branch", t.get("dest_branch_id")),
                "to": t.get("dest_name") or "",
                "date_start": t.get("date_start") or "",
                "date_end": t.get("date_end") or "",
                "distance": t.get("distance") or 0.0,
                "total_cost": round((t.get("fuel_cost") or 0) + (t.get("tolls") or 0)
                                     + (t.get("driver_allowance") or 0)
                                     + (t.get("other_cost") or 0), 2),
            }

        done = [t for t in trips if t.get("state") == "done"]
        month_trips = [t for t in done
                       if ((t.get("date_end") or t.get("date_start") or "")[:7] == month)]
        by_vehicle = {}
        by_driver = {}
        for t in done:
            m = (t.get("date_end") or t.get("date_start") or "")[:7] == month
            if not m:
                continue
            vk = t.get("vehicle_id")
            e = by_vehicle.setdefault(vk, {
                "vehicle": _name_of("fleet.vehicle", vk, ("plate", "name")),
                "trips": 0, "km": 0.0, "fuel": 0.0, "costs": 0.0})
            e["trips"] += 1
            e["km"] += t.get("distance") or 0
            e["fuel"] += t.get("fuel_cost") or 0
            e["costs"] += ((t.get("fuel_cost") or 0) + (t.get("tolls") or 0)
                           + (t.get("driver_allowance") or 0) + (t.get("other_cost") or 0))
            dk = t.get("driver_id")
            d = by_driver.setdefault(dk, {
                "driver": _name_of("fleet.driver", dk),
                "trips": 0, "km": 0.0, "allowance": 0.0, "costs": 0.0})
            d["trips"] += 1
            d["km"] += t.get("distance") or 0
            d["allowance"] += t.get("driver_allowance") or 0
            d["costs"] += ((t.get("fuel_cost") or 0) + (t.get("tolls") or 0)
                           + (t.get("driver_allowance") or 0) + (t.get("other_cost") or 0))
        for e in list(by_vehicle.values()) + list(by_driver.values()):
            for k in ("km", "fuel", "costs", "allowance"):
                if k in e:
                    e[k] = round(e[k], 2)

        alerts = []

        def _alert(kind, label, name, val):
            if not val:
                return
            try:
                exp = datetime.date.fromisoformat(str(val)[:10])
            except Exception:
                return
            days = (exp - today).days
            if days <= 30:
                alerts.append({"kind": kind, "name": name, "field": label,
                               "expiry": str(val)[:10], "days_left": days})

        for v in vehicles:
            nm = v.get("plate") or v.get("name") or ""
            _alert("عربية", "انتهاء الترخيص", nm, v.get("license_expiry"))
            _alert("عربية", "انتهاء التأمين", nm, v.get("insurance_expiry"))
        for d in drivers:
            _alert("سائق", "انتهاء الرخصة", d.get("name") or "", d.get("license_expiry"))

        active = [_trip_row(t) for t in trips if t.get("state") == "on_trip"]
        return {
            "vehicles": {
                "total": len(vehicles),
                "available": sum(1 for v in vehicles if v.get("state") == "available"),
                "on_trip": sum(1 for v in vehicles if v.get("state") == "on_trip"),
                "maintenance": sum(1 for v in vehicles if v.get("state") == "maintenance"),
            },
            "drivers": {
                "total": len(drivers),
                "available": sum(1 for d in drivers if d.get("state") == "available"),
                "on_trip": sum(1 for d in drivers if d.get("state") == "on_trip"),
            },
            "trips_active_count": len(active),
            "trips_today": sum(1 for t in trips
                                if (t.get("date_start") or "")[:10] == today.isoformat()),
            "month": {
                "trips": len(month_trips),
                "km": round(sum(t.get("distance") or 0 for t in month_trips), 2),
                "fuel": round(sum(t.get("fuel_cost") or 0 for t in month_trips), 2),
                "costs": round(sum((t.get("fuel_cost") or 0) + (t.get("tolls") or 0)
                                    + (t.get("driver_allowance") or 0)
                                    + (t.get("other_cost") or 0)
                                    for t in month_trips), 2),
            },
            "active_trips": active,
            "recent_trips": [_trip_row(t) for t in trips[:10]],
            "by_vehicle": sorted(by_vehicle.values(), key=lambda x: -x["km"]),
            "by_driver": sorted(by_driver.values(), key=lambda x: -x["km"]),
            "alerts": sorted(alerts, key=lambda x: x["days_left"]),
        }


def setup():
    """سماح بالرحلة المخططة دون تحديد عربية/سائق (تُعَيَّن لاحقًا عند بدء الرحلة)."""
    from erp import db
    for col in ("vehicle_id", "driver_id"):
        try:
            db.execute(f'ALTER TABLE "fleet_trip" ALTER COLUMN "{col}" DROP NOT NULL')
        except Exception:
            # قاعدة حديثة (العمود قابل للإفراغ أصلاً) أو إصدار.sqlite لا يدعم التعديل — نُتجاهل بأمان
            pass
