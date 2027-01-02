export PYTHONPATH=trial
tests="tests/test_browser_tab.py"; pick="model_is_run or every_view or another_example or data_with_an or one_python_does"
sysctl hw.memsize hw.ncpu hw.model; sw_vers
run() { uv run --group browser pytest -p again -q -n 0 -s --tb=line --browser webkit $tests -k "$pick" 2>&1 | grep -E "^TRIAL|^(FAILED|ERROR) |passed|failed"; }
if [ "$1" = long ]; then TIMES=60 DEADLINE=46 run; sleep 20; uv run python trial/reports.py
else end=$(( $(date +%s) + 46*60 )); n=0; while [ $(date +%s) -lt $end ]; do n=$((n+1)); echo "ROUND $n"; TIMES=1 run; sleep 3; uv run python trial/reports.py; done; fi
sleep 15; uv run python trial/reports.py
log show --last 60m --style compact --predicate 'eventMessage CONTAINS[c] "jetsam" OR eventMessage CONTAINS "memorystatus: kill"' 2>/dev/null | grep -i "webkit\|kill" | tail -20 | cut -c1-250
exit 0
