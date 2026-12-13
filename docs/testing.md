# Testing Guide & Verification Matrix

All unit, API, browser, and Terraform tests below run **offline** (no AWS credentials, Docker registry, or live AWS charges required). Live AWS acceptance scripts live strictly under [tests/integration/](../tests/integration/) and run opt-in via `--run-live`.

## Test Suite Summary

| Suite | Command | Count | AWS Required |
| --- | --- | ---: | --- |
| Unit tests (`tests/unit/`) | `.\.venv\Scripts\python.exe -m pytest tests/unit -W error` | 160 | No (Moto mocks & Pillow) |
| API contract & journey tests (`tests/api/`) | `.\.venv\Scripts\python.exe -m pytest tests/api -W error` | 62 | No (Moto DynamoDB/SQS/S3) |
| Evidence archive integrity | `.\.venv\Scripts\python.exe scripts/audit_evidence.py` | 157 files (7,110 IDs) | No |
| Frontend Chrome E2E & WCAG | `$env:PIXELFLOW_BROWSER="chrome"; npm --prefix frontend test` | 23 | No (local mock & IndexedDB) |
| Terraform mocked suites | `terraform -chdir=terraform test` (+ `infra/site`, `infra/state`) | 40 (`37 + 2 + 1`) | No (Terraform mocks) |
| Live AWS integration suites | `python -m tests.integration.<module> --run-live` | 7 modules | **Yes** (live AWS charges apply) |

## Live Integration Modules (Require AWS Credentials)

Do **not** invoke integration tests on shared production traffic. They require an authorized AWS CLI session (`pixelflow-temporary`, `ap-south-1`).

| Module | Purpose |
| --- | --- |
| [s3_sqs_events.py](../tests/integration/s3_sqs_events.py) | Verify `ObjectCreated` S3 -> SQS delivery, output isolation, visibility timeout, and SQS DLQ redrive |
| [sqs_worker_flow.py](../tests/integration/sqs_worker_flow.py) | Verify live worker polling, 50-image batch processing, crash recovery, and corrupt-image DLQ routing |
| [dlq_lease_recovery.py](../tests/integration/dlq_lease_recovery.py) | Verify DynamoDB leases, competing workers, pause/crash recovery, and DLQ reconciler |
| [ecs_service_e2e.py](../tests/integration/ecs_service_e2e.py) | Upload 102 test images to live ECS service, test `StopTask` replacement, verify 102 thumbnails |
| [docker_worker_local.py](../tests/integration/docker_worker_local.py) | Run local Linux container with scoped STS federation token against live AWS SQS/S3/DynamoDB |
| [monitoring_alarms.py](../tests/integration/monitoring_alarms.py) | Verify CloudWatch metric filters, dashboard widgets, DLQ monitoring, and alarms during load |
| [cloudwatch_dashboard.py](../tests/integration/cloudwatch_dashboard.py) | Query CloudWatch Logs Insights saved queries and export dashboard metric series |

## Run Offline Verification (PowerShell)

```powershell
$python = '.\.venv\Scripts\python.exe'
& $python -V
& $python -m pip check
& $python -m pytest tests/unit/test_image_processor.py tests/unit/test_local_tools.py -v --no-header -W error
$LASTEXITCODE
```

Expect Python 3.12, no broken requirements, **37 passed** for those two modules and **222 passed** across the full offline Python suite (`160` unit + `62` API). The `tests/unit` suite also includes [offline S3/SQS mock checks](../tests/unit/test_s3_sqs_events.py), worker lifecycle tests, and Moto DynamoDB metadata checks. Warnings fail this run so unexpected decoder warnings are visible. The tests clear the five image configuration variables within each test and restore them afterwards.

For any single case, copy its full identifier from the collection listing, including brackets. Quote it as shown. The same commands work for every row below.

```powershell
& $python -m pytest tests/unit --collect-only -q
& $python -m pytest -v 'tests/unit/test_image_processor.py::test_thumbnail_and_metadata[portrait]'
& $python -m pytest -v tests/unit/test_local_tools.py::test_batch_100
& $python -m pytest -v -k 'test_missing_tail'
```

The portrait and batch commands each run one test. The final command runs all three cut-off formats. Substitute any function name from the tables after `-k` to run that group. Tests marked **deselected** were outside the filter.

## Processor checks

See [test_image_processor.py](../tests/unit/test_image_processor.py). Every successful geometry case reopens and decodes the returned JPEG, checks RGB mode, validates both sets of dimensions and file lengths, and checks that metadata can be serialized and elapsed time is nonnegative.

