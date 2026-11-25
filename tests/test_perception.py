"""Perception: simulated VLM captions -> structured detections."""
from drone_analyst.models import Activity
from drone_analyst.perception import find_zone, parse_description


def one(text, zone="Main Gate"):
    dets = parse_description(text, zone)
    assert len(dets) == 1, dets
    return dets[0]


def test_truck_logged_correctly():
    d = one("Blue Ford F150 truck parked at garage")
    assert (d.kind, d.subtype) == ("vehicle", "truck")
    assert d.label == "Blue Ford F150"
    assert d.entity_id == "veh:blue-ford-f150"
    assert d.zone == "Garage" and d.activity == Activity.PARKED


def test_f_dash_150_normalised_to_same_identity():
    assert one("Blue Ford F-150 truck enters gate").entity_id == "veh:blue-ford-f150"


def test_plate_overrides_descriptive_identity():
    d = one("Silver Honda Civic ABC-1234 parked at driveway")
    assert d.entity_id == "veh:abc-1234" and d.plate == "ABC-1234"


def test_person_with_clothing_descriptor():
    d = one("Person in dark hoodie loitering at main gate")
    assert d.kind == "person" and d.entity_id == "person:dark-hoodie"
    assert d.activity == Activity.LOITER and d.zone == "Main Gate"


def test_person_without_clothing_is_unknown():
    assert one("A man walking near the garage").entity_id == "person:unknown"


def test_delivery_van_is_not_a_person():
    d = one("White Amazon van enters driveway")
    assert d.kind == "vehicle" and d.entity_id == "veh:white-amazon-van"


def test_multiple_clauses_in_one_frame():
    dets = parse_description("Delivery person in uniform carrying package to front door; White Amazon van parked at driveway", "Driveway")
    kinds = {d.kind: d for d in dets}
    assert kinds["person"].zone == "Front Door" and kinds["person"].activity == Activity.CARRYING
    assert kinds["vehicle"].zone == "Driveway" and kinds["vehicle"].activity == Activity.PARKED


def test_mixed_clause_person_only_verbs_do_not_leak_to_vehicle():
    dets = {d.kind: d for d in parse_description("Man in grey jacket carrying toolbox from Blue Ford F150 truck into garage", "Garage")}
    assert dets["person"].activity == Activity.CARRYING
    assert dets["vehicle"].activity != Activity.CARRYING


def test_intrusion_and_suspicious_vocabulary():
    assert one("Person in dark hoodie climbing over perimeter fence").activity == Activity.INTRUSION
    assert one("Person crouching near the shed, looking around").activity == Activity.SUSPICIOUS
    assert one("Man forcing the door at garage").activity == Activity.INTRUSION


def test_idle_frames_yield_no_detections():
    assert parse_description("No activity along perimeter fence", "Perimeter Fence") == []


def test_hazards_and_gate_state():
    kinds = {d.entity_id for d in parse_description("Smoke and flames visible at shed", "Shed")}
    assert kinds == {"hazard:smoke", "hazard:fire"}
    d = one("Main gate still open, no vehicle present")
    assert d.kind == "state" and d.entity_id == "state:main-gate-open"


def test_animal():
    d = one("Fox crossing the backyard")
    assert d.kind == "animal" and d.zone == "Backyard"


def test_zone_falls_back_to_telemetry_location():
    assert one("Person standing still", zone="Driveway").zone == "Driveway"
    assert find_zone("walking along the perimeter fence into the backyard") == "Perimeter Fence"


def test_exit_vs_enter():
    assert one("Blue Ford F150 truck exits through main gate").activity == Activity.EXIT
    assert one("Blue Ford F150 truck enters through main gate").activity == Activity.ENTER
