"""Unit tests for the ingestion scripts. Run: pytest -q"""
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ingestion"))

from upload_to_gcs import object_name  # noqa: E402
from validate_data import normalise_header, validate  # noqa: E402

HEADER = ("Row ID,Order ID,Order Date,Ship Date,Ship Mode,Customer ID,Customer Name,"
          "Segment,City,State,Country,Postal Code,Market,Region,Product ID,Category,"
          "Sub-Category,Product Name,Sales,Quantity,Discount,Profit,Shipping Cost,"
          "Order Priority")


def row(rid, oid="CA-1", od="01-01-2014", sd="03-01-2014", qty="2", sales="100",
        disc="0.1", profit="10", cat="Technology", pid="P-1", cid="C-1"):
    return (f"{rid},{oid},{od},{sd},Standard Class,{cid},Ann Lee,Consumer,Pune,"
            f"Maharashtra,India,,APAC,Central Asia,{pid},{cat},Phones,Phone X,"
            f"{sales},{qty},{disc},{profit},5.5,High")


def write(tmp_path, lines):
    p = tmp_path / "gs.csv"
    p.write_text("\n".join([HEADER, *lines]) + "\n", encoding="utf-8")
    return p


def failed(report, name):
    return next(c for c in report["checks"] if c["check"] == name)["failed_rows"]


def test_header_normalisation():
    assert normalise_header("Sub-Category") == "sub_category"
    assert normalise_header(" Row ID ") == "row_id"
    assert normalise_header("SubCategory") == "sub_category"


def test_clean_file_passes(tmp_path):
    report, _ = validate(write(tmp_path, [row(1), row(2, oid="CA-2", pid="P-2")]))
    assert report["status"] == "PASS"
    assert report["row_count"] == 2
    assert report["date_formats"]["order_date"]["format"] == "%d-%m-%Y"


def test_row_level_issues_are_reported_not_blocking(tmp_path):
    lines = [
        row(1),
        row(2, oid="CA-2", qty="-1"),                      # negative quantity
        row(3, oid="CA-3", od="31-02-2014"),               # invalid date
        row(4, oid="CA-4", od="05-01-2014", sd="01-01-2014"),  # ship before order
        row(5, oid="CA-5", disc="1.5"),                    # bad discount
        row(6, oid="CA-6", cat=" technology"),             # inconsistent label
        row(7, oid="CA-7", profit="-50"),                  # legit loss
        row(8),                                            # duplicate of row 1
    ] + [row(100 + i, oid=f"OK-{i}", pid=f"P-{i}") for i in range(30)]  # clean bulk
    report, _ = validate(write(tmp_path, lines))
    assert report["status"] == "PASS"  # nothing structural is wrong
    assert failed(report, "quantity_positive") == 1
    assert failed(report, "order_date_parseable") == 1
    assert failed(report, "ship_date_not_before_order_date") == 1
    assert failed(report, "discount_between_0_and_1") == 1
    assert failed(report, "category_labels_consistent") == 1
    assert failed(report, "no_exact_duplicate_lines") == 1
    assert report["negative_profit_rows"] == 1


def test_missing_required_column_blocks(tmp_path):
    p = tmp_path / "bad.csv"
    p.write_text("Order ID,Sales\nCA-1,100\n", encoding="utf-8")
    report, _ = validate(p)
    assert report["status"] == "FAIL"


def test_malformed_row_blocks(tmp_path):
    report, _ = validate(write(tmp_path, [row(1), "2,CA-2,only,three"]))
    assert report["status"] == "FAIL"
    assert failed(report, "consistent_field_count") == 1


def test_cp1252_file_detected(tmp_path):
    p = tmp_path / "gs.csv"
    p.write_bytes(("\n".join([HEADER, row(1).replace("Ann Lee", "Zoë Müller")]) + "\n")
                  .encode("cp1252"))
    report, _ = validate(p)
    assert report["encoding"] == "cp1252"
    assert report["status"] == "PASS"


def test_object_name_is_hive_partitioned():
    assert object_name("global_superstore", date(2026, 12, 14)) == (
        "raw/global_superstore/ingest_date=2026-12-14/global_superstore_20261214.csv")


# --------------------------------------------------------------------------- #
# load_to_bigquery.py (sandbox ingestion path)
# --------------------------------------------------------------------------- #
from datetime import datetime, timezone  # noqa: E402

import load_to_bigquery as lb  # noqa: E402


def test_bq_safe_columns_replaces_invalid_names():
    assert lb.bq_safe_columns(["order_id", "记录数", "1st"]) == [
        "order_id", "extra_col_1", "extra_col_2"]


def test_partition_decorator():
    assert lb.partition_decorator("p.sales_raw.raw_x", date(2026, 12, 14)) == \
        "p.sales_raw.raw_x$20261214"


def test_payload_keeps_raw_values_and_adds_lineage(tmp_path):
    p = tmp_path / "gs.csv"
    p.write_bytes(("\n".join([HEADER, row(1).replace("Ann Lee", "Zoë"),
                              row(2, qty="-1")]) + "\n").encode("cp1252"))
    report, _ = validate(p)
    cols = lb.bq_safe_columns(report["columns_normalised"])
    data, n = lb.build_payload(p, report, cols, date(2026, 12, 14),
                               datetime(2026, 12, 14, 10, 0, tzinfo=timezone.utc))
    text = data.decode("utf-8")
    assert n == 2
    assert text.splitlines()[0].endswith("_ingest_date,_source_file,_source_sha256,_loaded_at")
    assert "Zoë" in text                       # transcoded to UTF-8
    assert ",-1," in text                            # bad values NOT fixed in raw
    assert "2026-12-14,gs.csv," in text


def test_raw_table_is_partitioned_and_load_truncates_partition_only():
    schema = lb.build_raw_schema(["order_id", "sales"])
    table = lb.build_raw_table("p.sales_raw.raw_x", schema)
    assert table.time_partitioning.field == "_ingest_date"
    assert [f.field_type for f in schema][:2] == ["STRING", "STRING"]
    cfg = lb.build_load_config(schema)
    assert cfg.write_disposition == "WRITE_TRUNCATE"
    assert cfg.max_bad_records == 0


def test_timestamp_style_dates_are_recognised(tmp_path):
    p = write(tmp_path, [row(1, od="2014-06-18 00:00:00.000", sd="2014-06-20 00:00:00.000")])
    report, _ = validate(p)
    assert report["status"] == "PASS"
    assert report["date_formats"]["order_date"]["format"] == "%Y-%m-%d %H:%M:%S.%f"
    assert report["date_range"]["order_date"] == ["2014-06-18", "2014-06-18"]


def test_unrecognised_date_format_blocks(tmp_path):
    p = write(tmp_path, [row(1, od="June 18th 2014"), row(2, oid="CA-2", od="18th of June")])
    report, _ = validate(p)
    assert report["status"] == "FAIL"
    assert failed(report, "order_date_format_recognised") == 1
