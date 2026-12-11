"""Offline development check for original Webb products; not a science verdict."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re

PUBLIC_MIRROR = "https://stpubdata.s3.amazonaws.com/jwst/public"
BLOCK, CARD, LIMIT = 2880, 80, 4_000_000
# These are exact published public product keys, not user-provided network URLs.
VISITS = {
    "2023_f1550c": ("02243007001", "2023-07-03", "* eps Ind", "F1550C", "4QPM_1550"),
    "2023_f1065c": ("02243008001", "2023-07-03", "* eps Ind", "F1065C", "4QPM_1065"),
    "2025_f1140c": ("05037002001", "2025-05-10", "* eps Ind", "F1140C", "4QPM_1140"),
    "reference_2025": ("05037003001", "2025-05-10", "V* DI Tuc", "F1140C", "4QPM_1140"),
}
KEYS = frozenset(("FILENAME", "TELESCOP", "INSTRUME", "PROGRAM", "OBSERVTN", "VISIT_ID",
                  "DATE-OBS", "TARGNAME", "FILTER", "CORONMSK", "EXP_TYPE"))
FITS_STRING = re.compile(r"= '((?:[^']|'')*)'\s*(?:/.*)?$")


def filename(visit, acquisition=False):
    suffix = "02101_00001_mirimage_cal" if acquisition else "04101_00001_mirimage_rate"
    return f"jw{visit}_{suffix}.fits"


def object_url(visit, name):
    return f"{PUBLIC_MIRROR}/jw{visit[:5]}/jw{visit}/{name}"


def read_original(path):
    with path.open("rb") as input_file:
        data = input_file.read(LIMIT + 1)
    if not BLOCK < len(data) <= LIMIT or len(data) % BLOCK:
        raise ValueError(f"Expected a bounded, block-aligned FITS file: {path.name}")
    return data


def primary_header(data):
    """Read a strict selected subset of strings, not HDUs, pixels or the full FITS specification."""
    if data[:CARD].decode("ascii", "replace").split("/", 1)[0].strip() != "SIMPLE  =                    T":
        raise ValueError("Missing FITS SIMPLE primary card")
    values = {}
    for offset in range(CARD, min(len(data), 64 * BLOCK), CARD):
        card = data[offset:offset + CARD].decode("ascii")
        key = card[:8].strip()
        if card == "END".ljust(CARD):
            stop = (offset // BLOCK + 1) * BLOCK
            required = KEYS - {"CORONMSK"} if values.get("EXP_TYPE") == "MIR_TACQ" else KEYS
            if not required.issubset(values) or stop >= len(data):
                raise ValueError("Incomplete primary FITS identity or missing image bytes")
            if data[offset + CARD:stop].strip(b" "):
                raise ValueError("Nonblank FITS primary header padding")
            return values
        if key not in KEYS:
            continue
        match = FITS_STRING.fullmatch(card[8:].rstrip())
        if key in values or not match:
            raise ValueError(f"Missing or ambiguous FITS keyword value: {key}")
        values[key] = match[1].replace("''", "'").strip()
    raise ValueError("Missing terminator in bounded FITS primary header")


def expected_header(visit_spec):
    visit, date, target, band, mask = visit_spec
    return {
        "FILENAME": filename(visit), "TELESCOP": "JWST", "INSTRUME": "MIRI",
        "PROGRAM": visit[:5], "OBSERVTN": visit[5:8], "VISIT_ID": visit,
        "DATE-OBS": date, "TARGNAME": target, "FILTER": band, "CORONMSK": mask,
        "EXP_TYPE": "MIR_4QPM",
    }


def mismatches(header, expected):
    return sorted(key for key, value in expected.items() if header.get(key) != value)


def inspected(directory, visit, name):
    data = read_original(directory / name)
    header = primary_header(data)
    if header["FILENAME"] != name or header["VISIT_ID"] != visit:
        raise ValueError(f"File name or visit disagrees with the primary FITS header: {name}")
    return {"url": object_url(visit, name), "bytes": len(data), "sha256": sha256(data).hexdigest(),
            "header": header}


def run(directory):
    products = {}
    for case, spec in VISITS.items():
        visit = spec[0]
        item = inspected(directory, visit, filename(visit))
        wrong = mismatches(item["header"], expected_header(spec))
        if wrong:
            raise ValueError(f"Public product {case} differs in: {', '.join(wrong)}")
        products[case] = item
    visit = VISITS["2025_f1140c"][0]
    acquired = inspected(directory, visit, filename(visit, acquisition=True))
    expected = expected_header(VISITS["2025_f1140c"])
    negative = {
        "wrong_epoch_product": mismatches(products["2023_f1065c"]["header"], expected),
        "same_epoch_reference_star": mismatches(products["reference_2025"]["header"], expected),
        "same_visit_target_acquisition": mismatches(acquired["header"], expected),
    }
    required = {
        "wrong_epoch_product": {"PROGRAM", "DATE-OBS", "FILTER"},
        "same_epoch_reference_star": {"OBSERVTN", "TARGNAME"},
        "same_visit_target_acquisition": {"EXP_TYPE", "FILTER"},
    }
    if acquired["header"]["EXP_TYPE"] != "MIR_TACQ" or any(
        not want.issubset(negative[key]) for key, want in required.items()
    ):
        raise ValueError("A real-product control did not show the expected mismatch")
    return {
        "scope": "original_public_fits_primary_header_identity_development_only",
        "products": products,
        "target_acquisition_control": acquired,
        "rejected_as_2025_science_product": negative,
        "scientific_verdict": None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, nargs="?", help="Directory holding the five original FITS files")
    parser.add_argument("--list-urls", action="store_true")
    args = parser.parse_args()
    if args.list_urls:
        for visit, *_ in VISITS.values():
            print(object_url(visit, filename(visit)))
        visit = VISITS["2025_f1140c"][0]
        print(object_url(visit, filename(visit, acquisition=True)))
    elif args.directory:
        print(json.dumps(run(args.directory), indent=2, sort_keys=True))
    else:
        parser.error("Supply an original-file directory or --list-urls")


if __name__ == "__main__":
    main()
