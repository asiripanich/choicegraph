#!/bin/bash
# all formats x tests, cold then warm; one fresh process per run
out=${1:-results/results.jsonl}
mkdir -p results
for t in ${TESTS:-open full_all gather_1m gather_10k rows_100}; do
 for f in omx_default omx_default_pytables omx_f32_gzip omx_f32_raw omx_f32_contig npy zarr_lz4 zarr_zstd feather feather_lz4 parquet; do
  for m in cold warm; do
   [ "$t" = open ] && [ "$m" = warm ] && continue
   timeout 1200 python3 scripts/bench.py $f $t $m >> $out 2>> results/errors.log || echo "{\"format\":\"$f\",\"test\":\"$t\",\"mode\":\"$m\",\"error\":true}" >> $out
  done
 done
done
echo DONE >> results/errors.log