| Function and case | What must happen |
| --- | --- |
| `test_thumbnail_and_metadata[landscape]` | 1200 × 800 JPEG becomes 300 × 200. |
| `test_thumbnail_and_metadata[portrait]` | 600 × 1200 JPEG becomes 150 × 300. |
| `test_thumbnail_and_metadata[square]` | 900 × 900 JPEG becomes 300 × 300. |
| `test_thumbnail_and_metadata[png]` | 640 × 480 PNG becomes 300 × 225. |
| `test_thumbnail_and_metadata[webp]` | 480 × 640 WebP becomes 225 × 300. |
| `test_thumbnail_and_metadata[small]` | A 31 × 17 PNG stays 31 × 17. |
| `test_thumbnail_and_metadata[large]` | A 4000 × 3000 JPEG becomes 300 × 225. |
| `test_exif_rotation_and_metadata_removal` | EXIF orientation 6 puts red above blue, yields 150 × 300 and removes the artist tag. Stored width remains 800 in metadata. |
| `test_transparency` (PNG, WebP) | Transparent black becomes white. Half-transparent red becomes pink within JPEG rounding tolerance. |
| `test_palette_transparency` | A transparent palette entry becomes white. |
| `test_missing_tail` (JPEG, PNG, WebP) | Removing the final two bytes produces `INVALID_IMAGE`. |
| `test_png_checksum` | A flipped checksum bit produces `INVALID_IMAGE`. |
| `test_unsupported_format` | A valid GIF produces `UNSUPPORTED_FORMAT`. |
| `test_animated_image` | A two-frame PNG produces `ANIMATED_IMAGE`. |
| `test_limits_before_decode` | Exact byte and pixel limits pass. Exceeding either by one yields `BYTE_LIMIT` or `PIXEL_LIMIT` before pixel loading. |
| `test_pillow_bomb_guard` (warning, error) | A temporarily lowered Pillow threshold exercises both paths safely with a 10 × 10 fixture. Both yield `PIXEL_LIMIT`. |
| `test_webp_before_open` (VP8, VP8L, VP8X) | Lossy, lossless and extended WebP pass at the exact limit. One excess pixel triggers rejection before Pillow opens the file. |
| `test_environment_overrides` | All five settings are honored. A 160 × 60 box yields 120 × 60 and the JPEG quantization tables match quality 35. |
| `test_bad_environment` (five cases) | Reject quality 101, zero width, nonnumeric height, negative bytes and zero pixels. Each error names the offending variable. |

## Local tools and batch checks

See [test_local_tools.py](../tests/unit/test_local_tools.py). These tests launch the scripts with the same interpreter that runs pytest.

| Function | Expected result |
| --- | --- |
| `test_batch_100` | Generate and process 100 textured files. All nine format and shape pairings occur. All 100 outputs decode, fit the box, preserve aspect ratio and leave source bytes unchanged. |
| `test_seed_and_dimensions` (solid, textured, noise) | Fixed 42 × 89 PNG. Same seed gives identical bytes in the same environment. A different seed changes them. |
| `test_corrupt_dataset` | Reject all five files. Empty PNG gives `EMPTY_IMAGE`. Random bytes, text disguised as JPEG, half a JPEG and an invalid PNG header give `INVALID_IMAGE`. |
| `test_cli_uses_content_and_preserves_files` | A PNG named .jpg is detected as PNG. Writing to the input path returns 2 and preserves the original. |
| `test_cli_rejection` | Text disguised as JPEG gives error JSON, exit 1 and no thumbnail. |
| `test_generator_guards` | Zero count, excessive area and an existing destination are refused. Existing bytes stay intact. |

## Make your own fixtures

```powershell
$fixtures = "samples/fixtures-$([guid]::NewGuid())"
& $python load-testing/generate_images.py --output "$fixtures/valid" --count 9 --width 800 --height 600 --formats JPEG PNG WEBP --complexity textured --seed 42
& $python load-testing/generate_corrupted.py --output "$fixtures/corrupt" --seed 42
Get-ChildItem "$fixtures/valid", "$fixtures/corrupt"
```

Expect nine valid and five invalid files. A fresh output directory avoids collisions. Mixed layout cycles the long and short sides, swaps them for portrait and uses the shorter side for squares. Use unequal sides for a mix. Use `--layout fixed` for exact width and height. The generator caps area at 16 million pixels and each side at 16383 for codec compatibility. An encoded image can still exceed the processor's byte limit.

`--count` accepts positive integers including 100, 500, 1000 and 2000. Files are generated one at a time. Check available disk space before increasing counts. Solid fills are useful for geometry, textured samples combine gradients, edges and noise, and noise stresses compression. All are synthetic. These tests establish local correctness only. They measure neither cloud throughput nor performance on real photographs.

## Short demonstration

1. Run the [README example](../README.md#run-locally-in-powershell). Compare the original and thumbnail in a viewer. The aspect ratio stays 4 to 3. Use the printed sizes to compute percentage reduction as `100 * (1 - thumbnailSize / originalSize)`.
2. Run the truncated case and show the error code and missing output. Explain that a readable header alone does not prove the image can be decoded.
3. Run the portrait test and the 100-file test. Explain why the processor returns bytes and metadata separately. A future storage adapter can write the image and record just the small metadata fields.
4. Explain why the byte and pixel limits are separate. A 4000 × 3000 photo has 12 million pixels. One four-byte-per-pixel buffer takes about 46 MiB before temporary copies, even if its JPEG is much smaller.

## Troubleshooting and evidence

- **Wrong Python or missing package** — use the explicit interpreter above and run `& $python -m pip install -r requirements-dev.txt`. To recreate the environment on a new machine, follow the [setup instructions](../README.md#run-locally-in-powershell).
- **WebP unavailable** — check `& $python -c "from PIL import features; print(features.check('webp'))"`. Expect `True`. Install a Pillow wheel with WebP support for Python 3.12.
- **Import error for worker** — start from the folder containing `worker` and use `-m worker`.
- **LOCAL_ERROR** — check the source path, permissions, settings and whether the destination exists. Pick a new output path.
- **Unexpected rejection** — inspect the error code, encoded file length, dimensions and active environment overrides. Unknown data and unrecognized formats may share `INVALID_IMAGE`.
- **Failed assertion** — repeat the failing identifier with `-vv -x` to see inputs and the first mismatch.

The [saved unit test log](evidence/phase-1-pytest.txt) is the historical baseline. Run the full current offline suite without modifying repository evidence:

```powershell
& $python -m pytest tests/unit tests/api -q -W error
& $python -m ruff check worker backend scripts tests load-testing
& $python -m ruff format --check worker backend scripts tests load-testing
& $python -m mypy --explicit-package-bases worker backend scripts tests load-testing
```
