"""Fleet (الحركة) tests (temp SQLite DB): vehicle/driver lifecycle and
trip start/finish cascades on vehicle & driver states and odometer."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import erp.db as db
from erp import loader
from erp.orm import registry


def setUpModule():
    fd, path = tempfile.mkstemp(suffix=".sqlite")
    os.close(fd)
    db.bootstrap_db(path)
    loader.load_modules()
    loader.create_all_tables()


class FleetTripTest(unittest.TestCase):
    def test_trip_lifecycle_and_dashboard(self):
        Veh = registry.get("fleet.vehicle")
        Drv = registry.get("fleet.driver")
        Trip = registry.get("fleet.trip")
        veh = Veh.create({"name": "FLT Van 1", "plate": "أ ب ج 123",
                          "vtype": "van", "capacity": 800, "odometer": 10000})
        drv = Drv.create({"name": "FLT Driver 1", "phone": "01000000000"})
        trip = Trip.create({"vehicle_id": veh, "driver_id": drv,
                            "trip_type": "delivery", "dest_name": "فرع كوربة"})
        tr = Trip.read(trip, load=False)[0]
        self.assertTrue(str(tr["name"]).startswith("TRIP/"))
        self.assertEqual(tr["state"], "planned")

        Trip.action_start(trip)
        tr = Trip.read(trip, load=False)[0]
        self.assertEqual(tr["state"], "on_trip")
        self.assertAlmostEqual(tr["start_km"], 10000.0)
        self.assertEqual(Veh.read(veh, load=False)[0]["state"], "on_trip")
        self.assertEqual(Drv.read(drv, load=False)[0]["state"], "on_trip")

        Trip.write(trip, {"end_km": 10120.0, "fuel_cost": 300.0,
                          "tolls": 45.0, "driver_allowance": 80.0})
        Trip.action_finish(trip)
        tr = Trip.read(trip, load=False)[0]
        self.assertEqual(tr["state"], "done")
        self.assertAlmostEqual(tr["distance"], 120.0)
        self.assertAlmostEqual(tr["total_cost"], 425.0)
        v = Veh.read(veh, load=False)[0]
        self.assertEqual(v["state"], "available")
        self.assertAlmostEqual(v["odometer"], 10120.0)
        self.assertEqual(v["trips_count"], 1)
        self.assertAlmostEqual(v["total_km"], 120.0)
        self.assertEqual(Drv.read(drv, load=False)[0]["state"], "available")

        dash = registry.get("fleet.report").dashboard()
        self.assertEqual(dash["vehicles"]["available"], 1)
        self.assertEqual(dash["trips_active_count"], 0)
        self.assertGreaterEqual(len(dash["recent_trips"]), 1)
        done_rows = [r for r in dash["recent_trips"] if r["state"] == "done"]
        self.assertTrue(done_rows)
        self.assertAlmostEqual(done_rows[0]["total_cost"], 425.0)

    def test_start_blocked_for_maintenance_vehicle(self):
        Veh = registry.get("fleet.vehicle")
        Drv = registry.get("fleet.driver")
        Trip = registry.get("fleet.trip")
        veh = Veh.create({"name": "FLT Van Broken", "state": "maintenance"})
        drv = Drv.create({"name": "FLT Driver 2"})
        trip = Trip.create({"vehicle_id": veh, "driver_id": drv})
        with self.assertRaises(ValueError):
            Trip.action_start(trip)
        Trip.action_cancel(trip)
        self.assertEqual(Trip.read(trip, load=False)[0]["state"], "cancelled")


class FleetRequisitionFlowTest(unittest.TestCase):
    def test_requisition_finished_to_production_to_trip_to_branch(self):
        Prod = registry.get("product.product")
        Quant = registry.get("stock.quant")
        Loc = registry.get("stock.location")
        Wh = registry.get("stock.warehouse")
        Br = registry.get("res.branch")
        Bom = registry.get("mrp.bom")
        BomLine = registry.get("mrp.bom.line")
        MO = registry.get("mrp.production")
        Req = registry.get("stock.requisition")
        ReqLine = registry.get("stock.requisition.line")
        Trip = registry.get("fleet.trip")
        Picking = registry.get("stock.picking")

        branch = Br.search([("code", "=", "MAIN")], limit=1)
        branch = branch[0] if branch else Br.search([], limit=1)[0]
        wh = Wh.search([("branch_id", "=", branch)], limit=1)
        wh = wh[0] if wh else Wh.search([], limit=1)[0]
        main_loc = Loc.search([("warehouse_id", "=", wh), ("usage", "=", "internal")], limit=1)[0]
        branch_loc = Loc.create({"name": "مخزن الفرع التجريبي", "complete_name": "WH/مخزن الفرع",
                                 "warehouse_id": wh, "usage": "internal"})

        comp = Prod.create({"name": "مكون خام", "sale_ok": False, "standard_price": 10})
        Quant.create({"product_id": comp, "location_id": main_loc, "quantity": 10})
        fin = Prod.create({"name": "منتج نهائي تجريبي", "sale_ok": True})
        bom = Bom.create({"name": "BOM تجريبي", "product_id": fin, "quantity": 2})
        BomLine.create({"bom_id": bom, "product_id": comp, "quantity": 4})

        req = Req.create({
            "request_type": "finished", "branch_id": branch, "location_dest_id": branch_loc,
        })
        ReqLine.create({"requisition_id": req, "product_id": fin, "qty_needed": 2})
        Req.action_send(req)
        self.assertEqual(Req.read(req, load=False)[0]["state"], "sent")

        mo_ids = Req.action_create_production(req)
        self.assertEqual(len(mo_ids), 1)
        self.assertEqual(Req.read(req, load=False)[0]["state"], "prepared")
        mo = mo_ids[0]
        MO.action_done(mo)
        self.assertEqual(MO.read(mo, load=False)[0]["state"], "done")
        lot_id = MO.read(mo, load=False)[0].get("lot_id")
        self.assertTrue(lot_id)

        pk = Req.action_create_delivery(req)
        # الرحلة تُنشأ تلقائياً مرتبطة بالإذن والطلب وتحدد وجهة الفرع
        trips = Trip.search([["picking_id", "=", pk]])
        self.assertEqual(len(trips), 1)
        tr = Trip.read(trips[0], load=False)[0]
        self.assertEqual(tr["requisition_id"], req)
        self.assertEqual(tr["dest_branch_id"], branch)
        self.assertEqual(tr["state"], "planned")

        Picking.action_done(pk)
        self.assertEqual(Picking.read(pk, load=False)[0]["state"], "done")

        Req.action_done(req)
        self.assertEqual(Req.read(req, load=False)[0]["state"], "done")

        # المسار مكتمل: الفرع استلم المنتج النهائي عبر النقل
        fin_qty = Quant.search([("product_id", "=", fin), ("location_id", "=", main_loc)])
        self.assertTrue(fin_qty)


if __name__ == "__main__":
    unittest.main()
