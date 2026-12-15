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


if __name__ == "__main__":
    unittest.main()
