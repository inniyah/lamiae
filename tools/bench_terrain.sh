#!/bin/sh
# Compare the frame rate of the same hills built three ways:
#   hills      cubes shaped from a height function (tools/examples/hills.py)
#   levels     cubes by levels, Populous style (tools/examples/levels.py)
#   hillsmesh  a smooth mesh in 16 tiles (tools/examples/hills_mesh.py)
#
#   tools/bench_terrain.sh [path to lamiae64.bin] [seconds]
#
# Run it from the repository. It generates the three maps in a scratch home
# folder (it doesn't touch ~/.lamiae), opens the engine once per map at the
# given size (BENCH_SIZE, 1280x720 by default) with no frame cap and vsync
# off, stands at the same spot looking the same way in first person, and
# prints the average frames per second over the given time (10 by default)
# after a few seconds to settle.

BIN=${1:-./build/lamiae64.bin}
SECS=${2:-10}
SIZE=${BENCH_SIZE:-1280x720}
HOMEDIR=${TMPDIR:-/tmp}/lamiae-bench
rm -rf "$HOMEDIR"
mkdir -p "$HOMEDIR/games/platformer/maps"

python3 tools/examples/hills.py "$HOMEDIR/games/platformer/maps/hills.ogz" || exit 1
python3 tools/examples/levels.py "$HOMEDIR/games/platformer/maps/levels.ogz" || exit 1
python3 tools/examples/hills_mesh.py "$HOMEDIR" hillsmesh > /dev/null || exit 1
for m in hills levels; do
	cp games/platformer/maps/side-art.cfg "$HOMEDIR/games/platformer/maps/$m-art.cfg"
done

for m in hills levels hillsmesh; do
	cat > "$HOMEDIR/bench.cfg" <<EOF
maxfps 0
vsync 0
newgame platformer
sleep 2500 [map $m]
sleep 4500 [camprofile 0; moveprofile 0; thirdperson 0; hudline ""]
benchsum = 0
benchn = 0
benchsample = [benchsum = (+f \$benchsum (getfps 1)); benchn = (+ \$benchn 1)]
benchloop = [benchsample; if (< \$benchn $((SECS * 5))) [sleep 200 [benchloop]] [echo (format "BENCH %1 %2 fps" $m (divf \$benchsum \$benchn)); quit]]
sleep 7000 [benchloop]
EOF
	"$BIN" -u"$HOMEDIR" -w${SIZE%x*} -h${SIZE#*x} -x"exec $HOMEDIR/bench.cfg" 2>&1 | grep '^BENCH'
done
