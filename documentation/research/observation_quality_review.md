# Candidate observation quality review

## Purpose and scope

The multi-year PM/weather table is a research candidate, not an approved training target or a set of farm measurements. This review preserves every source record and uses a stream-specific empirical 99.5th percentile only to assemble a manual high-tail review queue. It does not classify high readings as invalid, clip them, or remove them.

Run `python -m data_pipeline.validation.review_candidate_quality` to regenerate the ignored intermediate outputs:

- `datasets/intermediate/observation_quality_summary.csv`
- `datasets/intermediate/observation_quality_upper_tail.csv`
- `datasets/intermediate/observation_quality_review.md`

The procedure groups by station, pollutant, and provider source. The quantile uses linear interpolation at `(n - 1) × 0.995`. It reports source coverage in separate 100%, 75–99%, 1–74%, zero, and unreported tiers. A `p99.5` threshold is a descriptive screening cutoff; it is not a regulatory standard or a model preprocessing decision.

## Current audit findings

The 297,217-row candidate file contains finite, nonnegative PM values throughout. The review script writes 1,497 upper-tail rows to a separate review file and preserves their source, timestamp, coverage, and weather fields. There are 16 station/pollutant/source streams; quantiles differ materially between sources and stations, which argues against one global cap. XKDR's coverage is unreported; that category remains distinct from both complete and partial OpenAQ coverage.

For Patna (station `10599`), PM10 OpenAQ stream `12236101` has 6,715 candidate records, an empirical p99.5 review threshold of 246 µg/m³, and a maximum of 961 µg/m³. Its recent 30-day export contains 634 records. The 961 record is at 2026-11-08 20:30 UTC / 2026-11-09 02:00 IST; the preserved OpenAQ API response reports 1 observed 15-minute sample out of 4 expected for that hourly aggregate (25% coverage) and `hasFlags=false`.

This high value occurs during a wider episode: PM10 was 801 at 22:00 IST (75% coverage), then 961 at 02:00 IST (25%), 880 at 03:00, 638 at 04:00, and 509 at 05:00 (the latter three at 100% coverage). The separate PM2.5 sensor records similarly elevated values during the same night, including 964 at 23:00 IST (25% coverage), 845 at 02:00, and 663 at 03:00 (both 100%). The co-occurring episode supports reviewing this as a possible real pollution event, while the single-sample 961/964 hourly aggregates still deserve a coverage caveat. Neither the event pattern nor the provider's no-flag field proves every value is valid.

## Handling recommendation

Keep the source observations unchanged. For exploratory baselines, retain all finite, nonnegative values and carry source coverage as a quality annotation, not as an input feature. Then report a paired sensitivity comparison for OpenAQ using all reported coverage versus complete (100%) coverage, evaluated on the same complete-coverage test targets. Keep XKDR's unreported-coverage streams as a separate source stratum; do not silently classify them as complete or incomplete. Report impacts by station, pollutant, source, and lead time, and do not select a rule based on which one improves the score. High-tail records remain included unless raw provider evidence gives a separate reason to invalidate them.
