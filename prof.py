"""cProfile wrapper around bench.py."""
import cProfile
import io
import pstats
import runpy
import sys

target = sys.argv[1] if len(sys.argv) > 1 else "bench.py"
rank = sys.argv[2] if len(sys.argv) > 2 else "tottime"
count = sys.argv[3] if len(sys.argv) > 3 else "30"
sys.argv = [target] + (sys.argv[4:] if len(sys.argv) > 4 else [])

profile = cProfile.Profile()
profile.enable()
runpy.run_path(target, run_name="__main__")
profile.disable()
stream = io.StringIO()
pstats.Stats(profile, stream=stream).sort_stats(rank).print_stats(int(count))
text = stream.getvalue()
print("\n=== PROFILE (top %s by %s) ===" % (count, rank))
print(text[:12000])